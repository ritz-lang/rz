#!/usr/bin/env python3
"""Enum-layout differential harness: ritz0's result is the reference (AGAST #5383).

The defect class (#5336, #5341) is an enum payload whose declared aggregate is
lost: `Some(t.cells[i])` loads a `%Cell` and stores it as `i64`, or ritz0 picks
the wrong `Option<Struct>` monomorph and reads a field from the wrong offset.
Both compilers must agree with ritz0, and the IR must type every payload store
with the aggregate it actually stores.

Each `.ritz` file under `corpus/` is a freestanding program: it builds an enum
with an aggregate payload, then prints what it read back -- payload values,
`sizeof`, and struct-field offsets taken through a pointer.  For each fixture
the harness:

* compiles it with ritz0 and with ritz1;
* links each `.ll` (clang, `-nostdlib`) and runs it, capturing stdout and the
  exit status;
* reads the emitted IR: a scalar `store` of an aggregate-typed value, or into a
  named-aggregate pointer, is the defect; each enum's tag width must match
  ritz0's, and ritz0's payload store types are pinned in `expected.json`.

`expected.json` records ritz0's observation per fixture as the golden
reference.  Its `known_fail` entries cite the open ticket a fixture is expected
to disagree on: a fixture that disagrees is excused, and one that now agrees
fails until its entry is removed (strict xpass, like known-failures/*.toml).
Regenerate the reference (the `known_fail` entries are preserved) with:

    python3 tools/enum_layout/driver.py --write-expected

The harness needs clang, the ritz1 binary and the runtime start
object; `make enum-layout-diff` builds the last two, and the pytest skips
(non-gating) when any of them is absent.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
RITZ_ROOT = HERE.parents[1]  # tools/enum_layout -> tools -> projects/ritz
CORPUS = HERE / "corpus"
EXPECTED = HERE / "expected.json"
RITZ0 = RITZ_ROOT / "ritz0" / "ritz0.py"
RITZ1_SELFHOSTED = RITZ_ROOT / "ritz1" / "build" / "ritz1"
# The runtime start object ritz1's `main` links against.  `make -C runtime`
# writes it under runtime/; `make -C ritz1 bootstrap` writes an identical copy
# under ritz1/build/, so either is enough to run the harness after a build.
RITZ_START_CANDIDATES = (
    RITZ_ROOT / "runtime" / "ritz_start.x86_64.o",
    RITZ_ROOT / "ritz1" / "build" / "ritz_start.x86_64.o",
)

COMPILE_TIMEOUT_S = 300
LINK_TIMEOUT_S = 120
RUN_TIMEOUT_S = 60

TARGET = "x86_64-unknown-linux-gnu"

# A value type with no aggregate content: an integer, a float, a pointer.
_SCALAR = re.compile(r"^(?:i\d+|half|float|double|bfloat|x86_fp80|fp128|ptr)$")
# One LLVM value type, including the bracketed and braced aggregate forms.
_TYPE = (r'(?:%[-\w.$]+|%"[^"]+"|\[[^\]]*\]|\{[^}]*\}|'
         r"i\d+|half|float|double|bfloat|x86_fp80|fp128|ptr)")
# `%name = <instruction ...>`; the name is an SSA temporary.
_DEF = re.compile(r'^\s*(?P<name>%[-\w.$]+|%"[^"]+")\s*=\s*(?P<rhs>.*)$')
# `store <value-type> <value>, <dest-type> <dest>`; the destination is named.
# A trailing `, !dbg !N` (or other metadata) is allowed.
_STORE = re.compile(
    rf"^\s*store\s+(?P<ty>{_TYPE})\s+(?P<val>.+?),\s*"
    rf'(?P<dest>{_TYPE}\*?)\s+(?P<dname>%[-\w.$]+|%"[^"]+")(?:\s*,.*)?$')
# `%name = type { ... }`, or packed, `<{ ... }>` (an enum with a payload)
_TYPE_BODY = re.compile(
    r'^\s*(?P<name>%[-\w.$]+|%"[^"]+")\s*=\s*type\s*<?\{(?P<body>[^}]*)\}>?\s*$')
_STRUCT_PREFIX = re.compile(r"^(?:struct|enum)\.")
_MODULE_PREFIX = re.compile(r"^ritz_module_\d+\.")
_INT_WIDTH = re.compile(r"^[iu](\d+)$")


_BINARIES = {"ritz0": RITZ0, "ritz1": RITZ1_SELFHOSTED}


def executable(compiler: str) -> Path | None:
    """The compiler binary, or None when it is not built."""
    path = _BINARIES[compiler]
    return path if path.is_file() else None


def start_object() -> Path | None:
    """The runtime start object, from whichever build wrote it first."""
    return next((p for p in RITZ_START_CANDIDATES if p.is_file()), None)


def corpus() -> list[Path]:
    """Every fixture, in a stable order."""
    return sorted(CORPUS.glob("*.ritz"))


@dataclass(frozen=True)
class Observation:
    """What one compiler did with one fixture."""

    status: str  # ok | refused | link-failed | run-failed
    rc: int
    stdout: str
    detail: str
    violations: tuple[tuple[int, str, str], ...]  # (line, why, text)
    payload_stores: tuple[tuple[str, int], ...]  # (normalised type, line)
    tags: dict[str, int]  # ritz0 only: enum name -> tag width in bits
    tags_all: dict[str, int]  # every named type -> first-field width in bits

    def reference(self) -> dict:
        """The part of the observation `expected.json` records."""
        return {
            "status": self.status,
            "rc": self.rc,
            "stdout": self.stdout,
            "detail": self.detail,
            "payload_stores": sorted({ty for ty, _ in self.payload_stores}),
            "tags": dict(sorted(self.tags.items())),
        }


def _normalize_type(ty: str) -> str:
    """A type's spelling without its module prefix: `%Cell` for both
    `%"struct.ritz_module_1.Cell"` (ritz0) and `%Cell` (ritz1)."""
    ty = ty.strip()
    if not ty.startswith("%"):
        return ty  # an array or literal type: spelling is already stable
    name = ty[1:]
    if name.startswith('"') and name.endswith('"'):
        name = name[1:-1]
    name = _STRUCT_PREFIX.sub("", name)
    return _MODULE_PREFIX.sub("", name)


def _raw_type_name(raw: str) -> str:
    inner = raw[1:]
    if inner.startswith('"') and inner.endswith('"'):
        inner = inner[1:-1]
    return inner


def _is_aggregate(ty: str) -> bool:
    ty = ty.strip()
    return ty.startswith("%") or ty.startswith("[") or ty.startswith("{")


def _is_aggregate_pointer(dest: str) -> bool:
    """Is `dest` a pointer to an aggregate (struct, enum or array), which a
    scalar may never be stored into?  `i64*`/`i8*`/`ptr` are not."""
    if not dest.endswith("*"):
        return False
    return _is_aggregate(dest[:-1])


def _defined_type(rhs: str) -> str | None:
    """The result type of an SSA instruction, where it is a value (not a
    pointer), or None when it cannot be read.

    `extractvalue` is deliberately absent: its result is the extracted field's
    type, which the first token is not."""
    m = re.match(
        rf"(?:load|call|phi|select|insertvalue)\s+({_TYPE})", rhs)
    if m:
        return m.group(1)
    m = re.match(
        r"(?:add|sub|mul|udiv|sdiv|urem|srem|and|or|xor|shl|lshr|ashr|"
        r"fadd|fsub|fmul|fdiv|frem)\s+(\S+)", rhs)
    if m:
        return m.group(1)
    if rhs.startswith(("icmp", "fcmp")):
        return "i1"
    if rhs.startswith(("getelementptr", "alloca", "bitcast", "ptrtoint",
                       "inttoptr", "addrspacecast")):
        return "ptr"
    return None


def payload_store_violations(ir: str) -> tuple[tuple[int, str, str], ...]:
    """Store instructions that put a scalar where an aggregate belongs.

    ritz0 spells pointers with their pointee type, so a `store i64 ...,
    %"struct.X"*` is visible on the line.  ritz1 uses opaque `ptr`, so the
    stored value is followed back to the instruction that defined it: a
    `store i64 %.7` where `%.7 = load %Cell` is the #5336 defect.
    """
    types: dict[str, str] = {}
    found: list[tuple[int, str, str]] = []
    for lineno, line in enumerate(ir.splitlines(), 1):
        text = line.strip()
        if text.startswith("define "):
            types.clear()  # register names are per function
        store = _STORE.match(text)
        if store:
            ty = store.group("ty").strip()
            val = store.group("val").strip()
            dest = store.group("dest").strip()
            if _SCALAR.match(ty):
                if _is_aggregate_pointer(dest):
                    found.append((
                        lineno,
                        f"scalar {ty} stored into aggregate pointer {dest}",
                        text))
                elif dest == "ptr" and val.startswith("%"):
                    value_type = types.get(val)
                    if value_type is not None and _is_aggregate(value_type):
                        found.append((
                            lineno,
                            f"scalar {ty} stored of {value_type}-typed {val}",
                            text))
        definition = _DEF.match(text)
        if definition:
            ty = _defined_type(definition.group("rhs").strip())
            if ty is None:
                types.pop(definition.group("name"), None)
            else:
                types[definition.group("name")] = ty
    return tuple(found)


def payload_stores(ir: str) -> tuple[tuple[str, int], ...]:
    """The aggregate value types this IR stores, normalised, with their line."""
    out: list[tuple[str, int]] = []
    for lineno, line in enumerate(ir.splitlines(), 1):
        store = _STORE.match(line.strip())
        if not store:
            continue
        ty = store.group("ty").strip()
        if _SCALAR.match(ty) or ty.endswith("*"):
            continue
        if _is_aggregate(ty):
            out.append((_normalize_type(ty), lineno))
    return tuple(out)


def _type_bodies(ir: str) -> list[tuple[str, str]]:
    """(raw name, first field type) for every `%name = type { ... }` or `<{ ... }>`."""
    out: list[tuple[str, str]] = []
    for line in ir.splitlines():
        m = _TYPE_BODY.match(line.strip())
        if not m:
            continue
        fields = m.group("body").split(",")
        out.append((m.group("name"), fields[0].strip()))
    return out


def enum_tags(ir: str) -> dict[str, int]:
    """Each enum's tag width in bits, from ritz0's IR.

    ritz0 names an enum type `enum.<module>.<name>`, which is how an enum is
    told from a struct here; ritz1 does not, so this is only called on ritz0's
    IR and the test looks ritz1's widths up by the normalised name."""
    out: dict[str, int] = {}
    for raw, first in _type_bodies(ir):
        if not _raw_type_name(raw).startswith("enum."):
            continue
        m = _INT_WIDTH.match(first)
        if m:
            out[_normalize_type(raw)] = int(m.group(1))
    return out


def first_field_widths(ir: str) -> dict[str, int]:
    """Every named type's first-field width in bits, where it is an integer."""
    out: dict[str, int] = {}
    for raw, first in _type_bodies(ir):
        m = _INT_WIDTH.match(first)
        if m:
            out[_normalize_type(raw)] = int(m.group(1))
    return out


def _first_diagnostic(text: str, src: Path) -> str:
    """The first line naming an error, with the fixture's path made stable."""
    for line in text.splitlines():
        if "error" in line.lower():
            return line.replace(f"{src}:", "main.ritz:").strip()
    tail = text.strip().splitlines()
    return tail[-1].replace(f"{src}:", "main.ritz:").strip() if tail else ""


def observe(compiler: str, source: Path, work: Path) -> Observation:
    """Compile, link and run one fixture with one compiler."""
    work.mkdir(parents=True, exist_ok=True)
    src = work / "main.ritz"
    src.write_text(source.read_text())
    ll = work / "main.ll"
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    if compiler == "ritz0":
        cmd = [sys.executable, str(RITZ0), "main.ritz", "-o", "main.ll"]
    else:
        cmd = [str(RITZ1_SELFHOSTED), "main.ritz", "-o", "main.ll"]
    proc = subprocess.run(cmd, cwd=work, env=env, capture_output=True,
                          text=True, timeout=COMPILE_TIMEOUT_S, check=False)
    if proc.returncode != 0 or not ll.exists():
        return Observation(
            "refused", proc.returncode, "",
            _first_diagnostic(proc.stdout + proc.stderr, src), (), (), {},
            {})

    ir = ll.read_text()
    violations = payload_store_violations(ir)
    stores = payload_stores(ir)
    tags = enum_tags(ir) if compiler == "ritz0" else {}
    tags_all = first_field_widths(ir)
    exe = work / "main"
    link = link_ll(compiler, ll, exe)
    if link.returncode != 0:
        return Observation(
            "link-failed", link.returncode, "",
            _first_diagnostic(link.stderr, src), violations, stores, tags,
            tags_all)
    run = subprocess.run([str(exe)], cwd=work, capture_output=True, text=True,
                         timeout=RUN_TIMEOUT_S, check=False)
    status = "ok" if run.returncode == 0 else "run-failed"
    return Observation(status, run.returncode, run.stdout, run.stderr.strip(),
                       violations, stores, tags, tags_all)


def link_ll(compiler: str, ll: Path,
            exe: Path) -> subprocess.CompletedProcess:
    """Link a `.ll` freestanding; ritz1's `main` needs the runtime start."""
    cmd = ["clang", f"--target={TARGET}", str(ll)]
    if compiler != "ritz0":
        start = start_object()
        if start is None:
            raise RuntimeError(
                "the runtime start object is missing; run "
                "`make -C runtime ritz_start.x86_64.o`")
        cmd.append(str(start))
    cmd += ["-o", str(exe), "-nostdlib", "-no-pie"]
    return subprocess.run(cmd, capture_output=True, text=True,
                          timeout=LINK_TIMEOUT_S, check=False)


def load_expected() -> dict:
    return json.loads(EXPECTED.read_text())


def write_expected() -> None:
    """Record ritz0's observation for every fixture, keeping known_fail."""
    previous = load_expected() if EXPECTED.is_file() else {"fixtures": {}}
    fixtures: dict[str, dict] = {}
    with tempfile.TemporaryDirectory(prefix="enum-layout-") as d:
        work = Path(d)
        for source in corpus():
            obs = observe("ritz0", source, work / source.stem / "ritz0")
            entry = obs.reference()
            old = previous["fixtures"].get(source.stem, {})
            if "known_fail" in old:
                entry["known_fail"] = old["known_fail"]
            fixtures[source.stem] = entry
    EXPECTED.write_text(json.dumps({"fixtures": fixtures}, indent=2) + "\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--write-expected", action="store_true",
                    help="regenerate expected.json from ritz0 (keeps known_fail)")
    args = ap.parse_args(argv)
    if args.write_expected:
        write_expected()
        print(f"wrote {EXPECTED}")
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
