"""A compound assignment's value takes the forms `=`'s does (AGAST #6802).

`s += if c` + its arms, `a[0] += match n` + its arms, `s += 1 + if c` + its
arms: ritz1's grammar read a compound assignment's value as `expr NEWLINE`,
so the block that ends the value in a DEDENT ended the statement early and
the next line failed to parse.  Its three compound forms -- a name, `*e`, and
any other lvalue -- now take `assign_rhs`, the value of a plain `=`.

One row per grammar alternative a block value can reach, spread over the
operator families (each `op=` is one `compound_op` token, so the operators
need not cross the targets).
"""

from __future__ import annotations

import pytest

from test_ref_into_value import COMPILERS
from test_table_rows import assert_refusals, assert_runs

_IF = "if n > 0\n{i}    {a}\n{i}else\n{i}    {b}\n"
_MATCH = "match n\n{i}    3 => {a}\n{i}    _ => {b}\n"


def _body(decl: str, target: str, op: str, rhs: str, tail: str) -> str:
    """`go(n)` declaring `decl`, applying `target op rhs`, returning `tail`."""
    return (f"struct P\n    f: i32\n\nfn go(n: i32) -> i32\n    {decl}\n    {target} {op} {rhs}    {tail}\n\n"
            "pub fn main() -> i32\n    go(3)\n")


def _if(a: str, b: str) -> str:
    return _IF.format(i="    ", a=a, b=b)


def _match(a: str, b: str) -> str:
    return _MATCH.format(i="    ", a=a, b=b)


# name -> (program, exit code)
RUNS = {
    # The ticket's repro: a local, `+=`, a block `if`.
    "local_add_if": (_body("var s: i32 = 0", "s", "+=", _if("1", "2"), "s"), 1),
    "local_sub_match": (_body("var s: i32 = 10", "s", "-=", _match("4", "1"), "s"), 6),
    # A block `if` as the right operand of the value, not the value itself.
    "local_mul_nested_if": (_body("var s: i32 = 2", "s", "*=", "1 + " + _if("2", "5"), "s"), 6),
    # The arms are typed: a wrapping op does not type a bare literal arm.
    "index_wrap_add_match": (_body("var a: [2]i32 = [7, 0]", "a[0]", "+%=", _match("n + 2", "n"), "a[0]"), 12),
    "index_sub_nested_if": (_body("var a: [2]i32 = [9, 0]", "a[0]", "-=", "1 + " + _if("2", "5"), "a[0]"), 6),
    "field_mul_if": (_body("var p: P = P { f: 4 }", "p.f", "*=", _if("3", "5"), "p.f"), 12),
    "field_add_match": (_body("var p: P = P { f: 4 }", "p.f", "+=", _match("3", "5"), "p.f"), 7),
    # `*e op=` is its own alternative of the grammar.
    "deref_add_if": (_body("var s: i32 = 5\n    let q: *i32 = @&s", "*q", "+=", _if("2", "9"), "s"), 7),
    # The block value is followed by more statements at the target's indent.
    "local_add_if_then_more": (_body("var s: i32 = 0", "s", "+=", _if("1", "2") + "    s += 10\n", "s"), 11),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_compound_assign_takes_block_value(tmp_path, compiler):
    assert_runs(compiler, tmp_path, RUNS)


# An `if` with no `else` parses as the value, and is refused at the `if` as
# for `=`, not at the line after it.
REFUSALS = {
    "local_add_open_if": (_body("var s: i32 = 0", "s", "+=", "^if n > 0\n        1\n", "s"),
                          "an `if` with no `else` has no value when its condition is false, so it cannot be "
                          "used as a value here; add an `else` arm"),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_compound_assign_refuses_open_if(tmp_path, compiler):
    assert_refusals(compiler, tmp_path, REFUSALS)
