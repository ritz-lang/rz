"""A field of `(p + i)`, `p` a `*S`, is a place in S's array.

`p + i` is a pointer, so `(p + i).x` names element i's field the way
`(p as *S).x` names the cast's, and `@(p + i).x`, `@&(p + i).x` and a store
into it work on every compiler:

    read(@(nodes + c).entry)    # ritz0: Cannot get address of: BinOp
    (nodes + c).next = 3

Element 0 holds 10 and element 1 holds 20, so a misaligned place reads a
value distinct from both. Each program returns 0 when right, else the number
of the first check that failed.
"""

import pytest

from test_ritz1_array_pointer_index import COMPILERS, run_with  # noqa: F401 (fixture)

pytestmark = pytest.mark.batched

_DEFS = """\
struct In
    y: i16

struct S
    x: i32
    w: i64
    arr: [3]i32
    inner: In

fn get_x(x: @i32) -> i32
    *x

fn set_w(w: @&i64, v: i64)
    *w = v

fn get_y(inner: @In) -> i16
    inner.y

"""

_SETUP = ("    var a: [2]S\n    a[0].x = 10\n    a[1].x = 20\n    a[0].w = 0\n    a[1].w = 0\n"
          "    a[1].arr[2] = 0\n    a[1].inner.y = 7\n    let p: *S = @a[0]\n    let i: i64 = 1\n")

# Each row: (statements, the check that they saw or changed element 1 only).
ROWS = [
    ("let r: i32 = get_x(@(p + i).x)", "r == 20"),
    ("set_w(@&(p + i).w, 5)", "a[1].w == 5 and a[0].w == 0"),
    ("(p + i).x = 21", "a[1].x == 21 and a[0].x == 10"),
    ("(p + i).arr[2] = 9", "a[1].arr[2] == 9"),
    ("let y: i16 = get_y(@(p + i).inner)", "y == 7"),
    ("let r2: i32 = get_x(@(p + i - 1).x)", "r2 == 10"),
]


def _program() -> str:
    body = _SETUP
    for n, (stmt, check) in enumerate(ROWS, start=1):
        body += f"    {stmt}\n    if not ({check})\n        return {n}\n"
    return _DEFS + "pub fn main() -> i32\n" + body + "    return 0\n"


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_field_through_pointer_arithmetic_is_a_place(run_with, compiler):  # noqa: F811
    assert run_with(compiler, "place_through_ptr_arith", _program()) == 0
