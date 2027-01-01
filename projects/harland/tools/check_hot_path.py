#!/usr/bin/env python3
"""Fail if netd's packet path can reach an indirect call.

docs/NETWORK_FASTPATH.md section 2: NetSvc is generic over its NIC queue,
its clock and its app wake, so nothing on the packet path calls through a
pointer. This builds /bin/netd keeping its LLVM IR, takes every NetSvc
instance's pass (service, poll, poll_phased) as a root, follows the direct
calls through every module, and fails if a function it reaches makes an
indirect call: a call whose callee is a register, not a function. The
allocator's page hooks are such calls, so a pass that allocates fails too.
A failed check (arithmetic, a slice's bounds) ends netd, so what it calls on
the way out is not the packet path.

    check_hot_path.py              build netd's IR and check it
    check_hot_path.py --ir DIR     check the .ll files already in DIR

Exit: 0 nothing reachable calls indirectly, 1 something does (each path is
printed), 2 an error (no IR, or no root in it).
"""

import contextlib
import os
import re
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set

HARLAND = Path(__file__).resolve().parents[1]
ROOT = HARLAND.parents[1]
RITZ = ROOT / "projects" / "ritz"
SYSTEM = HARLAND / "system"

# The passes netd runs per wake: every instance of each is a root. ritz1's
# symbol for an instance ends in 16 hex digits of a digest of its code.
ROOTS = re.compile(r"^NetSvc\$.*_(service|poll|poll_phased)(__[0-9a-f]{16})?$")

# Where a program that must stop goes: the traps of the checks the compiler
# emits, and the hook ritzlib's own checks end in. None returns.
STOPS = re.compile(r"^(__ritz_\w+_trap|ritz_platform_fatal)$")

_NAME = r'(?:"[^"]*"|[-\w.$]+)'
_DEFINE = re.compile(r"^define\b[^@]*@(" + _NAME + r")\(")
_CALL = re.compile(r"\b(?:call|invoke)\b(.*)$")
# The callee: the first function or register name an argument list follows.
_CALLEE = re.compile(r"([@%])(" + _NAME + r")\(")


class CheckError(Exception):
    """netd's IR could not be made."""


@dataclass
class Fn:
    """One function: the functions it calls directly, and its indirect calls."""
    callees: Set[str] = field(default_factory=set)
    indirect: List[str] = field(default_factory=list)


def _bare(name: str) -> str:
    return name[1:-1] if name.startswith('"') else name


def parse_module(text: str, fns: Dict[str, Fn]) -> None:
    """Add the functions `text` (one module's IR) defines to `fns`. A name
    defined in several modules (a generic instance each one emits) is one
    function: its calls are the union."""
    current: Optional[Fn] = None
    for line in text.splitlines():
        if current is None:
            m = _DEFINE.match(line)
            if m:
                current = fns.setdefault(_bare(m.group(1)), Fn())
            continue
        if line.startswith("}"):
            current = None
            continue
        call = _CALL.search(line)
        if not call:
            continue
        rest = call.group(1)
        if re.search(r"\basm\b", rest.split("(", 1)[0]):
            continue
        callee = _CALLEE.search(rest)
        if not callee:
            continue
        if callee.group(1) == "%":
            current.indirect.append(line.strip())
        else:
            current.callees.add(_bare(callee.group(2)))


def indirect_paths(fns: Dict[str, Fn], roots: List[str]) -> List[str]:
    """For each function reachable from `roots`, but not through STOPS, that
    calls indirectly: the call chain from a root to it and the call, one line
    each."""
    parent: Dict[str, Optional[str]] = {r: None for r in roots}
    queue = list(roots)
    found: List[str] = []
    while queue:
        name = queue.pop(0)
        fn = fns.get(name)
        if fn is None:
            continue                 # declared only: outside netd's IR
        if fn.indirect:
            chain = [name]
            while parent[chain[-1]] is not None:
                chain.append(parent[chain[-1]])
            found.append(" -> ".join(reversed(chain)) + ": " + fn.indirect[0])
        for callee in sorted(fn.callees):
            if callee not in parent and not STOPS.match(callee):
                parent[callee] = name
                queue.append(callee)
    return found


def check(ir_dir: Path) -> int:
    files = sorted(ir_dir.glob("*.ll"))
    if not files:
        print(f"check_hot_path: no .ll files in {ir_dir}", file=sys.stderr)
        return 2
    fns: Dict[str, Fn] = {}
    for f in files:
        parse_module(f.read_text(errors="replace"), fns)
    roots = sorted(n for n in fns if ROOTS.match(n))
    if not roots:
        print(f"check_hot_path: no NetSvc pass in {ir_dir}", file=sys.stderr)
        return 2
    found = indirect_paths(fns, roots)
    for line in found:
        print(f"check_hot_path: indirect call on the packet path: {line}", file=sys.stderr)
    if found:
        return 1
    print(f"check_hot_path: {len(roots)} passes, no indirect call reachable")
    return 0


def build_ir(out: Path) -> Path:
    """Build netd into `out` and return the directory with its modules' IR.
    Nothing in the tree is written: other boots stage from system/build.
    ritz1, the compiler the gate builds packages with, unless COMPILER says
    otherwise. Raises CheckError when it does not build."""
    sys.path.insert(0, str(RITZ))
    import build_pipeline
    import manifest
    import resolve

    # The path `rz` gives a build: the package, then what it depends on.
    paths = [*resolve.dependency_package_dirs(SYSTEM), RITZ]
    os.environ["RITZ_PATH"] = os.pathsep.join(str(p) for p in paths)
    config = manifest.load(SYSTEM / "ritz.toml")
    netd = next(b for b in manifest.plan_binaries(SYSTEM, config).buildable if b.name == "netd")
    with contextlib.redirect_stdout(sys.stderr):
        elf = build_pipeline.compile_freestanding_binary(
            netd, out, SYSTEM, keep_artifacts=True, use_cache=False,
            profile=manifest.get_build_profile(config, None),
            dependencies=resolve.package_import_namespaces(config, SYSTEM),
            source_roots=resolve.package_sources(config),
            compiler=os.environ.get("COMPILER", "ritz1"))
    if elf is None:
        raise CheckError("netd did not build")
    return out / "obj"


def main(argv: List[str]) -> int:
    if len(argv) == 3 and argv[1] == "--ir":
        return check(Path(argv[2]))
    if len(argv) != 1:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix="netd-ir-") as tmp:
        try:
            return check(build_ir(Path(tmp)))
        except CheckError as e:
            print(f"check_hot_path: {e}", file=sys.stderr)
            return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
