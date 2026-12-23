"""A type-mismatch diagnostic names Ritz types, the same words in all three
compilers.

ritz0 finds these mismatches where llvmlite refuses a store or a call, or
where it compares the LLVM types a `let` produced; it used to print LLVM's
spellings (`%"struct.ritz_module_1.P"`, `i8**`, `double`, `i1`), where
ritz1 names the type the source wrote (`P`, `*u8`, `f64`, `bool`).  An
integer's sign is not in its LLVM type, so an unsigned value is named from
its Ritz type (`u64`, not `i64`).

A `"..."` literal is a `StrView` outside a `Span<u8>` slot
(LANGUAGE_SPEC §3.5), so a slot of another Span names it a `StrView`.

Each row is one refusal: the `^` marks the line and column every compiler
reports it at, and the message is the whole of the diagnostic's text.
"""

import pytest

from test_ref_into_value import COMPILERS, _assert_refused

P = """\
struct P
    a: i64
    b: i64

fn mk() -> P
    return P { a: 1, b: 2 }

fn sz() -> u64
    return 5

fn t(s: P) -> i64
    0

fn u(n: u32) -> i64
    0

fn view(s: StrView) -> i64
    0

struct Other
    n: i64

struct Holder
    p: *u8

"""


def _main(body):
    return P + "fn main() -> i32\n" + body + "    0\n"


MSG_PAYLOAD_EQ = ("'==' is not supported for struct type 'Shape' — a variant carries a "
                  "payload, so `==` would compare tags only; use `match` to test the variant")

BORROWS = """\
struct D
    x: i32
    y: i64

struct E
    x: i32
    y: i64

struct Holds
    d: D

fn w(n:& i32)
    n = 1

fn wc(e:& E)
    e.x = 1

fn wa(a:& [2]i32) -> i32
    a[0]

"""


def _borrow(body):
    return BORROWS + "fn main() -> i32\n" + body + "    0\n"


ARRAYS = """\
struct S
    x: i32
    y: i64

struct H
    a: [3]i32
    m: [2][3]u8

const K: [3]i32 = [1, 2, 3]

var G: [3]i32

fn num(n: i64)
    pass

fn flag(b: bool)
    pass

fn text(s: StrView)
    pass

fn one(s: S)
    pass

fn arr(a: [3]i32)
    pass

fn grid(a: [2][3]i32)
    pass

fn at(p: *[3]i32)
    pass

fn first(p: *i32)
    pass

fn shared(r: @[3]i32)
    pass

fn lent(a:& [3]i32)
    a[0] = 1

fn same<T>(a: [3]T, b: T)
    pass

fn slots() -> **S
    null as **S

fn cells() -> **i32
    null as **i32

"""


def _arrays(body, decls=""):
    """`body` in a main that has an array of each kind."""
    return (ARRAYS + decls + "fn main() -> i32\n    var a: [3]i32\n    var b: [2]i32\n    var m: [2][3]i32\n"
            "    var u: [3]u32\n    var ss: [2]S\n    var s: S\n    var h: H\n    let n: i32 = 1\n" + body + "    0\n")


def _misfit(fn, param, declared, actual):
    return (f"argument 1 of `{fn}` has the wrong type: parameter {param} is declared "
            f"`{declared}` but its argument is {actual}")


def _not_iterable(ty):
    return (f"for loop iterable not supported: a value of type `{ty}` is not an "
            "array, a pointer to one, or a `{ptr, len}` header such as a Vec")


CAST = ("cannot cast struct `S` to `{to}`: a struct is not an integer "
        "(read one of its fields, or take its address with @)")
OTHER_ELEMENT = "an array only fits a slot of the same element type: write a loop to convert it"
OTHER_LITERAL_ELEMENT = "array literal element 0 is not the array's element type"

# name -> (the statement, its message): a value that holds an array, or an
# element of one, where a value of another type goes.
ARRAY_ROWS = {
    # An argument: both types, whatever each one is.
    "arg_array_for_int": ("num(^a)", _misfit("num", "`n`", "i64", "a `[3]i32`")),
    "arg_const_array_for_int": ("num(^K)", _misfit("num", "`n`", "i64", "a `[3]i32`")),
    "arg_global_array_for_int": ("num(^G)", _misfit("num", "`n`", "i64", "a `[3]i32`")),
    "arg_grid_for_int": ("num(^m)", _misfit("num", "`n`", "i64", "a `[2][3]i32`")),
    "arg_row_for_int": ("num(^m[1])", _misfit("num", "`n`", "i64", "a `[3]i32`")),
    "arg_field_for_int": ("num(^h.a)", _misfit("num", "`n`", "i64", "a `[3]i32`")),
    "arg_address_for_int": ("num(^@a)", _misfit("num", "`n`", "i64", "a `@[3]i32`")),
    "arg_array_for_bool": ("flag(^a)", _misfit("flag", "`b`", "bool", "a `[3]i32`")),
    "arg_array_for_text": ("text(^a)", _misfit("text", "`s`", "StrView", "a `[3]i32`")),
    "arg_address_for_text": ("text(^@a)", _misfit("text", "`s`", "StrView", "a `@[3]i32`")),
    "arg_array_for_struct": ("one(^ss)", _misfit("one", "`s`", "S", "a `[2]S`")),
    "arg_int_for_array": ("arr(^n)", _misfit("arr", "`a`", "[3]i32", "a `i32`")),
    "arg_struct_for_array": ("arr(^s)", _misfit("arr", "`a`", "[3]i32", "a `S`")),
    "arg_null_for_array": ("arr(^null)", _misfit("arr", "`a`", "[3]i32", "`null`")),
    "arg_wrong_length": ("arr(^b)", _misfit("arr", "`a`", "[3]i32", "a `[2]i32`")),
    "arg_wrong_length_of_generic": ("same<i32>(^b, 1)", _misfit("same", "`a`", "[3]i32", "a `[2]i32`")),
    "arg_int_for_grid": ("grid(^n)", _misfit("grid", "`a`", "[2][3]i32", "a `i32`")),
    "arg_int_for_array_pointer": ("at(^n)", _misfit("at", "`p`", "*[3]i32", "a `i32`")),
    "arg_lent_wrong_length": ("lent(^b)", _misfit("lent", "`a`", "@&[3]i32", "a `[2]i32`")),
    "arg_lent_other_sign": ("lent(^u)", _misfit("lent", "`a`", "@&[3]i32", "a `[3]u32`")),
    # ... but where the fix is another way to write it, that.
    "arg_array_for_pointer": ("first(^a)", "a whole array is not a pointer: `@a[0]` points at its first element"),
    "arg_array_for_reference": ("shared(^a)", "a value doesn't fit a reference slot: write `@x` to borrow it"),
    "arg_other_element": ("arr(^u)", OTHER_ELEMENT),
    # An element that is a struct is no number.
    "element_as_int": ("let k = ^ss[1] as i32", CAST.format(to="i32")),
    "element_as_unsigned": ("let k = ^ss[1] as u64", CAST.format(to="u64")),
    "element_through_a_pointer_as_int": ("let q = @ss\n    let k = ^q[1] as i64", CAST.format(to="i64")),
    "element_equality": ("let k = ^ss[1] == 5", "'==' is not supported for struct type 'S'"),
    "element_inequality": ("let k = ^5 != ss[1]", "cannot compare i64 with S"),
    "element_equality_with_null": ("let k = ^null == ss[1]", "cannot compare null with S"),
    "element_equality_with_an_element": ("let k = ^ss[0] != ss[1]", "'!=' is not supported for struct type 'S'"),
    # A `for` over what isn't an array or a header.
    "for_over_a_call_of_two_pointers": ("for v in ^slots()\n        pass", _not_iterable("**S")),
    "for_over_a_call_of_two_pointers_to_int": (
        "for v in ^cells()\n        pass", _not_iterable("**i32")),
    "for_over_an_int": ("for v in ^n\n        pass", _not_iterable("i32")),
    "for_over_an_element": ("for v in ^a[1]\n        pass", _not_iterable("i32")),
    "for_over_a_struct_element": ("for v in ^ss[1]\n        pass", _not_iterable("S")),
    "for_over_a_loop_variable": ("for r in m\n        for v in r\n            for w in ^v\n                pass",
                                 _not_iterable("i32")),
    "for_over_null": ("for v in ^null\n        pass", _not_iterable("null")),
    # A value that is no array, where one goes.
    "let_int_into_grid": ("^let g: [2][3]i32 = 0", "`g` is declared `[2][3]i32` but its initialiser has type `i64`"),
    "let_struct_into_array": ("^let g: [2]i32 = s", "`g` is declared `[2]i32` but its initialiser has type `S`"),
    "store_int_into_array": ("^a = 0", "cannot assign to `a`: cannot store i64 to [3]i32: mismatching types"),
    "store_null_into_array": ("^a = null", "cannot assign to `a`: cannot store null to [3]i32: mismatching types"),
    "store_text_into_array": ('^a = "x"', "cannot assign to `a`: cannot store StrView to [3]i32: mismatching types"),
    "store_int_into_global_array": ("^G = 0", "cannot assign to `G`: cannot store i64 to [3]i32: mismatching types"),
    "store_int_into_grid": ("^m = 0", "cannot assign to `m`: cannot store i64 to [2][3]i32: mismatching types"),
    "store_struct_into_grid": ("^m = s", "cannot assign to `m`: cannot store S to [2][3]i32: mismatching types"),
    "store_int_into_array_field": ("^h.a = 0", "cannot assign to field `a`: cannot store i64 to [3]i32: mismatching types"),
    "store_int_into_row": ("^m[1] = 0", "cannot store i64 to [3]i32: mismatching types"),
    "store_int_into_field_row": ("^h.m[1] = 0", "cannot store i64 to [3]u8: mismatching types"),
    # An array literal or fill whose elements aren't its slot's.
    "store_flat_fill_into_grid": ("m = ^[0; 2]", OTHER_ELEMENT),
    "store_flat_fill_into_field_grid": ("h.m = ^[0; 2]", OTHER_ELEMENT),
    "store_struct_fill_into_grid": ("m = ^[s; 2]", OTHER_ELEMENT),
    "store_row_fill_into_array": ("a = ^[a; 3]", OTHER_ELEMENT),
    "let_flat_fill_into_grid": ("let g: [2][3]i32 = ^[0; 2]", OTHER_ELEMENT),
    "arg_flat_fill_for_grid": ("grid(^[0; 2])", OTHER_ELEMENT),
    "store_flat_literal_into_grid": ("m = [^1, 2]", OTHER_LITERAL_ELEMENT),
    "store_row_literal_into_array": ("a = [^a, a, a]", OTHER_LITERAL_ELEMENT),
}

PLACE_MISFIT = ("argument 1 of `{f}` has the wrong type: "
                "this place doesn't hold what the `:&` parameter borrows")
WHOLE_ARRAY = ("a whole array is not a value here (index it, copy it into an array "
               "of the same type, or take its address with @)")

# name -> (marked source, message)
ROWS = {
    "let_struct_into_int": (
        _main("    ^let n: i64 = mk()\n"),
        "`n` is declared `i64` but its initialiser has type `P`"),
    "let_struct_into_float": (
        _main("    ^let f: f64 = mk()\n"),
        "`f` is declared `f64` but its initialiser has type `P`"),
    "let_struct_into_bool": (
        _main("    ^let b: bool = mk()\n"),
        "`b` is declared `bool` but its initialiser has type `P`"),
    "let_unsigned_into_struct": (
        _main("    ^let p: P = sz()\n"),
        "`p` is declared `P` but its initialiser has type `u64`"),
    "let_unsigned_local_into_struct": (
        _main("    var w: u16 = 1\n    ^let p: P = w\n"),
        "`p` is declared `P` but its initialiser has type `u16`"),
    "let_float_into_struct": (
        _main("    ^let p: P = 1.5\n"),
        "`p` is declared `P` but its initialiser has type `f64`"),
    "let_bool_into_struct": (
        _main("    ^let p: P = true\n"),
        "`p` is declared `P` but its initialiser has type `bool`"),
    "store_struct_into_ptr_local": (
        _main('    var p: *u8 = c"a"\n    let v = Other { n: 1 }\n    ^p = v\n'),
        "cannot assign to `p`: cannot store Other to *u8: mismatching types"),
    "store_struct_into_ptr_field": (
        _main("    var h: Holder\n    let v = Other { n: 1 }\n    ^h.p = v\n"),
        "cannot assign to field `p`: cannot store Other to *u8: mismatching types"),
    "store_struct_into_unsigned": (
        _main("    var n: u32 = 0\n    ^n = mk()\n"),
        "cannot assign to `n`: cannot store P to u32: mismatching types"),
    "store_int_into_struct": (
        _main("    var p: P = mk()\n    ^p = 3\n"),
        "cannot assign to `p`: cannot store i64 to P: mismatching types"),
    "arg_pointer_for_strview": (
        _main('    let q: *u8 = c"hello"\n    view(^q)\n'),
        "argument 1 of `view` has the wrong type: parameter `s` is declared "
        "`StrView` but its argument is a pointer"),
    "arg_float_for_struct": (
        _main("    let x: f64 = 1.0\n    t(^x)\n"),
        "argument 1 of `t` has the wrong type: parameter `s` is declared `P` "
        "but its argument is a float"),
    "arg_bool_for_struct": (
        _main("    t(^true)\n"),
        "argument 1 of `t` has the wrong type: parameter `s` is declared `P` "
        "but its argument is a `bool`"),
    "arg_null_for_struct": (
        _main("    t(^null)\n"),
        "argument 1 of `t` has the wrong type: parameter `s` is declared `P` "
        "but its argument is `null`"),
    "arg_c_literal_for_struct": (
        _main('    t(^c"x")\n'),
        "argument 1 of `t` has the wrong type: parameter `s` is declared `P` "
        "but its argument is a `*u8`"),
    "arg_int_for_struct": (
        _main("    t(^5)\n"),
        "argument 1 of `t` has the wrong type: parameter `s` is declared `P` "
        "but its argument is an integer"),
    "arg_struct_for_unsigned": (
        _main("    u(^mk())\n"),
        "argument 1 of `u` has the wrong type: parameter `n` is declared `u32` "
        "but its argument is a `P`"),
    "payload_enum_equality": (
        "enum Shape\n    A(i64)\n    B(i64)\n\n"
        "fn same(x: Shape, y: Shape) -> i32\n    if ^x == y\n        return 1\n    0\n\n"
        "fn main() -> i32\n    0\n",
        MSG_PAYLOAD_EQ),
    "literal_into_other_span_let": (
        'fn main() -> i32\n    ^let s: Span<i32> = "abc"\n    0\n',
        "`s` is declared `Span$i32` but its initialiser is a `StrView`"),
    "literal_into_other_span_arg": (
        'fn take(s: Span<i32>) -> i32\n    0\n\nfn main() -> i32\n    take(^"abc")\n',
        "parameter `s` is declared `Span$i32` but its argument is a `StrView`"),
    "literal_into_other_span_field": (
        'struct H\n    s: Span<i32>\n\nfn main() -> i32\n    var h: H\n    ^h.s = "abc"\n    0\n',
        "field `s` is declared `Span$i32` but the value assigned is a `StrView`"),
    "literal_into_other_span_return": (
        'fn r() -> Span<i32>\n    ^return "abc"\n\nfn main() -> i32\n    0\n',
        "the fn is declared `-> Span$i32` but its return value is a `StrView`"),
    # A `:&` parameter's place of another type, said as ritz1 says it.
    "place_of_another_int": (
        _borrow("    var x: i64 = 1\n    w(^x)\n"), PLACE_MISFIT.format(f="w")),
    "place_of_another_struct": (
        _borrow("    var d: D\n    wc(^d)\n"), PLACE_MISFIT.format(f="wc")),
    "place_of_another_sign": (
        _borrow("    var x: u32 = 1\n    w(^x)\n"), PLACE_MISFIT.format(f="w")),
    "place_not_an_array": (
        _borrow("    var p: i32 = 1\n    wa(^p)\n"),
        _misfit("wa", "`a`", "@&[2]i32", "a `i32`")),
    "place_of_another_array": (
        _borrow("    var b: [5]i32\n    wa(^b)\n"),
        _misfit("wa", "`a`", "@&[2]i32", "a `[5]i32`")),
    # A whole array is no number or struct.
    "var_array_into_int": (
        _borrow("    var b: [2]i32 = [1, 3]\n    var x: i64 = ^b\n"), WHOLE_ARRAY),
    "const_array_into_int": (
        "const K: [4]i32 = [0, 0, 0, 3]\n\nfn main() -> i32\n    var x: i64 = ^K\n    0\n",
        WHOLE_ARRAY),
    "assign_array_to_int": (
        _borrow("    var b: [2]i32\n    var x: i64 = 0\n    x = ^b\n"), WHOLE_ARRAY),
    "assign_array_to_struct_field": (
        _borrow("    var b: [2]D\n    var h: Holds\n    h.d = ^b\n"), WHOLE_ARRAY),
    "lent_array_into_struct": (
        BORROWS + "fn mk(c:& [2]D) -> i32\n    let d: D = ^c\n    d.x\n\nfn main() -> i32\n    0\n",
        WHOLE_ARRAY),
    "deref_of_a_lent_arrays_address": (
        BORROWS + "fn mk(a:& [2]D) -> i32\n    let d: D = ^*@a\n    d.x\n\nfn main() -> i32\n    0\n",
        WHOLE_ARRAY),
    "index_of_a_lent_arrays_deref": (
        BORROWS + "fn g(a:& [2]i32) -> i32\n    return (^*a)[1]\n\nfn main() -> i32\n    0\n",
        WHOLE_ARRAY),
    **{name: (_arrays(f"    {stmt}\n"), message) for name, (stmt, message) in ARRAY_ROWS.items()},
    # A `fn(..)` type names no parameter, so it is said by its number.
    "fn_value_other_array": (
        _arrays("    let f: fn(@[3]i32) = shared\n    f(^@b)\n"), _misfit("f", "1", "@[3]i32", "a `@[2]i32`")),
    "method_array_for_int": (
        _arrays("    s.put(^a)\n", "impl S\n    fn put(self: @S, n: i64)\n        pass\n\n"),
        _misfit("put", "`n`", "i64", "a `[3]i32`").replace("argument 1", "argument 2")),
    "method_other_array_pointer": (
        _arrays("    s.at(^@b)\n", "impl S\n    fn at(self: @S, p: *[3]i32)\n        pass\n\n"),
        "a reference to one type doesn't fit a reference to another: cast it with `as`"),
    "for_over_a_pointer_to_an_array_pointer": (
        "fn g(p: **[3]i32) -> i32\n    for v in ^p\n        pass\n    0\n\nfn main() -> i32\n    0\n",
        _not_iterable("**[3]i32")),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", list(ROWS))
def test_mismatch_names_ritz_types(compiler, name, tmp_path):
    marked, message = ROWS[name]
    _assert_refused(compiler, tmp_path, name, marked, message)


# ritz0's own refusals, which ritz1 words its own way, still name Ritz types.
RITZ0_ROWS = {
    "store_through_a_pointer": (
        P + "fn g(p: *i64)\n    ^*p = mk()\n\nfn main() -> i32\n    0\n",
        "cannot store P to i64: mismatching types"),
}


@pytest.mark.integration
@pytest.mark.parametrize("name", list(RITZ0_ROWS))
def test_ritz0_refusal_names_ritz_types(name, tmp_path):
    marked, message = RITZ0_ROWS[name]
    _assert_refused("ritz0", tmp_path, name, marked, message)


@pytest.mark.unit
@pytest.mark.parametrize("llvm,ritz", [
    ("[2 x [3 x i32]]**", "**[2][3]i32"),
    ("{i32, [3 x i32]}*", "*(i32, [3]i32)"),
    ("{i1, {double, float}}", "(bool, (f64, f32))"),
    ("i64", "i64"),
])
def test_llvm_spelling(llvm, ritz):
    from emitter_llvmlite import LLVMEmitter
    assert LLVMEmitter._llvm_spelling(llvm, {}) == ritz


@pytest.mark.unit
def test_llvm_spelling_names_a_struct():
    from emitter_llvmlite import LLVMEmitter
    named = {'%"struct.m.C"': "C"}
    assert LLVMEmitter._llvm_spelling('[2 x %"struct.m.C"]*', named) == "*[2]C"
