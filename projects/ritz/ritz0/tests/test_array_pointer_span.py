"""A pointer to an array is a Span of it, and `@` of the pointer isn't (AGAST #6454).

`p: @[N]T` or `@&[N]T` already points at the array, so `p` in a
`[T]` slot is `{ p, N }`, as `@a` of the array itself is (LANGUAGE_SPEC §3.4).  A raw
`*[N]T` vouches for nothing, so its view is borrowed in writing, `@*p`: ritz0
refused `p` in two wordings, and ritz1 accepted it, building the Span in a
`let` and emitting the `ptr` where it goes as an argument.
That Span is the way to a slice: an array doesn't slice, so neither does a
pointer to one, and the refusal of `p[lo..hi]` names the way.

lx's lxk hit three faults on the way to `rows[0..n]` with `rows: @&[N]WaitRow`:

- `let all: [WaitRow] = @rows`, a pointer to the pointer, was accepted:
  ritz0 crashed in its emitter, and ritz1 stored the `ptr` where the
  `%Span$WaitRow` goes, which clang refused.  As an argument or an assigned
  value ritz0 refused it in two other wordings.  All three now refuse it at
  the `@`, in every slot, in one wording.
- a tail `p` of a `-> [T]` fn emitted the `ptr` as the Span on ritz1;
- `for r in xs[lo..hi]` over a Span ran on ritz0 and was "not supported" on
  ritz1, which also named that, not the slice, when the slice was refused.
"""

import pytest

from test_ref_into_value import COMPILERS
from test_table_rows import assert_refusals, assert_runs

ROW = "struct Row\n    v: i64\n\n"
ROWS = "    var rows: [4]Row = [Row { v: 1 }, Row { v: 2 }, Row { v: 4 }, Row { v: 8 }]\n"
SUM = ("fn sum(xs: [Row]) -> i64\n"
       "    var t: i64 = 0\n"
       "    for r in xs\n"
       "        t = t + r.v\n"
       "    t\n\n")


def _through(param, body, arg="@&rows"):
    """`total` reads `rows` through `param`; main passes `arg`."""
    return (f"{ROW}{SUM}fn total(rows: {param}) -> i64\n{body}\n"
            f"pub fn main() -> i32\n{ROWS}    total({arg}) as i32\n")


RUNS = {
    # lxk's wait_pick, as the refusal says to write it.
    "a_view_then_its_slice": (_through("@&[4]Row", (
        "    let all: [Row] = rows\n"
        "    var t: i64 = 0\n"
        "    for r in all[0..3]\n"
        "        t = t + r.v\n"
        "    t\n")), 7),
    "an_argument": (_through("@[4]Row", "    sum(rows)\n", "@rows"), 15),
    "a_raw_pointer_borrowed": (_through("*[4]Row", "    sum(@*rows)\n", "@rows"), 15),
    "a_tail": (f"{ROW}{SUM}fn view(rows: @[4]Row) -> [Row]\n    rows\n\n"
               f"pub fn main() -> i32\n{ROWS}    sum(view(@rows)) as i32\n", 15),
    "a_return": (f"{ROW}{SUM}fn view(rows: @[4]Row) -> [Row]\n    return rows\n\n"
                 f"pub fn main() -> i32\n{ROWS}    sum(view(@rows)) as i32\n", 15),
    "a_loop_over_a_span_slice": (
        "fn total(xs: [i64]) -> i64\n"
        "    var t: i64 = 0\n"
        "    for x in xs[1..3]\n"
        "        t = t + x\n"
        "    t\n\n"
        "pub fn main() -> i32\n"
        "    let a: [4]i64 = [1, 2, 4, 8]\n"
        "    total(@a) as i32\n", 6),
}

RAW = "a `*[N]T` doesn't fit a Span slot: write `@*p` to borrow the array it points at"
ADDR = "`@p` of a pointer to an array doesn't fit a Span slot: write `p`, which already points at the array"
SLICE = ("a pointer to an array can't be sliced (only String, Vec and Span can): "
         "`let s: [T] = p` makes a Span of the array, and a Span slices")

REFUSALS = {
    "addr_into_a_let": (_through("@&[4]Row", "    let all: [Row] = ^@rows\n    sum(all)\n"), ADDR),
    "addr_assigned": (_through("@&[4]Row", (
        "    var all: [Row] = rows\n"
        "    all = ^@rows\n"
        "    sum(all)\n")), ADDR),
    "addr_as_an_argument": (_through("@[4]Row", "    sum(^@rows)\n", "@rows"), ADDR),
    "mut_addr_of_a_raw_pointer": (_through("*[4]Row", "    sum(^@&rows)\n", "@rows"), ADDR),
    # Not "a reference to a local": `rows` is the caller's.
    "addr_as_a_tail": (f"{ROW}fn view(rows: @[4]Row) -> [Row]\n    ^@rows\n\n"
                       f"pub fn main() -> i32\n{ROWS}    view(@rows).len as i32\n", ADDR),
    "raw_pointer_into_a_let": (_through("*[4]Row", "    let all: [Row] = ^rows\n    sum(all)\n", "@rows"), RAW),
    "raw_pointer_as_an_argument": (_through("*[4]Row", "    sum(^rows)\n", "@rows"), RAW),
    "slice_in_a_let": (_through("@&[4]Row", "    let s: [Row] = ^rows[0..2]\n    sum(s)\n"), SLICE),
    "slice_as_a_loop": (_through("@&[4]Row", (
        "    var t: i64 = 0\n"
        "    for r in ^rows[0..2]\n"
        "        t = t + r.v\n"
        "    t\n")), SLICE),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_pointer_to_an_array_is_a_span_of_it(compiler, tmp_path):
    assert_runs(compiler, tmp_path, RUNS)


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_neither_its_address_nor_its_slice_is(compiler, tmp_path):
    assert_refusals(compiler, tmp_path, REFUSALS)
