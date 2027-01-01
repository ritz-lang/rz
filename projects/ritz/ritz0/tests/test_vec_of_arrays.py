#!/usr/bin/env python3
"""A `Vec<[N]T>` and a `Span<[N]T>`: an element is an array.

The instance's `data: *T` is a `*[N]T`, so `v[i]` is a row, as an element of a
2-D array is one, and every rule for a row holds of it.

The rows are the element read, written, borrowed, lent and looped over, by how
the Vec is reached (a local, a field, a reference, a call's result) and what
the array holds; an array that owns something; then the Vec's own methods.
Last, STORES: what a store into a Vec or over a whole array drops (§13.6).
Each exits with what its program means, so no compiler is the oracle.
"""

import pytest

import test_ritz1_for_header as for_header
import test_table_rows as table_rows
from ref_rules import REF_TO_OTHER_TYPE
from test_index_through_reference import _string_objects
from test_table_rows import ALL, Prefix, Row, Run

MOVE_OUT = "cannot move out of a reference"
LENT = Prefix("cannot borrow `v` as mutable")
WRONG_ARGUMENT = Prefix("argument 1 of `f` has the wrong type: ")
NARROWS = Prefix("implicit narrowing: ")

TYPES = """\
import ritzlib.gvec
import ritzlib.span
import ritzlib.string

struct Box
    n: i32

enum Color
    Red
    Blue

struct H
    rows: Vec<[2]i32>

struct R
    a: [2]i32

# Counts its drops.
struct D
    hits: *i32

impl Drop for D
    fn drop(self: @&D)
        *self.hits += 1

impl H
    fn all(self: @H) -> @Vec<[2]i32>
        @self.rows

# [3, 4], [5, 6]
fn rows() -> Vec<[2]i32>
    var v = vec_new<[2]i32>()
    v.push([3, 4])
    v.push([5, 6])
    v

fn sum(xs: [i32]) -> i32
    var t: i32 = 0
    for x in xs
        t += x
    t * 10 + xs.len() as i32

fn pair(r: @[2]i32) -> i32
    r[0] * 10 + r[1]

fn next(n: @&i64) -> i64
    *n += 1
    *n - 1

"""
ROWS = "    var v = rows()\n"
GRID = "    let g: [2][2]i32 = [ [1, 2], [3, 4]]\n"
BOXES = "    var b = vec_new<[2]Box>()\n    b.push([Box { n: 5 }, Box { n: 6 }])\n"
OPTIONS = "    var b = vec_new<[2]Option<i32>>()\n    b.push([None, Some(5)])\n"
LISTS = "    var d = vec_new<[2]Vec<i32>>()\n    d.push([vec_new<i32>(), vec_new<i32>()])\n"
NESTED = "    var vs = vec_new<Vec<[2]i32>>()\n    vs.push(rows())\n"


def _row(name, body, want, setup=ROWS, fns=""):
    return Row(name, ALL, Run(TYPES + fns + "pub fn main() -> i32\n" + setup + body, want))


def _refused(name, body, message, setup=ROWS, fns=""):
    """`body` with a `^` where `message` is reported."""
    return Row(name, ALL, table_rows._refusal(
        TYPES + fns + "pub fn main() -> i32\n" + setup + body, message))


def _dropped(name, body, want):
    """How many of a `d: Vec<[2]D>`'s elements are dropped by the end of `body`,
    `d`'s scope, which opens with one array of two in it."""
    lines = "var d = vec_new<[2]D>()\nd.push([D { hits: p }, D { hits: p }])\n" + body
    inner = "".join(f"        {line}\n" for line in lines.splitlines())
    return _row(name, "    if true\n" + inner + "    *p\n", want,
                setup="    var hits: i32 = 0\n    let p: *i32 = @&hits\n")


TABLE = [
    # An element of an element, by the way to the Vec.
    _row("local", "    v[1][0] * 10 + v[0][1]\n", 54),
    _row("field", "    let h = H { rows: v }\n    h.rows[1][0] * 10 + h.rows[0][1]\n", 54),
    _row("ref_local", "    let r: @Vec<[2]i32> = @v\n    r[1][0] * 10 + r[0][1]\n", 54),
    _row("ref_param", "    f(@v, 1)\n", 56, fns="fn f(v: @Vec<[2]i32>, i: i64) -> i32\n    v[i][0] * 10 + v[i][1]\n\n"),
    _row("span_param", "    f(@v)\n", 56, fns="fn f(v: Span<[2]i32>) -> i32\n    v[1][0] * 10 + v[1][1]\n\n"),
    _row("call_result", "    let h = H { rows: v }\n    h.all()[1][0] * 10 + h.all()[0][1]\n", 54),
    # The whole element.
    _row("copied", "    let r: [2]i32 = v[1]\n    r[0] * 10 + r[1]\n", 56),
    _row("copied_untyped", "    let r = v[1]\n    r[0] * 10 + r[1]\n", 56),
    _row("copy_is_a_copy", "    let r = v[1]\n    v[1][0] = 9\n    r[0] * 10 + v[1][0]\n", 59),
    _row("stored", "    v[0] = [7, 8]\n    v[0][0] * 10 + v[0][1]\n", 78),
    _row("stored_from_another", "    v[0] = v[1]\n    v[0][0] * 10 + v[0][1]\n", 56),
    _row("element_stored", "    v[1][0] = 9\n    v[1][0] * 10 + v[1][1]\n", 96),
    _row("element_added_to", "    v[1][0] += 2\n    v[1][0] * 10 + v[1][1]\n", 76),
    _row("stored_through_ref", "    f(@&v)\n    v[1][1]\n", 7, fns="fn f(v: @&Vec<[2]i32>)\n    v[1][1] = 7\n\n"),
    _row("passed_by_value", "    f(v[1])\n", 56, fns="fn f(r: [2]i32) -> i32\n    r[0] * 10 + r[1]\n\n"),
    # Borrowed and lent.
    _row("borrowed", "    let r: @[2]i32 = @v[1]\n    r[0] * 10 + r[1]\n", 56),
    _row("borrowed_untyped", "    let r = @v[1]\n    r[0] * 10 + r[1]\n", 56),
    _row("borrowed_argument", "    pair(@v[1])\n", 56),
    _row("borrowed_mutably", "    let r: @&[2]i32 = @&v[1]\n    r[0] = 8\n    v[1][0]\n", 8),
    _row("element_borrowed", "    let n: @i32 = @v[1][0]\n    *n\n", 5),
    _row("into_span", "    let r: [i32] = @v[1]\n    sum(r)\n", 112),
    _row("span_argument", "    sum(@v[0])\n", 72),
    _row("index_runs_once", "    var n: i64 = 1\n    let x = v[next(@&n)][0]\n    x * 10 + n as i32\n", 52),
    _refused("borrowed_at_another_length", "    let r: @[3]i32 = ^@v[1]\n    0\n", REF_TO_OTHER_TYPE),
    _refused("borrowed_as_another_type", "    let r: @Box = ^@v[1]\n    0\n", REF_TO_OTHER_TYPE),
    _refused("copied_at_another_length", "    ^let r: [3]i32 = v[1]\n    0\n",
             "array length does not match the local array's length"),
    _refused("argument_of_another_length", "    f(^@v[1])\n", WRONG_ARGUMENT,
             fns="fn f(r: @[3]i32) -> i32\n    r[2]\n\n"),
    _refused("argument_of_another_type", "    f(^@v[1])\n", WRONG_ARGUMENT,
             fns="fn f(r: @[2]Box) -> i32\n    r[1].n\n\n"),
    _refused("written_while_a_row_is_lent", "    let c: @[2]i32 = @v[0]\n    ^v[0][1] = 4\n    c[1]\n",
             "cannot assign to `v[_][_]` - `v[_]` is already borrowed as immutable"),
    _refused("pushed_while_a_row_is_lent", "    let c: @[2]i32 = @v[0]\n    ^v.push([1, 2])\n    c[1]\n", LENT),
    _refused("pushed_while_an_element_is_lent", "    let c: @i32 = @v[0][0]\n    ^v.push([1, 2])\n    *c\n", LENT),
    _refused("field_written_while_a_struct_is_lent", "    let c: @Box = @b[0][0]\n    ^b[0][0].n += 4\n    c.n\n",
             "cannot assign to `b[_][_].n` - `b[_][_]` is already borrowed as immutable", setup=BOXES),
    _refused("narrowed", "    ^let x: i32 = w[0][0]\n    x\n", NARROWS,
             setup="    var w = vec_new<[2]i64>()\n    w.push([200, 2])\n"),
    _refused("grid_narrowed", "    ^let x: i32 = g[0][0]\n    x\n", NARROWS,
             setup="    let g: [1][2]i64 = [ [200, 2]]\n"),
    # Elsewhere a row can go.
    _row("row_length", "    v[1].len as i32 * 10 + g[1].len as i32\n", 22, setup=ROWS + GRID),
    _row("into_field", "    var r = R { a: v[1] }\n    let x = r.a[1]\n    r.a = v[0]\n    x * 10 + r.a[1]\n", 64),
    _row("grid_row_into_field", "    let r = R { a: g[1] }\n    r.a[1]\n", 4, setup=GRID),
    _row("grid_row_pushed", "    v.push(g[1])\n    v[2][0]\n", 3, setup=ROWS + GRID),
    _row("returned", "    f(@v)[1]\n", 6, fns="fn f(v: @Vec<[2]i32>) -> [2]i32\n    v[1]\n\n"),
    _row("vec_of_vecs", "    vs[0][1][0] = 7\n    vs[0][0] = [1, 2]\n    vs[0][1][0] * 10 + vs[0][0][1]\n", 72, setup=NESTED),
    _row("pointer_to_one", "    let p = v.get_ptr(1)\n    (*p)[1]\n", 6),
    # A loop binds each element, a copy.
    _row("loop", "    var t: i32 = 0\n    for r in v\n        t = t * 10 + r[0] + r[1]\n    t\n", 81),
    _row("loop_over_ref", "    let h = H { rows: v }\n    var t: i32 = 0\n    for r in @h.rows\n"
         "        t = t * 10 + r[0] + r[1]\n    t\n", 81),
    _row("loop_over_call", "    let h = H { rows: v }\n    var t: i32 = 0\n    for r in h.all()\n"
         "        t = t * 10 + r[0] + r[1]\n    t\n", 81),
    _row("loop_over_element", "    var t: i32 = 0\n    for x in v[1]\n        t = t * 10 + x\n    t\n", 56),
    _row("loop_over_borrowed_element", "    var t: i32 = 0\n    for x in @v[1]\n        t = t * 10 + x\n    t\n", 56),
    _row("loop_over_borrowed_grid_row", "    var t: i32 = 0\n    for x in @g[1]\n        t = t * 10 + x\n    t\n", 34, setup=GRID),
    _row("loop_over_structs", "    var t: i32 = 0\n    for r in b\n        for x in r\n            t = t * 10 + x.n\n    t\n",
         56, setup=BOXES),
    _row("loop_over_grids", "    var b = vec_new<[2][2]i32>()\n    b.push([ [1, 2], [3, 4]])\n    b[0][1] = [1, 9]\n"
         "    var t: i32 = 0\n    for g in b\n        for r in g\n            for x in r\n                t += x\n    t\n",
         13, setup=""),
    Row("loop_over_a_programs_own_vec", ALL, Run(
        "struct Vec<T>\n    data: *[2]i32\n    len: i64\n\npub fn main() -> i32\n" + GRID
        + "    let v = Vec<i32> { data: @g[0], len: 2 }\n    var t: i32 = 0\n    for r in v\n"
        "        t = t * 10 + r[0] + r[1]\n    t\n", 37)),
    # What the array holds.
    _row("structs", "    b[0][1].n = 7\n    b[0][0].n * 10 + b[0][1].n\n", 57, setup=BOXES),
    _row("bytes", "    var b = vec_new<[3]u8>()\n    b.push([1, 2, 3])\n    b.push([4, 5, 6])\n"
         "    b[1][0] as i32 * 10 + b[0][2] as i32\n", 43, setup=""),
    _row("options", "    if b[0][0].is_none() then b[0][1].unwrap_or(0) else 1\n", 5, setup=OPTIONS),
    _row("option_stored", "    b[0][0] = Some(6)\n    match b[0][0]\n        Some(x) => x\n        None => 0\n", 6, setup=OPTIONS),
    _row("enums", "    var b = vec_new<[2]Color>()\n    b.push([Color.Red, Color.Red])\n    b[0][1] = Color.Blue\n"
         "    match b[0][1]\n        Blue => 5\n        Red => 6\n", 5, setup=""),
    _row("enum_copied", "    var b = vec_new<[2]Color>()\n    b.push([Color.Red, Color.Blue])\n    let c = b[0][1]\n"
         "    match c\n        Blue => 5\n        Red => 6\n", 5, setup=""),
    # An instance that only the array's type names.
    _row("option_only_a_vec_names", "    var b = vec_new<[2]Option<u16>>()\n    b.push([None, None])\n    b.len() as i32\n", 1, setup=""),
    _row("option_only_a_grid_names", "    var g: [2][1]Option<i16>\n    g[0][0] = None\n    g[1][0] = Some(5)\n    3\n", 3, setup=""),
    _row("option_only_a_grid_field_names", "    var q: Q\n    q.n = 4\n    q.n\n", 4, setup="",
         fns="struct Q\n    n: i32\n    g: [2][1]Option<i8>\n\n"),
    _row("option_only_a_grid_param_names", "    3\n", 3, setup="",
         fns="fn f(q: @[2][1]Option<u32>) -> i32\n    if q[1][0].is_none() then 4 else 5\n\n"
             "fn g(q: [2][1]Option<u64>) -> i32\n    if q[1][0].is_none() then 4 else 5\n\n"),
    _row("one_of_two_type_arguments", "    var x: i32 = 4\n    var g: [2]i32 = [7, 8]\n"
         "    let t = Two<i32, [2]i32> { a: @&x, b: @&g }\n    *t.a * 10 + (*t.b)[1]\n", 48, setup="",
         fns="struct Two<A, B>\n    a: *A\n    b: *B\n\n"),
    _row("lists", "    d[0][1].push(65)\n    d[0][1][0]\n", 65, setup=LISTS),
    _row("grids", "    var b = vec_new<[2][2]i32>()\n    b.push([ [1, 2], [3, 4]])\n    b.push([ [5, 6], [7, 8]])\n"
         "    b[1][0][1] * 10 + b[0][1][0]\n", 63, setup=""),
    # An element that owns something: dropped once, and never moved out.
    _dropped("dropped_with_the_vec", "", 2),
    _dropped("dropped_when_an_element_is_stored", "d[0][1] = D { hits: p }", 3),
    _dropped("kept_when_stored_through_a_pointer", "let q: *Vec<[2]D> = @&d\n(*q)[0][1] = D { hits: p }", 2),
    _dropped("dropped_when_an_array_is_set", "d.set(0, [D { hits: p }, D { hits: p }])", 4),
    _dropped("dropped_when_popped", "let t = d.pop()", 2),
    _dropped("dropped_when_truncated", "d.push([D { hits: p }, D { hits: p }])\nd.truncate(1)", 4),
    _row("grid_element_dropped", "    if true\n        var b = vec_new<[1][2]D>()\n"
         "        b.push([ [D { hits: p }, D { hits: p }]])\n        b[0][0][1] = D { hits: p }\n    *p\n", 3,
         setup="    var hits: i32 = 0\n    let p: *i32 = @&hits\n"),
    _refused("owned_row_moved_out", "    let z = ^d[0]\n    0\n", MOVE_OUT, setup=LISTS),
    _refused("owned_row_pushed", "    d.push(^d[0])\n    0\n", MOVE_OUT, setup=LISTS),
    _refused("owned_element_moved_out", "    let z = ^d[0][1]\n    0\n", MOVE_OUT, setup=LISTS),
    # The Vec's own methods.
    _row("pop", "    let r: [2]i32 = v.pop()\n    r[0] * 10 + v.len() as i32\n", 51),
    _row("get", "    let r = v.get(1)\n    r[0] * 10 + r[1]\n", 56),
    _row("set", "    v.set(0, [7, 8])\n    v[0][0] * 10 + v[0][1]\n", 78),
    _row("grown", "    for i in 0..20\n        v.push([i as i32, 1])\n    v[21][0] + v[0][0] + v[1][1]\n", 28),
    _row("zeroed", "    var z = vec_zeroed<[2]i32>(3)\n    z[2][1] = 4\n    z[2][1] * 10 + z[1][1]\n", 40, setup=""),
]


OWNERS = """\
struct F
    d: D
    n: i32

struct Held
    v: Vec<D>

struct Pair
    a: [2]D

struct Grid
    g: [1][2]D

struct Seen
    s: Span<F>

struct Cells
    cells: [2]D

impl IndexMut for Cells
    fn index_mut(self: @&Cells, key: i64) -> @&D
        @&self.cells[key]

impl Held
    fn store(self: @&Held, p: *i32)
        self.v[0] = mk(p)

fn mk(p: *i32) -> D
    D { hits: p }

"""


def _counted(name, setup, store, want, fns=""):
    """How many `D`s are dropped by the end of the scope that runs `setup`, then
    the store under test. One that leaks the old value counts short."""
    inner = "".join(f"        {line}\n" for line in (setup + "\n" + store).splitlines())
    return _row("store_" + name, "    if true\n" + inner + "    *p\n", want,
                setup="    var hits: i32 = 0\n    let p: *i32 = @&hits\n", fns=OWNERS + fns)


ONE = "var d = vec_new<D>()\nd.push(mk(p))"
FIELDS = "var d = vec_new<F>()\nd.push(F { d: mk(p), n: 3 })"
ROW = "var d = vec_new<[2]D>()\nd.push([mk(p), mk(p)])"
PAIR = "var g: [2]D = [mk(p), mk(p)]"
PLANE = "var g: [1][2]D = [ [mk(p), mk(p)]]"
TWO = "[mk(p), mk(p)]"

STORES = [
    # An element of a Vec, by the way to the Vec.
    _counted("local", ONE, "d[0] = mk(p)", 2),
    _counted("each_time", ONE, "for i in 0..3\n    d[0] = mk(p)", 4),
    _counted("match_arm", ONE, "match *p\n    0 => d[0] = mk(p)\n    _ => pass", 2),
    _counted("through_ref", ONE, "f(@&d, p)", 2, "fn f(v: @&Vec<D>, p: *i32)\n    v[0] = mk(p)\n\n"),
    _counted("through_deref_of_ref", ONE, "f(@&d, p)", 2, "fn f(v: @&Vec<D>, p: *i32)\n    (*v)[0] = mk(p)\n\n"),
    _counted("generic", ONE, "f<D>(@&d, mk(p))", 2, "fn f<T>(v: @&Vec<T>, x: T)\n    v[0] = x\n\n"),
    _counted("vec_field", ONE, "var h = Held { v: d }\nh.v[0] = mk(p)", 2),
    _counted("vec_field_of_self", ONE, "var h = Held { v: d }\nh.store(p)", 2),
    _counted("vec_in_a_vec", ONE, "var o = vec_new<Vec<D>>()\no.push(d)\no[0][0] = mk(p)", 2),
    _counted("vec_in_a_vec_through_ref", ONE, "var o = vec_new<Vec<D>>()\no.push(d)\nf(@&o, p)", 2,
             "fn f(o: @&Vec<Vec<D>>, p: *i32)\n    o[0][0] = mk(p)\n\n"),
    # A part of an element.
    _counted("field", FIELDS, "d[0].d = mk(p)", 2),
    _counted("array_field", "var d = vec_new<Pair>()\nd.push(Pair { a: [mk(p), mk(p)] })", f"d[0].a = {TWO}", 4),
    _counted("array_field_element", "var d = vec_new<Pair>()\nd.push(Pair { a: [mk(p), mk(p)] })", "d[0].a[1] = mk(p)", 3),
    # An element that isn't a struct: an enum, a tuple's part.
    _counted("option", "var d = vec_new<Option<D>>()\nd.push(Some(mk(p)))", "d[0] = None", 1),
    _counted("tuple", "var d = vec_new<(D, i32)>()\nd.push((mk(p), 1))", "d[0].0 = mk(p)", 2),
    # A whole array, in a Vec or a grid.
    _counted("row", ROW, f"d[0] = {TWO}", 4),
    _counted("row_from_a_local", ROW, f"let a: [2]D = {TWO}\nd[0] = a", 4),
    _counted("row_that_reads_the_old", "var d = vec_new<[2]F>()\nd.push([F { d: mk(p), n: 3 }, F { d: mk(p), n: 4 }])",
             "d[0] = [F { d: mk(p), n: d[0][1].n }, F { d: mk(p), n: 1 }]\n*p = *p * 10 + d[0][0].n", 26),
    _counted("grid_row", PLANE, f"g[0] = {TWO}", 4),
    _counted("field_grid_row", "var h = Grid { g: [ [mk(p), mk(p)]] }", f"h.g[0] = {TWO}", 4),
    _counted("grid_plane", "var g: [1][1][2]D = [ [ [mk(p), mk(p)]]]", f"g[0] = [ {TWO}]", 4),
    # Through a reference to an array.
    _counted("array_ref", PAIR, "f(@&g, p)", 4, f"fn f(r: @&[2]D, p: *i32)\n    *r = {TWO}\n\n"),
    _counted("array_ref_from_a_local", PAIR, "f(@&g, p)", 4,
             f"fn f(r: @&[2]D, p: *i32)\n    let a: [2]D = {TWO}\n    *r = a\n\n"),
    _counted("array_lent", PAIR, "f(g, p)", 4, f"fn f(r:& [2]D, p: *i32)\n    r = {TWO}\n\n"),
    _counted("array_ref_element", PAIR, "let r: @&[2]D = @&g\n(*r)[0] = mk(p)", 3),
    _counted("grid_ref", PLANE, "f(@&g, p)", 4, f"fn f(r: @&[1][2]D, p: *i32)\n    *r = [ {TWO}]\n\n"),
    _counted("index_mut", "var m: Cells = Cells { cells: [mk(p), mk(p)] }", "m[0] = mk(p)", 3),
    _counted("element_that_is_a_ref", "var g: D = mk(p)\nvar d = vec_new<@&D>()\nd.push(@&g)", "*d[0] = mk(p)", 2),
    # A raw write drops nothing: a `*T` on the way, or a Span's buffer.
    _counted("raw_pointer_to_vec", ONE, "let q: *Vec<D> = @&d\nq[0] = mk(p)", 1),
    _counted("raw_buffer", ONE, "d.data[0] = mk(p)", 1),
    _counted("raw_element_pointer", "var g: F = F { d: mk(p), n: 1 }\nvar d = vec_new<*F>()\nd.push(@&g)", "d[0].d = mk(p)", 1),
    _counted("raw_span", ONE, "f(@&d, p)", 1, "fn f(s: Span<D>, p: *i32)\n    s[0] = mk(p)\n\n"),
    _counted("raw_span_row_element", ROW, "f(@&d, p)", 2, "fn f(s: Span<[2]D>, p: *i32)\n    s[0][1] = mk(p)\n\n"),
    _counted("raw_span_field_through_ref", FIELDS, "var h = Seen { s: @&d }\nf(@&h, p)", 1,
             "fn f(h: @&Seen, p: *i32)\n    h.s[0].d = mk(p)\n\n"),
]
TABLE += STORES


@pytest.mark.integration
@pytest.mark.parametrize("compiler,chunk", table_rows.chunks(TABLE),
                         ids=[f"{c}-{i}" for c, i in table_rows.chunks(TABLE)])
def test_every_row(ritz1_bin, tmp_path, compiler, chunk):
    def strings(compiler):
        return _string_objects(compiler, ritz1_bin)

    table_rows.assert_rows(compiler, table_rows.chunk(TABLE, compiler, chunk),
                           build=for_header.batch_build(ritz1_bin, strings),
                           compile=for_header.batch_compile(ritz1_bin), work=tmp_path)
