"""A field name declared twice in one struct or struct-style variant is refused.

`struct P` with `url: u64` then `url: u32` compiled on all three compilers,
and a read of `p.url` picked one of the two slots.  ritz0 refused the
variant form at the variant, with its own wording; ritz1 accepted both.

All three now refuse it at the second field's name, with one message:
"field `url` is declared twice in `P` (first at line 2)".  The same name in
two different structs, or in two variants of one enum, is not a repeat.
"""

import pytest

from test_ref_into_value import COMPILERS, _assert_refused, _run

pytestmark = pytest.mark.integration

MAIN = "\npub fn main() -> i32\n    0\n"

# name -> (owner, first line, program).  `^` marks the second field's name.
ROWS = {
    "struct": ("P", 2, "struct P\n    url: u64\n    ^url: u32\n"),
    "generic_struct": ("Pair", 2, "struct Pair<T>\n    a: T\n    b: i32\n    ^a: T\n"),
    "mut_ref_field": ("H", 2, "struct H\n    r: @&i32\n    ^r:& i32\n"),
    "variant": ("Navigate", 3,
                "enum Msg\n    Navigate\n        url: u64\n        ^url: u32\n    Quit\n"),
    "generic_variant": ("Filled", 3,
                        "enum Slot<T>\n    Filled\n        value: T\n"
                        "        version: u32\n        ^value: T\n    Empty\n"),
}


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("row", sorted(ROWS))
def test_duplicate_field_refused(request, tmp_path, compiler, row):
    if compiler != "ritz0":
        request.getfixturevalue("ritz1_bin")
    owner, first, program = ROWS[row]
    message = f"field `{program.split('^')[1].split(':')[0]}` is declared twice in `{owner}` (first at line {first})"
    _assert_refused(compiler, tmp_path, row, program + MAIN, message)


# One name in two structs, or in two variants of one enum, is two fields.
DISTINCT = """\
struct A
    x: i32

struct B
    x: i64

enum E
    One
        x: i32
    Two
        x: i64

pub fn main() -> i32
    let a = A { x: 1 }
    let b = B { x: 2 }
    let e = E.Two { x: 4 }
    var n: i64 = 0
    match e
        E.Two { x } => n = x
        _ => pass
    (a.x as i64 + b.x + n) as i32
"""


@pytest.mark.parametrize("compiler", COMPILERS)
def test_same_name_in_different_owners_compiles(request, tmp_path, compiler):
    if compiler != "ritz0":
        request.getfixturevalue("ritz1_bin")
    assert _run(compiler, tmp_path, "distinct", DISTINCT) == 7
