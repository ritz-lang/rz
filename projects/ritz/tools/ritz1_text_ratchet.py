#!/usr/bin/env python3
"""Down-only ratchet on how much ritz1's emitter still speaks C text (AGAST #4696).

Milestone M1.5 (#4695): ritz1 is idiomatic Ritz.  Its emitter wrote IR as
`emit_str(s, c"...")` fragments of NUL-terminated text.  A file ported to the
pattern in ritz1/ARCHITECTURE.md "Emitter style" writes whole instructions with
`format_into(s, "...")` and holds text as a StrView.  This counts, per
hand-written file under ritz1/src, what is left of the old form:

    c_literals   `c"..."` literals            (S-TEXT-1: C interop only)
    emit_str     `emit_str(` calls            (the legacy shim)
    malloc       `malloc(` calls              (AGAST #5048: Vec/Box/Arena, not raw;
                 an Allocator's own `a.malloc(` is the owning form, not counted)
    calloc       `calloc(` calls              (zeroed raw allocation: the same
                 bypass as malloc; compile_new<T> on the compile's Arena)
    realloc      `realloc(` calls             (AGAST #5048: no hand-grown arrays)
    free         `free(` calls                (AGAST #5048: an owning type drops;
                 `a.free(` likewise not counted)
    u8_params    `*u8` in fn signatures       (S-PTR-1/2: StrView, not a pointer)
    u8_locals    `*u8` declared by a `var`/`let` (AGAST #5044: a view unwrapped
                 to `*u8` in a body; allocator buffers count too)
    u8_fields    a struct field whose type names `*u8`, a `fn(*u8, ..)` field
                 included (AGAST #5045: text, flags or an opaque handle)
    sys_write    `sys_write(` calls           (text is printed with ritzlib.io's
                 eprints/eprintln, not the raw syscall on an unwrapped view)
    memcmp       `memcmp(` calls              (StrView.eq / starts_with / slice)
    memcpy       `memcpy(` calls              (String.push_str, a Span copy)
    memmove      `memmove(` calls             (String.insert_str)
    i32_flags    a fn `-> i32` whose every value is a 0/1 (the literal, or a
                 bool cast to i32), and a
                 flag-named `i32` param, field or 0/1-initialised local
                 (S-BOOL-2/3: a predicate returns bool, a flag is a bool)
    out_params   a parameter a fn writes its result back through: the
                 standard_report out-param rule, applied to every fn, a
                 private one included (S-RESULT-3: return the value)
    unwrap_sentinel
                 `.unwrap_or(` a negative literal, `-1` or `0 - 1`
                 (S-RESULT-1: `match` the Option, or pass it on with `?`)
    globals      a module-level `var`         (S-ORG-4: state is a field of the
                 context it belongs to, passed to what reads it)
    null_returns an API fn answering "not found" with `return null`
                 (S-OPTION-1: absence is Option<*T>; standard_report's
                 null-return rule, so the two agree)

Each count may go down and may not go up: porting a file lowers its row (lower
the baseline when you do).  A file with no baseline row is pinned at 0.  A
ported file pins 0 in every column, and a count above its pin fails
`make tools-ratchets`.

    ritz1_text_ratchet.py            # compare this tree to the baseline
    ritz1_text_ratchet.py --update   # rewrite the baseline to this tree's counts

`--update` only lowers (the first one writes the file, and the first one after
a column is added seeds that column): it refuses to write a count above its
pin.  The generated parser_gen and tokens_gen are not counted; the generated
lexer_scan_gen is, at 0, so ritzgen's lexer stays Ritz.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_TOOLS = Path(__file__).resolve().parent
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

from standard_report import count_c_literals, out_param_fns, scan_source  # noqa: E402  (needs the path insert)

DEFAULT_SRC = _TOOLS.parent / "ritz1" / "src"
DEFAULT_BASELINE = _TOOLS / "ritz1_text_baseline.json"
GENERATED_MODULES = ("parser_gen", "tokens_gen")
COLUMNS = (
    "c_literals",
    "emit_str",
    "malloc",
    "calloc",
    "realloc",
    "free",
    "u8_params",
    "u8_locals",
    "u8_fields",
    "sys_write",
    "memcmp",
    "memcpy",
    "memmove",
    "i32_flags",
    "out_params",
    "unwrap_sentinel",
    "globals",
    "null_returns",
)

_FN_LINE = re.compile(r"^\s*(?:pub\s+)?fn\s")
_EMIT_STR = re.compile(r"\bemit_str\(")
_MALLOC = re.compile(r"(?<![.\w])malloc\(")
_CALLOC = re.compile(r"(?<![.\w])calloc\(")
_REALLOC = re.compile(r"\brealloc\(")
_FREE = re.compile(r"(?<![.\w])free\(")
# The raw write syscall and libc's memory primitives, called as free fns.
_RAW_CALLS = {name: re.compile(rf"(?<![.\w]){name}\(") for name in ("sys_write", "memcmp", "memcpy", "memmove")}
# `var x: *u8`, `let x: *u8 = ...` or `pub var g: *u8`: the declared type, not
# a cast, starts with `*u8` (a `;` may chain decls).
_U8_DECL = re.compile(r"(?:^|;)\s*(?:pub\s+)?(?:var|let)\s+\w+\s*:\s*\*u8\b")
# A field: an indented `name: <type>` alone on its line (no `=`, no struct
# literal's `{`), whose type names `*u8` anywhere: `p: *u8`, `f: fn(*u8) -> i32`.
_U8_FIELD = re.compile(r"^\s+\w+\s*:\s*[^={]*\*u8\b[^={]*$")

# An Option collapsed to a negative number, which the next line tests for.
_UNWRAP_SENTINEL = re.compile(r"\.unwrap_or\(\s*(?:0\s*)?-\s*\d+\s*\)")

# Module state: a `var` in column 0.
_GLOBAL = re.compile(r"^(?:pub\s+)?var\s")

# What a flag is called: an `is_`/`has_`/`in_` question, or one of the words
# ritz1 uses for a yes/no state.  A counter, index or register goes by another
# name.
_FLAG_NAME = r"(?:(?:is|has|in)_\w+|first|seen|ok|done|found|mute)"
_FLAG_PARAM = re.compile(rf"[(,]\s*{_FLAG_NAME}\s*:\s*i32\b")
_FLAG_FIELD = re.compile(rf"^\s+{_FLAG_NAME}\s*:\s*i32\s*$")
_BIT = r"(?:0|1)"
# A local holds a flag when it starts as a 0/1 literal, a bool cast to i32,
# or an `if .. then 0|1 else 0|1`; one set from a call (a label or a register)
# is not.
_FLAG_LOCAL = re.compile(
    rf"^\s*(?:var|let)\s+{_FLAG_NAME}\s*:\s*i32\s*=\s*"
    rf"(?:{_BIT}|.*\bas\s+i32|if\s.*\bthen\s+{_BIT}\s+else\s+{_BIT})\s*$"
)
_FN_HEAD = re.compile(r"^(\s*)(?:pub\s+)?fn\s+(\w+)")
_RETURN = re.compile(r"^\s*(?:.*=>\s*)?return\b\s*(.*?)\s*$")
_ARM = re.compile(r"^.*=>\s*(.*)$")
_IF_BIT = re.compile(rf"^if\s.*\bthen\s+{_BIT}\s+else\s+{_BIT}$")
# A comparison or a logical operator (not a shift), or a call that answers a
# yes/no question: what a cast to i32 turns from a bool into a 0/1.
_BOOLISH = re.compile(
    r"==|!=|<=|>=|(?<![<>-])[<>](?![<>=])|\b(?:and|or|not)\b"
    r"|\.(?:eq|starts_with|ends_with|contains|is_some|is_none|is_ok|is_err)\("
)
_BOOL_CAST = re.compile(r"^(.*)\bas\s+i32$")


def _is_bit_value(value: str) -> bool:
    """`value` is a 0/1: the literal, an `if .. then 1 else 0`, or a bool
    cast to i32 (`(a == b) as i32`)."""
    value = value.strip()
    if value in ("0", "1") or _IF_BIT.match(value):
        return True
    cast = _BOOL_CAST.match(value)
    return cast is not None and _BOOLISH.search(cast.group(1)) is not None


def _code(line: str) -> str:
    """`line` as code: string contents blanked, a trailing `#` comment cut."""
    out = []
    i, end = 0, len(line)
    while i < end:
        ch = line[i]
        if ch == "#":
            break
        if ch == "'":  # a char literal such as '#' or '\\n'
            j = i + 2 if i + 1 < end and line[i + 1] == "\\" else i + 1
            if j + 1 < end and line[j + 1] == "'":
                i = j + 2
                continue
        if ch == '"':
            i += 1
            while i < end and line[i] != '"':
                i += 2 if line[i] == "\\" else 1
            out.append('""')
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _is_bit_predicate(lines: list[str], head: int) -> bool:
    """True when the fn whose header starts at `lines[head]` is `-> i32` and
    every value it returns is a 0/1 (_is_bit_value)."""
    depth, end, sig = 0, head, ""
    while end < len(lines):
        sig += lines[end]
        depth += lines[end].count("(") - lines[end].count(")")
        end += 1
        if depth <= 0:
            break
    if not re.search(r"->\s*i32\s*$", sig):
        return False
    base = _indent(lines[head])
    body: list[int] = []
    for k in range(end, len(lines)):
        if not lines[k].strip():
            continue
        if _indent(lines[k]) <= base:
            break
        body.append(k)
    if not body:
        return False
    for k in body:
        ret = _RETURN.match(lines[k])
        if ret and not _is_bit_value(ret.group(1)):
            return False
    last = lines[body[-1]].strip()
    if _RETURN.match(last):
        return True
    arm = _ARM.match(last)
    if not _is_bit_value(arm.group(1) if arm else last):
        return False
    # A tail `match`: every arm beside the last must give 0 or 1 too.
    at = _indent(lines[body[-1]])
    for k in reversed(body):
        if _indent(lines[k]) < at:
            break
        other = _ARM.match(lines[k].strip())
        if _indent(lines[k]) == at and other and not _is_bit_value(other.group(1)):
            return False
    return True


def count_i32_flags(text: str) -> int:
    """The i32_flags column: 0/1 predicates and flag-named i32 declarations."""
    lines = [_code(raw).rstrip() for raw in text.split("\n")]
    n = 0
    attr = ""
    for i, line in enumerate(lines):
        head = _FN_HEAD.match(line)
        if head:
            exempt = head.group(2) == "main" or attr in ("[[test]]", "[[test_helper]]")
            if not exempt and _is_bit_predicate(lines, i):
                n += 1
            sig = line
            j = i
            while sig.count("(") > sig.count(")") and j + 1 < len(lines):
                j += 1
                sig += lines[j]
            n += len(_FLAG_PARAM.findall(sig))
        elif _FLAG_FIELD.match(line) or _FLAG_LOCAL.match(line):
            n += 1
        if line.strip():
            attr = line.strip()
    return n


def count_file(text: str) -> dict[str, int]:
    out = dict.fromkeys(COLUMNS, 0)
    out["i32_flags"] = count_i32_flags(text)
    out["out_params"] = len(out_param_fns(text))
    out["null_returns"] = sum(1 for site in scan_source(text, "") if site.key == "null-return")
    for raw in text.split("\n"):
        out["c_literals"] += count_c_literals(raw)
        line = _code(raw)
        out["emit_str"] += len(_EMIT_STR.findall(line))
        out["malloc"] += len(_MALLOC.findall(line))
        out["calloc"] += len(_CALLOC.findall(line))
        out["realloc"] += len(_REALLOC.findall(line))
        out["free"] += len(_FREE.findall(line))
        for name, call in _RAW_CALLS.items():
            out[name] += len(call.findall(line))
        out["unwrap_sentinel"] += len(_UNWRAP_SENTINEL.findall(line))
        out["globals"] += 1 if _GLOBAL.match(line) else 0
        if _FN_LINE.match(line):
            out["u8_params"] += line.count("*u8")
        else:
            out["u8_locals"] += len(_U8_DECL.findall(line))
            out["u8_fields"] += 1 if _U8_FIELD.match(line) else 0
    return out


def measure(src: Path) -> dict[str, dict[str, int]]:
    rows: dict[str, dict[str, int]] = {}
    for f in sorted(src.glob("*.ritz")):
        if f.stem in GENERATED_MODULES:
            continue
        rows[f.stem] = count_file(f.read_text(errors="replace"))
    return rows


def breaches(
    measured: dict[str, dict[str, int]], baseline: dict[str, dict[str, int]], columns: tuple[str, ...] = COLUMNS
) -> list[str]:
    """Every count above its pin, as `<file>.<column>: <n> > pin <p>`."""
    out = []
    for name, row in measured.items():
        pins = baseline.get(name, {})
        for col in columns:
            if row[col] > pins.get(col, 0):
                out.append(f"{name}.{col}: {row[col]} > pin {pins.get(col, 0)}")
    return out


def lowered(measured: dict[str, dict[str, int]], baseline: dict[str, dict[str, int]]) -> dict[str, dict[str, int]]:
    """The baseline with this tree's counts, rows that are all zero dropped."""
    out = {}
    for name, row in measured.items():
        if any(row.values()):
            out[name] = dict(row)
    return out


def load(path: Path) -> dict[str, dict[str, int]]:
    return json.loads(path.read_text())["files"] if path.exists() else {}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--src", type=Path, default=DEFAULT_SRC)
    ap.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    ap.add_argument("--update", action="store_true", help="lower the baseline to this tree")
    args = ap.parse_args(argv)
    measured = measure(args.src)
    baseline = load(args.baseline)
    # The first --update has no baseline to be held to: it writes the tree's
    # counts.  Likewise a column no baseline row has yet (one just added):
    # its first --update seeds it.  A plain
    # check still pins an unseeded column at 0.
    held = COLUMNS
    if args.update:
        held = tuple(c for c in COLUMNS if any(c in row for row in baseline.values()))
    bad = [] if args.update and not args.baseline.exists() else breaches(measured, baseline, held)
    if bad:
        print("ritz1 text ratchet: a count went up (it may only go down):")
        for line in bad:
            print(f"  {line}")
        return 1
    if args.update:
        doc = {
            "comment": "AGAST #4696: per-file counts of the old emitter text form; down-only. "
            "Regenerate with `ritz1_text_ratchet.py --update` after porting a file.",
            "files": lowered(measured, baseline),
        }
        args.baseline.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
        print(f"wrote {args.baseline}")
        return 0
    totals = {c: sum(r[c] for r in measured.values()) for c in COLUMNS}
    print(f"ritz1 text ratchet ok: {totals}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
