#!/usr/bin/env python3
"""A bare array literal in a `[T]` slot, for every element type (LANGUAGE_SPEC
§3.4).

A `[T]` is a `Span<T>`, a reference to elements somewhere else. An array
literal there is a view of a copy of it: lent to a call for the statement, or
held as long as a `let` binding. Anywhere else (a field, a tail) the copy would
be gone, so it is refused at the literal.  ritz1 once passed a `[StrView]`
literal's address where the Span goes, which clang then refused.

Each row runs on ritz0, ritz1_bootstrap and ritz1, and all three must report
the same `line:col: message`, whatever the element type.
"""

import pytest

from array_rules import ELEMENT_MISMATCH, LITERAL_SPAN_ESCAPES, VEC_ELEMENT_MISMATCH
from ref_rules import REF_TO_OTHER_TYPE, VALUE_INTO_SHARED_REF, lent_temp_escapes
from test_ref_into_value import COMPILERS, _main
from test_table_rows import Row, Run, assert_refusals, assert_ritzlib_rows, assert_runs

pytestmark = pytest.mark.integration

HEAD = """\
struct P
    x: i32

struct Q
    x: i32

enum Step
    Stay
    Go(i32)

enum Turn
    Left
    Right(i32)

var BYTE: u8 = 5
var ONE: P = P { x: 1 }
var TWO: P = P { x: 2 }
var OTHER: Q = Q { x: 3 }
var TEXT: StrView = "a"
var BYTES: [2]u8 = [1, 2]

"""

# Each element type and a two-element literal of it.
ELEMENTS = {
    "i64": ("i64", "[1, 2]"),
    "u8": ("u8", "[1 as u8, 2 as u8]"),
    "strview": ("StrView", '["a", "b"]'),
    "struct": ("P", "[P { x: 1 }, P { x: 2 }]"),
    "enum": ("Step", "[Step.Stay, Step.Go(2)]"),
    "pointer": ("*u8", "[@BYTE, @BYTE]"),
    "struct-pointer": ("*P", "[@ONE, @TWO]"),
    "reference": ("@P", "[@ONE, @TWO]"),
    "mutable-reference": ("@&P", "[@&ONE, @&TWO]"),
}

# `{T}` is the element type, `{L}` the literal; `^` marks where the error lands.
SITES = {
    "field": "struct H\n    xs: [{T}]\n\nfn f() -> i64\n    let h = H { xs: ^{L} }\n    h.xs.len\n",
    "tail": "fn f() -> [{T}]\n    ^{L}\n",
}

# What does fit: the literal, bare or under `@`, straight into a call; bare as
# a `let`'s value; or `@` of a local holding it (a `let` of `@[..]` would
# outlive the literal's temporary).
BORROWED = {
    "argument": "fn count(xs: [{T}]) -> i64\n    xs.len\n\nfn f() -> i64\n    count(@{L})\n",
    "bare-argument": "fn count(xs: [{T}]) -> i64\n    xs.len\n\nfn f() -> i64\n    count({L})\n",
    "bare-let": "fn f() -> i64\n    let xs: [{T}] = {L}\n    xs.len\n",
    "let": "fn f() -> i64\n    let a: [2]{T} = {L}\n    let xs: [{T}] = @a\n    xs.len\n",
}

# `[]` has no element to name its type: the slot's T is the only one there is.
# A pointer and a reference are each a T the slot spells its own way.
EMPTY_ELEMENTS = {
    "i64": "i64",
    "u8": "u8",
    "bool": "bool",
    "strview": "StrView",
    "struct": "P",
    "enum": "E",
    "pointer": "*u8",
    "reference": "@P",
}

EMPTY_HEAD = HEAD + "enum E\n    A\n    B(i32)\n\n"

# Each reads 7 past the length and the loop, so a run that never gets there
# can't pass for one that read 0.
EMPTY = {
    "argument": "fn seen(xs: [{T}]) -> i64\n    var n: i64 = xs.len() + 7\n    for x in xs\n        n += 100\n    n\n\n"
                "fn f() -> i64\n    seen(@[])\n",
    "bare-argument": "fn seen(xs: [{T}]) -> i64\n    var n: i64 = xs.len() + 7\n    for x in xs\n        n += 100\n    n\n\n"
                     "fn f() -> i64\n    seen([])\n",
    "between-arguments": "fn seen(a: i64, xs: [{T}], b: i64) -> i64\n    a + xs.len() + b\n\n"
                         "fn f() -> i64\n    seen(3, [], 4)\n",
    "method-argument": "struct M\n    k: i64\n\nimpl M\n    fn seen(self: @M, xs: [{T}]) -> i64\n        self.k + xs.len()\n\n"
                       "fn f() -> i64\n    let m = M { k: 7 }\n    m.seen([])\n",
    "bare-let": "fn f() -> i64\n    let xs: [{T}] = []\n    xs.len() + 7\n",
    "inferred-length": "fn f() -> i64\n    let a: []{T} = []\n    let xs: [{T}] = @a\n    xs.len() + 7\n",
}

FILL_OF_NONE = "Array fill count must be positive"

# What `[]` is not: a fill of none is refused in every slot, and `@[]` where no
# slot names T has no type to be empty of.
NOT_EMPTY = {
    "fill-argument": ("fn seen(xs: [i64]) -> i64\n    xs.len()\n\nfn f() -> i64\n    seen(^[1; 0])\n", FILL_OF_NONE),
    "fill-let": ("fn f() -> i64\n    let xs: [i64] = ^[1; 0]\n    xs.len()\n", FILL_OF_NONE),
    "fill-array-let": ("fn f() -> i64\n    let a: [0]i64 = ^[1; 0]\n    7\n", FILL_OF_NONE),
    "pointer-param": ("fn seen(p: *i64) -> i64\n    7\n\nfn f() -> i64\n    seen(@^[])\n",
                      "Empty array literal needs a declared array type (e.g. `let a: [0]u8 = []`)"),
}

# Slots that spell their element another way: a generic's own T, a generic
# instance, a span of spans, and a fn value's param.
EMPTY_ELSEWHERE = {
    "generic": "fn seen<T>(xs: [T]) -> i64\n    xs.len() + 7\n\nfn f() -> i64\n    seen<P>([])\n",
    "generic-instance": "fn seen(xs: Span<Option<i64>>) -> i64\n    xs.len() + 7\n\nfn f() -> i64\n    seen([])\n",
    "span-of-spans": "fn seen(xs: Span<Span<i64>>) -> i64\n    xs.len() + 7\n\nfn f() -> i64\n    seen([])\n",
    "fn-value": "fn seen(xs: [i64]) -> i64\n    xs.len() + 7\n\nfn f() -> i64\n    let g: fn([i64]) -> i64 = seen\n    g([])\n",
}

WITH_SPAN = "import ritzlib.option { Option }\nimport ritzlib.span { Span }\n\n"

STEPS = """\
fn steps(xs: [Step]) -> i64
    var n: i64 = 0
    for x in xs
        match x
            Stay => n = n + 10
            Go(by) => n = n + by as i64
    n

"""

# Each element is read back, so one stored at another width or tag shows.
READ_BACK = {
    "enum": (STEPS + "fn f() -> i64\n    steps([Step.Go(3), Step.Stay])\n", 13),
    "enum-lent": (STEPS + "fn f() -> i64\n    steps(@[Step.Go(3), Step.Stay])\n", 13),
    "enum-bare-variant": (STEPS + "fn f() -> i64\n    steps([Go(3), Stay])\n", 13),
    "enum-local": (STEPS + "fn f() -> i64\n    let s: Step = Step.Go(4)\n    steps([s, s])\n", 8),
    "enum-fill": (STEPS + "fn f() -> i64\n    steps([Step.Go(4); 3])\n", 12),
    "enum-if-arm": (STEPS + "fn f() -> i64\n    let c: bool = ONE.x == 1\n"
                    "    steps([if c then Step.Go(1) else Step.Stay, Step.Go(2)])\n", 3),
    "enum-method": ("struct M\n    k: i64\n\nimpl M\n    fn seen(self: @M, xs: [Step]) -> i64\n        self.k + xs.len\n\n"
                    "fn f() -> i64\n    let m = M { k: 7 }\n    m.seen([Step.Stay, Step.Stay])\n", 9),
    "enum-type-argument": ("fn seen<T>(xs: [T]) -> i64\n    xs.len\n\n"
                           "fn f() -> i64\n    seen<Step>([Step.Stay, Step.Go(1)])\n", 2),
    "pointer": ("fn sum(xs: [*u8]) -> i64\n    *xs[0] as i64 + *xs[1] as i64\n\nfn f() -> i64\n    sum([@BYTE, @BYTE])\n", 10),
    "struct-pointer": ("fn sum(xs: [*P]) -> i64\n    xs[0].x as i64 * 10 + xs[1].x as i64\n\nfn f() -> i64\n    sum([@ONE, @TWO])\n", 12),
    "reference": ("fn sum(xs: [@P]) -> i64\n    xs[0].x as i64 * 10 + xs[1].x as i64\n\nfn f() -> i64\n    sum([@ONE, @TWO])\n", 12),
    "mutable-reference": ("fn clear(xs: [@&P])\n    xs[1].x = 9\n\n"
                          "fn f() -> i64\n    var p: P = P { x: 1 }\n    clear([@&ONE, @&p])\n    p.x as i64\n", 9),
    "enum-pointer": ("fn seen(xs: [*Step]) -> i64\n    xs.len\n\nfn f() -> i64\n    let s: Step = Step.Stay\n    seen([@s, @s])\n", 2),
    "fn": ("fn inc(n: i64) -> i64\n    n + 1\n\nfn call(xs: [fn(i64) -> i64]) -> i64\n    let g: fn(i64) -> i64 = xs[1]\n    g(4)\n\n"
           "fn f() -> i64\n    call([inc, inc])\n", 5),
}

SUM_OPTIONS = """\
fn sum(xs: Span<Option<i64>>) -> i64
    var n: i64 = 0
    for x in xs
        match x
            Some(v) => n = n + v
            None => n = n + 10
    n

"""

DROPS = """\
var DROPPED: i64 = 0

struct Held
    n: i64

impl Drop for Held
    fn drop(self: @&Held)
        DROPPED += self.n

enum Slot
    Free
    Full(Held)

"""

# With ritzlib.span in scope the slot is an instance, `Span$ptr_P`, by the time
# the literal reaches it.
WITH_SPAN_READ_BACK = {
    "option": (SUM_OPTIONS + "fn f() -> i64\n    sum([Some(5), None])\n", 15),
    "option-none-first": (SUM_OPTIONS + "fn f() -> i64\n    sum([None, Some(5)])\n", 15),
    "option-let": (SUM_OPTIONS + "fn f() -> i64\n    let xs: Span<Option<i64>> = [Some(5), None]\n    sum(xs)\n", 15),
    "struct-pointer": READ_BACK["struct-pointer"],
    "enum": READ_BACK["enum"],
    "text-as-bytes": ('fn seen(xs: Span<Span<u8>>) -> i64\n    xs[1].len\n\nfn f() -> i64\n    seen(["a", "bcd"])\n', 3),
    "arrays-as-spans": ("fn seen(xs: Span<Span<i64>>) -> i64\n    xs[0][0] * 10 + xs[1].len\n\nfn f() -> i64\n"
                        "    let a: [2]i64 = [4, 5]\n    let b: [3]i64 = [6, 7, 8]\n    seen([@a, @b])\n", 43),
    "arrays-as-spans-let": ("fn f() -> i64\n    let a: [2]i64 = [4, 5]\n    let b: [3]i64 = [6, 7, 8]\n"
                            "    let xs: []Span<i64> = [@a, @b]\n"
                            "    let first: Span<i64> = xs[0]\n    first[0] * 10 + xs[1].len\n", 43),
    "text-arrays-as-spans-let": ('fn f() -> i64\n    let a: []StrView = ["ab", "c"]\n    let b: []StrView = ["d"]\n'
                                 "    let xs: []Span<StrView> = [@a, @b]\n"
                                 "    let first: Span<StrView> = xs[0]\n    first[0].len * 10 + xs[1].len\n", 21),
    "narrow-integer": ("fn seen(xs: [u8]) -> i64\n    xs[1] as i64\n\nfn f() -> i64\n    seen([1, 2])\n", 2),
    "enum-drops-once": (DROPS + "fn seen(xs: [Slot]) -> i64\n    xs.len\n\n"
                        "fn f() -> i64\n    let n: i64 = seen([Slot.Free, Slot.Full(Held { n: 30 })])\n    n + DROPPED\n", 32),
    "option-drops-once": (DROPS + "fn seen(xs: Span<Option<Held>>) -> i64\n    xs.len\n\n"
                          "fn f() -> i64\n    let n: i64 = seen([None, Some(Held { n: 30 })])\n    n + DROPPED\n", 32),
}


def _not_element(i):
    return f"array literal element {i} is not the array's element type"


TEXT_INTO_POINTER = (
    'a string literal is a `StrView`; a `*u8` slot takes `c"..."` (C interop only)'
    " — or use a `StrView` API (S-TEXT-1)")
STRVIEW_INTO_POINTER = "a StrView is not a `*u8`: write `.ptr` if you know it is NUL-terminated"

# A literal with an element that is no T, and where it is refused.
WRONG = {
    "enum-integer": ("Step", "[^1, 2]", _not_element(0)),
    "enum-other-enum": ("Step", "[Step.Stay, ^Turn.Left]", _not_element(1)),
    "enum-struct": ("Step", "[^ONE, TWO]", _not_element(0)),
    "enum-text": ("Step", '[^"a", "b"]', _not_element(0)),
    "enum-pointer": ("Step", "[^@ONE, @TWO]", _not_element(0)),
    "enum-fill": ("Step", "^[1; 2]", ELEMENT_MISMATCH),
    "struct-other-struct": ("P", "[^OTHER, OTHER]", _not_element(0)),
    "pointer-enum": ("*u8", "[^Step.Stay, Step.Stay]", _not_element(0)),
    "pointer-value": ("*u8", "[@BYTE, ^BYTE]", VALUE_INTO_SHARED_REF),
    "pointer-other-pointee": ("*u8", "[@BYTE, ^@ONE]", REF_TO_OTHER_TYPE),
    "struct-pointer-other-pointee": ("*P", "[@ONE, ^@OTHER]", REF_TO_OTHER_TYPE),
    "reference-value": ("@P", "[^ONE, TWO]", VALUE_INTO_SHARED_REF),
    "reference-other-referent": ("@P", "[@ONE, ^@OTHER]", REF_TO_OTHER_TYPE),
    "integer-text": ("i32", '[^"a", 2]', "a string literal does not fit in `i32`"),
    "pointer-text": ("*u8", '[^"a", @BYTE]', TEXT_INTO_POINTER),
    "pointer-strview": ("*u8", "[^TEXT, @BYTE]", STRVIEW_INTO_POINTER),
    "span-other-array": ("Span<i64>", "[^@BYTES, @BYTES]", ELEMENT_MISMATCH),
    "option-integer": ("Option<i64>", "[^1, 2]", _not_element(0)),
    "option-enum": ("Option<i64>", "[^Step.Stay, Step.Stay]", _not_element(0)),
}

WRONG_SITES = {
    "argument": "fn count(xs: Span<{T}>) -> i64\n    xs.len\n\nfn f() -> i64\n    count({L})\n",
    "let": "fn f() -> i64\n    let xs: Span<{T}> = {L}\n    xs.len\n",
}

ESCAPE = "fn same(xs: [{T}]) -> [{T}]\n    xs\n\nfn f() -> i64\n    let s: [{T}] = same(^{L})\n    s.len\n"


def _fill(site_src, element):
    ty, lit = ELEMENTS[element]
    return HEAD + site_src.replace("{T}", ty).replace("{L}", lit)


def _refusal_rows():
    return {f"bare_literal[{element}-{site}]":
            (_main(_fill(SITES[site], element), "    0\n"), LITERAL_SPAN_ESCAPES)
            for element in sorted(ELEMENTS) for site in sorted(SITES)}


def _wrong_rows():
    return {f"wrong_element[{element}-{site}]":
            (_main(HEAD + src.replace("{T}", ty).replace("{L}", lit), "    f() as i32\n"), message)
            for element, (ty, lit, message) in WRONG.items() for site, src in WRONG_SITES.items()}


def _escape_rows():
    return {f"escaping_literal[{element}]": (_main(_fill(ESCAPE, element), "    f() as i32\n"), lent_temp_escapes("@.."))
            for element in ("i64", "enum", "struct-pointer")}


def _read_back_rows():
    rows = {f"read_back[{name}]": (_main(HEAD + src, "    f() as i32\n"), want)
            for name, (src, want) in READ_BACK.items()}
    return rows | {f"read_back_with_span[{name}]": (_main(WITH_SPAN + HEAD + src, "    f() as i32\n"), want)
                   for name, (src, want) in WITH_SPAN_READ_BACK.items()}


def _run_rows():
    return {f"borrowed_literal[{element}-{site}]":
            (_main(_fill(BORROWED[site], element), "    f() as i32\n"), 2)
            for element in sorted(ELEMENTS) for site in sorted(BORROWED)}


def _empty_rows():
    elsewhere = {f"empty_literal[{site}]": (_main(EMPTY_HEAD + src, "    f() as i32\n"), 7)
                 for site, src in EMPTY_ELSEWHERE.items()}
    return elsewhere | {f"empty_literal[{element}-{site}]":
            (_main(EMPTY_HEAD + EMPTY[site].replace("{T}", EMPTY_ELEMENTS[element]), "    f() as i32\n"), 7)
            for element in sorted(EMPTY_ELEMENTS) for site in sorted(EMPTY)}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_bare_literal_is_refused_at_the_literal(tmp_path, compiler):
    assert_refusals(compiler, tmp_path, _refusal_rows())


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_borrowed_literal_runs(tmp_path, compiler):
    assert_runs(compiler, tmp_path, _run_rows())


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_empty_literal_is_an_empty_view_of_the_slots_element(tmp_path, compiler):
    assert_runs(compiler, tmp_path, _empty_rows())


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_fill_of_none_or_an_untyped_empty_literal_is_refused(tmp_path, compiler):
    assert_refusals(compiler, tmp_path, {f"not_empty[{site}]": (_main(src, "    f() as i32\n"), message)
                                         for site, (src, message) in NOT_EMPTY.items()})


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_lent_literals_elements_are_the_slots(tmp_path, compiler):
    assert_runs(compiler, tmp_path, _read_back_rows())


# A borrowed Vec is a `Span` of its elements as an element too (§13).
VECS = """\
import ritzlib.span
import ritzlib.gvec { Vec, vec_new }

fn f() -> i64
    var v: Vec<%s> = vec_new<%s>()
    v.push(4)
    v.push(5)
    let xs: []Span<i64> = [^@v]
    xs[0].len
"""


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_borrowed_vec_is_a_span_element(tmp_path, compiler, ritz1_bin):
    fits = _main(VECS.replace("^", "") % ("i64", "i64"), "    f() as i32\n")
    assert_ritzlib_rows(compiler, [Row("vec_as_span", (compiler,), Run(fits, 2))], ritz1_bin, tmp_path)
    other = _main(VECS % ("u8", "u8"), "    f() as i32\n")
    assert_refusals(compiler, tmp_path, {"vec_of_another_element": (other, VEC_ELEMENT_MISMATCH)})


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_element_of_another_type_is_refused_at_the_element(tmp_path, compiler):
    assert_refusals(compiler, tmp_path, _wrong_rows())


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_literal_lent_to_a_call_that_returns_its_view_is_refused(tmp_path, compiler):
    assert_refusals(compiler, tmp_path, _escape_rows())
