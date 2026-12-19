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
        "argument 1 of `wa` has the wrong type: the parameter points at an array"),
    "place_of_another_array": (
        _borrow("    var b: [5]i32\n    wa(^b)\n"),
        "argument 1 of `wa` has the wrong type: the array isn't the one the parameter points at"),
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
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", list(ROWS))
def test_mismatch_names_ritz_types(compiler, name, tmp_path):
    marked, message = ROWS[name]
    _assert_refused(compiler, tmp_path, name, marked, message)


# ritz0's own refusals, which ritz1 words its own way, still name Ritz types.
FOR_NOT_ITERABLE = ("for loop iterable not supported: a value of type `{ty}` is not an "
                    "array, a pointer to one, or a `{{ptr, len}}` header such as a Vec")
RITZ0_ROWS = {
    "for_over_an_int": (
        "fn main() -> i32\n    var n: i32 = 3\n    for v in ^n\n        pass\n    0\n",
        FOR_NOT_ITERABLE.format(ty="i32")),
    "for_over_a_pointer_to_an_array_pointer": (
        "fn g(p: **[3]i32) -> i32\n    for v in ^p\n        pass\n    0\n\nfn main() -> i32\n    0\n",
        FOR_NOT_ITERABLE.format(ty="**[3]i32")),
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
