"""An array reached through something else: a row, an element, a step, a field.

`v[i]` of a `Vec<[N]T>`, `g[i]` of a `[M][N]T`, `*(p + k)` of a `*[N]T` and a
field `pl: @[M][N]T` are all arrays (LANGUAGE_SPEC §4.2, LARB R9), so each is
copied whole into an initializer or an `if`, and indexed in place, as an array
local is.  An array of references holds them at their own type, and an element
that is an Option or Result is one: `let c = o[0]` is a copy of it, and
`.unwrap()` reads a copy payload out of it, borrowed or not.  A reference to an
array is no reference to its element.
"""

import pytest

import test_ritz1_for_header as for_header
from ref_rules import REF_TO_OTHER_TYPE
from test_index_through_reference import _string_objects
from test_ref_into_value import COMPILERS
from test_table_rows import assert_refusals, assert_runs

pytestmark = pytest.mark.integration

PRELUDE = """\
import ritzlib.gvec { Vec, vec_new }
import ritzlib.option { Option }
import ritzlib.result { Result }
import ritzlib.string { String, string_from }

struct Box
    n: i32

struct Plane
    pl: @[2][2]i32

struct MutPlane
    pl: @&[2][2]i32

struct Boxes
    pl: @[2][2]Box

struct Cube
    pl: @[2][2][2]i32

struct Floats
    pl: @[2][2]f64

struct Held
    bp: @[2]Box
    m: [2][2]i32

struct One
    b: @Box

struct Maybe
    o: Option<i32>

struct Carrier
    o: Option<String>

struct Wrap<T>
    p: *T

struct Lend<T>
    r: @T

enum Shade
    Light
    Dark(i32)

fn rows() -> Vec<[2]i32>
    var v = vec_new<[2]i32>()
    v.push([3, 4])
    v.push([5, 6])
    v

fn float_rows() -> Vec<[2]f64>
    var v = vec_new<[2]f64>()
    v.push([3.0, 4.0])
    v.push([5.0, 6.0])
    v

fn row() -> [2]i32
    [7, 8]

fn plane() -> [2][2]i32
    [ [1, 2], [3, 4] ]

fn step(p: *[2]f64) -> *[2]f64
    p

fn options() -> Vec<Option<i32>>
    var o = vec_new<Option<i32>>()
    o.push(Some(3))
    o.push(Some(4))
    o

fn names() -> Vec<Option<String>>
    var o = vec_new<Option<String>>()
    o.push(Some(string_from("ab")))
    o

fn through<T>(p: *T) -> *T
    let w: Wrap<T> = Wrap<T> { p: p }
    let q: *T = w.p
    q

fn twice<T>(p: **T) -> **T
    p

fn first<T>(a: T, b: T) -> T
    a

"""

GRID = "var g: [2][2]i32 = [ [1, 2], [3, 4] ]"
BOXES = "let a: [2]Box = [Box { n: 1 }, Box { n: 2 }]"
BOX_GRID = "var g: [2][2]Box = [ [Box { n: 1 }, Box { n: 2 }], [Box { n: 3 }, Box { n: 4 }] ]"
CUBE = "var g: [2][2][2]i32 = [ [ [1, 2], [3, 4] ], [ [5, 6], [7, 8] ] ]"


def _main(*lines: str, decls: str = "") -> str:
    """`lines` as the body of `main`, after `decls`."""
    return PRELUDE + decls + "pub fn main() -> i32\n" + "".join(f"    {line}\n" for line in lines)


def _lent(param: str, body: str, *lines: str, ret: str = "i32") -> str:
    """`f(param)` with `body`, and a `main` of `lines`."""
    return _main(*lines, decls=f"fn f({param}) -> {ret}\n    {body}\n\n")


# ---------------------------------------------------------------------------
# A reference to an array is no reference to its element
# ---------------------------------------------------------------------------

ARRAY_REF_REFUSED = {
    "field": (_main(BOXES, "let h: Held = Held { bp: @a, m: plane() }", "let s: @Box = ^h.bp", "s.n"), REF_TO_OTHER_TYPE),
    "local": (_main(BOXES, "let z: @[2]Box = @a", "let s: @Box = ^z", "s.n"), REF_TO_OTHER_TYPE),
    "assigned": (_main(BOXES, "let b: Box = Box { n: 3 }", "let z: @[2]Box = @a", "var s: @Box = @b",
                       "s = ^z", "s.n"), REF_TO_OTHER_TYPE),
    "returned": (_lent("z: @[2]Box", "^z", BOXES, "f(@a).n", ret="@Box"), REF_TO_OTHER_TYPE),
    "in_a_field": (_main(BOXES, "let z: @[2]Box = @a", "let o: One = One { b: ^z }", "o.b.n"), REF_TO_OTHER_TYPE),
    "element_as_the_array": (_main("let b: Box = Box { n: 1 }", "let s: @Box = @b", "let z: @[2]Box = ^s", "z[1].n"),
                             REF_TO_OTHER_TYPE),
}

ARRAY_REF_RUNS = {
    "an_element_of_it": (_main(BOXES, "let z: @[2]Box = @a", "let s: @Box = @z[1]", "s.n"), 2),
    # In an instance, `*T` is a pointer to the array.
    "through_a_generic": (_main("var a: [2]Box = [Box { n: 1 }, Box { n: 2 }]",
                                "let q: *[2]Box = through<[2]Box>(@&a)", "(*q)[1].n"), 2),
}


# ---------------------------------------------------------------------------
# Rows as values
# ---------------------------------------------------------------------------

INITIALIZER_ROWS = {
    "vec_elements": (_main("let v = rows()", "let a: [2][2]i32 = [v[0], v[1]]", "a[1][0]"), 5),
    "grid_rows": (_main(GRID, "let a: [2][2]i32 = [g[1], g[0]]", "a[0][0]"), 3),
    "a_local_twice": (_main("let x: [2]i32 = [7, 8]", "let a: [2][2]i32 = [x, x]", "a[1][0]"), 7),
    "a_call_and_a_literal": (_main("let a: [2][2]i32 = [[1, 2], row()]".replace("[[", "[ ["), "a[1][0]"), 7),
    "an_if": (_main("let x: [2]i32 = [5, 6]", "let a: [2][2]i32 = [if x[0] == 5 then x else row(), x]", "a[0][1]"), 6),
    "a_referent": (_lent("r: @[2]i32", "let a: [2][2]i32 = [*r, *r]\n    a[1][0]",
                         "let x: [2]i32 = [7, 8]", "f(@x)"), 7),
    "structs": (_main(BOXES, "let m: [2][2]Box = [a, a]", "m[1][1].n"), 2),
    "planes": (_main("let x: [2]i32 = [7, 8]", "let a: [2][2][2]i32 = [plane(), [x, x]]",
                     "a[0][1][1] * 10 + a[1][1][1]"), 48),
    "in_a_field": (_main(BOXES, "let x: [2]i32 = [7, 8]", "let h: Held = Held { bp: @a, m: [x, x] }", "h.m[1][1]"), 8),
    "moved_rows": (_main("let x: [1]String = [string_from(\"ab\")]", "let y: [1]String = [string_from(\"abc\")]",
                         "let a: [2][1]String = [x, y]", "(a[0][0].len() + a[1][0].len()) as i32"), 5),
}

INITIALIZER_REFUSED = {
    "a_row_moved_twice": (_main("let x: [1]String = [string_from(\"ab\")]", "let a: [2][1]String = [x, x]", "0"),
                          "use of moved value"),
    "a_row_of_a_vec_moved": (_main("var v = vec_new<[1]String>()", "v.push([string_from(\"ab\")])",
                                   "let a: [1][1]String = [^v[0]]", "0"), "cannot move out of a reference"),
}

IF_ROWS = {
    "vec_elements": (_main("let v = rows()", "let x = if v.len() > 1 then v[1] else v[0]", "x[0]"), 5),
    "grid_rows": (_main(GRID, "let x = if g[0][0] == 1 then g[1] else g[0]", "x[0]"), 3),
    "a_match": (_main("let v = rows()", "let x = match v.len()", "    2 => v[1]", "    _ => v[0]", "x[0]"), 5),
    "nested": (_main(GRID, "let x = if g[0][0] == 1 then (if g[0][1] == 2 then g[1] else g[0]) else g[0]", "x[0]"), 3),
    "nested_in_each_arm": (_main(GRID, "let c = g[0][1] == 2",
                                 "let x = if c then (if c then g[1] else g[0]) else (if c then g[0] else g[1])",
                                 "x[0]"), 3),
    "a_copy": (_main(GRID, "let x = if g[0][0] == 1 then g[1] else g[0]", "g[1][0] = 9", "x[0]"), 3),
    "planes": (_main(CUBE, "let x = if g[0][0][0] == 1 then g[1] else g[0]", "x[1][0]"), 7),
    "plane_locals": (_main(GRID, "let h: [2][2]i32 = plane()", "let x = if g[0][0] == 1 then g else h",
                           "x[1][0]"), 3),
    "a_field_or_a_call": (_main(BOXES, "let h: Held = Held { bp: @a, m: [row(), row()] }",
                                "let x = if a[0].n == 1 then h.m else plane()", "x[1][0]"), 7),
    "floats": (_main("let v = float_rows()", "let x = if v.len() > 1 then v[1] else v[0]", "x[0] as i32"), 5),
}


# ---------------------------------------------------------------------------
# Rows in place
# ---------------------------------------------------------------------------

FLOAT_GRID = "var g: [2][2]f64 = [ [1.0, 2.0], [3.0, 4.0] ]"

STEPPED = {
    "a_vecs_pointer": (_main("let v = rows()", "let p = v.as_ptr()", "(*(p + 1))[1]"), 6),
    "a_vecs_data": (_main("let v = rows()", "(*(v.data + 1))[1]"), 6),
    "back": (_main(GRID, "let p: *[2]i32 = @&g[1]", "(*(p - 1))[1]"), 2),
    "stored": (_main(GRID, "let p: *[2]i32 = @&g[0]", "(*(p + 1))[1] = 9", "g[1][1]"), 9),
    "borrowed": (_main(GRID, "let p: *[2]i32 = @&g[0]", "let r: @i32 = @(*(p + 1))[1]", "*r"), 4),
    "structs": (_main(BOX_GRID, "let p: *[2]Box = @&g[0]", "(*(p + 1))[1].n"), 4),
    "planes": (_main(CUBE, "let p: *[2][2]i32 = @&g[0]", "(*(p + 1))[0][1]"), 6),
    "floats": (_main(FLOAT_GRID, "let p: *[2]f64 = @&g[0]", "((*(p + 1))[1] + (*(p + 1))[0]) as i32"), 7),
    "floats_of_a_call": (_main(FLOAT_GRID, "(*(step(@&g[0]) + 1))[1] as i32"), 4),
    "floats_of_a_method": (_main("let v = float_rows()", "(*(v.as_ptr() + 1))[1] as i32"), 6),
    "functions": (_main("let a: [2][2]fn(i32) -> i32 = [ [one, one], [one, two] ]",
                        "let p: *[2]fn(i32) -> i32 = @a[0]", "let k: i32 = 7", "(*(p + 1))[1](k)",
                        decls="fn one(x: i32) -> i32\n    x + 1\n\nfn two(x: i32) -> i32\n    x + 2\n\n"), 9),
    "a_call_copied": (_main(GRID, "let c = *(hop(@&g[0]) + 1)", "c[1]",
                            decls="fn hop(p: *[2]i32) -> *[2]i32\n    p\n\n"), 4),
}

PLANE_FIELD = {
    "read": (_main(GRID, "let h: Plane = Plane { pl: @g }", "h.pl[1][1]"), 4),
    "of_a_reference": (_lent("h: @Plane", "h.pl[1][1]", GRID, "f(@Plane { pl: @g })"), 4),
    "stored": (_main(GRID, "let h: MutPlane = MutPlane { pl: @&g }", "h.pl[1][1] = 9", "g[1][1]"), 9),
    "structs": (_main(BOX_GRID, "let h: Boxes = Boxes { pl: @g }", "h.pl[1][1].n"), 4),
    "three_deep": (_main(CUBE, "let h: Cube = Cube { pl: @g }", "h.pl[1][0][1]"), 6),
    "floats": (_main(FLOAT_GRID, "let h: Floats = Floats { pl: @g }", "h.pl[1][1] as i32"), 4),
    "a_row_copied": (_main(GRID, "let h: Plane = Plane { pl: @g }", "let r = h.pl[1]", "r[0]"), 3),
    "a_row_lent": (_main(GRID, "let h: Plane = Plane { pl: @g }", "let r: @[2]i32 = @h.pl[1]", "r[1]"), 4),
    "the_plane_copied": (_main(GRID, "let h: Plane = Plane { pl: @g }", "let c = *h.pl", "c[1][0]"), 3),
}

FLOAT_CUBE = "var g: [2][2][2]f64 = [ [ [1.0, 2.0], [3.0, 4.0] ], [ [5.0, 6.0], [7.0, 8.0] ] ]"
FLOAT_PLANE = "let p: *[2][2]f64 = @&g[0]"

# A generic's pointer to its `T`, at a `T` that is a plane: its shape and its
# type as written say the same.
PLANE_ARGUMENT = {
    "returned": (_main(FLOAT_CUBE, FLOAT_PLANE, "(*through<[2][2]f64>(p))[1][0] as i32"), 3),
    "returned_and_stepped": (_main(FLOAT_CUBE, FLOAT_PLANE, "(*(through<[2][2]f64>(p) + 1))[1][0] as i32"), 7),
    "returned_and_copied": (_main(FLOAT_CUBE, FLOAT_PLANE, "let c = *(through<[2][2]f64>(p) + 1)",
                                  "c[0][1] as i32"), 6),
    "returned_twice_pointed": (_main(FLOAT_CUBE, FLOAT_PLANE, "(**twice<[2][2]f64>(@p))[1][1] as i32"), 4),
    "a_field_stepped": (_main(FLOAT_CUBE, FLOAT_PLANE, "let w: Wrap<[2][2]f64> = Wrap<[2][2]f64> { p: p }",
                              "(*(w.p + 1))[1][0] as i32"), 7),
    "a_lent_field": (_main(FLOAT_CUBE, "let w: Lend<[2][2]f64> = Lend<[2][2]f64> { r: @g[1] }",
                           "w.r[1][0] as i32"), 7),
    "of_references": (_main("let x: f64 = 7.0", "let a: [2][1]@f64 = [ [@x], [@x] ]",
                            "*(*through<[2][1]@f64>(@a))[1][0] as i32"), 7),
}


# ---------------------------------------------------------------------------
# Arrays of references
# ---------------------------------------------------------------------------

def _ref_row(elem: str, value: str, read: str, kind: str = "@") -> str:
    """`read` of `b`, a `Vec<[2]@elem>` with one row of `@x`, `x` being `value`."""
    return _main(f"var x: {elem} = {value}", f"var b = vec_new<[2]{kind}{elem}>()", f"b.push([{kind}x, {kind}x])", read)


# A u8 or i16 read at its own width: the next byte of `x` isn't 0.
BYTES = ("let x: [2]u8 = [7, 9]", "var b = vec_new<[2]@u8>()", "b.push([@x[0], @x[0]])")

REF_ELEMENTS = {
    "pushed": (_ref_row("i32", "7", "*b[0][1]"), 7),
    "floats": (_ref_row("f64", "7.0", "*b[0][1] as i32"), 7),
    "structs": (_ref_row("Box", "Box { n: 7 }", "b[0][1].n"), 7),
    "views": (_ref_row("StrView", "\"ab\"", "b[0][1].len as i32"), 2),
    "bytes": (_main(*BYTES, "if *b[0][1] == 7 then 7 else 0"), 7),
    "stored_through": (_main("var x: i32 = 7", "var b = vec_new<[1]@&i32>()", "b.push([@&x])", "*b[0][0] = 9", "x"), 9),
    "planes": (_main("let x: i32 = 7", "var b = vec_new<[2][1]@i32>()", "b.push([ [@x], [@x] ])", "*b[0][1][0]"), 7),
    "a_generics_argument": (_main("let x: i32 = 7", "let a: [2]@i32 = [@x, @x]",
                                  "let c = first<[2]@i32>(a, [@x, @x])", "*c[1]"), 7),
    "an_inferred_argument": (_main("let x: i32 = 7", "let a: [2]@i32 = [@x, @x]", "let c = first(a, a)", "*c[1]"), 7),
    "raw_floats": (_main("let x: f64 = 7.0", "var b = vec_new<[1]*f64>()", "b.push([@x])", "*b[0][0] as i32"), 7),
    "of_an_array": (_main("let x: f64 = 7.0", "let a: [2]@f64 = [@x, @x]", "*a[1] as i32"), 7),
    "of_a_lent_array": (_lent("p: @[2]@f64", "*p[1] as i32", "let x: f64 = 7.0", "let a: [2]@f64 = [@x, @x]", "f(@a)"), 7),
    "of_a_pointed_array": (_lent("p: *[2]@i32", "*(*p)[1]", "let x: i32 = 7", "let a: [2]@i32 = [@x, @x]", "f(@a)"), 7),
    "stored_in_a_lent_array": (_main("let x: i32 = 1", "let y: i32 = 7", "var a: [2]@i32 = [@x, @x]", "f(@&a, @y)",
                                     "*a[1]", decls="fn f(p: @&[2]@i32, y: @i32)\n    p[1] = y\n\n"), 7),
    "of_a_stepped_row": (_main("let x: i32 = 7", "let a: [2][1]@i32 = [ [@x], [@x] ]",
                               "let p: *[1]@i32 = @a[0]", "*(*(p + 1))[0]"), 7),
    "let_of_one": (_ref_row("f64", "7.0", "let r = b[0][1]\n    *r as i32"), 7),
    "let_of_a_struct": (_ref_row("Box", "Box { n: 7 }", "let r = b[0][1]\n    r.n"), 7),
    "let_stored_through": (_main("var x: [2]u8 = [7, 3]", "let a: [1]@&u8 = [@&x[0]]", "let r = a[0]", "*r = 6",
                                 "(x[0] + x[1]) as i32"), 9),
}

F64S = ("let x: f64 = 7.0", "let a: [2]{k}f64 = [@x, @x]")
F64_ROWS = ("let x: f64 = 7.0", "let a: [2][2]{k}f64 = [ [@x, @x], [@x, @x] ]")
F64_VEC = ("let x: f64 = 7.0", "var b = vec_new<[2]{k}f64>()", "b.push([@x, @x])")


def _of(lines: tuple[str, ...], kind: str) -> list[str]:
    """`lines` with `{k}` the element's `@` or `*`."""
    return [line.replace("{k}", kind) for line in lines]


def _pointed(k: str) -> dict[str, tuple[str, int]]:
    """An element of an array behind a pointer or a reference, read at its own width."""
    held = f"struct Lent\n    r: @[2]{k}f64\n    p: *[2]{k}f64\n\n"
    same = f"fn same(p: *[2]{k}f64) -> *[2]{k}f64\n    p\n\n"
    planes = f"struct Lent\n    r: @[2][1]{k}f64\n\n"
    return {
        "local": (_lent(f"p: *[2]{k}f64", "*(*p)[1] as i32", *_of(F64S, k), "f(@a)"), 7),
        "compared": (_lent(f"p: *[2]{k}f64", "if *(*p)[1] > 6.0 then 7 else 1", *_of(F64S, k), "f(@a)"), 7),
        "stepped": (_lent(f"p: *[2]{k}f64", "*(*(p + 1))[1] as i32", *_of(F64_ROWS, k), "f(@a[0])"), 7),
        "twice": (_lent(f"p: **[2]{k}f64", "*(**p)[1] as i32", *_of(F64S, k),
                        f"let p: *[2]{k}f64 = @a", "f(@p)"), 7),
        "let": (_lent(f"p: *[2]{k}f64", "let r = (*p)[1]\n    *r as i32", *_of(F64S, k), "f(@a)"), 7),
        "plane": (_lent(f"p: *[2][1]{k}f64", "*(*(p + 1))[1][0] as i32", "let x: f64 = 7.0",
                        f"let a: [2][2][1]{k}f64 = [ [ [@x], [@x] ], [ [@x], [@x] ] ]", "f(@a[0])"), 7),
        "fields": (_main(*_of(F64S, k), "let h: Lent = Lent { r: @a, p: @a }", "(*h.r[1] + *(*h.p)[1]) as i32",
                         decls=held), 14),
        "plane_field": (_main("let x: f64 = 7.0", f"let a: [2][1]{k}f64 = [ [@x], [@x] ]",
                              "let h: Lent = Lent { r: @a }", "*h.r[1][0] as i32", decls=planes), 7),
        "call": (_main(*_of(F64S, k), "*(*same(@a))[1] as i32", decls=same), 7),
        "vec_data": (_main(*_of(F64_VEC, k), "*(*b.data)[1] as i32"), 7),
        "vec_method": (_main(*_of(F64_VEC, k), "*(*b.as_ptr())[1] as i32"), 7),
        "bytes": (_lent(f"p: *[1]{k}u8", "if *(*p)[0] == 7 then 7 else 0", "let x: [2]u8 = [7, 9]",
                        f"let a: [1]{k}u8 = [@x[0]]", "f(@a)"), 7),
    }


POINTED = {f"{name}_{word}": row for word, k in (("ref", "@"), ("ptr", "*")) for name, row in _pointed(k).items()}
POINTED["stored_through"] = (_lent("p: *[1]@&i32", "*(*p)[0] = 7\n    0", "var x: i32 = 1",
                                   "let a: [1]@&i32 = [@&x]", "f(@a) + x"), 7)

POINTED["two_indexes"] = (_main("let x: [2]f64 = [7.0, 9.0]", "let a: [2]*f64 = [@x[0], @x[0]]",
                               "let h: Lent = Lent { r: @a }", "let c = h.r[1][1]", "c as i32",
                               decls="struct Lent\n    r: @[2]*f64\n\n"), 9)
POINTED["at_an_instance"] = (_main("let x: i32 = 7", "let a: [2]*i32 = [@x, @x]", "read<i32>(@a)",
                                  decls="fn read<T>(p: *[2]*T) -> T\n    *(*p)[1]\n\n"), 7)


def _untyped(k: str) -> dict[str, tuple[str, int]]:
    """An untyped copy of an array of pointers or references: what its elements point at, at its own width."""
    x, grid = "let x: f64 = 7.0", f"let g: [2][1]{k}f64 = [ [@x], [@x] ]"
    one = f"let g: [1]{k}f64 = [@x]"
    read = "*r[0] as i32"
    made = f"fn made(x: {k}f64) -> [1]{k}f64\n    [x]\n\n"
    return {
        "row": (_main(x, grid, "let r = g[1]", read), 7),
        "copied_again": (_main(x, grid, "var r = g[1]", "let q = r", "*q[0] as i32"), 7),
        "array": (_main(x, one, "let r = g", read), 7),
        "plane": (_main(x, grid, "let r = g", "*r[1][0] as i32"), 7),
        "if": (_main(x, grid, "let r = if x > 6.0 then g[1] else g[0]", read), 7),
        "call": (_main(x, "let r = made(@x)", read, decls=made), 7),
        "pointed": (_main(x, one, f"let p: *[1]{k}f64 = @g", "let r = *p", read), 7),
        "of_a_vec": (_main(x, f"var b = vec_new<[1]{k}f64>()", "b.push([@x])", "let r = b[0]", read), 7),
        "element": (_main(x, grid, "let r = g[1]", "let e = r[0]", "*e as i32"), 7),
        "stepped_row": (_lent(f"p: *[2][1]{k}f64", f"let r = (*(p + 1))[1]\n    {read}", x,
                              f"let a: [2][2][1]{k}f64 = [ [ [@x], [@x] ], [ [@x], [@x] ] ]", "f(@a[0])"), 7),
        "if_stepped": (_lent(f"p: *[1]{k}f64", f"let r = if p != null then *(p + 1) else *p\n    {read}", x,
                             grid, "f(@g[0])"), 7),
    }


UNTYPED = {f"{name}_{word}": row for word, k in (("ref", "@"), ("ptr", "*")) for name, row in _untyped(k).items()}
UNTYPED |= {
    "twice_pointed": (_main("let x: [2]u8 = [7, 9]", "let y: *u8 = @x[0]", "let g: [1]**u8 = [@y]", "let r = g",
                            "if **r[0] == 7 then 7 else 0"), 7),
    "stepped_row_of_floats": (_lent("p: *[2][1]f64", "let r = (*(p + 1))[1]\n    r[0] as i32",
                                    "let a: [2][2][1]f64 = [ [ [1.0], [1.0] ], [ [1.0], [7.0] ] ]", "f(@a[0])"), 7),
    "stored_through": (_main("var x: [2]u8 = [7, 3]", "let g: [2][1]@&u8 = [ [@&x[0]], [@&x[0]] ]", "let r = g[1]",
                             "*r[0] = 6", "(x[0] + x[1]) as i32"), 9),
}

REF_ELEMENTS_REFUSED = {
    "another_referent": (_main("let x: i64 = 7", "var b = vec_new<[1]@i32>()", "b.push([^@x])", "0"), REF_TO_OTHER_TYPE),
    "a_shared_one_written_through": (_main("var x: i32 = 7", "let a: [1]@i32 = [@x]", "let r = a[0]", "^*r = 3", "x"),
                                     "cannot write through an `@T`: make it `@&T`"),
}


# ---------------------------------------------------------------------------
# Elements that are enums
# ---------------------------------------------------------------------------

ENUM_LETS = {
    "unwrap": (_main("let o = options()", "let c = o[0]", "c.unwrap()"), 3),
    "unwrap_or": (_main("let o = options()", "let c = o[0]", "c.unwrap_or(9)"), 3),
    "match": (_main("let o = options()", "let c = o[0]", "match c", "    Some(n) => n", "    None => 9"), 3),
    "a_copy": (_main("var o = options()", "let c = o[0]", "o[0] = None", "c.unwrap_or(9)"), 3),
    "assigned": (_main("let o = options()", "var c = o[0]", "c = o[1]", "c.unwrap()"), 4),
    "result": (_main("var o = vec_new<Result<i32, i32>>()", "o.push(Err(5))", "let c = o[0]", "match c",
                     "    Ok(n) => n", "    Err(e) => e"), 5),
    "user_enum": (_main("var o = vec_new<Shade>()", "o.push(Shade.Dark(4))", "let c = o[0]", "match c",
                        "    Light => 0", "    Dark(n) => n"), 4),
}

UNWRAPS = {
    "vec_element": (_main("let o = options()", "o[0].unwrap()"), 3),
    "lent_array_element": (_lent("r: @[2]Option<i32>", "r[1].unwrap()",
                                 "let a: [2]Option<i32> = [Some(3), Some(4)]", "f(@a)"), 4),
    "reference": (_lent("r: @Option<i32>", "r.unwrap()", "let a: Option<i32> = Some(3)", "f(@a)"), 3),
    "field_of_an_element": (_main("var v = vec_new<Maybe>()", "v.push(Maybe { o: Some(3) })", "v[0].o.unwrap()"), 3),
    # Only the payload it takes out has to be a copy.
    "an_error_that_moves": (_lent("r: @Result<i32, String>", "r.unwrap()",
                                  "let a: Result<i32, String> = Ok(3)", "f(@a)"), 3),
    "generic_at_a_copy": (_main("let a: Option<i32> = Some(3)", "take<i32>(@a)",
                                decls="fn take<T>(r: @Option<T>) -> T\n    r.unwrap()\n\n"), 3),
}

MOVED = "cannot move out of a reference"

UNWRAPS_REFUSED = {
    "vec_element": (_main("let o = names()", "let s = ^o[0].unwrap()", "0"), MOVED),
    "lent_array_element": (_lent("r: @[1]Option<String>", "let s = ^r[0].unwrap()\n    0",
                                 "let a: [1]Option<String> = [None]", "f(@a)"), MOVED),
    "reference": (_lent("r: @Option<String>", "let s = ^r.unwrap()\n    0", "let a: Option<String> = None", "f(@a)"), MOVED),
    "field_of_an_element": (_main("var v = vec_new<Carrier>()", "v.push(Carrier { o: None })",
                                  "let s = ^v[0].o.unwrap()", "0"), MOVED),
}

RUNS = {
    f"{table}.{name}": row
    for table, rows in {
        "array_ref": ARRAY_REF_RUNS, "initializer": INITIALIZER_ROWS, "if": IF_ROWS, "stepped": STEPPED,
        "plane_field": PLANE_FIELD, "plane_argument": PLANE_ARGUMENT,
        "ref_element": REF_ELEMENTS, "pointed": POINTED, "untyped": UNTYPED,
        "enum_let": ENUM_LETS, "unwrap": UNWRAPS,
    }.items()
    for name, row in rows.items()
}

REFUSED = {
    f"{table}.{name}": row
    for table, rows in {
        "array_ref": ARRAY_REF_REFUSED, "initializer": INITIALIZER_REFUSED, "ref_element": REF_ELEMENTS_REFUSED,
        "unwrap": UNWRAPS_REFUSED,
    }.items()
    for name, row in rows.items()
}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_array_reached_through_another_place(ritz1_bin, tmp_path, compiler):
    build = for_header.batch_build(ritz1_bin, lambda c: _string_objects(c, ritz1_bin))
    assert_runs(compiler, tmp_path, RUNS, build=build, compile=for_header.batch_compile(ritz1_bin))


@pytest.mark.parametrize("compiler", COMPILERS)
def test_what_an_array_or_its_element_refuses(ritz1_bin, tmp_path, compiler):
    assert_refusals(compiler, tmp_path, REFUSED, compile=for_header.batch_compile(ritz1_bin))
