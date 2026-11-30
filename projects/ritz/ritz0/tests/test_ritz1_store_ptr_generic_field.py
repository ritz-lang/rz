"""AGAST #5338: a store through a `*T` field of an `impl<T>` at T = `*E`.

`Vec<T>.data` is `*T`, so `Vec<*u8>.data` is `**u8` and `*(data + i)` is a
`*u8` slot.  ritz1 could not resolve that pointee in the monomorphised
impl, so it typed the store by the value instead: for `*(data + i) =
ptr_read<T>(data + i - 1)` it looked up the generic template's return type
and emitted `store %T %val`, which clang rejects (`'%.74' defined with type
'i64' but expected '%T = type { i8 }'`).  `Vec<*u8>.insert` / `remove` /
`remove_at` are the repro; `Vec<*i64>` is the same shape with a number.

The destination pointee now resolves to the pointer it is, and the
value-typed fallback reads a call's substituted instance, never the
template's `T`.  Each program reads what it wrote, so a byte-shifted or
miscopied element shows; it returns 0 only when every check holds.
"""

import pytest

import test_ritz1_for_header as for_header

compile_with = for_header.compile_with
run_with = for_header.run_with

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1_selfhosted"]

# insert in the middle, remove from the middle, remove_at the front, then
# read the survivor: every mutating shift writes through the `*T` field's
# pointee.
PROGRAMS = {
    "ptr_u8": """\
import ritzlib.gvec

pub fn main() -> i32
    var v: Vec<*u8> = vec_new<*u8>()
    v.push(c"a")
    v.push(c"c")
    if not v.insert(1, c"b")
        return 1
    let p0: *u8 = v.get(0)
    let p1: *u8 = v.get(1)
    let p2: *u8 = v.get(2)
    if (*(p0) as i64) != 97
        return 2
    if (*(p1) as i64) != 98
        return 3
    if (*(p2) as i64) != 99
        return 4
    let gone: *u8 = v.remove(1)
    if (*(gone) as i64) != 98
        return 5
    if v.len != 2
        return 6
    v.remove_at(0)
    if v.len != 1
        return 7
    let last: *u8 = v.get(0)
    if (*(last) as i64) != 99
        return 8
    return 0
""",
    "ptr_i64": """\
import ritzlib.gvec

pub fn main() -> i32
    var a: i64 = 7
    var b: i64 = 8
    var c: i64 = 9
    var v: Vec<*i64> = vec_new<*i64>()
    v.push(@a)
    v.push(@c)
    if not v.insert(1, @b)
        return 1
    let p0: *i64 = v.get(0)
    let p1: *i64 = v.get(1)
    let p2: *i64 = v.get(2)
    if (*(p0)) != 7
        return 2
    if (*(p1)) != 8
        return 3
    if (*(p2)) != 9
        return 4
    let gone: *i64 = v.remove(1)
    if (*(gone)) != 8
        return 5
    if v.len != 2
        return 6
    v.remove_at(0)
    if v.len != 1
        return 7
    let last: *i64 = v.get(0)
    if (*(last)) != 9
        return 8
    return 0
""",
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("pointee", sorted(PROGRAMS))
def test_store_through_pointer_typed_generic_field(run_with, compiler, pointee):
    assert run_with(compiler, f"ptr_field_{pointee}", PROGRAMS[pointee]) == 0


# A store whose address is a call's result: get_deref_store_type has no arm
# for it, so the destination is unknown and the value's substituted instance
# is all that keeps the template's `T` out of the store.
CALL_ADDRESS = """\
import ritzlib.gvec
import ritzlib.ptr { ptr_read }

fn at(p: **u8, i: i64) -> **u8
    return p + i

fn copy(dst: **u8, src: **u8)
    *(at(dst, 0)) = ptr_read<*u8>(at(src, 0))

pub fn main() -> i32
    var v: Vec<*u8> = vec_new<*u8>()
    v.push(c"a")
    v.push(c"c")
    copy(v.data, v.data + 1)
    let p: *u8 = v.get(0)
    if (*(p) as i64) != 99
        return 1
    return 0
"""


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_call_address_store_types_by_instance(run_with, compiler):
    assert run_with(compiler, "call_address", CALL_ADDRESS) == 0


# The destination resolves a `*T` field's pointee to the pointer it is, so a
# store through it is `store ptr` whatever the value is: here a deref, which
# the value-typed fallback cannot type at all (it would store an i64).
FIELD_STORE_IR = """\
import ritzlib.gvec

struct Box<T>
    d: *T

impl<T> Box<T>
    fn put(self: @&Box<T>, i: i64, p: *T)
        *(self.d + i) = *(p)

pub fn main() -> i32
    var v: Vec<*u8> = vec_new<*u8>()
    v.push(c"a")
    var b: Box<*u8>
    b.d = v.data
    b.put(0, v.data)
    return 0
"""


@pytest.mark.integration
def test_member_store_types_by_destination(compile_with, tmp_path):
    comp, ll, _ = compile_with("ritz1_bootstrap", "field_store_ir", FIELD_STORE_IR)
    assert comp.returncode == 0, comp.stdout[-2000:] + comp.stderr[-2000:]
    ir = ll.read_text()
    start = -1
    pos = ir.find("@Box$ptr_u8_put")
    while pos >= 0:
        line_start = ir.rfind("\n", 0, pos) + 1
        if ir[line_start:pos].lstrip().startswith("define"):
            start = line_start
            break
        pos = ir.find("@Box$ptr_u8_put", pos + 1)
    assert start >= 0, "the monomorphised put was not emitted"
    body = ir[start : ir.find("\n}", start)]
    # i64_value_to_ptr marks the value it converts; without the destination's
    # pointee the store is `store i64`, which has no conversion.
    assert "#1754 *T->@&T" in body, body
    assert "store ptr" in body, body

