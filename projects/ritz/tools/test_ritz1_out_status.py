"""ritz1 has no `-> i32`/bool status + out-param helper, any out-name (AGAST #4991).

#4926 ported the `out*` / `*_out` / `**T` ones; ritz1_out_status.py finds the
shape whatever the parameter is called.  See its docstring for the rule.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ritz1_out_status import scan_source, scan_tree  # noqa: E402


def _sites(src: str) -> list[str]:
    return [s.split(": ", 1)[1] for s in scan_source(src)]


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
        "fn f(ctx: *ParseCtx, vi: *i32) -> i32\n"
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
        "fn f(ctx: *ParseCtx, sv: StrView) -> i32\n"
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
def test_ritz1_has_no_status_out_param_helper():
    """DONE WHEN of #4991: 0 in ritz1/src, generated files included."""
    sites = scan_tree()
    assert sites == [], (
        f"{len(sites)} `-> i32`/bool + out-param helper(s) in ritz1/src; return "
        "Option/Result or a struct of the results (S-RESULT-3):\n  " + "\n  ".join(sites))
