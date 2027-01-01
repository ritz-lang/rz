#!/usr/bin/env python3
"""`[]` through a pointer or reference that isn't a name (AGAST #3816).

`h.get()[0].a` with `get(self: @H) -> @Vec<P>` is element 0 of the Vec the
call returns, as `p[0].a` is on a local `p: @Vec<P>` (LARB R9, #2440).
ritz0 indexed the pointer by whole Vecs, took `h.get()[0]` for the Vec
itself and refused `.a` ("Unknown field 'a' in struct 'Vec$P'"); ritz1 and
ritz1 were "unhandled EXPR_MEMBER".  A field holding one,
`w.p[0]`, failed the same way.

The rows split by base shape (method call, function call, field) and by use
(read, store, `+=`, `@`), with a struct, a scalar and a String element, and a
String base.  `calls` counts how often the base runs: under `+=` it must be
once.  `@` of an element is judged by the element's type, not the Vec's.  Each
row exits with what its program means, so no compiler is the oracle.
"""

import pytest

import test_ritz1_for_header as for_header
import test_table_rows as table_rows
from test_index_through_reference import _string_objects
from test_table_rows import ALL, Row, Run

TYPES = """\
import ritzlib.gvec
import ritzlib.string

struct P
    a: i32

struct H
    v: Vec<P>
    n: Vec<i32>
    s: String
    names: Vec<String>
    calls: i32

struct W
    p: *Vec<P>

impl H
    pub fn get(self: @H) -> @Vec<P>
        @self.v
    pub fn get_mut(self: @&H) -> @&Vec<P>
        @&self.v
    pub fn raw(self: *H) -> *Vec<P>
        self.calls += 1
        @self.v
    pub fn ints(self: @H) -> @Vec<i32>
        @self.n
    pub fn str(self: @H) -> @String
        @self.s
    pub fn all(self: @H) -> @Vec<String>
        @self.names
    pub fn all_mut(self: @&H) -> @&Vec<String>
        @&self.names
    pub fn me(self: @H) -> @H
        self

fn getv(h: @H) -> @Vec<P>
    @h.v

fn second_len(names: @[2]String) -> i64
    names[1].len()

fn mk() -> H
    var s: String = string_new()
    s.data = vec_new<u8>()
    s.data.push(120)
    s.data.push(121)
    var h = H { v: vec_new<P>(), n: vec_new<i32>(), s: s, names: vec_new<String>(), calls: 0 }
    h.v.push(P { a: 5 })
    h.v.push(P { a: 7 })
    h.n.push(11)
    h.n.push(13)
    h.names.push(string_from("abcd"))
    h.names.push(string_from("xyz"))
    h

"""


def _row(name, body, want):
    return Row(name, ALL, Run(TYPES + "pub fn main() -> i32\n    var h = mk()\n" + body, want))


OTHER_TYPE = "a reference to one type doesn't fit a reference to another: cast it with `as`"


def _refused(name, body, message):
    """`body` with a `^` where `message`, the whole diagnostic, is reported."""
    return Row(name, ALL, table_rows._refusal(TYPES + "pub fn main() -> i32\n    var h = mk()\n" + body, message))


TABLE = [
    # The ticket's repro: a method returning `@Vec<P>`, read.
    _row("method_ref_read", "    h.get()[1].a\n", 7),
    _row("fn_ref_read", "    getv(@h)[0].a\n", 5),
    _row("method_mut_ref_store", "    h.get_mut()[1].a = 9\n    h.v[1].a\n", 9),
    # `+=` through a `*Vec<P>` call: the call runs once (calls == 1).
    _row("method_ptr_compound", "    h.raw()[0].a += 3\n    h.v[0].a * 10 + h.calls\n", 81),
    _row("field_ptr_read", "    let w = W { p: @h.v }\n    w.p[1].a\n", 7),
    # `Vec` and `String` are move-only: the call's reference is bound to
    # a name first, or ritz1 reads the Vec out of it to index.
    _row("scalar_elem_read", "    let iv: @Vec<i32> = h.ints()\n    iv[1]\n", 13),
    _row("string_byte_read", "    let sv: @String = h.str()\n    sv[1] as i32\n", 121),
    # The elements are Strings, each with a buffer of its own: the index
    # steps over whole Strings, never into the first one's bytes.
    _row("string_elem_method", "    h.all()[1].len() as i32\n", 3),
    _row("string_elem_view", "    h.all()[0].as_view().len as i32\n", 4),
    _row("string_elem_byte", "    h.all()[1][0] as i32\n", 120),
    _row("string_elem_borrow", "    let s: @String = @h.all()[1]\n    s.len() as i32\n", 3),
    _row("string_elem_store", "    h.all_mut()[1] = string_from(\"q\")\n    h.names[1].len() as i32\n", 1),
    _row("string_elem_mutate", "    h.all_mut()[1].push(33)\n    h.names[1].len() as i32\n", 4),
    _row("string_elem_of_a_calls_field", "    h.me().names[1].len() as i32\n", 3),
    _row("string_elem_of_an_array",
         "    let names: [2]String = [string_from(\"a\"), string_from(\"bc\")]\n    second_len(@names) as i32\n", 2),
    # `@` of the element is a reference to the element, not to the Vec.
    _row("struct_elem_borrow", "    let p: @P = @h.get()[1]\n    p.a\n", 7),
    _row("scalar_elem_borrow", "    let n: @i32 = @h.ints()[1]\n    *n\n", 13),
    _row("elem_borrow_mut", "    let p: @&P = @&h.get_mut()[1]\n    p.a = 9\n    h.v[1].a\n", 9),
    _refused("elem_borrow_of_another_type", "    let p: @H = ^@h.get()[1]\n    0\n", OTHER_TYPE),
    _refused("elem_borrow_of_another_type_by_name",
             "    let v: @Vec<P> = h.get()\n    let p: @H = ^@v[1]\n    0\n", OTHER_TYPE),
    _refused("elem_borrow_of_another_sign", "    let n: @u32 = ^@h.ints()[1]\n    0\n", OTHER_TYPE),
    _refused("elem_borrow_mut_through_a_shared_ref", "    let p: @&P = ^@&h.get()[1]\n    0\n",
             "cannot borrow through an `@T` as mutable: make it `@&T`"),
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
