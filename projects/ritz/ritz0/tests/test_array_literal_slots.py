#!/usr/bin/env python3
"""An array literal sized by itself and an array literal lent to a `[T]` slot
(LANGUAGE_SPEC §3.3 "Inferred length", §3.4 "An array literal as a span").

`let args: []StrView = ["-p", "--model", m]` is an `[3]StrView`: the length is
the literal's count, written once. A `[]T` anywhere else (a parameter, a
field, a local with no literal) is refused at its `[`.

A literal in a `[T]` slot is a view of a stack copy of it. Passed straight to
a call, the copy lives to the end of the statement, as `@[..]` always did; as
a `let` or `var`'s value, as long as the binding. Anywhere else (a `return`,
an `=`, a struct field) the copy would be gone, so it is refused at the
literal. All three compilers print the same words.
"""

import pytest

from array_rules import INFERRED_LENGTH, LITERAL_SPAN_ESCAPES
from test_ref_into_value import COMPILERS, _assert_refused, _ids, _main, _run

# Each test's rows share one compile (batching.py).
pytestmark = [pytest.mark.integration, pytest.mark.batched]

PRELUDE = """\
import ritzlib.strview

const N: i64 = 4

var DROPS: i64 = 0
var TABLE: []i64 = [5, 6, 7]
const PRIMES: []i64 = [2, 3, 5, 7]

struct Tag
    n: i64

impl Drop for Tag
    fn drop(self: @&Tag)
        DROPS += 1

fn total(xs: [i64]) -> i64
    var t: i64 = 0
    for x in xs
        t += x
    t

fn total8(xs: Span<u8>) -> i64
    var t: i64 = 0
    for x in xs
        t += x as i64
    t

fn widths(names: [StrView]) -> i64
    var t: i64 = 0
    for s in names
        t += s.len
    t

struct Acc
    n: i64

fn count<T>(xs: [T]) -> i64
    xs.len

impl Acc
    fn add(self: @&Acc, xs: [i64])
        for x in xs
            self.n += x

"""

# Each returns 3 when the literal took the length, element type and storage
# the rule gives it.
INFERRED = {
    "list": "fn f() -> i32\n    let a: []i64 = [1, 2, 3]\n    a[2] as i32\n",
    "len": "fn f() -> i32\n    let a: []i64 = [7, 8, 9]\n    a.len as i32\n",
    "fill": "fn f() -> i32\n    var a: []u8 = [0; 3]\n    a[2] = 3\n    (a[2] as i64 + a.len - 3) as i32\n",
    "fill-const": "fn f() -> i32\n    let a: []i64 = [1; N]\n    (a.len - 1) as i32\n",
    "element-type": "fn f() -> i32\n    let a: []u8 = [1, 2, 255]\n    (a[2] / 85) as i32\n",
    "strview": "fn f() -> i32\n    let a: []StrView = [\"a\", \"bc\", \"def\"]\n    a[2].len as i32\n",
    "nested": "fn f() -> i32\n    let m: [][2]i64 = [ [1, 2], [3, 4]]\n    (m.len + m[1][0] - 2) as i32\n",
    "drop": "fn f() -> i32\n    var a: []Tag = [Tag { n: 1 }, Tag { n: 3 }]\n    a[1].n as i32\n",
    "drop-count": ("fn g() -> i64\n    let a: []Tag = [Tag { n: 1 }, Tag { n: 2 }]\n    a.len\n\n"
                   "fn f() -> i32\n    g()\n    (DROPS + 1) as i32\n"),
    "global": "fn f() -> i32\n    (TABLE.len + PRIMES.len + TABLE[2] - PRIMES[3] - 4) as i32\n",
    "lent": "fn f() -> i32\n    let a: []i64 = [1, 1, 1]\n    total(@a) as i32\n",
}

SPANS = {
    "argument": "fn f() -> i32\n    total([1, 2]) as i32\n",
    "argument-u8": "fn f() -> i32\n    total8([1, 1, 1]) as i32\n",
    "argument-strview": "fn f() -> i32\n    widths([\"a\", \"\", \"bc\"]) as i32\n",
    "argument-fill": "fn f() -> i32\n    total([1; 3]) as i32\n",
    "argument-lent": "fn f() -> i32\n    total8(@[1, 1, 1]) as i32\n",
    "generic": "fn f() -> i32\n    count<u8>([1, 2, 3]) as i32\n",
    "method": "fn f() -> i32\n    var acc: Acc = Acc { n: 0 }\n    acc.add([1, 2])\n    acc.n as i32\n",
    "let": "fn f() -> i32\n    let s: [i64] = [1, 1, 1]\n    total(s) as i32\n",
    "let-span": "fn f() -> i32\n    let s: Span<i64> = [1, 2, 0]\n    total(s) as i32\n",
    "var": "fn f() -> i32\n    var s: [i64] = [0, 1]\n    s[0] = 2\n    total(s) as i32\n",
    "let-drop": "fn f() -> i32\n    let s: [Tag] = [Tag { n: 1 }, Tag { n: 2 }]\n    (s[0].n + s[1].n) as i32\n",
    "let-drop-count": ("fn g() -> i64\n    let s: [Tag] = [Tag { n: 1 }, Tag { n: 2 }]\n    s.len\n\n"
                       "fn f() -> i32\n    g()\n    (DROPS + 1) as i32\n"),
    "argument-drop-count": ("fn tags(ts: [Tag]) -> i64\n    ts.len\n\n"
                            "fn f() -> i32\n    tags([Tag { n: 1 }, Tag { n: 2 }])\n    (DROPS + 1) as i32\n"),
    "loop": ("fn f() -> i32\n    var t: i64 = 0\n    for i in 0..3\n"
             "        let s: [i64] = [i, 1]\n        t += s[1]\n    t as i32\n"),
}


@pytest.mark.parametrize("name", _ids(INFERRED))
@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_inferred_length_is_the_literals(tmp_path, compiler, name):
    assert _run(compiler, tmp_path, name, _main(PRELUDE + INFERRED[name], "    f()\n")) == 3


@pytest.mark.parametrize("name", _ids(SPANS))
@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_array_literal_fills_a_span_slot(tmp_path, compiler, name):
    assert _run(compiler, tmp_path, name, _main(PRELUDE + SPANS[name], "    f()\n")) == 3


# `^` marks where the refusal is reported.
NOT_INFERRED = {
    "param": "fn g(xs: ^[]i64) -> i64\n    xs[0]\n",
    "field": "struct S\n    xs: ^[]i64\n",
    "return": "fn g() -> ^[]i64\n    [1]\n",
    "no-init": "fn g() -> i64\n    var a: ^[]i64\n    0\n",
    "call-init": "fn h() -> [2]i64\n    [1, 2]\n\nfn g() -> i64\n    let a: ^[]i64 = h()\n    a[0]\n",
    "inner": "fn g() -> i64\n    let m: [2]^[]i64 = [[1], [2]]\n    0\n",
    "pointer": "fn g(p: *^[]i64) -> i64\n    0\n",
}

ESCAPES = {
    "return": "fn g() -> [i64]\n    return ^[1, 2]\n",
    "tail": "fn g() -> [i64]\n    ^[1, 2]\n",
    "assign": "fn g() -> i64\n    var s: [i64] = [1]\n    s = ^[1, 2]\n    total(s)\n",
    "field": ("struct H\n    xs: [i64]\n\n"
              "fn g() -> i64\n    let h: H = H { xs: ^[1, 2] }\n    total(h.xs)\n"),
}


@pytest.mark.parametrize("name", _ids(NOT_INFERRED))
@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_inferred_length_needs_a_literal_initialiser(tmp_path, compiler, name):
    _assert_refused(compiler, tmp_path, name, _main(PRELUDE + NOT_INFERRED[name], "    0\n"),
                    INFERRED_LENGTH)


@pytest.mark.parametrize("name", _ids(ESCAPES))
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_span_literal_does_not_outlive_its_copy(tmp_path, compiler, name):
    _assert_refused(compiler, tmp_path, name, _main(PRELUDE + ESCAPES[name], "    0\n"),
                    LITERAL_SPAN_ESCAPES)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_bound_span_literal_ends_with_its_binding(tmp_path, compiler):
    src = PRELUDE + "fn g() -> [i64]\n    let s: [i64] = [1, 2]\n    ^s\n"
    _assert_refused(compiler, tmp_path, "escape", _main(src, "    0\n"),
                    "cannot return a reference to local `s[..]`: it ends with the fn")


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_span_literal_takes_the_slots_element_type(tmp_path, compiler):
    src = PRELUDE + "fn f() -> i32\n    total8([1, ^256])\n    0\n"
    _assert_refused(compiler, tmp_path, "narrow", _main(src, "    f()\n"), "`256` does not fit in `u8`")


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_span_literal_names_no_type_param(tmp_path, compiler):
    src = PRELUDE + "fn f() -> i64\n    ^count([1, 2])\n"
    _assert_refused(compiler, tmp_path, "infer", _main(src, "    0\n"),
                    "can't infer `T` for `count`: write `count<T>(...)`")
