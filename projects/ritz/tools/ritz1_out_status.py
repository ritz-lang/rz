#!/usr/bin/env python3
"""ritz1's `-> i32`/bool status + out-param signatures, any out-name (AGAST #4991).

Milestone M1.5 (#4695): ritz1 is idiomatic Ritz.  #4926 ported the helpers
that wrote a result through `out*` / `*_out` / `**T` and returned an integer
status; this finds the shape whatever the parameter is called, so a helper
can't keep the C shape by naming its out-param `vi`, `lo` or `err`.

A site is a non-test fn returning an integer or bool, with a parameter
`p: *T` / `p:& T` / `p: @&T` (not `self`, not a `*u8` byte buffer) that

  (a) the fn writes a *value* back through: the pointee is a scalar,
      StrView/String or a pointer, written any way; or the fn stores a whole
      value, `*p = ...` / `*(p + k) = ...`.  Field writes into a struct the fn
      is handed (`ctx.count = ...`) mutate a context, not an out-param; and
  (b) returns a status: every value it gives is a literal code (`0`, `1`,
      `true`), or some path gives a negative-literal sentinel (`-1`, `0 - 1`).

The Ritz form is `Option<T>` / `Result<T, E>` / a struct of the results
(docs/STANDARD.md S-RESULT-3).  Generated files are scanned too: ritzgen
emits the same shape as hand-written code (tools/ritzgen_py).

#5047 widens the scan: a `-1` / `0 - 1` "not found" sentinel return *without*
an out-param is the same C habit (`int find(...)` returning -1), so it is
counted too and must be `Option<T>` / `Result<T, E>` / an enum (S-RESULT-1).

#5046 adds the yes/no predicate with no out-param: a non-test fn whose
integer return is exactly the literal `0` and the literal `1` is a `bool`
spelled as a code (S-BOOL-2).  A constant `0` or `1` is not a decision, so
it is left to the `-> ()` rule (#4991).  Generated files are scanned too:
`p_expect` and `lexer_same` are the two this catches (tools/ritzgen_py).

    ritz1_out_status.py [DIR]    # list every site set; exit 1 if any
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

_TOOLS = Path(__file__).resolve().parent
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

import standard_report as sr  # noqa: E402  (needs the path insert)

DEFAULT_SRC = _TOOLS.parent / "ritz1" / "src"

# A literal status code: `0`, `1`, `-1`, `true`, `false`.
_LITERAL = re.compile(r"^-?\s*\d+$|^true$|^false$")
# A negative-literal sentinel: `-1`, `- 1`, `0 - 1`.
_SENTINEL = re.compile(r"^(?:-\s*\d+|0\s*-\s*\d+)$")


def _results(fn: sr.Fn) -> list[str]:
    """Every value `fn` can give: each `return X`, and its tail expression."""
    if not fn.body:
        return []
    out = [m.group(1) for _, c in fn.body if (m := sr.RETURN_RE.match(c))]
    base = min(len(c) - len(c.lstrip()) for _, c in fn.body)
    tail = fn.body[-1][1]
    if len(tail) - len(tail.lstrip()) == base:
        t = tail.strip()
        out.append(t[len("return"):].strip() if re.match(r"return\b", t) else t)
    return out


def returns_status(fn: sr.Fn) -> bool:
    """`fn`'s integer/bool return is a status, not a value (rule (b))."""
    if not (fn.ret in sr.INT_TYPES or fn.ret == "bool"):
        return False
    results = _results(fn)
    if any(_SENTINEL.match(r) for r in results):
        return True
    return bool(results) and all(_LITERAL.match(r) for r in results)


def sentinel_return(fn: sr.Fn) -> bool:
    """`fn`'s integer return is a `-1` / `0 - 1` "not found" sentinel.

    The same C habit as a status + out-param helper, but with no out-param:
    `int find(...)` returning -1 for "not found" (AGAST #5047).  The Ritz
    form is `Option<T>` / `Result<T, E>` / an enum (S-RESULT-1).
    """
    if fn.ret not in sr.INT_TYPES:
        return False
    return any(_SENTINEL.match(r) for r in _results(fn))


def out_params(fn: sr.Fn) -> list[str]:
    """The parameters `fn` writes a value back through (rule (a)), as `name: T`."""
    out = []
    for (name, ty), mode in zip(fn.params, fn.modes or [""] * len(fn.params)):
        if name == "self":
            continue
        pointee = sr.out_pointee(ty, mode)
        if pointee is None:
            continue
        writes = [c for _, c in fn.body if sr.assigns(c, name)]
        if not writes:
            continue
        # `*p = v` / `*(p + k) = v`, not `*(p.field + k) = v`.
        whole = re.compile(r"^\s*\*\s*\(?\s*" + re.escape(name) + r"\b(?!\s*\.)")
        if sr.writes_back(pointee) or any(whole.match(c) for c in writes):
            out.append(f"{name}:& {ty}" if mode == "&" else f"{name}: {ty}")
    return out


def scan_source(text: str, path: str = "<src>") -> list[str]:
    """`path:line: fn(param) -> ret` for each site in one source."""
    fns, _, _ = sr.parse_fns(text)
    sites = []
    for fn in fns:
        if fn.is_test or not returns_status(fn):
            continue
        for p in out_params(fn):
            sites.append(f"{path}:{fn.line}: {fn.name}({p}) -> {fn.ret}")
    return sites


def scan_tree(src: Path = DEFAULT_SRC) -> list[str]:
    sites = []
    for p in sorted(src.rglob("*.ritz")):
        sites.extend(scan_source(p.read_text(), str(p.relative_to(src))))
    return sites


def scan_sentinel_source(text: str, path: str = "<src>") -> list[str]:
    """`path:line: fn -> ret` for each sentinel-returning fn in one source."""
    fns, _, _ = sr.parse_fns(text)
    return [
        f"{path}:{fn.line}: {fn.name} -> {fn.ret}"
        for fn in fns
        if not fn.is_test and sentinel_return(fn)
    ]


def scan_sentinel_tree(src: Path = DEFAULT_SRC) -> list[str]:
    """Every `-1` / `0 - 1` "not found" sentinel return in `src` (tests exempt)."""
    sites = []
    for p in sorted(src.rglob("*.ritz")):
        sites.extend(scan_sentinel_source(p.read_text(), str(p.relative_to(src))))
    return sites


# A fn that answers a yes/no question but spells the answer as an integer
# (S-BOOL-2): its every result is the literal 0 or 1, and both occur.  A
# constant `0` or `1` is a status or a count, not a decision, so it is not
# this rule's; the `-> ()` / `Result` rules (#4991) cover it.
_BOOL_RESULTS = frozenset({"0", "1"})


def boolean_result(fn: sr.Fn) -> bool:
    """`fn`'s integer return is a yes/no answer: exactly 0 and 1, never else.

    `main` is exempt: its integer return is the process exit status, which
    the language requires to be `i32` (LANGUAGE_SPEC §5.7).
    """
    if fn.ret not in sr.INT_TYPES or fn.name == "main":
        return False
    return set(_results(fn)) == _BOOL_RESULTS


def scan_bool_source(text: str, path: str = "<src>") -> list[str]:
    """`path:line: fn -> ret` for each integer-returning predicate in one source."""
    fns, _, _ = sr.parse_fns(text)
    return [
        f"{path}:{fn.line}: {fn.name} -> {fn.ret}"
        for fn in fns
        if not fn.is_test and boolean_result(fn)
    ]


def scan_bool_tree(src: Path = DEFAULT_SRC) -> list[str]:
    """Every integer-returning yes/no predicate in `src` (tests exempt)."""
    sites = []
    for p in sorted(src.rglob("*.ritz")):
        sites.extend(scan_bool_source(p.read_text(), str(p.relative_to(src))))
    return sites


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    src = Path(argv[0]) if argv else DEFAULT_SRC
    sites = scan_tree(src)
    for s in sites:
        print(s)
    print(f"{len(sites)} status + out-param site(s)", file=sys.stderr)
    sentinels = scan_sentinel_tree(src)
    for s in sentinels:
        print(s)
    print(f"{len(sentinels)} sentinel-return fn(s)", file=sys.stderr)
    booleans = scan_bool_tree(src)
    for s in booleans:
        print(s)
    print(f"{len(booleans)} integer-returning predicate(s)", file=sys.stderr)
    return 1 if (sites or sentinels or booleans) else 0


if __name__ == "__main__":
    sys.exit(main())
