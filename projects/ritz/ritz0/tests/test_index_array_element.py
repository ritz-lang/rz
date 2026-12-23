"""`xs[i][j]` where `xs[i]`, an element of an array, is a Span, Vec or String.

`[]` sees through the element as it does through a local holding one
(LANGUAGE_SPEC §7.8): the same place, read or written, whatever holds the
array.  What the element's own element may not do (be moved out, narrow
silently, be written through an `@T`) is refused at the same place on all three
compilers, for an array's element and for a Vec's.
"""

import pytest

from ref_rules import MOVE_OUT_OF_REF, WRITE_THROUGH_SHARED
from test_ref_into_value import COMPILERS
from test_table_rows import Prefix, Row, Run, assert_refusals, assert_ritzlib_rows

pytestmark = pytest.mark.integration

HEAD = """\
import ritzlib.gvec { Vec, vec_new }
import ritzlib.span
import ritzlib.string { String, string_from }

struct P
    x: i32
    y: i64

struct Rows
    rows: [2]Span<u8>

var ROWS: [2]Span<u8>
var CALLS: i32 = 0

fn one() -> i64
    CALLS += 1
    1

fn pair(a: i32, b: i32) -> Vec<i32>
    var v: Vec<i32> = vec_new<i32>()
    v.push(a)
    v.push(b)
    v

fn words() -> Vec<String>
    var v: Vec<String> = vec_new<String>()
    v.push(string_from("abc"))
    v

fn main() -> i32
"""

SPANS = """\
    var a: [3]u8 = [10, 20, 200]
    var b: [2]u8 = [40, 50]
    var xs: [2]Span<u8> = [@a, @b]
"""

VECS = "    var xs: [2]Vec<i32> = [pair(1, 2), pair(3, 4)]\n"


def _spans_of(elem, literal):
    return f"    let a: [2]{elem} = {literal}\n    let xs: [2]Span<{elem}> = [@a, @a]\n"


POINTS = _spans_of("P", "[P { x: 1, y: 2 }, P { x: 3, y: 4 }]")

RUNS = {
    # What holds the array.
    "local": (SPANS + "    xs[0][0] as i32\n", 10),
    "global": (SPANS + "    ROWS[1] = @b\n    ROWS[1][1] as i32\n", 50),
    "field": (SPANS + "    let r: Rows = Rows { rows: [@a, @b] }\n    r.rows[1][1] as i32\n", 50),
    "two_dimensions": (SPANS + "    let g: [2][2]Span<u8> = [ [@a, @b], [@b, @a] ]\n    g[0][1][1] as i32\n", 50),
    # What the element is.
    "vec": (VECS + "    xs[1][0]\n", 3),
    "string": ('    let xs: [1]String = [string_from("abc")]\n    xs[0][1] as i32\n', 98),
    "span_of_spans": (SPANS + "    let ys: [1]Span<Span<u8>> = [@xs]\n    ys[0][1][1] as i32\n", 50),
    # The stride, width and sign of what it holds.
    "u8_is_unsigned": (SPANS + "    if xs[0][2] == 200 then 1 else 0\n", 1),
    "i16_is_signed": (_spans_of("i16", "[7, -5]") + "    xs[1][1] as i32 + 10\n", 5),
    "f32": (_spans_of("f32", "[1.5, 2.5]") + "    if xs[1][1] == 2.5 then 1 else 0\n", 1),
    "struct": (POINTS + "    let p: P = xs[1][1]\n    p.x\n", 3),
    "struct_field": (POINTS + "    xs[1][1].x\n", 3),
    # A place: stored to, compounded with each index run once, and lent.
    "store": (SPANS + "    xs[1][1] = 9\n    b[1] as i32\n", 9),
    "compound": (VECS + "    xs[one()][one()] += 5\n    xs[1][1] + 10 * CALLS\n", 29),
    "address": (SPANS + "    let p: @u8 = @xs[1][1]\n    *p as i32\n", 50),
}

NARROWS = Prefix("implicit narrowing: ")

REFUSED = {
    "move_out_of_an_array_element": ("    let xs: [1]Vec<String> = [words()]\n    let s: String = ^xs[0][0]\n    0\n", MOVE_OUT_OF_REF),
    "move_out_of_a_vec_element": (
        "    var xs: Vec<Vec<String>> = vec_new<Vec<String>>()\n    xs.push(words())\n"
        "    let s: String = ^xs[0][0]\n    0\n", MOVE_OUT_OF_REF),
    "narrowing_read": (VECS + "    ^let n: u8 = xs[0][0]\n    0\n", NARROWS),
    "narrowing_store": (SPANS + "    let n: i64 = 5\n    xs[0][0] = ^n\n    0\n", NARROWS),
    "write_through_shared": (
        "    0\n\nfn f(xs: @[2]Span<i32>)\n    ^xs[1][0] = 8\n", WRITE_THROUGH_SHARED),
}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_array_element_indexes(tmp_path, compiler, ritz1_bin):
    rows = [Row(name, (compiler,), Run(HEAD + body, want)) for name, (body, want) in RUNS.items()]
    assert_ritzlib_rows(compiler, rows, ritz1_bin, tmp_path)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_what_an_element_may_not_do_is_refused(tmp_path, compiler):
    assert_refusals(compiler, tmp_path, {name: (HEAD + body, message) for name, (body, message) in REFUSED.items()})
