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
from test_ref_into_value import COMPILERS, _run
from test_table_rows import assert_refusals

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
    return (ARRAYS + decls + "fn main() -> i32\n    var a: [3]i32 = [0; 3]\n    var b: [2]i32 = [0; 2]\n"
            "    var m: [2][3]i32 = [ [0; 3]; 2]\n    var u: [3]u32 = [0; 3]\n    var ss: [2]S = [S {}; 2]\n"
            "    var s = S {}\n    var h = H {}\n    let n: i32 = 1\n" + body + "    0\n")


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


# A pointer carries no length, so none but one at an array or a Vec is a view.
POINTERS = """\
import ritzlib.span
import ritzlib.gvec
import ritzlib.string

struct P
    a: i64
    b: i64

struct H
    p: *u8
    s: [u8]

impl P
    fn total(self: @P, xs: [u8]) -> i64
        xs.len

fn f(xs: [u8]) -> i64
    xs.len

fn ints(xs: [i32]) -> i64
    xs.len

fn view(s: StrView) -> i64
    s.len

fn whole(p: P) -> i64
    p.a

fn after<T>(x: T, xs: [u8]) -> i64
    xs.len

fn raw() -> *u8
    null

fn arr(a: *[4]u8) -> *[4]u8
    a

"""


def _pointers(body):
    return (POINTERS + "fn main() -> i32\n    var a: [4]u8 = [1, 2, 3, 4]\n"
            "    let p: *u8 = @a[0]\n" + body + "    0\n")


def _is_a_pointer(fn, param, declared, n=1):
    return (f"argument {n} of `{fn}` has the wrong type: parameter `{param}` is declared "
            f"`{declared}` but its argument is a pointer")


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
        ("argument 1 of `view` has the wrong type: parameter `s` is declared "
        "`StrView` but its argument is a pointer")),
    "arg_pointer_local_for_span": (
        _pointers("    f(^p)\n"), _is_a_pointer("f", "xs", "Span$u8")),
    "arg_pointer_for_span_of_another": (
        _pointers("    ints(^p)\n"), _is_a_pointer("ints", "xs", "Span$i32")),
    "arg_pointer_call_for_span": (
        _pointers("    f(^raw())\n"), _is_a_pointer("f", "xs", "Span$u8")),
    "arg_pointer_field_for_span": (
        _pointers('    let h = H { p: p, s: "x" }\n    f(^h.p)\n'),
        _is_a_pointer("f", "xs", "Span$u8")),
    "arg_element_address_for_span": (
        _pointers("    f(^@a[0])\n"), _is_a_pointer("f", "xs", "Span$u8")),
    "arg_pointer_address_for_span": (
        _pointers("    f(^@p)\n"), _is_a_pointer("f", "xs", "Span$u8")),
    "arg_pointer_step_for_span": (
        _pointers("    f(^p + 1)\n"), _is_a_pointer("f", "xs", "Span$u8")),
    "arg_array_address_cast_for_span": (
        _pointers("    f(^@a as *u8)\n"), _is_a_pointer("f", "xs", "Span$u8")),
    "arg_pointer_arms_for_span": (
        _pointers("    f(^if a[0] == 1 then p else raw())\n"),
        _is_a_pointer("f", "xs", "Span$u8")),
    "arg_pointer_element_for_span": (
        _pointers("    var ps: [2]*u8 = [p, p]\n    f(^ps[1])\n"),
        _is_a_pointer("f", "xs", "Span$u8")),
    "arg_pointer_through_pointer_for_span": (
        _pointers("    let pp: **u8 = @p\n    f(^*pp)\n"),
        _is_a_pointer("f", "xs", "Span$u8")),
    "arg_borrowed_scalar_address_for_span": (
        POINTERS + "fn g(x:& u8) -> i64\n    f(^@x)\n\nfn main() -> i32\n    0\n",
        _is_a_pointer("f", "xs", "Span$u8")),
    "arg_struct_address_for_span": (
        _pointers("    let s: P = P { a: 1, b: 2 }\n    f(^@s)\n"),
        _is_a_pointer("f", "xs", "Span$u8")),
    "method_arg_pointer_for_span": (
        _pointers("    let s: P = P { a: 1, b: 2 }\n    s.total(^p)\n"),
        _is_a_pointer("total", "xs", "Span$u8", n=2)),
    "generic_arg_pointer_for_span": (
        _pointers("    after<i32>(1, ^p)\n"), _is_a_pointer("after", "xs", "Span$u8", n=2)),
    "arg_pointer_call_for_strview": (
        _pointers("    view(^raw())\n"), _is_a_pointer("view", "s", "StrView")),
    "arg_pointer_call_for_struct": (
        _pointers("    whole(^raw())\n"), _is_a_pointer("whole", "p", "P")),
    "let_pointer_into_span": (
        _pointers("    ^let s: [u8] = p\n"), "cannot initialize Span<u8> with *u8"),
    "store_pointer_into_span": (
        _pointers('    var s: [u8] = "x"\n    ^s = p\n'),
        "cannot assign to `s`: cannot store *u8 to Span$u8: mismatching types"),
    "field_pointer_into_span": (
        _pointers("    let h = H { p: p, s: ^p }\n"),
        "field `s` of `H` is `Span$u8`, not `*u8`"),
    "field_bool_into_span": (
        _pointers("    let h = H { p: p, s: ^true }\n"),
        "field `s` of `H` is `Span$u8`, not `bool`"),
    "let_int_into_span": (
        _pointers("    ^let s: [u8] = 5\n"),
        "`s` is declared `Span$u8` but its initialiser has type `i64`"),
    "let_pointer_address_into_span": (
        _pointers("    ^let s: [u8] = @p\n"), "cannot initialize Span<u8> with @*u8"),
    "let_pointer_arms_into_span": (
        _pointers("    ^let s: [u8] = if a[0] == 1 then p else raw()\n"),
        "cannot initialize Span<u8> with *u8"),
    "store_pointer_address_into_span": (
        _pointers('    var s: [u8] = "x"\n    ^s = @p\n'),
        "cannot assign to `s`: cannot store @*u8 to Span$u8: mismatching types"),
    "return_pointer_as_span": (
        "fn r(p: *u8) -> [u8]\n    ^return p\n\nfn main() -> i32\n    0\n",
        "return type *u8 doesn't match expected Span<u8>"),
    "arg_float_for_struct": (
        _main("    let x: f64 = 1.0\n    t(^x)\n"),
        ("argument 1 of `t` has the wrong type: parameter `s` is declared `P` "
        "but its argument is a float")),
    "arg_bool_for_struct": (
        _main("    t(^true)\n"),
        ("argument 1 of `t` has the wrong type: parameter `s` is declared `P` "
        "but its argument is a `bool`")),
    "arg_null_for_struct": (
        _main("    t(^null)\n"),
        ("argument 1 of `t` has the wrong type: parameter `s` is declared `P` "
        "but its argument is `null`")),
    "arg_c_literal_for_struct": (
        _main('    t(^c"x")\n'),
        ("argument 1 of `t` has the wrong type: parameter `s` is declared `P` "
        "but its argument is a `*u8`")),
    "arg_int_for_struct": (
        _main("    t(^5)\n"),
        ("argument 1 of `t` has the wrong type: parameter `s` is declared `P` "
        "but its argument is an integer")),
    "arg_struct_for_unsigned": (
        _main("    u(^mk())\n"),
        ("argument 1 of `u` has the wrong type: parameter `n` is declared `u32` "
        "but its argument is a `P`")),
    "payload_enum_equality": (
        ("enum Shape\n    A(i64)\n    B(i64)\n\n"
        "fn same(x: Shape, y: Shape) -> i32\n    if ^x == y\n        return 1\n    0\n\n"
        "fn main() -> i32\n    0\n"),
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
        _borrow("    var b: [5]i32 = [0; 5]\n    wa(^b)\n"),
        _misfit("wa", "`a`", "@&[2]i32", "a `[5]i32`")),
    # A whole array is no number or struct.
    "var_array_into_int": (
        _borrow("    var b: [2]i32 = [1, 3]\n    var x: i64 = ^b\n"), WHOLE_ARRAY),
    "const_array_into_int": (
        "const K: [4]i32 = [0, 0, 0, 3]\n\nfn main() -> i32\n    var x: i64 = ^K\n    0\n",
        WHOLE_ARRAY),
    "assign_array_to_int": (
        _borrow("    var b: [2]i32 = [0; 2]\n    var x: i64 = 0\n    x = ^b\n"), WHOLE_ARRAY),
    "assign_array_to_struct_field": (
        _borrow("    var b: [2]D = [D {}; 2]\n    var h: Holds\n    h.d = ^b\n"), WHOLE_ARRAY),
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


STORES = """\
import ritzlib.gvec
import ritzlib.option

struct P
    a: i64
    b: i64

impl P
    pub fn me(self: @P) -> P
        P { a: self.a, b: 2 }

struct Q
    n: i64

enum E
    A
    B

enum S
    One(i64)
    Two

struct H
    p: *i64
    s: P
    n: i64
    a: [2]i64

struct Refs
    n: @&i64
    s: @&P
    p: @&*P
    a: @&[2]i64
    q: *[2]P

struct Pair<T>
    x: T
    y: T

fn mk() -> P
    P { a: 1, b: 2 }

fn mq() -> Q
    Q { n: 1 }

"""


def _store(sig, *body):
    return (STORES + f"fn g({sig})\n" + "".join(f"    {line}\n" for line in body)
            + "\nfn main() -> i32\n    0\n")


P_TO_I64 = "cannot store P to i64: mismatching types"
Q_TO_P = "cannot store Q to P: mismatching types"
C_INTO_VIEW = 'a `c"..."` literal is a `*u8`, not a `StrView`: write a plain `"..."` literal'
OTHER_REFERENT = "a reference to one type doesn't fit a reference to another: cast it with `as`"

# A store through a pointer or into an element: the slot is what `*p` or
# `p[i]` holds, in every form the target is written.
ROWS.update({
    "store_through_a_pointer": (_store("p: *i64", "^*p = mk()"), P_TO_I64),
    "store_through_a_reference": (_store("p: @&i64", "^*p = mk()"), P_TO_I64),
    "store_through_an_offset": (_store("p: *i64", "^*(p + 1) = mk()"), P_TO_I64),
    "store_through_two_levels": (_store("p: **i64", "^**p = mk()"), P_TO_I64),
    "store_through_a_field": (_store("h: @H", "^*h.p = mk()"), P_TO_I64),
    "store_through_a_reference_field": (_store("r: @&Refs", "^*r.n = mk()"), P_TO_I64),
    "store_another_struct_through_a_reference_field": (
        _store("r: @&Refs", "^*r.s = mq()"), Q_TO_P),
    "store_another_referent_through_a_reference_field": (
        _store("r: @&Refs, q: *Q", "*r.p = ^q"), OTHER_REFERENT),
    "store_into_a_reference_fields_element": (_store("r: @&Refs", "^r.a[0] = mk()"), P_TO_I64),
    "store_an_int_into_an_array_pointer_fields_element": (
        _store("r: @&Refs", "^r.q[1] = 5"), "cannot store i64 to P: mismatching types"),
    "store_method_result": (_store("p: *i64, v: @P", "^*p = v.me()"), P_TO_I64),
    "store_deref_of_a_struct": (_store("p: *i64, v: @P", "^*p = *v"), P_TO_I64),
    "store_struct_param": (_store("p: *i64, v: P", "^*p = v"), P_TO_I64),
    "store_view_param": (
        _store("p: *i64, v: StrView", "^*p = v"),
        "cannot store StrView to i64: mismatching types"),
    "store_into_a_pointer_element": (_store("p: *i64", "^p[0] = mk()"), P_TO_I64),
    "store_into_an_array_element": (
        _store("k: i64", "var v: [2]i64 = [1, 2]", "^v[0] = mk()"), P_TO_I64),
    "store_into_a_vec_element": (
        _store("k: i64", "var v = vec_new<i64>()", "^v[0] = mk()"), P_TO_I64),
    "store_through_an_inferred_reference": (
        _store("p: *P", "var q: *P = p", "let r = @&q", "^**r = mq()"), Q_TO_P),
    "store_into_a_field_element": (_store("h: @&H", "^h.a[0] = mk()"), P_TO_I64),
    "store_into_a_deref_field_element": (_store("h: *H", "^(*h).a[0] = mk()"), P_TO_I64),
    "store_into_a_lent_array_element": (_store("a:& [2]i64", "^a[0] = mk()"), P_TO_I64),
    "store_into_an_array_pointer_element": (_store("a: *[2]i64", "^a[0] = mk()"), P_TO_I64),
    "store_into_a_lent_int": (
        _store("p:& i64", "^p = mk()"), "cannot assign to `p`: " + P_TO_I64),
    "store_into_a_lent_struct": (
        _store("c:& P", "^c = mq()"),
        "`c` is declared `P` but the value assigned is a `Q`"),
    "store_another_struct": (_store("p: *P", "^*p = mq()"), Q_TO_P),
    "store_another_struct_literal": (_store("p: *P", "^*p = Q { n: 1 }"), Q_TO_P),
    "store_another_struct_into_an_element": (_store("p: *P", "^p[1] = mq()"), Q_TO_P),
    "store_another_struct_deref": (_store("p: *P, q: *Q", "^*p = *q"), Q_TO_P),
    "store_another_struct_into_self": (
        STORES + "impl H\n    pub fn set(self: @&H)\n        ^*self = mq()\n\nfn main() -> i32\n    0\n",
        "cannot store Q to H: mismatching types"),
    "store_a_bare_variant_into_a_struct": (
        _store("p: *P", "^*p = Two"), "cannot store S to P: mismatching types"),
    "store_an_int_into_a_struct": (
        _store("p: *P", "^*p = 5"), "cannot store i64 to P: mismatching types"),
    "store_an_int_into_an_enum": (
        _store("p: *S", "^*p = 5"), "cannot store i64 to S: mismatching types"),
    "store_an_int_into_a_span": (
        _store("p: *Span<u8>", "^*p = 5"),
        "cannot store i64 to Span$u8: mismatching types"),
    "store_a_struct_into_a_byte": (
        _store("p: *u8", "^*p = mk()"), "cannot store P to u8: mismatching types"),
    "store_null_into_a_struct": (
        _store("p: *P", "^*p = null"), "cannot store null to P: mismatching types"),
    "store_a_c_literal_into_a_view": (_store("p: *StrView", '*p = ^c"a"'), C_INTO_VIEW),
    "store_a_c_literal_into_a_view_element": (
        _store("p: *StrView", 'p[0] = ^c"a"'), C_INTO_VIEW),
    "store_a_c_literal_into_a_view_local": (
        _store("k: i64", 'var s: StrView = "a"', 's = ^c"b"'), C_INTO_VIEW),
    "store_a_float_into_an_int": (
        _store("p: *i64, f: f64", "^*p = f"), "cannot assign f64 to i64"),
    "store_a_float_into_an_element": (
        _store("p: *i64, f: f64", "^p[0] = f"), "cannot assign f64 to i64"),
    "store_an_enum_into_an_int": (
        _store("p: *i64", "^*p = E.A"), "expected i64, found enum 'E'; convert with `as`"),
    "store_an_enum_into_an_element": (
        _store("p: *i64", "^p[0] = E.A"), "expected i64, found enum 'E'; convert with `as`"),
    "store_another_referent": (_store("p: **P, q: *Q", "*p = ^q"), OTHER_REFERENT),
    "store_another_referent_into_an_element": (
        _store("p: **P, q: *Q", "p[0] = ^q"), OTHER_REFERENT),
    "store_another_referent_into_an_array_pointer": (
        _store("p: *[2]*P, q: *Q", "p[0] = ^q"), OTHER_REFERENT),
    "store_another_struct_into_a_deref_field": (
        _store("h: *H", "^(*h).s = mq()"),
        "field `s` is declared `P` but the value assigned is a `Q`"),
    "store_another_struct_into_an_element_field": (
        _store("h: *H", "^h[0].s = mq()"),
        "field `s` is declared `P` but the value assigned is a `Q`"),
    "store_a_struct_into_a_deref_int_field": (
        _store("h: *H", "^(*h).n = mk()"),
        "cannot assign to field `n`: " + P_TO_I64),
})


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_mismatch_names_ritz_types(compiler, tmp_path):
    assert_refusals(compiler, tmp_path, ROWS)


# The same stores with a value of the slot's type, and the two pointer stores
# no compiler judges.
ACCEPTED_STORES = {
    "scalar": ("p: *i64, h: @H, v: @P", "*p = 5", "p[0] = v.a", "*(p + 1) = h.n", "*h.p = 6"),
    "narrow": ("p: *u8, f: *f32, b: *bool", "*p = 5", "p[1] = 'x'", "*f = 1.5", "*b = true"),
    "struct": ("p: *P, v: @P, w: P", "*p = mk()", "p[0] = v.me()", "*p = *v", "*p = w",
               "*p = P { a: 1, b: 2 }"),
    "levels": ("p: **P, q: *P, r: **i64", "*p = q", "p[1] = q", "**p = mk()", "**r = 5",
               "*p = null"),
    "array_pointers": ("a: *[2]*P, b: @&[2]i64, q: *P", "a[0] = q", "b[1] = 5", "(*b)[0] = 6"),
    "elements": ("h: @&H, a:& [2]i64, c:& P, n:& i64, v: @&Vec<i64>",
                 "v[0] = 5", "h.a[1] = 5", "a[0] = 5", "c = mk()", "n = 5"),
    "fields": ("h: *H", "(*h).s = mk()", "h[0].s = mk()", "(*h).n = 5", "(*h).a[0] = 5"),
    "reference_fields": ("r: @&Refs, q: *P", "*r.n = 5", "*r.s = mk()", "*r.p = q", "r.a[0] = 5",
                         "r.q[1] = mk()"),
    "levels_out": ("v: **Vec<P>, p: *P, e: *P", "var q = p", "let r = @&q", "*r = e",
                   "(*v)[0] = mk()"),
    "enums": ("p: *E, s: *S, t: *S", "*p = E.B", "*s = Two", "*s = One(3)", "s[1] = *t"),
    "views": ("p: *StrView, s: StrView, q: *Span<u8>, t: Span<u8>", '*p = "a"', "*p = s",
              '*q = "a"', "*q = t"),
    "instances": ("p: *Pair<i64>, q: *Pair<i64>, r: *Pair<P>", "*p = *q",
                  "*p = Pair<i64> { x: 1, y: 2 }", "(*p).x = 5", "(*r).y = mk()"),
    "enum_as_int": ("p: *i64", "*p = E.A as i64"),
    "unjudged_pointers": ("p: *i64, q: *u8, r: **u8, n: i64", "*p = q", "*r = n"),
}


# Each pointer a view is built from: the length comes with what it points at.
VIEWS = _pointers("""\
    var v: Vec<u8> = vec_new<u8>()
    var vs: [1]Vec<u8> = [vec_new<u8>()]
    let pa: *[4]u8 = @a
    if f(@a) != 4 or f(@&a) != 4 or f(@*pa) != 4 or f(@*arr(@a)) != 4
        return 1
    if f(@[1, 2]) != 2 or f(if a[0] == 1 then @a else @a) != 4
        return 2
    if f(@v) != 0 or f(@&v) != 0 or f(@vs[0]) != 0
        return 3
    if view(@a) != 4 or view(pa) != 4 or view(arr(@a)) != 4 or view(p as *[4]u8) != 4
        return 4
""")


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", list(ACCEPTED_STORES))
def test_store_of_the_slots_type_is_accepted(compiler, name, tmp_path):
    assert _run(compiler, tmp_path, name, _store(*ACCEPTED_STORES[name])) == 0


# A generic's slot is what its argument makes it.
GENERIC_STORES = STORES + """\
fn put<T>(p: *T, v: T)
    *p = v

fn put_at<T>(p: *T, i: i64, v: T)
    p[i] = v

fn main() -> i32
    var n: i64 = 0
    var s: P = mk()
    var e: E = E.A
    put<i64>(@&n, 5)
    put<P>(@&s, mk())
    put<E>(@&e, E.B)
    put_at<i64>(@&n, 0, 6)
    put_at<P>(@&s, 0, mk())
    return (n + s.a) as i32
"""


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_store_in_a_generic_is_accepted(compiler, tmp_path):
    assert _run(compiler, tmp_path, "generic", GENERIC_STORES) == 7


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_pointer_at_elements_is_a_view(compiler, tmp_path):
    assert _run(compiler, tmp_path, "views", VIEWS) == 0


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
