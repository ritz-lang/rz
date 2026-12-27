"""Why a module-level value is no constant, in one wording on every compiler (AGAST #6991).

A const that doesn't fold is refused with the reason: the name that is no
constant, the zero divisor, the overflow, or what kind of expression it is.
`null` fits a pointer global only.  Each row is the whole message, at the `^`,
from ritz0, ritz1_bootstrap and ritz1.
"""

import pytest

from test_ref_into_value import COMPILERS
from test_table_rows import assert_refusals, assert_runs

MAIN = "\npub fn main() -> i32\n    0\n"
CALL = "fn n() -> i32\n    1\n\n"
POINT = "struct P\n    a: i32\n\n"
COLOR = "enum Color\n    Red\n    Blue\n\n"

NULL = "global 'g' is not a pointer but has a null initializer"
ELEMENT = "const 'T': element {} is not a constant integer expression ({})"
VALUE = "const 'K': value is not a constant expression ({})"
UNKNOWN = "Unknown constant '{}' in constant expression"
OVERFLOW = "integer overflow in `{}` in constant expression"

NULL_GLOBALS = {
    **{f"null_into_{ty}": (f"var g: {ty} = ^null\n", NULL)
       for ty in ("i32", "i64", "u8", "usize", "bool", "f64", "f32", "StrView", "[2]i32")},
    "null_into_struct": (POINT + "var g: P = ^null\n", NULL),
    "null_into_enum": (COLOR + "var g: Color = ^null\n", NULL),
    "null_through_an_alias": ("type A = i32\nvar g: A = ^null\n", NULL),
    "null_through_a_cast": ("var g: i32 = ^null as i32\n", NULL),
}

# The integer expression -> why it has no value.
INT_REASONS = {
    "divide_by_zero": ("1 / 0", "Division by zero in constant expression"),
    "modulo_by_zero": ("1 % 0", "Modulo by zero in constant expression"),
    "shift_count": ("1 << 64", "shift count out of range in constant expression"),
    "unknown_name": ("NOPE", UNKNOWN.format("NOPE")),
    "a_float_const": ("F + 1", UNKNOWN.format("F")),
    "overflow": ("9223372036854775807 + 1", OVERFLOW.format("+")),
    "call": ("n()", "a call is not a constant"),
    "call_in_a_cast": ("-n() as i32", "a call is not a constant"),
    "null": ("null", "`null` is not a number"),
    "string": ('c"a"', "a string is not a number"),
    "float": ("1.5", "a float is not an integer"),
    "cast_to_float": ("1 as f64", "Cast to a float type in an integer constant expression"),
    "field": ("p.a", "a field is not a constant"),
    "index": ("p[0]", "an indexed value is not a constant"),
    "struct": ("P { a: 1 }", "a struct or tuple literal is not a number"),
    "tuple": ("(1, 2)", "a struct or tuple literal is not a number"),
    "if": ("if true then 1 else 2", "an `if` is not a constant"),
    "try": ("n()?", "a `?` is not a constant"),
    "address": ("@1", "Unsupported operator '@' in constant expression"),
    # The first fault, left to right, is the one named.
    "left_fault_first": ("n() + NOPE", "a call is not a constant"),
    "fault_before_unknown": ("1 / 0 + NOPE", "Division by zero in constant expression"),
    "unknown_before_overflow": ("NOPE + (9223372036854775807 + 1)", UNKNOWN.format("NOPE")),
}

FLOAT_REASONS = {
    "unknown_name": ("J + 1.0", UNKNOWN.format("J")),
    "divide_by_zero": ("1.0 / 0.0", "Division by zero in constant expression"),
    "call": ("n() * 2.0", "a call is not a constant"),
    "null": ("null", "`null` is not a number"),
    "bool": ("true + 1.5", "a bool is not a number"),
    "modulo": ("1.5 % 2.0", "Unsupported operator '%' in float constant expression"),
    "wrapping": ("1.5 +% 2.0", "Unsupported operator '+%' in float constant expression"),
    "bit_not": ("~1.5", "Unsupported operator '~' in float constant expression"),
    "not": ("not 1.5", "Unsupported operator 'not' in float constant expression"),
    "and": ("1.5 and 2.5", "Unsupported operator 'and' in float constant expression"),
}

DECLS = CALL + POINT + "const F: f64 = 1.5\n"

CONSTS = {
    **{f"scalar_{name}": (DECLS + f"^const K: i32 = {expr}\n", VALUE.format(why))
       for name, (expr, why) in INT_REASONS.items()},
    **{f"element_{name}": (DECLS + f"const T: [2]i32 = [1, ^{expr}]\n", ELEMENT.format(1, why))
       for name, (expr, why) in INT_REASONS.items()},
    "fill": ("const T: [2]i32 = [^NOPE; 2]\n", ELEMENT.format(0, UNKNOWN.format("NOPE"))),
    **{f"float_{name}": (DECLS + f"^const K: f64 = {expr}\n", VALUE.format(why))
       for name, (expr, why) in FLOAT_REASONS.items()},
    "element_divides_a_wider_type": (
        "const T: [1]i32 = [(^1 as u64) / 0]\n",
        ELEMENT.format(0, "Division by zero in constant expression")),
    "overflow_through_a_const": (
        "const MAXV: i64 = 9223372036854775807\n^const K: i64 = MAXV + 1\n",
        VALUE.format(OVERFLOW.format("+"))),
    "self_reference": ("^const K: i32 = K + 1\n", VALUE.format(UNKNOWN.format("K"))),
    "null_into_bool": ("^const K: bool = null\n", VALUE.format("`null` is not a number")),
    "pointer_from_a_call": (
        "fn at() -> *u8\n    null\n\n^const K: *u8 = at()\n",
        VALUE.format("only numeric consts may have a computed value")),
    "array_from_null": (
        "^const K: [2]i32 = null\n",
        VALUE.format("only numeric consts may have a computed value")),
}

NON_CONSTANT = ("{} has a non-constant initializer: a constant initialiser is a literal, a const, "
                "arithmetic or a cast of those, a unit enum variant, or an array or struct literal "
                "of them (§4.3)")
MIXED = "struct M\n    a: i32\n    x: f64\n\n"

# A part of a global, or of a const that is no table.
PARTS = {
    "global_element": ("var g: [2]i32 = [1, ^null]\n", NON_CONSTANT.format("global 'g' element 1")),
    "global_int_field": (MIXED + "var g: M = M { a: ^null, x: 1.0 }\n",
                         NON_CONSTANT.format("global 'g' field 'a'")),
    "const_int_field": (MIXED + "const K: M = M { a: ^NOPE, x: 1.0 }\n",
                        NON_CONSTANT.format("const 'K' field 'a'")),
    "const_float_field": (MIXED + "const K: M = M { a: 1, x: ^NOPE }\n",
                          NON_CONSTANT.format("const 'K' field 'x'")),
    "const_float_element": ("const K: [2]f64 = [1.0, ^NOPE]\n",
                            NON_CONSTANT.format("const 'K' element 1")),
    "const_enum": (COLOR + "fn c() -> i32\n    1\n\nconst K: Color = ^c()\n",
                   NON_CONSTANT.format("const 'K'")),
    "float_in_an_int_field": (MIXED + "const K: M = M { a: ^1.5, x: 1.0 }\n",
                              "const 'K' field 'a' is not a float type but has a float initializer"),
}

UNKNOWN_TYPES = {
    "array_of": ("const T: [2]^Nope = [1, 2]\n", "unknown type `Nope`"),
    "fill_of": ("const T: [2]^Nope = [1; 2]\n", "unknown type `Nope`"),
    "array_of_pointers_to": ("const T: [1]*^Nope = [null]\n", "unknown type `Nope`"),
    "scalar": ("const T: ^Nope = 1\n", "unknown type `Nope`"),
    "pointer_to": ("const T: *^Nope = null\n", "unknown type `Nope`"),
}

# Each still a constant, on every compiler.
ACCEPTED = {
    "null_pointer_global": ("var p: *u8 = null\n" + MAIN.replace("0", "if p == null then 3 else 1"), 3),
    "null_pointer_pointer_global": (
        "var p: **u8 = null\n" + MAIN.replace("0", "if p == null then 3 else 1"), 3),
    "null_through_a_pointer_alias": (
        "type A = *u8\nvar p: A = null\n" + MAIN.replace("0", "if p == null then 3 else 1"), 3),
    "logical_operators": (
        "const A: bool = true and not false\nconst B: bool = false or not A\n"
        + MAIN.replace("0", "if A and not B then 3 else 1"), 3),
    "char_in_a_float": (
        "const K: f64 = 'A' + 0.5\n" + MAIN.replace("0", "if K == 65.5 then 3 else 1"), 3),
    # An item gated to another target is dropped before its array lengths
    # fold, so they may name a const gated out with it.
    "array_length_gated_out_with_its_const": (
        '[[target_os = "harland"]]\nconst GATED_LEN: i64 = 4\n\n'
        '[[target_os = "harland"]]\nstruct Gated\n    a: [GATED_LEN]i64\n\n'
        '[[target_os = "harland"]]\nfn gated(a: [GATED_LEN]i64) -> [GATED_LEN]i64\n'
        "    [0; GATED_LEN]\n" + MAIN.replace("0", "3"), 3),
}


def _with_main(rows):
    return {name: (program + MAIN, message) for name, (program, message) in rows.items()}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_null_fits_a_pointer_global_only(tmp_path, compiler):
    assert_refusals(compiler, tmp_path, _with_main(NULL_GLOBALS))


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_const_that_does_not_fold_says_why(tmp_path, compiler):
    assert_refusals(compiler, tmp_path, _with_main(CONSTS))


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_part_that_is_no_constant_is_named(tmp_path, compiler):
    assert_refusals(compiler, tmp_path, _with_main(PARTS))


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_const_of_an_unknown_type_names_the_type(tmp_path, compiler):
    assert_refusals(compiler, tmp_path, _with_main(UNKNOWN_TYPES))


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_constants_that_stay_accepted(tmp_path, compiler):
    assert_runs(compiler, tmp_path, ACCEPTED)
