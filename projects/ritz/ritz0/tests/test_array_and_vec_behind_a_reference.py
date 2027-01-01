#!/usr/bin/env python3
"""An array or a Vec reached through a reference, where ritz1 had no type for it (AGAST #7724).

ritz0 compiled every row here, and ritz1 none of them:

- `let z = h.np` of an `@[N]T` field: `z[i]` was "a reference is one value, not
  a buffer".  The field's type gave the reference and not the array behind it.
- `let r: [i32] = @g[i]` of a row of a 2-D array: the row's address was stored
  where the Span goes, and only clang refused it.
- `for o in h.all()` of a call returning an `@Vec<T>`, and `for x in h.np`: "for
  loop iterable not supported".  A loop took a header by value from a call, and
  an array by name or behind a `*`.

Each row exits with what its program means, so no compiler is the oracle.
"""

import pytest

import test_ritz1_for_header as for_header
import test_table_rows as table_rows
from ref_rules import REF_TO_OTHER_TYPE
from test_index_through_reference import _string_objects
from test_table_rows import ALL, Row, Run

TYPES = """\
import ritzlib.gvec
import ritzlib.span
import ritzlib.string

enum Color
    Red
    Blue

struct Box
    n: i32

struct Lent
    np: @[2]i32
    bp: @[2]Box
    ap: @[2]Option<i32>
    mp: @&[2]i32
    rp: *[2]i32

impl Lent
    fn nums(self: @Lent) -> @[2]i32
        self.np
    fn boxes(self: @Lent) -> @[2]Box
        self.bp
    fn counted(self: @Lent, calls: @&i32) -> @[2]i32
        *calls += 1
        self.np

struct H
    nums: Vec<i32>
    boxes: Vec<Box>
    held: Vec<Option<i32>>
    won: Vec<Result<i32, Color>>
    colors: Vec<Color>
    names: Vec<String>
    calls: i32

impl H
    fn all_nums(self: @H) -> @Vec<i32>
        @self.nums
    fn all_boxes(self: @H) -> @Vec<Box>
        @self.boxes
    fn all_held(self: @H) -> @Vec<Option<i32>>
        @self.held
    fn all_won(self: @H) -> @Vec<Result<i32, Color>>
        @self.won
    fn all_colors(self: @H) -> @Vec<Color>
        @self.colors
    fn all_names(self: @H) -> @Vec<String>
        @self.names
    fn mut_nums(self: @&H) -> @&Vec<i32>
        self.calls += 1
        @&self.nums
    fn raw_nums(self: @H) -> *Vec<i32>
        @self.nums as *Vec<i32>

fn mk() -> H
    var h = H { nums: vec_new<i32>(), boxes: vec_new<Box>(), held: vec_new<Option<i32>>(),
        won: vec_new<Result<i32, Color>>(), colors: vec_new<Color>(), names: vec_new<String>(), calls: 0 }
    h.nums.push(3)
    h.nums.push(4)
    h.boxes.push(Box { n: 5 })
    h.boxes.push(Box { n: 6 })
    h.held.push(None)
    h.held.push(Some(7))
    h.won.push(Err(Color.Blue))
    h.won.push(Ok(8))
    h.colors.push(Color.Red)
    h.colors.push(Color.Blue)
    h.names.push(string_from("ab"))
    h.names.push(string_from("cde"))
    h

fn nums_of(h: @H) -> @Vec<i32>
    @h.nums

fn total(xs: [i32]) -> i32
    var t: i32 = 0
    for x in xs
        t += x
    t * 10 + xs.len() as i32

struct View
    xs: [i32]

fn same(xs: @[i32]) -> @[i32]
    xs

fn next(n: @&i64) -> i64
    *n += 1
    *n - 1

"""

ARRAYS = """\
    let ns: [2]i32 = [3, 4]
    let bs: [2]Box = [Box { n: 5 }, Box { n: 6 }]
    let os: [2]Option<i32> = [None, Some(7)]
    var ms: [2]i32 = [8, 9]
    let l = Lent { np: @ns, bp: @bs, ap: @os, mp: @&ms, rp: @ns }
"""
GRID = "    var g: [2][3]i32 = [ [1, 2, 3], [4, 5, 6]]\n"
OWNER = "    var h = mk()\n"


def _program(body, setup, fns=""):
    return TYPES + fns + "pub fn main() -> i32\n" + setup + body


def _row(name, setup, body, want, fns=""):
    return Row(name, ALL, Run(_program(body, setup, fns), want))


def _refused(name, setup, body, message, fns=""):
    """`body` with a `^` where `message`, the whole diagnostic, is reported."""
    return Row(name, ALL, table_rows._refusal(_program(body, setup, fns), message))


def _sum(name, setup, iterable, value, want, fns=""):
    """The sum of `value` over `for x in iterable`."""
    return _row(name, setup, f"    var t: i32 = 0\n    for x in {iterable}\n        t += {value}\n    t\n", want, fns)


OTHER_ELEMENT = "an array only fits a slot of the same element type: write a loop to convert it"

TABLE = [
    # A local that copies an `@[N]T` field.
    _row("field_scalar", ARRAYS, "    let z = l.np\n    z[0] * 10 + z[1]\n", 34),
    _row("field_struct", ARRAYS, "    let z = l.bp\n    z[0].n * 10 + z[1].n\n", 56),
    _row("field_option", ARRAYS, "    let z = l.ap\n    if z[0].is_none() then z[1].unwrap_or(0) else 1\n", 7),
    _row("field_mut", ARRAYS, "    let z = l.mp\n    z[1] = 2\n    ms[1] * 10 + z[0]\n", 28),
    _row("field_raw", ARRAYS, "    let z = l.rp\n    z[0] * 10 + z[1]\n", 34),
    _row("field_element_borrow", ARRAYS, "    let z = l.bp\n    let b: @Box = @z[1]\n    b.n\n", 6),
    _row("field_copied_twice", ARRAYS, "    let y = l.np\n    let z = y\n    z[1]\n", 4),
    _row("field_through_ref", ARRAYS, "    f(@l)\n", 34,
         "fn f(l: @Lent) -> i32\n    let z = l.np\n    z[0] * 10 + z[1]\n\n"),
    _refused("field_element_of_another_type", ARRAYS, "    let z = l.bp\n    let c: @Color = ^@z[1]\n    0\n",
             REF_TO_OTHER_TYPE),
    _refused("field_of_another_length", ARRAYS, "    let z = l.np\n    let r: @[3]i32 = ^z\n    0\n", REF_TO_OTHER_TYPE),
    _row("field_into_span", ARRAYS, "    let s: [i32] = l.np\n    total(s)\n", 72),
    # And what a method returns: it was "the element this index reads has no type".
    _row("method_scalar", ARRAYS, "    let z = l.nums()\n    z[0] * 10 + z[1]\n", 34),
    _row("method_struct", ARRAYS, "    let z = l.boxes()\n    z[0].n * 10 + z[1].n\n", 56),
    _row("method_indexed", ARRAYS, "    l.nums()[0] * 10 + l.boxes()[1].n\n", 36),
    _row("method_copied", ARRAYS, "    let a: [2]i32 = *l.nums()\n    a[0] * 10 + a[1]\n", 34),
    _row("method_into_span", ARRAYS, "    let s: [i32] = l.nums()\n    total(s) + total(l.nums())\n", 144),
    _row("method_into_span_runs_once", ARRAYS,
         "    var calls: i32 = 0\n    let s: [i32] = l.counted(@&calls)\n    total(s) + calls\n", 73),
    _refused("method_element_of_another_type", ARRAYS,
             "    let z = l.boxes()\n    let c: @Color = ^@z[1]\n    0\n", REF_TO_OTHER_TYPE),
    # A row of a 2-D array as a Span: the row's elements, and its length.
    _row("row_let", GRID, "    let r: [i32] = @g[1]\n    total(r)\n", 153),
    _row("row_let_span", GRID, "    let r: Span<i32> = @g[1]\n    total(r)\n", 153),
    _row("row_let_mut", GRID, "    let r: [i32] = @&g[1]\n    total(r)\n", 153),
    _row("row_argument", GRID, "    total(@g[0])\n", 63),
    _row("row_assigned", GRID, "    var r: [i32] = @g[0]\n    r = @g[1]\n    total(r)\n", 153),
    _row("row_in_a_struct", GRID, "    let v = View { xs: @g[1] }\n    total(v.xs)\n", 153),
    _row("row_through_ref", GRID, "    f(@g)\n", 216,
         "fn f(q: @[2][3]i32) -> i32\n    let r: [i32] = @q[0]\n    total(r) + total(@q[1])\n\n"),
    _row("row_of_a_plane", "    let c: [2][2][2]i32 = [ [ [1, 2], [3, 4]], [ [5, 6], [7, 8]]]\n",
         "    let r: [i32] = @c[1][0]\n    total(r)\n", 112),
    _row("row_index_runs_once", GRID, "    var n: i64 = 1\n    let r: [i32] = @g[next(@&n)]\n    total(r) + n as i32\n", 155),
    _refused("row_of_another_element", GRID, "    let r: [u8] = ^@g[1]\n    0\n", OTHER_ELEMENT),
    _refused("plane_is_no_row", "    let c: [2][2][2]i32 = [ [ [1, 2], [3, 4]], [ [5, 6], [7, 8]]]\n",
             "    let r: [i32] = ^@c[1]\n    0\n", OTHER_ELEMENT),
    # `for` over what a call refers to, walked where it is.
    _sum("for_scalar", OWNER, "h.all_nums()", "x", 7),
    _sum("for_struct", OWNER, "h.all_boxes()", "x.n", 11),
    _sum("for_option", OWNER, "h.all_held()", "x.unwrap_or(1)", 8),
    _sum("for_result", OWNER, "h.all_won()", "x.unwrap_or(1)", 9),
    _sum("for_enum", OWNER, "h.all_colors()", "(if x == Color.Blue then 2 else 1)", 3),
    _sum("for_owned", OWNER, "h.all_names()", "x.len() as i32", 5),
    _sum("for_fn_call", OWNER, "nums_of(@h)", "x", 7),
    _sum("for_raw", OWNER, "h.raw_nums()", "x", 7),
    _sum("for_span_ref", "    let ns: [2]i32 = [3, 4]\n    let s: [i32] = @ns\n", "same(@s)", "x", 7),
    _row("for_owned_survives", OWNER, "    for x in h.all_names()\n        x.len()\n"
         "    (h.names[0].len() + h.names[1].len()) as i32\n", 5),
    _row("for_call_runs_once", OWNER, "    var t: i32 = 0\n    for x in h.mut_nums()\n        t += x\n    t * 10 + h.calls\n", 71),
    # And over an array behind a field or a call.
    _sum("for_array_field", ARRAYS, "l.np", "x", 7),
    _sum("for_struct_array_field", ARRAYS, "l.bp", "x.n", 11),
    _sum("for_option_array_field", ARRAYS, "l.ap", "x.unwrap_or(1)", 8),
    _sum("for_raw_array_field", ARRAYS, "l.rp", "x", 7),
    _sum("for_array_call", ARRAYS, "l.nums()", "x", 7),
    _sum("for_array_field_local", ARRAYS + "    let z = l.np\n", "z", "x", 7),
]


@pytest.mark.integration
@pytest.mark.parametrize("compiler,chunk", table_rows.chunks(TABLE),
                         ids=[f"{c}-{i}" for c, i in table_rows.chunks(TABLE)])
def test_every_row(ritz1_bin, tmp_path, compiler, chunk):
    def strings(compiler):
        return _string_objects(compiler, ritz1_bin)

    table_rows.assert_rows(compiler, table_rows.chunk(TABLE, compiler, chunk),
                           build=for_header.batch_build(ritz1_bin, strings),
                           compile=for_header.batch_compile(ritz1_bin), work=tmp_path)
