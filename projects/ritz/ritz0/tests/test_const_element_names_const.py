"""A const element or field that names another const (LANGUAGE_SPEC §4.3: a const
is a constant initialiser) has that const's value in ritz0, ritz1_bootstrap and
ritz1; an element that is no constant is a located error in all three, never a
zeroed element.
"""

import pytest
from test_private_const_no_clash import _run as _run_files
from test_private_const_no_clash import _write
from test_ref_into_value import _assert_refused, _ids, _run

pytestmark = [pytest.mark.integration, pytest.mark.batched]

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

DECLS = """\
struct P
    a: i32
    b: i32

struct H
    p: P
    s: StrView

struct V
    v: [2]i32

enum Color
    Red
    Blue

const NAME: StrView = "/etc"
const Q: P = P { a: 5, b: 6 }
const K: i32 = 7
"""

# (declarations, a condition true when T reads back right)
RESOLVED = {
    "strview": ('const T: [2]StrView = ["/run", NAME]',
                "T[0].len == 4 and T[1].len == 4 and *(T[1].ptr + 1) == 'e'"),
    "strview_declared_later": ('const T: [2]StrView = ["/run", LATE]\nconst LATE: StrView = "abcde"',
                               "T[1].len == 5"),
    "strview_alias": ('const B: StrView = NAME\nconst T: [2]StrView = [B, "/r"]',
                      "T[0].len == 4 and T[1].len == 2"),
    "strview_fill": ("const T: [3]StrView = [NAME; 3]",
                     "T[2].len == 4 and *(T[2].ptr + 3) == 'c'"),
    "integer": ("const T: [2]i32 = [1, K]", "T[1] == 7"),
    "struct": ("const T: [2]P = [P { a: 1, b: 2 }, Q]",
               "T[0].b == 2 and T[1].a == 5 and T[1].b == 6"),
    "struct_declared_later": ("const T: [1]P = [R]\nconst R: P = Q", "T[0].b == 6"),
    "struct_alias": ("type Pair = P\ntype Pt = Pair\nconst R: Pt = Pt { a: 1, b: 6 }\n"
                     "const T: [2]P = [R, Pt { a: 1, b: 2 }]", "T[0].b == 6 and T[1].b == 2"),
    "enum": ("const E: Color = Color.Blue\nconst T: [2]Color = [Color.Red, E]",
             "T[1] == Color.Blue"),
    "strview_field": ("const T: [1]H = [H { p: P { a: 1, b: 2 }, s: NAME }]",
                      "T[0].s.len == 4 and *(T[0].s.ptr + 1) == 'e'"),
    "struct_field": ('const T: [1]H = [H { p: Q, s: "x" }]', "T[0].p.b == 6 and T[0].s.len == 1"),
    "array_field": ("const T: [1]V = [V { v: W }]\nconst W: [2]i32 = [8, 9]", "T[0].v[1] == 9"),
    "array_field_through_an_alias": ("type Id = i32\nconst W: [2]Id = [8, 9]\n"
                                     "const T: [1]V = [V { v: W }]", "T[0].v[1] == 9"),
    "strview_field_of_struct_const": ("const T: H = H { p: Q, s: NAME }",
                                      "T.s.len == 4 and T.p.a == 5"),
    "global_strview": ("var T: StrView = NAME", "T.len == 4"),
    "global_strview_table": ('var T: [2]StrView = ["/run", NAME]',
                             "T[1].len == 4 and *(T[1].ptr + 1) == 'e'"),
}


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", _ids(RESOLVED))
def test_a_named_const_is_its_value(tmp_path, compiler, name):
    decl, cond = RESOLVED[name]
    src = f"{DECLS}{decl}\n\npub fn main() -> i32\n    if {cond} then 3 else 1\n"
    assert _run(compiler, tmp_path, name, src) == 3


NON_CONSTANT = ("has a non-constant initializer: a constant initialiser is a literal, a const, "
                "arithmetic or a cast of those, a unit enum variant, or an array or struct "
                "literal of them (§4.3)")

# `^` marks the element the error is at.
REFUSED = {
    "strview_unknown": ('const T: [2]StrView = ["/run", ^NOPE]', f"element 1 {NON_CONSTANT}"),
    "strview_integer": ('const T: [2]StrView = ["/run", ^4]', f"element 1 {NON_CONSTANT}"),
    "strview_integer_const": ('const T: [2]StrView = ["/run", ^K]', f"element 1 {NON_CONSTANT}"),
    "strview_global": ('var g: StrView = "x"\nconst T: [2]StrView = ["/run", ^g]',
                       f"element 1 {NON_CONSTANT}"),
    "strview_struct_const": ('const T: [2]StrView = ["/run", ^Q]',
                             "element 1 names const `Q`, which is not a `StrView`"),
    "strview_fill": ("const T: [2]StrView = [^K; 2]", f"element 0 {NON_CONSTANT}"),
    "struct_unknown": ("const T: [2]P = [Q, ^NOPE]", f"element 1 {NON_CONSTANT}"),
    "struct_string": ('const T: [2]P = [Q, ^"x"]', f"element 1 {NON_CONSTANT}"),
    "struct_strview_const": ("const T: [2]P = [Q, ^NAME]",
                             "element 1 names const `NAME`, which is not a `P`"),
    "struct_other_literal": ("const T: [2]P = [Q, ^V { v: [1, 2] }]",
                             "element 1 is a `V` literal for a `P`"),
    "field_string": ('const T: [1]H = [H { p: ^"x", s: "x" }]',
                     "element 0 field 'p' is not a struct literal"),
    "field_array_length": ("const W: [3]i32 = [7, 8, 9]\nconst T: [1]V = [V { v: ^W }]",
                           "element 0 field 'v' names const `W`, which is not a `[2]i32`"),
    "field_array_element": ("const W: [2]i64 = [8, 9]\nconst T: [1]V = [V { v: ^W }]",
                            "element 0 field 'v' names const `W`, which is not a `[2]i32`"),
    "field_array_sign": ("const W: [2]u32 = [8, 9]\nconst T: [1]V = [V { v: ^W }]",
                         "element 0 field 'v' names const `W`, which is not a `[2]i32`"),
}


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", _ids(REFUSED))
def test_an_element_that_is_no_constant_is_an_error(tmp_path, compiler, name):
    decl, why = REFUSED[name]
    src = f"{DECLS}{decl}\n\npub fn main() -> i32\n    3\n"
    _assert_refused(compiler, tmp_path, name, src, f"const 'T' {why}")


# A name in a const's initialiser is looked up in the file that wrote it, which
# matters once the table is imported beside another private const of the name.
TABLES = """\
const NAME: StrView = "/tables"
const N: i64 = LATE + 1
const LATE: i64 = 4
const Q: P = P { a: N }

pub struct P
    a: i64

pub const NAMES: [2]StrView = ["/run", NAME]
pub const NUMBERS: [2]i64 = [1, N]
pub const PAIRS: [1]P = [Q]
pub const SHARED: P = P { a: N }
"""


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("cond", ["NAMES[1].len == 7", "NUMBERS[1] == 5", "PAIRS[0].a == 5",
                                  "mine[0].a == 5 and MINE[0].a == 5",
                                  "own_name.len == 4 and own_number == 40"])
def test_an_imported_table_reads_its_own_files_consts(tmp_path, compiler, cond):
    _write(tmp_path, {
        "tables": TABLES,
        "t": 'import tables\n\nconst NAME: StrView = "/etc"\nconst LATE: i64 = 40\n'
             "const N: i64 = 50\n\nvar own_name: StrView = NAME\nvar own_number: i64 = LATE\n"
             "var mine: [1]P = [SHARED]\nconst MINE: [1]P = [SHARED]\n\n"
             f"fn main() -> i32\n    if {cond} then 3 else 1\n"})
    assert _run_files(compiler, tmp_path, ["tables", "t"]) == 3
