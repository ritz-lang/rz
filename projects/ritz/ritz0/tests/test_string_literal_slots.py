#!/usr/bin/env python3
"""A bare `"..."` is always a `StrView`; a `*u8` slot never takes one (LARB R3,
AGAST #2341, #4694).

A literal has no fixed type until a slot gives it one, as `5`, `null` and `[1, 2]`
already behave, but `"..."` is `StrView` always: a `*u8` slot (`let`, `var`, `=`,
`return`, a tail, a field, an array element, an `if`/`match` arm, an argument)
refuses a bare `"..."` outright, at the literal, with the same words from ritz0
and ritz1. `c"..."` is the only literal `*u8` fills one with, and every literal
is stored NUL-terminated regardless.

A non-literal StrView (`sv as *u8` too) and a String never fit `*u8` either:
write `.ptr` or `s.as_ptr()`. A literal that doesn't fit its element or scalar
type is an error wherever it is, and a non-literal array element narrows only
under section 7.5. `[1, 300]` into `[2]u8` was a silent 44 on both compilers.

Every table goes through ritz0, ritz1_bootstrap and ritz1, which must give the
same located error. The accepted half is run, not only compiled, so rejecting
everything fails it, and so does a literal handed over as a `{ ptr, len }` pair.

The matrices are table rows (AGAST #4141): `test_every_row[<compiler>-<chunk>]`
checks REJECTED and ACCEPTED with test_table_rows' assert_rows, each row under
the id its parametrised test had less the compiler
(`test_what_does_not_fit_is_a_located_error[strview_let-ritz0]` is
`what_does_not_fit_is_a_located_error[strview_let]` on ritz0), and a failure
names its rows.  `test_type_check_rows` does the same for the typing pass's
two lists (`type_check_takes_a_literal_in_a_pointer_slot[let]`).
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

import batching
import fast_link
import test_table_rows as table_rows
from ritz0_inproc import run_ritz0
from test_table_rows import Refused, Row, Run
from test_typing_pass_only import compile_typing_only

# Each test's rows share one compile per compiler (batching.py).
pytestmark = pytest.mark.batched

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BUILD = RITZ_ROOT / "ritz1" / "build"
RITZ_START = RITZ_ROOT / "runtime" / "ritz_start.x86_64.o"

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

# ritz0 needs the import to know a StrView's fields. Each table's line numbers
# count from after it, so `_compile` adds it and the assertion adds its one line.
_PRELUDE = "import ritzlib.strview\n"
_MAIN = "fn main() -> i32\n    0\n"
_SV = "struct Holder\n    p: *u8\n"
_STRVIEW = "a StrView is not a `*u8`: write `.ptr` if you know it is NUL-terminated"
_STRING = "a String is not a `*u8`: write `s.as_ptr()`"
_IMPORT_STRING = "import ritzlib.string\n"
_MAKE_STRING = 'var s: String = string_from("A")'
# A bare `"..."` is always a `StrView`; a `*u8` slot never takes
# one, wherever that slot is. ritz0's `_refuse_strview_literal_as_ptr` and
# ritz1's `lit_refuse_string_as_ptr` (literal_slot.ritz) give the same words.
_PTR_LITERAL = ('a string literal is a `StrView`; a `*u8` slot takes '
                '`c"..."` (C interop only) — or use a `StrView` API (S-TEXT-1)')


def _fn(params, body, ret="i64"):
    """`fn f(params) -> ret` with `body` indented, then a main: line 2 is body[0]."""
    return f"fn f({params}) -> {ret}\n" + "".join(
        f"    {line}\n" for line in body.split("\n")) + _MAIN


def _fits(value, ty):
    return f"`{value}` does not fit in `{ty}`"


# name -> (source, line, col, message)
REJECTED = {
    # A non-literal StrView, at every slot a literal is legal in.
    "strview_let": (_fn("s: StrView", "let p: *u8 = s\n0"), 2, 18, _STRVIEW),
    "strview_var": (_fn("s: StrView", "var p: *u8 = s\n0"), 2, 18, _STRVIEW),
    "strview_assign": (_fn("s: StrView", "var p: *u8 = null\np = s\n0"), 3, 9, _STRVIEW),
    "strview_return": (_fn("s: StrView", "return s", "*u8"), 2, 12, _STRVIEW),
    "strview_tail": (_fn("s: StrView", "s", "*u8"), 2, 5, _STRVIEW),
    "strview_field": (_SV + _fn("s: StrView", "let h = Holder { p: s }\n0"), 4, 25, _STRVIEW),
    "strview_field_assign": (_SV + _fn("s: StrView, h: *Holder", "h.p = s\n0"), 4, 11, _STRVIEW),
    "strview_element": (_fn("s: StrView", "let a: [1]*u8 = [s]\n0"), 2, 22, _STRVIEW),
    "strview_element_assign": (_fn("s: StrView", "var a: [1]*u8 = [null]\na[0] = s\n0"),
                               3, 12, _STRVIEW),
    # `c"A"`, not `"A"`: the other arm's literal would else be
    # refused first (the same slot refuses both), masking the StrView arm
    # this row means to test.
    "strview_arm": (_fn("s: StrView, n: i64", 'let p: *u8 = if n > 0\n    c"A"\nelse\n    s\n0'),
                    5, 9, _STRVIEW),
    "strview_arg": ("fn take(p: *u8) -> i32\n    0\n" + _fn("s: StrView", "take(s)\n0"),
                    4, 10, _STRVIEW),
    "strview_method_arg": ("struct W\n    n: i64\nimpl W\n    fn take(self, p: *u8) -> i32\n"
                           "        0\n" + _fn("s: StrView, w: W", "w.take(s)\n0"),
                           7, 12, _STRVIEW),
    "strview_extern_arg": ('extern fn take(p: *u8) -> i32\n' + _fn("s: StrView", "take(s)\n0"),
                           3, 10, _STRVIEW),
    "strview_arm_local": (_fn("n: i64", 'let p: *u8 = if n > 0\n    let s: StrView = "A"\n    s\n'
                                       'else\n    c"B"\n0'), 4, 9, _STRVIEW),
    "strview_arm_local_inferred": (_fn("n: i64", 'let p: *u8 = if n > 0\n    let s = "A"\n    s\n'
                                                'else\n    c"B"\n0'), 4, 9, _STRVIEW),
    "strview_fn_pointer_arg": ("fn take(p: *u8) -> i32\n    0\n"
                               + _fn("s: StrView", "let f: fn(*u8) -> i32 = take\nf(s)\n0"),
                               5, 7, _STRVIEW),
    "strview_local": (_fn("", 'let s = "A"\nlet p: *u8 = s\n0'), 3, 18, _STRVIEW),
    "strview_as": (_fn("s: StrView", "let p = s as *u8\n0"), 2, 13, _STRVIEW),
    "strview_as_literal_local": (_fn("", 'let s = "A"\nlet p = s as *u8\n0'), 3, 13, _STRVIEW),

    # A String.
    "string_let": (_IMPORT_STRING + _fn("", f"{_MAKE_STRING}\nlet p: *u8 = s\n0"), 4, 18, _STRING),
    "string_arg": (_IMPORT_STRING + "fn take(p: *u8) -> i32\n    0\n"
                   + _fn("", f"{_MAKE_STRING}\ntake(s)\n0"), 6, 10, _STRING),
    "string_return": (_IMPORT_STRING + _fn("", f"{_MAKE_STRING}\nreturn s", "*u8"),
                      4, 12, _STRING),
    "string_field": (_IMPORT_STRING + _SV
                     + _fn("", f"{_MAKE_STRING}\nlet h = Holder {{ p: s }}\n0"), 6, 25, _STRING),
    "string_arm_local": (_IMPORT_STRING + _fn("n: i64", "let p: *u8 = if n > 0\n"
                                              f"    {_MAKE_STRING}\n    s\nelse\n"
                                              '    c"B"\n0'), 5, 9, _STRING),
    "string_as": (_IMPORT_STRING + _fn("", f"{_MAKE_STRING}\nlet p = s as *u8\n0"), 4, 13, _STRING),

    # A literal that doesn't fit, wherever it is.
    "fit_let": (_fn("", "let a: u8 = 300\n0"), 2, 17, _fits(300, "u8")),
    "fit_var": (_fn("", "var a: u8 = 300\n0"), 2, 17, _fits(300, "u8")),
    "fit_negative": (_fn("", "let a: u8 = -1\n0"), 2, 17, _fits(-1, "u8")),
    "fit_i8": (_fn("", "let a: i8 = 200\n0"), 2, 17, _fits(200, "i8")),
    "fit_element": (_fn("", "var a: [2]u8 = [1, 300]\n0"), 2, 24, _fits(300, "u8")),
    "fit_element_let": (_fn("", "let a: [2]u8 = [300, 1]\n0"), 2, 21, _fits(300, "u8")),
    "fit_fill": (_fn("", "let a: [2]u8 = [300; 2]\n0"), 2, 21, _fits(300, "u8")),
    "fit_assign": (_fn("", "var a: u8 = 0\na = 300\n0"), 3, 9, _fits(300, "u8")),
    "fit_return": (_fn("", "return 300", "u8"), 2, 12, _fits(300, "u8")),
    "fit_tail": (_fn("", "300", "u8"), 2, 5, _fits(300, "u8")),
    "fit_arg": ("fn take(b: u8) -> i32\n    0\n" + _fn("", "take(300)\n0"), 4, 10, _fits(300, "u8")),
    "fit_element_field": ("struct A2\n    a: [2]u8\n" + _fn("", "let v = A2 { a: [1, 300] }\n0"),
                          4, 25, _fits(300, "u8")),
    "fit_element_arg": ("fn take(a: [2]u8) -> i32\n    0\n" + _fn("", "take([1, 300])\n0"),
                        4, 14, _fits(300, "u8")),
    "fit_method_tail": ("struct W\n    n: i64\nimpl W\n    fn g(self) -> u8\n        300\n" + _MAIN,
                        5, 9, _fits(300, "u8")),
    "fit_field": ("struct B\n    b: u8\n" + _fn("", "let v = B { b: 300 }\n0"),
                  4, 20, _fits(300, "u8")),
    "fit_arm": (_fn("n: i64", "let a: u8 = if n > 0\n    1\nelse\n    300\n0"),
                5, 9, _fits(300, "u8")),

    "fit_i32_hex": (_fn("", "let a: i32 = 0xDEADBEEF\n0"), 2, 18, _fits(3735928559, "i32")),
    "fit_i64_hex": (_fn("", "let a: i64 = 0xF000000000000000\n0"), 2, 18,
                    _fits(17293822569102704640, "i64")),
    "fit_u64_negative": (_fn("", "let a: u64 = -1\n0"), 2, 18, _fits(-1, "u64")),
    # ritz1 holds a literal as an i64, so 2^63.. reads negative and
    # -(2^63 + 1).. reads positive. Both are refused, and named as written.
    "fit_i64_two_63": (_fn("", "let a: i64 = 9223372036854775808\n0"), 2, 18,
                       _fits(9223372036854775808, "i64")),
    "fit_i64_u64_max": (_fn("", "let a: i64 = 18446744073709551615\n0"), 2, 18,
                        _fits(18446744073709551615, "i64")),
    "fit_i64_below_min": (_fn("", "let a: i64 = -9223372036854775809\n0"), 2, 18,
                          _fits(-9223372036854775809, "i64")),
    "fit_u64_below_i64_min": (_fn("", "let a: u64 = -9223372036854775809\n0"), 2, 18,
                              _fits(-9223372036854775809, "u64")),
    "fit_i32_below_i64_min": (_fn("", "let a: i32 = -9223372036854775809\n0"), 2, 18,
                              _fits(-9223372036854775809, "i32")),
    # ritz1 read 2^64.. mod 2^64, so these were 0, 10 and -1. A literal
    # past u64 fits nothing, in any base, and is named in decimal as ritz0 does.
    "fit_u64_two_64": (_fn("", "let a: u64 = 18446744073709551616\n0"), 2, 18,
                       _fits(18446744073709551616, "u64")),
    "fit_u8_wraps_small": (_fn("", "let a: u8 = 18446744073709551626\n0"), 2, 17,
                           _fits(18446744073709551626, "u8")),
    "fit_u64_hex_two_64": (_fn("", "let a: u64 = 0x10000000000000000\n0"), 2, 18,
                           _fits(18446744073709551616, "u64")),
    "fit_u64_bin_two_64": (_fn("", "let a: u64 = 0b1" + "0" * 64 + "\n0"), 2, 18,
                           _fits(18446744073709551616, "u64")),
    "fit_i64_neg_u64_max": (_fn("", "let c: i64 = -18446744073709551615\n0"), 2, 18,
                            _fits(-18446744073709551615, "i64")),
    "fit_i64_neg_two_64": (_fn("", "let c: i64 = -18446744073709551616\n0"), 2, 18,
                           _fits(-18446744073709551616, "i64")),
    "fit_const": ("const K: u8 = 300\n" + _MAIN, 1, 15, _fits(300, "u8")),
    "fit_const_element": ("const A: [2]u8 = [1, 300]\n" + _MAIN, 1, 22, _fits(300, "u8")),
    "fit_global": ("var G: u8 = 300\n" + _MAIN, 1, 13, _fits(300, "u8")),

    # A string literal isn't a number, and a number isn't a string.
    "string_lit_into_int": (_fn("", 'let a: i32 = "A"\n0'), 2, 18,
                            "a string literal does not fit in `i32`"),
    "string_lit_into_element": (_fn("", 'let a: [1]i32 = ["A"]\n0'), 2, 22,
                                "a string literal does not fit in `i32`"),

    # A non-literal element narrows only under section 7.5.
    "narrow_element": (_fn("k: i64", "let a: [2]u8 = [1, k]\n0"), 2, 24, "implicit narrowing"),
    "narrow_element_field": ("struct A2\n    a: [2]u8\n"
                             + _fn("k: i64", "let v = A2 { a: [1, k] }\n0"), 4, 25, "implicit narrowing"),
    "narrow_element_arg": ("fn take(a: [2]u8) -> i32\n    0\n"
                           + _fn("k: i64", "take([1, k])\n0"), 4, 14, "implicit narrowing"),
    "narrow_large_fill": (_fn("k: i64", "var a: [100]u8 = [k; 100]\n0"), 2, 23, "implicit narrowing"),
    "narrow_fill": (_fn("k: i64", "let a: [2]u8 = [k; 2]\n0"), 2, 21, "implicit narrowing"),
    "narrow_element_var": (_fn("k: i32", "var a: [2]u8 = [k, 1]\n0"), 2, 21, "implicit narrowing"),

    # A bare `"..."` in a `*u8` slot, wherever that slot is.
    # Each location is measured against the current emitter (ritz0 and ritz1
    # agree, test_string_literal_slots' own compile-and-check).
    "ptr_let": ('fn main() -> i32\n    let p: *u8 = "A"\n    *p as i32\n', 2, 18, _PTR_LITERAL),
    "ptr_var": ('fn main() -> i32\n    var p: *u8 = "A"\n    *p as i32\n', 2, 18, _PTR_LITERAL),
    "ptr_assign": ('fn main() -> i32\n    var p: *u8 = null\n    p = "A"\n    *p as i32\n',
                   3, 9, _PTR_LITERAL),
    "ptr_return": ('fn g() -> *u8\n    return "A"\nfn main() -> i32\n    *g() as i32\n',
                   2, 12, _PTR_LITERAL),
    "ptr_tail": ('fn g() -> *u8\n    "A"\nfn main() -> i32\n    *g() as i32\n', 2, 5, _PTR_LITERAL),
    "ptr_tail_if": ('fn g(n: i64) -> *u8\n    if n > 0\n        "A"\n    else\n        "B"\n'
                    "fn main() -> i32\n    *g(0) as i32\n", 3, 9, _PTR_LITERAL),
    "ptr_return_if": ('fn g(n: i64) -> *u8\n    return if n > 0\n        "A"\n    else\n'
                      '        "B"\nfn main() -> i32\n    *g(1) as i32\n', 3, 9, _PTR_LITERAL),
    "ptr_field": (_SV + 'fn main() -> i32\n    let h = Holder { p: "A" }\n    *h.p as i32\n',
                  4, 25, _PTR_LITERAL),
    "ptr_field_assign": (_SV + "fn main() -> i32\n    var h = Holder { p: null }\n"
                         '    h.p = "A"\n    *h.p as i32\n', 5, 11, _PTR_LITERAL),
    "ptr_field_through_pointer": (_SV + 'fn put(h: *Holder)\n    h.p = "A"\n'
                                  "fn main() -> i32\n    var h = Holder { p: null }\n"
                                  "    put(@h)\n    *h.p as i32\n", 4, 11, _PTR_LITERAL),
    "ptr_element": ('fn main() -> i32\n    let a: [2]*u8 = ["A", "B"]\n    *a[1] as i32\n',
                    2, 22, _PTR_LITERAL),
    "ptr_element_assign": ('fn main() -> i32\n    var a: [2]*u8 = [null, null]\n    a[1] = "B"\n'
                          "    *a[1] as i32\n", 3, 12, _PTR_LITERAL),
    "ptr_fill": ('fn main() -> i32\n    let a: [2]*u8 = ["A"; 2]\n    *a[1] as i32\n',
                2, 22, _PTR_LITERAL),
    "ptr_arm_if": ('fn main() -> i32\n    let n: i64 = 1\n    let p: *u8 = if n > 0\n        "A"\n'
                  '    else\n        "B"\n    *p as i32\n', 4, 9, _PTR_LITERAL),
    "ptr_arm_match": ('fn main() -> i32\n    let n: i64 = 2\n    let p: *u8 = match n\n'
                      '        1 => "A"\n        _ => "B"\n    *p as i32\n', 4, 14, _PTR_LITERAL),
    "ptr_arm_block_tail": ('fn main() -> i32\n    let n: i64 = 0\n    let p: *u8 = if n > 0\n'
                          '        let k: i64 = 1\n        "A"\n    else\n        "B"\n'
                          "    *p as i32\n", 5, 9, _PTR_LITERAL),
    "ptr_arm_beside_pointer": ('fn main() -> i32\n    let n: i64 = 1\n    let q: *u8 = c"B"\n'
                               '    let p: *u8 = if n > 0\n        "A"\n    else\n        q\n'
                               "    *p as i32\n", 5, 9, _PTR_LITERAL),
    "ptr_arg": ('fn take(p: *u8) -> i32\n    *p as i32\nfn main() -> i32\n    take("A")\n',
               4, 10, _PTR_LITERAL),
    "ptr_method_arg": ("struct W\n    n: i64\nimpl W\n    fn take(self, p: *u8) -> i32\n"
                       "        *p as i32\nfn main() -> i32\n    let w = W { n: 0 }\n"
                       '    w.take("A")\n', 8, 12, _PTR_LITERAL),
    "ptr_method_tail": ("struct W\n    n: i64\nimpl W\n    fn g(self) -> *u8\n        \"A\"\n"
                        "fn main() -> i32\n    let w = W { n: 0 }\n    *w.g() as i32\n",
                        5, 9, _PTR_LITERAL),
    "ptr_method_return": ("struct W\n    n: i64\nimpl W\n    fn g(self) -> *u8\n        return \"A\"\n"
                          "fn main() -> i32\n    let w = W { n: 0 }\n    *w.g() as i32\n",
                          5, 16, _PTR_LITERAL),
    "ptr_array_arg": ("fn take(a: [2]*u8) -> i32\n    *a[1] as i32\n"
                      'fn main() -> i32\n    take(["A", "B"])\n', 4, 11, _PTR_LITERAL),
    "ptr_array_field": ("struct A2\n    a: [2]*u8\n"
                        'fn main() -> i32\n    let v = A2 { a: ["A", "B"] }\n    *v.a[1] as i32\n',
                        4, 22, _PTR_LITERAL),
    "ptr_large_fill_field": ("struct A2\n    a: [100]*u8\n"
                            'fn main() -> i32\n    let v = A2 { a: ["A"; 100] }\n    *v.a[99] as i32\n',
                            4, 22, _PTR_LITERAL),
    "ptr_fn_pointer_arg": ('fn take(p: *u8) -> i32\n    *p as i32\nfn main() -> i32\n'
                          '    let f: fn(*u8) -> i32 = take\n    f("A")\n', 5, 7, _PTR_LITERAL),
    "ptr_as_cast": ('fn main() -> i32\n    let p = "A" as *u8\n    *p as i32\n', 2, 13, _PTR_LITERAL),
    "ptr_const": ('const P: *u8 = "A"\nfn main() -> i32\n    *P as i32\n', 1, 16, _PTR_LITERAL),
    "ptr_terminator_ends_a_scan": (
        'fn strlen_of(p: *u8) -> i64\n    var n: i64 = 0\n    while *(p + n) != 0\n        n += 1\n'
        '    n\nfn main() -> i32\n    strlen_of("ABC") as i32\n', 7, 15, _PTR_LITERAL),
    "ptr_nul_terminated": ('fn main() -> i32\n    let p: *u8 = "AB"\n    *(p + 2) as i32\n',
                          2, 18, _PTR_LITERAL),
    "ptr_empty_literal": ('fn main() -> i32\n    let p: *u8 = ""\n    *p as i32\n', 2, 18, _PTR_LITERAL),
    "ptr_global": ('var G: *u8 = "A"\nfn main() -> i32\n    *G as i32\n', 1, 14, _PTR_LITERAL),
    "ptr_const_element": ('const A: [2]*u8 = ["A", "B"]\nfn main() -> i32\n    *A[1] as i32\n',
                         1, 20, _PTR_LITERAL),
    "ptr_element_nested": ('fn main() -> i32\n    var a: [1][2]*u8 = [ ["A", "B"] ]\n'
                          "    *a[0][1] as i32\n", 2, 27, _PTR_LITERAL),
}


def _first(ret_body):
    return f"{ret_body}fn main() -> i32\n    *g() as i32\n"


# name -> (source, exit code)
ACCEPTED = {
    # Every `c"..."` literal is stored NUL-terminated, and fits a `*u8` slot
    # wherever one of the moved-to-REJECTED `ptr_*` rows above once took a
    # bare `"..."` there.
    "const_cstr": ('const P: *u8 = c"A"\nfn main() -> i32\n    *P as i32\n', 65),
    "strview_ptr_is_terminated": ('fn main() -> i32\n    let s: StrView = "AB"\n'
                                  "    *(s.ptr + 2) as i32\n", 0),

    # The default stays StrView, and only the slot's own literal is retyped.
    "default_is_strview": ('fn main() -> i32\n    let s = "AB"\n    s.len as i32\n', 2),
    "strview_slot": ('fn main() -> i32\n    let s: StrView = "AB"\n    s.len as i32\n', 2),
    "literal_inside_call_keeps_its_slot": (
        'fn len(s: StrView) -> *u8\n    s.ptr\n'
        'fn main() -> i32\n    let p: *u8 = len("A")\n    *p as i32\n', 65),
    "literal_into_strview_param": (
        'fn pick(s: StrView) -> i64\n    s.len\nfn main() -> i32\n    let n: i64 = pick("AB")\n'
        "    n as i32\n", 2),

    # An arm that leaves the function puts nothing into the `*u8` slot.
    "ptr_arm_match_returns": (
        'fn first(n: i64) -> Option<*u8>\n    if n > 0\n        return Some(c"A")\n    None\n'
        "fn main() -> i32\n    let p: *u8 = match first(1)\n        Some(q) => q\n"
        "        None => return 9\n    *p as i32\n", 65),

    # The ways out still work.
    "dot_ptr": ('fn take(p: *u8) -> i32\n    *p as i32\nfn main() -> i32\n'
                '    let s: StrView = "A"\n    take(s.ptr)\n', 65),

    # What fits still fits.
    "fit_edges": ("fn main() -> i32\n    let a: u8 = 255\n    let b: i8 = -128\n"
                  "    let c: u16 = 65535\n    (a as i32) - 255 + (b as i32) + 128 + (c as i32) - 65535\n", 0),
    "fit_u64_hex": ("fn main() -> i32\n    let a: u64 = 0xF000000000000000\n"
                    "    (a >> 60) as i32\n", 15),
    "fit_i64_min": ("fn main() -> i32\n    let b: i64 = -9223372036854775808\n    if b < 0\n"
                    "        return 3\n    0\n", 3),
    # The u64 controls, in decimal, and i64's own edge.
    "fit_u64_two_63": ("fn main() -> i32\n    let a: u64 = 9223372036854775808\n"
                       "    (a >> 63) as i32\n", 1),
    "fit_u64_max": ("fn main() -> i32\n    let a: u64 = 18446744073709551615\n"
                    "    (a >> 60) as i32\n", 15),
    # u64::MAX in hex is the last literal that doesn't overflow.
    "fit_u64_hex_max": ("fn main() -> i32\n    let a: u64 = 0xFFFFFFFFFFFFFFFF\n"
                        "    (a >> 60) as i32\n", 15),
    "fit_i64_max": ("fn main() -> i32\n    let a: i64 = 9223372036854775807\n"
                    "    (a >> 62) as i32\n", 1),
    "fit_cast_says_so": ("fn main() -> i32\n    let c: i64 = 0xF000000000000000 as i64\n    if c < 0\n"
                         "        return 4\n    0\n", 4),
    "fit_element_edges": ("fn main() -> i32\n    let a: [2]u8 = [0, 255]\n    a[1] as i32\n", 255),
    "fit_char_element": ("fn main() -> i32\n    let a: [2]u8 = ['A', 'B']\n    a[1] as i32\n", 66),
    "element_proven": ("fn main() -> i32\n    let k: i64 = 300\n    let a: [1]u8 = [k & 255]\n"
                       "    a[0] as i32\n", 44),
    "element_cast": ("fn main() -> i32\n    let k: i64 = 300\n    let a: [1]u8 = [k as u8]\n"
                     "    a[0] as i32\n", 44),
    "element_same_width": ("fn main() -> i32\n    let k: u8 = 7\n    let a: [1]u8 = [k]\n"
                           "    a[0] as i32\n", 7),
    "element_arith": ("fn main() -> i32\n    let k: u8 = 7\n    let a: [1]u8 = [k + 1]\n"
                      "    a[0] as i32\n", 8),
    "element_widens": ("fn main() -> i32\n    let k: u8 = 7\n    let a: [1]i64 = [k as i64]\n"
                       "    a[0] as i32\n", 7),
    # A global and a const array element are slots too: ritz1 points them at the
    # literal's own `@.str`. The `c"..."` spelling of both is the same
    # `*u8`; a bare `"..."` there is now `ptr_global` /
    # `ptr_const_element` above.
    "global_c": ('var G: *u8 = c"A"\nfn main() -> i32\n    *G as i32\n', 65),
    "const_element_c": ('const A: [2]*u8 = [c"A", c"B"]\nfn main() -> i32\n    *A[1] as i32\n', 66),
}


# An N-D initialiser's leaves are slots too.
REJECTED["fit_element_nested"] = (_fn("", "let a: [1][2]u8 = [ [1, 300] ]\n0"), 2, 29, _fits(300, "u8"))

# A bare `"..."` in a `*u8` slot that only a variant's
# scalar payload (a user enum's or Option's), a call through a fn pointer a
# struct field holds, or an explicit generic instantiation's argument gives it.
REJECTED.update({
    "ptr_enum_payload": ("enum E\n    V(*u8)\n    N\n"
                        'fn main() -> i32\n    let e = E.V("A")\n    match e\n'
                        "        V(p) => *p as i32\n        N => 0\n", 5, 17, _PTR_LITERAL),
    "ptr_option_payload": ("fn g() -> Option<*u8>\n    Some(\"A\")\n"
                          "fn main() -> i32\n    match g()\n        Some(p) => *p as i32\n        None => 0\n",
                          2, 10, _PTR_LITERAL),
    "ptr_fn_pointer_field_arg": ('struct H\n    f: fn(*u8) -> i32\nfn take(p: *u8) -> i32\n    *p as i32\n'
                                'fn main() -> i32\n    let h = H { f: take }\n    (h.f)("A")\n',
                                7, 11, _PTR_LITERAL),
    "ptr_generic_arg": ('fn id<T>(x: T) -> T\n    x\nfn main() -> i32\n'
                       '    let p: *u8 = id<*u8>("A")\n    *p as i32\n', 4, 26, _PTR_LITERAL),
})

# (R62): a `c"..."` is a bare `*u8`, so it fits no `{ ptr, len }`
# slot. ritz0 gave `.len` 120 with ritzlib.span imported and a traceback without;
# ritz1 stored an i64 as the struct, which clang refused. Only `"..."` fits.
_SPAN = "import ritzlib.span\n"


def _not_a(view):
    return f'a `c"..."` literal is a `*u8`, not a `{view}`: write a plain `"..."` literal'


REJECTED.update({
    "cstr_span_let": (_fn("", 'let s: Span<u8> = c"abc"\ns.len'), 2, 23, _not_a("Span<u8>")),
    "cstr_span_let_imported": (_SPAN + _fn("", 'let s: Span<u8> = c"abc"\ns.len'),
                               3, 23, _not_a("Span<u8>")),
    "cstr_span_arm": (_fn("n: i64", 'let s: Span<u8> = if n > 0\n    "A"\nelse\n    c"B"\ns.len'),
                      5, 9, _not_a("Span<u8>")),
    "cstr_span_arg": ("fn take(s: Span<u8>) -> i64\n    s.len\n" + _fn("", 'take(c"abc")'),
                      4, 10, _not_a("Span<u8>")),
    "cstr_span_return": (_fn("", 'return c"abc"', "Span<u8>"), 2, 12, _not_a("Span<u8>")),
    "cstr_span_tail_if": (_fn("n: i64", 'if n > 0\n    c"A"\nelse\n    "B"', "Span<u8>"),
                          3, 9, _not_a("Span<u8>")),
    "cstr_span_field": ("struct H\n    s: Span<u8>\n" + _fn("", 'let h = H { s: c"abc" }\nh.s.len'),
                        4, 20, _not_a("Span<u8>")),
    "cstr_strview_let": (_fn("", 'let s: StrView = c"abc"\ns.len'), 2, 22, _not_a("StrView")),
    # A UFCS helper's receiver is its first param, so the literal
    # meets the one after it: `StrView.cmp(self, other: StrView)`'s `other`.
    "cstr_strview_ufcs_arg": (_fn("v: StrView", 'v.cmp(c"abc") as i64'), 2, 11, _not_a("StrView")),
})

# ritz1 matched a UFCS method's arguments from the helper's first
# param when it wasn't named `self`, so `StrView.cmp_cstr(s: StrView, cstr: *u8)`
# met `c"abc"` with its StrView receiver param and refused it, failing all of
# ritzlib/tests/test_strview.ritz. Compiled, not run: a one-file link has no
# ritzlib.strview, and ritz0 resolves no free `strview_*` helper of a test's own.
# There is no cmp_cstr or eq_cstr; eq(self, b: StrView) is the live form.
_UFCS_RECEIVER = ('fn main() -> i32\n    let v: StrView = "abc"\n'
                  '    if v.eq("abc")\n        return 0\n    1\n')

# (R62): in a `Span<u8>` slot a `"..."` literal is a `Span<u8>` of its
# bytes. Each slot checks the length and every byte, past an escape, and exits 42.
_SPAN_BYTES = ("    if s.len != 3\n        return 1\n"
               "    if s[0] != 97 or s[1] != 9 or s[2] != 99\n        return 2\n    42\n")
ACCEPTED.update({
    "span_let": ('fn main() -> i32\n    let s: Span<u8> = "a\\tc"\n' + _SPAN_BYTES, 42),
    "span_arg": ("fn take(s: Span<u8>) -> i32\n" + _SPAN_BYTES
                 + 'fn main() -> i32\n    take("a\\tc")\n', 42),
    "span_return": ('fn g() -> Span<u8>\n    return "a\\tc"\n'
                    "fn main() -> i32\n    let s = g()\n" + _SPAN_BYTES, 42),
})

# (R49): only a `"..."` literal fits a `Span<u8>` slot; a StrView
# value never converts. ritz1 let the StrView / Span$u8 layout pair through.
_DECLARED = "`s` is declared `Span$u8` but its initialiser is a `StrView`"
_RETURNED = "the fn is declared `-> Span$u8` but its return value is a `StrView`"
REJECTED.update({
    "strview_span_let": (_fn("v: StrView", "let s: Span<u8> = v\ns.len"), 2, 5, _DECLARED),
    # A local inferred from a literal is a StrView value, not the literal.
    "strview_span_inferred_local": (_fn("", 'let v = "abc"\nlet s: Span<u8> = v\ns.len'),
                                    3, 5, _DECLARED),
    "strview_span_arg": ("fn take(s: Span<u8>) -> i64\n    s.len\n" + _fn("v: StrView", "take(v)"),
                         4, 10, "parameter `s` is declared `Span$u8` but its argument is a `StrView`"),
    # A method call's StrView, whatever its receiver: an imported impl's
    # method, a static method, a String's view. ritz1 typed only a local's
    # method of this file's impls, and passed the rest to clang as a Span$u8.
    "strview_span_arg_imported_method": ('const BODY: StrView = "abc"\nfn take(s: Span<u8>) -> i64\n    s.len\n'
                                         + _fn("", "take(BODY.slice(0, 1))"),
                                         5, 10,"parameter `s` is declared `Span$u8` but its argument is a `StrView`"),
    "strview_span_arg_static_method": ('struct H\n    n: i64\nimpl H\n    fn mk() -> StrView\n        "ab"\n'
                                       "fn take(s: Span<u8>) -> i64\n    s.len\n" + _fn("", "take(H.mk())"),
                                       9, 10, "parameter `s` is declared `Span$u8` but its argument is a `StrView`"),
    "string_view_span_arg": (_IMPORT_STRING + "fn take(s: Span<u8>) -> i64\n    s.len\n"
                             + _fn("", f"{_MAKE_STRING}\ntake(s.as_view())"),
                             6, 10, "parameter `s` is declared `Span$u8` but its argument is a `StrView`"),
    "strview_span_let_method": (_fn("v: StrView", "let s: Span<u8> = v.slice(0, 1)\ns.len"), 2, 5, _DECLARED),
    "strview_span_return": (_fn("v: StrView", "return v", "Span<u8>"), 2, 5, _RETURNED),
    "strview_span_tail": (_fn("v: StrView", "v", "Span<u8>"), 2, 5, _RETURNED),
    # (R62): nor does a String.
    "string_span_let": (_IMPORT_STRING + _fn("", f"{_MAKE_STRING}\nlet t: Span<u8> = s\nt.len"),
                        4, 5, "`t` is declared `Span$u8` but its initialiser is a `String`"),
    # Nor into a struct-literal field, at a let or a tail. ritz1 stored it.
    "strview_span_field": ("struct H\n    s: Span<u8>\n" + _fn("v: StrView", "let h = H { s: v }\nh.s.len"),
                           4, 20, "field `s` of `H` is `Span<u8>`, not `StrView`"),
    "strview_span_field_tail": ("struct H\n    s: Span<u8>\n" + _fn("v: StrView", "H { s: v }", "H"),
                                4, 12, "field `s` of `H` is `Span<u8>`, not `StrView`"),
    # Nor another instance of the field's own generic struct.  An
    # instance is named mangled on each side, as ritz0 names it; only the
    # built-in `Span<u8>` is spelled as written (ritz1 printed `Box2<u8>`).
    "other_instance_field": ("struct Box2<X>\n    v: X\nstruct Outer\n    b: Box2<u8>\n"
                             + _fn("", "let o = Outer { b: Box2<i64> { v: 300 } }\no.b.v as i64"),
                             6, 24, "field `b` of `Outer` is `Box2$u8`, not `Box2$i64`"),
})

# Nor does a `Span<u8>` value fit a StrView slot. ritz1 kept that
# way open for a local bound to a `"..."`, which it typed `Span$u8`.
_SV_RETURNED = "the fn is declared `-> StrView` but its return value is a `Span$u8`"
REJECTED.update({
    "span_strview_let": (_fn("v: Span<u8>", "let s: StrView = v\ns.len"), 2, 5,
                         "`s` is declared `StrView` but its initialiser is a `Span$u8`"),
    "span_strview_arg": ("fn take(s: StrView) -> i64\n    s.len\n" + _fn("v: Span<u8>", "take(v)"),
                         4, 10, "parameter `s` is declared `StrView` but its argument is a `Span$u8`"),
    "span_strview_return": (_fn("v: Span<u8>", "return v", "StrView"), 2, 5, _SV_RETURNED),
    "span_strview_tail": (_fn("v: Span<u8>", "v", "StrView"), 2, 5, _SV_RETURNED),
    "span_strview_field": ("struct H\n    s: StrView\n" + _fn("v: Span<u8>", "let h = H { s: v }\nh.s.len"),
                           4, 20, "field `s` of `H` is `StrView`, not `Span$u8`"),
})

# Nor does an enum value fit a struct field, from a local, a call
# or another struct's field.  ritz1 stored the `Option$StrView` as a StrView.
_W_PICK = 'struct W\n    s: StrView\nstruct P\n    o: Option<StrView>\nfn pick() -> Option<StrView>\n    Some("ab")\n'
_NOT_OPTION = "field `s` of `W` is `StrView`, not `Option$StrView`"
REJECTED.update({
    "option_field_local": (_W_PICK + _fn("", "let o = pick()\nlet w = W { s: o }\nw.s.len"), 9, 20, _NOT_OPTION),
    "option_field_call": (_W_PICK + _fn("", "let w = W { s: pick() }\nw.s.len"), 8, 20, _NOT_OPTION),
    "option_field_field": (_W_PICK + _fn("p: P", "let w = W { s: p.o }\nw.s.len"), 8, 20, _NOT_OPTION),
})
# A local bound to a `"..."` is a StrView: it fits each of those StrView slots.
ACCEPTED["literal_local_strview_slots"] = (
    "struct H\n    s: StrView\nfn take(s: StrView) -> i64\n    s.len\n"
    'fn r() -> StrView\n    let a = "ab"\n    return a\n'
    'fn t() -> StrView\n    let a = "abc"\n    a\n'
    'fn main() -> i32\n    let a = "abcd"\n    let s: StrView = a\n    let h = H { s: a }\n'
    # A copy of one is one too, and so is a `var` it is assigned to.
    '    let b = a\n    var c = "x"\n    c = a\n'
    "    (s.len + take(a) + r().len + t().len + h.s.len + take(b) + take(c)) as i32\n",
    4 + 4 + 2 + 3 + 4 + 4 + 4)

# StrView is built in, so the rule can't lean on ritzlib.strview.
# Without it ritz0 typed the literal as a bare `{ ptr, len }`, which no struct
# check could name: it compiled a fn main doesn't call, and crashed ("Cannot
# determine struct type for value", no location) on one it does. No _PRELUDE,
# and a test of their own so no batch lends them the import.
# name -> (source, line, col, message)
NO_IMPORT_REJECTED = {
    "strview_span_uncalled": (_fn("", 'let v: StrView = "abc"\nlet s: Span<u8> = v\n0'),
                              3, 5, _DECLARED),
    "strview_span_main": ('fn main() -> i32\n    let v: StrView = "abc"\n'
                          "    let s: Span<u8> = v\n    s.len as i32\n", 3, 5, _DECLARED),
}

# Shapes ritz1 refuses with an error of its own, whatever the literal: it lowers
# no tuple type and no `await`. `c"A"`, not `"A"`: a tuple
# element's `*u8` slot is as unforgiving of a bare literal as any other.
RITZ0_ACCEPTED = {
    "tuple_element": ('fn main() -> i32\n    let t: (i32, *u8) = (1, c"A")\n    *t.1 as i32\n', 65),
}

# Compiled, not run: nothing to link `take` against, and a one-file link has no
# ritzlib.string to call. A literal that stayed a StrView is refused, so this is
# the extern slot's own test. `c"A"`: an `extern fn`'s `*u8`
# param is exactly the C-interop boundary a bare literal never fills.
# `await` outside an async fn is the poll loop, which passes the arguments itself.
_ASYNC_ARG = 'async fn g(p: *u8) -> i32\n    *p as i32\nfn main() -> i32\n    await g(c"A")\n'
_EXTERN_ARG = 'extern fn take(p: *u8) -> i32\nfn main() -> i32\n    take(c"A")\n'
_STRING_AS_PTR = (_IMPORT_STRING + 'fn main() -> i32\n    var s: String = string_from("A")\n'
                  "    let p: *u8 = s.as_ptr()\n    *p as i32\n")


def _emit(compiler, src, ll, work, roots):
    env = dict(os.environ, RITZ_PATH=roots)
    if compiler == "ritz0":
        return run_ritz0([str(src), "-o", str(ll)], cwd=work, env=env, timeout=300)
    binary = RITZ1_BUILD / compiler
    # Never skip: the gate builds both ritz1 binaries before pytest.
    assert binary.exists(), f"{binary} missing; run `make -C ritz1 bootstrap`"
    return subprocess.run([str(binary), str(src), "-o", str(ll)], cwd=work,
                          env=env, capture_output=True, text=True, timeout=300)


def _compile(request, compiler, tmp_path, source, prelude=_PRELUDE):
    batching.per_row()
    src = tmp_path / "unit.ritz"
    src.write_text(prelude + source)
    ll = tmp_path / "unit.ll"
    if compiler != "ritz0":
        request.getfixturevalue("ritz1_bin")
    return _emit(compiler, src, ll, tmp_path, f"{RITZ_ROOT}:{tmp_path}"), ll


def _link_cmd(compiler, ll, exe):
    link = ["clang", "-w", str(ll), "-o", str(exe), "-nostdlib"]
    if compiler != "ritz0":
        link.insert(2, str(RITZ_START))
    return link


def _batch_build(compiler, src, work):
    """batching's `build`: compile and link a batch the way `_assert_runs` does a row,
    its module `work/<src's stem>.ll`."""
    ll = work / Path(src).with_suffix(".ll").name
    proc = _emit(compiler, src, ll, work, f"{RITZ_ROOT}:{work}")
    if proc.returncode != 0 or not ll.exists():
        return False, proc.stdout + proc.stderr, None
    exe = work / "unit"
    link = fast_link.clang(_link_cmd(compiler, ll, exe), cwd=work, capture_output=True, text=True)
    return link.returncode == 0, link.stderr, exe


def _batch_compile(compiler, src, work):
    proc = _emit(compiler, src, work / Path(src).with_suffix(".ll").name, work, f"{RITZ_ROOT}:{work}")
    return proc.returncode, proc.stdout + proc.stderr


def _refusal(request, compiler, tmp_path, source, line, col, prelude=_PRELUDE):
    """(returncode, output, "line:col" to look for): batched if it can be (AGAST #2806)."""
    if compiler != "ritz0":
        request.getfixturevalue("ritz1_bin")
    at = (line + prelude.count("\n"), col)
    got = batching.refused(compiler, prelude + source, _batch_compile, at=at,
                           filename="unit.ritz")
    if got is not None:
        return 1, got[0], got[1]
    proc, _ = _compile(request, compiler, tmp_path, source, prelude)
    return proc.returncode, proc.stdout + proc.stderr, f"{at[0]}:{col}"


def _assert_runs(request, compiler, tmp_path, name, source, code):
    if compiler != "ritz0":
        request.getfixturevalue("ritz1_bin")
    got = batching.run(compiler, _PRELUDE + source, _batch_build, compile=_batch_compile,
                       filename="unit.ritz")
    if got is not None:
        assert got == code, f"{compiler}, {name}"
        return
    proc, ll = _compile(request, compiler, tmp_path, source)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    exe = tmp_path / "unit"
    built = subprocess.run(_link_cmd(compiler, ll, exe), cwd=tmp_path, capture_output=True, text=True)
    assert built.returncode == 0, f"{compiler}, {name}: link:\n{built.stderr[-1500:]}"
    assert subprocess.run([str(exe)], timeout=60).returncode == code, f"{compiler}, {name}"


# ritz1's implicit-narrowing check runs on Sema, before
# emission, and any Sema error stops the compile there.  An `if` whose literal
# arms are i64 and do not all fit is refused as a narrowing first, at
# the `let`, so literal_slot's per-arm error (which ritz0 reports) is no
# longer reached.  Same row, ritz1's first refusal.
SEMA_FIRST = {
    "fit_arm": (2, 5, "implicit narrowing: `a` is declared `u8` but its "
                      "initialiser has type `i64`"),
}


def _rejected_rows():
    """REJECTED as rows, each where it's refused: SEMA_FIRST's on the ritz1s."""
    for name in sorted(REJECTED):
        source, line, col, message = REJECTED[name]
        rid = f"what_does_not_fit_is_a_located_error[{name}]"
        # The prelude is a line: the row's location is a line on.
        if name in SEMA_FIRST:
            yield Row(rid, ("ritz0",), Refused(_PRELUDE + source, message, at=(line + 1, col)))
            line, col, message = SEMA_FIRST[name]
            yield Row(rid, COMPILERS[1:], Refused(_PRELUDE + source, message, at=(line + 1, col)))
        else:
            yield Row(rid, COMPILERS, Refused(_PRELUDE + source, message, at=(line + 1, col)))


# Every REJECTED and ACCEPTED row, checked a chunk at a time per compiler.
ROWS = list(_rejected_rows()) + [
    Row(f"what_fits_compiles_and_runs[{name}]", COMPILERS, Run(_PRELUDE + ACCEPTED[name][0],
                                                                ACCEPTED[name][1]))
    for name in sorted(ACCEPTED)]


@pytest.mark.integration
@pytest.mark.parametrize("compiler,chunk", table_rows.chunks(ROWS),
                         ids=[f"{c}-{i}" for c, i in table_rows.chunks(ROWS)])
def test_every_row(request, tmp_path, compiler, chunk):
    """Each REJECTED row is refused with its message at its line:col, and each
    ACCEPTED row compiles, links and exits its code."""
    if compiler != "ritz0":
        request.getfixturevalue("ritz1_bin")
    table_rows.assert_rows(compiler, table_rows.chunk(ROWS, compiler, chunk),
                           build=_batch_build, compile=_batch_compile, work=tmp_path)


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", sorted(NO_IMPORT_REJECTED))
def test_a_strview_is_refused_without_its_import(request, tmp_path, compiler, name):
    source, line, col, message = NO_IMPORT_REJECTED[name]
    code, output, where = _refusal(request, compiler, tmp_path, source, line, col, prelude="")
    assert code != 0, f"{compiler} accepted it:\n{output}"
    assert message in output, output
    assert re.search(rf"unit\.ritz:{where}\b", output), output


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(RITZ0_ACCEPTED))
def test_ritz0_only_accepted(request, tmp_path, name):
    source, code = RITZ0_ACCEPTED[name]
    _assert_runs(request, "ritz0", tmp_path, name, source, code)


# The typing pass has its own wording (a default compile prints the emitter's
# where both refuse). Generic sites only. The `ptr_*` rows moved to REJECTED
# still pass the typing pass alone: `_slot_string_type` still
# types a literal `*u8` in a `*u8` slot for its own bookkeeping, and only the
# emitter's `_literal_into_slot` refuses it outright (test_typed_pass.py's
# `test_a_string_literal_in_a_u8_ptr_slot_is_a_u8_ptr`  has the same split).
CHECKED_ACCEPTED = ["ptr_let", "ptr_var", "ptr_assign", "ptr_return", "ptr_tail", "ptr_field",
                    "ptr_arg", "ptr_element", "ptr_arm_if", "ptr_arm_match",
                    "ptr_arm_beside_pointer", "ptr_tail_if", "strview_slot"]
CHECKED_REJECTED = ["strview_let", "strview_return", "strview_arg", "strview_field",
                    "strview_arm", "string_let", "string_arg"]


def _type_check(tmp_path, source):
    src = tmp_path / "unit.ritz"
    src.write_text(_PRELUDE + source)
    # Every pass but emission: a default compile reports the typing pass's
    # errors after the emitter's, whose words win where both refuse.
    return compile_typing_only(src, tmp_path / "unit.ll",
                               ritz_path=f"{RITZ_ROOT}:{tmp_path}")


def _type_check_wrong(here, accepted, name):
    """Why the typing pass gets the row wrong, or None."""
    here.mkdir()
    if accepted:
        # `strview_slot` lives in ACCEPTED; the `ptr_*` rows
        # moved to REJECTED when the emitter started refusing them, but the
        # typing pass alone still takes the literal, so their source is read
        # from wherever the name actually lives.
        source = ACCEPTED[name][0] if name in ACCEPTED else REJECTED[name][0]
        proc = _type_check(here, source)
        output = proc.stdout + proc.stderr
        return None if proc.returncode == 0 else f"want it accepted, got:\n{output[-800:]}"
    proc = _type_check(here, REJECTED[name][0])
    output = proc.stdout + proc.stderr
    if proc.returncode == 0 or "*u8" not in output:
        return f"want it refused naming `*u8`, got:\n{output[-800:]}"
    # The checker's own words: the emitter would have refused it anyway.
    if "is not a `*u8`" in output:
        return f"want the checker's words, not the emitter's, got:\n{output[-800:]}"
    return None


def test_type_check_rows(tmp_path):
    """A literal in a pointer slot passes the typing pass; a non-literal is
    refused in the checker's own words.  Every failing row is named."""
    rows = ([(f"type_check_takes_a_literal_in_a_pointer_slot[{n}]", True, n) for n in CHECKED_ACCEPTED]
            + [(f"type_check_refuses_a_non_literal_in_a_pointer_slot[{n}]", False, n)
               for n in CHECKED_REJECTED])
    failures = [(rid, f"ritz0 {rid}: {why}") for k, (rid, accepted, name) in enumerate(rows)
                for why in [_type_check_wrong(tmp_path / str(k), accepted, name)] if why]
    table_rows._assert_none("ritz0", failures, len(rows))


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_literal_fits_an_extern_param(request, tmp_path, compiler):
    proc, _ = _compile(request, compiler, tmp_path, _EXTERN_ARG)
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.integration
def test_a_literal_fits_an_async_param(request, tmp_path):
    # ritz0 only: ritz1 has no `await`, and ritz0's output for this doesn't link yet.
    proc, _ = _compile(request, "ritz0", tmp_path, _ASYNC_ARG)
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_ufcs_receiver_is_not_an_argument(request, tmp_path, compiler):
    proc, _ = _compile(request, compiler, tmp_path, _UFCS_RECEIVER)
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_string_as_ptr_is_the_way_out(request, tmp_path, compiler):
    proc, _ = _compile(request, compiler, tmp_path, _STRING_AS_PTR)
    assert proc.returncode == 0, proc.stdout + proc.stderr
