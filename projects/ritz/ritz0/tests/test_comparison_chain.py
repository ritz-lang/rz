"""Comparison chains (LANGUAGE_SPEC §7.2): the refusals, and a chain that awaits.

`a < b < c` is `a < b and b < c` with `b` evaluated once.  What a chain
computes is ritz0/test/test_comparison_chain.ritz, on all three compilers.  A
chain that isn't one-directional is refused in the same words by all three, at
the first operator that breaks it.  In an async fn the links of a chain run in
different states when a later operand awaits, so the shared operand has to
survive the suspension.
"""

import pytest

import ritz_ast as rast
from parser import COMPARISON_CHAIN_REFUSED, parse
from test_ref_into_value import COMPILERS, _assert_refused, _run

pytestmark = pytest.mark.batched

# name -> the comparison, `^` before the operator refused
REFUSED = {
    "equal_equal": "a == b ^== c",
    "not_equal_then_less": "a != b ^< c",
    "less_then_equal": "a < b ^== c",
    "less_then_not_equal": "a < b ^!= c",
    "up_then_down": "a < b ^> c",
    "down_then_up": "a >= b ^<= c",
    "third_link_turns": "a < b <= c ^> a",
    "equal_between_two_chains": "a < b ^== b < c",
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(REFUSED))
def test_a_mixed_chain_is_refused(compiler, name, tmp_path):
    src = ("pub fn main() -> i32\n    let a: i64 = 1\n    let b: i64 = 2\n    let c: i64 = 3\n"
           f"    if {REFUSED[name]}\n        return 1\n    0\n")
    _assert_refused(compiler, tmp_path, name, src, COMPARISON_CHAIN_REFUSED)


# `trace` holds each `note` digit in the order they ran.
_TRACE = """var trace: i64 = 0

fn note(digit: i64, value: i64) -> i64
    trace = trace * 10 + digit
    value

async fn later(digit: i64, value: i64) -> i64
    note(digit, value)

async fn chain(x: i64) -> bool
    {chain}

pub fn main() -> i32
    let held = await chain({x})
    if held == {held} and trace == {order} then 3 else 1
"""

# name -> (the chain, x, its value, the order its operands ran in)
AWAITS = {
    "shared_awaits": ("0 < await later(1, x) < 9", 5, "true", 1),
    "last_awaits": ("note(1, 1) < note(2, x) < await later(3, 9)", 5, "true", 123),
    # The second link is false only for the shared operand's own value.
    "last_awaits_second_false": ("note(1, 1) < note(2, x) < await later(3, 9)", 9, "false", 123),
    "last_never_awaited": ("note(1, 1) < note(2, x) < await later(3, 9)", 0, "false", 12),
    "all_await": ("await later(1, 1) < await later(2, x) <= await later(3, 9) < await later(4, 10)",
                  9, "true", 1234),
    "all_await_stops": ("await later(1, 1) < await later(2, x) <= await later(3, 9) < await later(4, 10)",
                        10, "false", 123),
    "literal_shared": ("x < 2 + 3 < await later(1, 9)", 4, "true", 1),
    "inner_link_awaits": ("note(1, 0) < note(2, x) < await later(3, 7) < note(4, 8)", 5, "true", 1234),
    "local_shared": ("0 < x < await later(1, 6)", 6, "false", 1),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(AWAITS))
def test_an_awaiting_chain_runs_each_operand_once(compiler, name, tmp_path):
    chain, x, held, order = AWAITS[name]
    src = _TRACE.format(chain=chain, x=x, held=held, order=order)
    assert _run(compiler, tmp_path, name, src) == 3


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_operand_held_across_an_await_needs_a_type(compiler, tmp_path):
    src = ("struct Meter\n    level: i64\n\nasync fn limit() -> i64\n    10\n\n"
           "async fn below(m: Meter) -> bool\n    0 < ^m.level < await limit()\n\n"
           "pub fn main() -> i32\n    if await below(Meter { level: 5 }) then 0 else 1\n")
    _assert_refused(compiler, tmp_path, "untyped_operand", src,
                    "cannot infer the type of the comparison chain's operand, which `below`'s future "
                    "holds across an `await`: bind it to a typed `let` first")


def _shape(e):
    if isinstance(e, rast.BinOp):
        return (e.op, _shape(e.left), _shape(e.right))
    return getattr(e, "name", None) or e.value


@pytest.mark.unit
@pytest.mark.parametrize("text, want", [
    ("a < b <= c < d", ("and", ("<", "a", "b"), ("and", ("<=", "b", "c"), ("<", "c", "d")))),
    ("a <= b + 1 < c and d", ("and", ("and", ("<=", "a", ("+", "b", 1)), ("<", ("+", "b", 1), "c")), "d")),
    ("a & b == c", ("&", "a", ("==", "b", "c"))),
    ("(a < b) == c", ("==", ("<", "a", "b"), "c")),
])
def test_how_a_chain_groups(text, want):
    assert _shape(parse(f"fn main()\n  {text}").items[0].body.expr) == want
