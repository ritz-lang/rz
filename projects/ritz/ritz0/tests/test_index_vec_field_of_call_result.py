#!/usr/bin/env python3
"""`[]` into a Vec, Span or String field of what a call returns (AGAST #5885).

`ed.document().blocks[0].kind` with `document(self: @Editor) -> @Document`
is element 0 of the Document's `blocks` Vec, as `d.blocks[0].kind` is once
the call's result is bound to `d`.  ritz1 refused it, "unhandled
EXPR_MEMBER": the field's base held a call, and the through-index place
names its base again at each use, so a call there would run twice under
`+=`.  The field's buffer is spilled once instead, as a call that returns
the Vec itself is (test_index_through_returned_ref.py).

The rows split by the call's result (`@D`, `@&D`, `*D`, `D` by value), the
element (a struct, its enum field, a scalar, a String byte) and the use
(read, store, `+=`).  `calls` counts how often the base runs: under `+=` it
must be once.  Each row exits with what its program means, so no compiler
is the oracle.
"""

import pytest

import test_ritz1_for_header as for_header
import test_table_rows as table_rows
from test_index_through_reference import _string_objects
from test_table_rows import ALL, Row, Run

TYPES = """\
import ritzlib.gvec
import ritzlib.string

enum Kind
    Para
    Head

struct B
    kind: Kind
    a: i32

struct D
    tag: i64
    v: Vec<B>
    n: Vec<i32>
    s: String

struct H
    d: D
    calls: i32

impl H
    pub fn doc(self: @H) -> @D
        @self.d
    pub fn doc_mut(self: @&H) -> @&D
        @&self.d
    pub fn raw(self: *H) -> *D
        self.calls += 1
        @self.d

fn docof(h: @H) -> @D
    @h.d

fn mkd() -> D
    var s: String = string_new()
    s.data = vec_new<u8>()
    s.data.push(120)
    s.data.push(121)
    var d = D { tag: 3, v: vec_new<B>(), n: vec_new<i32>(), s: s }
    d.v.push(B { kind: Kind.Para, a: 5 })
    d.v.push(B { kind: Kind.Head, a: 7 })
    d.n.push(11)
    d.n.push(13)
    d

"""


# ritz0 indexes no String field, call or not: `h.d.s[1]` is "Cannot index type".
RITZ1S = ("ritz1_bootstrap", "ritz1")


def _row(name, body, want, compilers=ALL):
    return Row(name, compilers, Run(TYPES + "pub fn main() -> i32\n    var h = H { d: mkd(), calls: 0 }\n" + body, want))


TABLE = [
    # The ticket's shape: an enum field of an element, through a method's `@D`.
    _row("method_ref_enum_field", "    if h.doc().v[1].kind == Kind.Head\n        return 1\n    2\n", 1),
    _row("method_ref_read", "    h.doc().v[1].a\n", 7),
    _row("fn_ref_read", "    docof(@h).v[0].a\n", 5),
    _row("scalar_elem_read", "    h.doc().n[1]\n", 13),
    _row("string_byte_read", "    h.doc().s[1] as i32\n", 121, RITZ1S),
    _row("method_mut_ref_store", "    h.doc_mut().v[1].a = 9\n    h.d.v[1].a\n", 9),
    _row("scalar_mut_ref_store", "    h.doc_mut().n[0] = 4\n    h.d.n[0] + h.d.n[1]\n", 17),
    # `+=` through a `*D` call: the call runs once (calls == 1).
    _row("method_ptr_compound", "    h.raw().v[0].a += 3\n    h.d.v[0].a * 10 + h.calls\n", 81),
    _row("scalar_ptr_compound", "    h.raw().n[1] += 2\n    h.d.n[1] * 10 + h.calls\n", 151),
    # A by-value result is a temporary: read its element, then it drops.
    _row("by_value_read", "    mkd().v[1].a + mkd().n[0]\n", 18),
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
