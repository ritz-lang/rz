"""ritz1 has no `-> i32`/bool status + out-param helper, any out-name (AGAST #4991).

#4926 ported the `out*` / `*_out` / `**T` ones; ritz1_out_status.py finds the
shape whatever the parameter is called.  See its docstring for the rule.
"""

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ritz1_out_status import (  # noqa: E402
    scan_bool_source,
    scan_bool_tree,
    scan_sentinel_source,
    scan_sentinel_tree,
    scan_source,
    scan_tree,
)
from standard_report import scan_tree as standard_scan  # noqa: E402

RITZ1_SRC = Path(__file__).resolve().parent.parent / "ritz1" / "src"


def _sites(src: str) -> list[str]:
    return [s.split(": ", 1)[1] for s in scan_source(src)]


def _sentinel_sites(src: str) -> list[str]:
    return [s.split(": ", 1)[1] for s in scan_sentinel_source(src)]


# Each shape the rule names, as a minimal fn: (source, expected sites).
FOUND = {
    "scalar out, any name, literal status": (
        "fn f(e: *Expr, vi: *i32) -> i32\n"
        "    *vi = 3\n"
        "    1\n",
        ["f(vi: *i32) -> i32"],
    ),
    "two scalar outs (lo/hi)": (
        "fn f(e: *Expr, lo: *i64, hi: *i64) -> i32\n"
        "    if e == null\n"
        "        return 0\n"
        "    *lo = 0\n"
        "    *hi = 9\n"
        "    1\n",
        ["f(lo: *i64) -> i32", "f(hi: *i64) -> i32"],
    ),
    "value return with a -1 sentinel": (
        "fn f(p: *u8, n: *i32) -> i32\n"
        "    *n = 0\n"
        "    if p == null\n"
        "        return -1\n"
        "    *n = 2\n"
        "    TOK_NE\n",
        ["f(n: *i32) -> i32"],
    ),
    "`0 - 1` sentinel": (
        "fn f(ctx: @&ParseCtx, vi: *i32) -> i32\n"
        "    if ctx == null\n"
        "        return 0 - 1\n"
        "    *vi = 1\n"
        "    found_i\n",
        ["f(vi: *i32) -> i32"],
    ),
    "whole struct stored through `err: *Token`": (
        "fn f(lex: *Lexer, err: *Token) -> i32\n"
        "    if lex.depth > 64\n"
        "        *err = token_new(1)\n"
        "        lex.pos = 0\n"
        "        return 1\n"
        "    0\n",
        ["f(err: *Token) -> i32"],
    ),
    "buffer filled `*(starts + n) =`": (
        "fn f(s: StrView, starts: *i32) -> i32\n"
        "    var n: i32 = 0\n"
        "    if s.len == 0\n"
        "        return -1\n"
        "    *(starts + n) = 0\n"
        "    n\n",
        ["f(starts: *i32) -> i32"],
    ),
    "bool status, mutable-borrow out": (
        "fn f(x:& i32) -> bool\n"
        "    x = 4\n"
        "    true\n",
        ["f(x:& i32) -> bool"],
    ),
}

CLEAN = {
    "Option return": (
        "fn f(e: *Expr) -> Option<i32>\n"
        "    if e == null\n"
        "        return None\n"
        "    Some(3)\n"
    ),
    "context struct mutated field by field": (
        "fn f(lex: *Lexer) -> i32\n"
        "    lex.pos = lex.pos + 1\n"
        "    if lex.pos > 9\n"
        "        return 1\n"
        "    0\n"
    ),
    "a context's own array, not the param": (
        "fn f(ctx: @&ParseCtx, sv: StrView) -> i32\n"
        "    *(ctx.names + ctx.count) = sv\n"
        "    ctx.count = ctx.count + 1\n"
        "    0\n"
    ),
    "value return, counter param (register allocator)": (
        "fn f(out: *String, regs: *i32) -> i32\n"
        "    let r: i32 = *regs\n"
        "    *regs = *regs + 1\n"
        "    r\n"
    ),
    "no status return": (
        "fn f(vi: *i32)\n"
        "    *vi = 3\n"
    ),
    "a *u8 byte buffer is S-PTR-2's, not this rule's": (
        "fn f(buf: *u8) -> i32\n"
        "    *buf = 0\n"
        "    0\n"
    ),
    "test fns are exempt": (
        "[[test]]\n"
        "fn test_f(vi: *i32) -> i32\n"
        "    *vi = 3\n"
        "    0\n"
    ),
}


# Each sentinel-return shape the scan catches: a `-1` "not
# found" return with no out-param, and the `Option<i32>` Ritz form that
# passes.  The status + out-param cases above already cover the with-out-param
# sentinel; these are the no-out-param ones.
SENTINEL_FOUND = {
    "find index returns -1": (
        "fn find(e: *Expr, name_sv: StrView) -> i32\n"
        "    if e == null\n"
        "        return -1\n"
        "    3\n",
        ["find -> i32"],
    ),
    "`0 - 1` sentinel, no out-param": (
        "fn idx(s: StrView) -> i64\n"
        "    if s.len == 0\n"
        "        return 0 - 1\n"
        "    1\n",
        ["idx -> i64"],
    ),
    "a -1 among other literal returns": (
        "fn f(n: i32) -> i32\n"
        "    if n < 0\n"
        "        return -1\n"
        "    if n == 0\n"
        "        return 0\n"
        "    1\n",
        ["f -> i32"],
    ),
}

SENTINEL_CLEAN = {
    "Option return": (
        "fn find(e: *Expr) -> Option<i32>\n"
        "    if e == null\n"
        "        return None\n"
        "    Some(3)\n"
    ),
    "no integer return": (
        "fn f() -> StrView\n"
        '    ""\n'
    ),
    "integer return, no sentinel": (
        "fn f() -> i32\n"
        "    7\n"
    ),
    "Result return": (
        "fn f(ok: bool) -> Result<i32, i32>\n"
        "    if ok then Ok(1) else Err(0)\n"
    ),
    "test fns are exempt": (
        "[[test]]\n"
        "fn test_f() -> i32\n"
        "    return -1\n"
    ),
}


# Integer returns that are really a yes/no answer: both literals are
# present, so it is a decision, not a constant status.
BOOL_FOUND = {
    "return 0/1 literal": (
        "fn is_empty(s: StrView) -> i32\n"
        "    if s.len == 0\n"
        "        return 1\n"
        "    0\n",
        ["is_empty -> i32"],
    ),
    "i64 predicate": (
        "fn has_tag(k: i64) -> i64\n"
        "    match k\n"
        "        3 =>\n"
        "            return 0\n"
        "    return 1\n",
        ["has_tag -> i64"],
    ),
}

BOOL_CLEAN = {
    "already bool": (
        "fn is_empty(s: StrView) -> bool\n"
        "    s.len == 0\n"
    ),
    "constant 1 is not a decision": (
        "fn one() -> i32\n"
        "    1\n"
    ),
    "constant 0 is not a decision": (
        "fn zero() -> i32\n"
        "    if true\n"
        "        return 0\n"
        "    0\n"
    ),
    "a value, not a predicate": (
        "fn code(n: i32) -> i32\n"
        "    n\n"
    ),
    "test fns are exempt": (
        "[[test]]\n"
        "fn test_f() -> i32\n"
        "    if true\n"
        "        return 1\n"
        "    0\n"
    ),
    "main's 0/1 is the exit status": (
        "pub fn main(args: Span<StrView>) -> i32\n"
        "    if args.len == 0\n"
        "        return 1\n"
        "    0\n"
    ),
}


def _bool_sites(src: str) -> list[str]:
    return [s.split(": ", 1)[1] for s in scan_bool_source(src)]


@pytest.mark.unit
@pytest.mark.parametrize("case", sorted(FOUND))
def test_finds_the_shape(case):
    src, want = FOUND[case]
    assert _sites(src) == want


@pytest.mark.unit
@pytest.mark.parametrize("case", sorted(CLEAN))
def test_leaves_the_ritz_shapes(case):
    assert _sites(CLEAN[case]) == []


@pytest.mark.unit
@pytest.mark.parametrize("case", sorted(SENTINEL_FOUND))
def test_finds_the_sentinel_shape(case):
    src, want = SENTINEL_FOUND[case]
    assert _sentinel_sites(src) == want


@pytest.mark.unit
@pytest.mark.parametrize("case", sorted(SENTINEL_CLEAN))
def test_leaves_the_ritz_sentinel_shapes(case):
    assert _sentinel_sites(SENTINEL_CLEAN[case]) == []


@pytest.mark.unit
@pytest.mark.parametrize("case", sorted(BOOL_FOUND))
def test_finds_the_yes_no_predicate(case):
    src, want = BOOL_FOUND[case]
    assert _bool_sites(src) == want


@pytest.mark.unit
@pytest.mark.parametrize("case", sorted(BOOL_CLEAN))
def test_leaves_the_bool_shapes(case):
    assert _bool_sites(BOOL_CLEAN[case]) == []


def _register_counter_pointers() -> list[str]:
    """`@s.fcx.reg_counter` sites: a builder takes the emitter and calls
    s.next_reg(), never a pointer to FnCtx's counter (#6796)."""
    takes = re.compile(r"@\s*s\.fcx\.reg_counter\b")
    return [
        f"{p.name}:{n}"
        for p in sorted(RITZ1_SRC.glob("*.ritz"))
        for n, line in enumerate(p.read_text().splitlines(), 1)
        if takes.search(line)
    ]


def _emitter_ir_out_params() -> list[str]:
    """emitter_ir's builders return their register, no `*T` out-param (#6796)."""
    found = standard_scan([RITZ1_SRC / "emitter_ir.ritz"])
    return [f"{s.path}:{s.line} {s.fn}: {s.detail}" for s in found if s.key == "out-param"]


# One row per DONE WHEN, each a scan of ritz1/src that must find nothing.
RITZ1_RULES = {
    "#5046 predicates return bool (S-BOOL-2)": scan_bool_tree,
    "#4991 no `-> i32`/bool + out-param helper (S-RESULT-3)": scan_tree,
    "#5047 no `-1` sentinel return (S-RESULT-1)": scan_sentinel_tree,
    "#6796 no pointer to the register counter leaves FnCtx": _register_counter_pointers,
    "#6796 emitter_ir has no out-param": _emitter_ir_out_params,
}


@pytest.mark.unit
def test_ritz1_has_no_c_result_shape():
    """Every row of RITZ1_RULES finds no site in ritz1/src, generated files included."""
    failures = {rule: sites for rule, scan in RITZ1_RULES.items() if (sites := scan())}
    assert failures == {}, "\n".join(
        f"{rule}: {len(sites)} site(s)\n  " + "\n  ".join(sites)
        for rule, sites in failures.items())
