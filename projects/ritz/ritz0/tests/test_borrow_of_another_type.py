#!/usr/bin/env python3
"""`@x` whose `x` is another type than its slot refers to is refused (AGAST #7707).

ritz1 took `let s: @Box = @h.items[1]` of a `Vec<String>` held by value, and
`let o: @Option<u8> = @h.o` of an `Option<i32>`, and read the memory as the
wrong type.  The tables that type a borrow had no type for an element of a
by-value container, nor for a local built from a variant, and judged only
structs, so an enum, an `Option` and a `Result` passed for any other.

The rows are the borrowed place (a field, a local, a parameter), by what it
holds (a Vec, a Span, an array, an Option, a Result, an enum) and where it
lands (a `let`, a store, an argument, a return, a struct literal's field).  The
`fits` rows are the same places with the right type: they run.
"""

import pytest

import test_ritz1_for_header as for_header
import test_table_rows as table_rows
from ref_rules import ADDR_INTO_VALUE, REF_TO_OTHER_TYPE
from test_index_through_reference import _string_objects
from test_table_rows import ALL, Row, Run

TYPES = """\
import ritzlib.gvec
import ritzlib.span
import ritzlib.string

struct Box
    n: i64

enum Color
    Red
    Green

enum Shape
    Dot
    Line(i32)

struct H
    items: Vec<String>
    nums: Vec<i32>
    boxes: Vec<Box>
    opts: Vec<Option<i32>>
    colors: Vec<Color>
    pair: [2]Option<i32>
    o: Option<i32>
    r: Result<i32, Color>
    c: Color
    b: Box
    grid: [2][3]i32

struct K
    o: @Option<u8>

fn mk() -> H
    var h = H { items: vec_new<String>(), nums: vec_new<i32>(), boxes: vec_new<Box>(),
        opts: vec_new<Option<i32>>(), colors: vec_new<Color>(), pair: [Some(1), Some(2)],
        o: Some(3), r: Ok(4), c: Color.Green, b: Box { n: 5 },
        grid: [ [1, 2, 3], [4, 5, 6]] }
    h.items.push(string_from("ab"))
    h.nums.push(6)
    h.boxes.push(Box { n: 7 })
    h.opts.push(Some(8))
    h.colors.push(Color.Green)
    h

fn held(o: @Option<i32>) -> i32
    match *o
        Some(n) => n
        None => 0

fn won(r: @Result<i32, Color>) -> i32
    match *r
        Ok(n) => n
        Err(_) => 0

fn is_green(c: @Color) -> i32
    match *c
        Color.Red => 0
        Color.Green => 1

fn bytes(o: @Option<u8>) -> i32
    0

fn boxed(b: @Box) -> i32
    0

"""

MAIN = "pub fn main() -> i32\n    let h = mk()\n"


def _runs(name, body, want, fns=""):
    return Row(name, ALL, Run(TYPES + fns + MAIN + body, want))


def _refused(name, body, fns="", message=REF_TO_OTHER_TYPE):
    """`body` with a `^` where `message`, the whole diagnostic, is reported."""
    return Row(name, ALL, table_rows._refusal(TYPES + fns + MAIN + body, message))


def _param_refused(name, param, body):
    """`body` borrows from `param`; nothing calls its fn."""
    return _refused(name, "    0\n", f"fn f({param}) -> i32\n{body}    0\n\n")


TABLE = [
    # An element of a container held by value.
    _refused("field_vec_struct", "    let b: @Box = ^@h.items[0]\n    0\n"),
    _refused("field_vec_sign", "    let n: @u32 = ^@h.nums[0]\n    0\n"),
    _refused("field_vec_option", "    let o: @Option<u8> = ^@h.opts[0]\n    0\n"),
    _refused("field_vec_enum", "    let s: @Shape = ^@h.colors[0]\n    0\n"),
    _refused("field_array_option", "    let o: @Option<u8> = ^@h.pair[0]\n    0\n"),
    _refused("field_vec_raw_slot", "    let p: *u8 = ^@h.nums[0]\n    0\n"),
    _refused("local_vec", "    let v: Vec<String> = vec_new<String>()\n    let b: @Box = ^@v[0]\n    0\n"),
    _param_refused("param_vec", "v: Vec<String>", "    let b: @Box = ^@v[0]\n"),
    _param_refused("param_span", "v: Span<Box>", "    let s: @String = ^@v[0]\n"),
    _param_refused("param_vec_pointer", "v: Vec<*Box>", "    let b: @Box = ^@v[0]\n"),
    _param_refused("param_ref_vec_pointer", "v: @Vec<*Box>", "    let b: @Box = ^@v[0]\n"),
    _refused("field_row_length", "    let r: @[4]i32 = ^@h.grid[1]\n    0\n"),
    _param_refused("param_row_length", "g: @[2][3]i32", "    let r: @[4]i32 = ^@g[1]\n"),
    _refused("elem_into_value", "    let n: i32 = ^@h.nums[0]\n    0\n", message=ADDR_INTO_VALUE),
    # A whole enum, Option or Result.
    _refused("field_option", "    let o: @Option<u8> = ^@h.o\n    0\n"),
    _refused("field_result", "    let r: @Result<i32, Shape> = ^@h.r\n    0\n"),
    _refused("field_enum", "    let s: @Shape = ^@h.c\n    0\n"),
    _refused("option_as_struct", "    let b: @Box = ^@h.o\n    0\n"),
    _refused("struct_as_option", "    let o: @Option<Box> = ^@h.b\n    0\n"),
    _refused("option_as_payload", "    let n: @i32 = ^@h.o\n    0\n"),
    _refused("local_option", "    let q: Option<i32> = Some(3)\n    let o: @Option<u8> = ^@q\n    0\n"),
    _refused("local_from_a_variant", "    let q = Shape.Line(3)\n    let c: @Color = ^@q\n    0\n"),
    _refused("local_from_a_bare_unit_variant", "    let q = Dot\n    let c: @Color = ^@q\n    0\n"),
    _refused("local_from_a_bare_variant", "    let q = Line(3)\n    let c: @Color = ^@q\n    0\n"),
    _param_refused("param_option", "q: Option<i32>", "    let o: @Option<u8> = ^@q\n"),
    _param_refused("param_lent_option", "q:& Option<i32>", "    let o: @Option<u8> = ^@q\n"),
    # Every slot.
    _refused("store", "    var o: @Option<i32> = @h.o\n    o = ^@h.r\n    0\n"),
    _refused("literal_field", "    let k = K { o: ^@h.o }\n    0\n"),
    _refused("returned", "    0\n", "fn give(h: @H) -> @Option<u8>\n    ^@h.o\n\n"),
    _refused("argument_enum", "    is_green(^@h.b)\n"),
    _refused("argument_scalar", "    bytes(^@h.nums[0])\n"),
    # A reference already held, passed on.
    _refused("argument_held_option", "    let o: @Option<i32> = @h.o\n    bytes(^o)\n",
             message="argument 1 of `bytes` has the wrong type: *Option$i32 != *Option$u8"),
    _refused("argument_held_enum", "    let c: @Color = @h.c\n    boxed(^c)\n",
             message="argument 1 of `boxed` has the wrong type: *Color != *Box"),
    _refused("argument_from_a_call", "    bytes(^give(@h))\n", "fn give(h: @H) -> @Option<i32>\n    @h.o\n\n",
             "argument 1 of `bytes` has the wrong type: *Option$i32 != *Option$u8"),
    # The same places, borrowed as what they hold.
    _runs("vec_elems_fit", "    let s: @String = @h.items[0]\n    let n: @i32 = @h.nums[0]\n"
          "    let b: @Box = @h.boxes[0]\n    s.len() as i32 + *n + b.n as i32\n", 15),
    _runs("vec_options_fit", "    let o: @Option<i32> = @h.opts[0]\n    held(o) + held(@h.opts[0])\n", 16),
    _runs("vec_enums_fit", "    let c: @Color = @h.colors[0]\n    is_green(c) + is_green(@h.colors[0])\n", 2),
    _runs("array_options_fit", "    let o: @Option<i32> = @h.pair[1]\n    held(o) + held(@h.pair[0])\n", 3),
    _runs("whole_enums_fit", "    let o: @Option<i32> = @h.o\n    let r: @Result<i32, Color> = @h.r\n"
          "    held(o) * 100 + won(r) * 10 + won(@h.r) + is_green(@h.c) - 200\n", 145),
    _runs("rows_fit", "    let r: @[3]i32 = @h.grid[1]\n    last(@h.grid) * 10 + r[0]\n", 64,
          "fn last(g: @[2][3]i32) -> i32\n    let r = @g[1]\n    r[2]\n\n"),
    _runs("vec_pointers_fit", "    var v = vec_new<*Box>()\n    v.push(@h.b)\n"
          "    let p: @*Box = @v[0]\n    (*p).n as i32\n", 5),
    _runs("local_from_a_bare_unit_variant_fits",
          "    let q = Green\n    let c: @Color = @q\n    is_green(c)\n", 1),
    # In a slot, a bare name is the slot's enum's first: another enum's `Leaf`
    # says nothing of it.
    Row("bare_variant_in_a_generic_enums_slot", ALL, Run("""\
enum Tree<T>
    Leaf
    Node(T)

enum Plant
    Leaf
    Root

struct S
    t: Tree<i32>

pub fn main() -> i32
    let s = S { t: Leaf }
    match s.t
        Leaf => 6
        Node(n) => n
""", 6)),
    _runs("local_from_a_variant_fits", "    let q = Color.Green\n    let c: @Color = @q\n    is_green(c)\n", 1),
    _runs("a_cast_is_the_way_out", "    let b: *u8 = @h.nums[0] as *u8\n    *b as i32\n", 6),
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
