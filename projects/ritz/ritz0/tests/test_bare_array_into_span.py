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

from array_rules import LITERAL_SPAN_ESCAPES
from test_ref_into_value import COMPILERS, _main
from test_table_rows import assert_refusals, assert_runs

pytestmark = pytest.mark.integration

HEAD = "struct P\n    x: i32\n\n"

# Each element type and a two-element literal of it.
ELEMENTS = {
    "i64": ("i64", "[1, 2]"),
    "u8": ("u8", "[1 as u8, 2 as u8]"),
    "strview": ("StrView", '["a", "b"]'),
    "struct": ("P", "[P { x: 1 }, P { x: 2 }]"),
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

# A fill of none is refused in every slot, whatever its value (LANGUAGE_SPEC
# §3.3): `[]` is the one spelling of an empty array.  `{F}` is the fill.
FILL_SITES = {
    "argument": "fn seen(xs: [i64]) -> i64\n    xs.len()\n\nfn f() -> i64\n    seen({F})\n",
    "lent-argument": "fn seen(xs: [i64]) -> i64\n    xs.len()\n\nfn f() -> i64\n    seen(@{F})\n",
    "array-argument": "fn seen(xs: [0]i64) -> i64\n    7\n\nfn f() -> i64\n    seen({F})\n",
    "let-span": "fn f() -> i64\n    let xs: [i64] = {F}\n    xs.len()\n",
    "let": "fn f() -> i64\n    let a: [0]i64 = {F}\n    7\n",
    "var": "fn f() -> i64\n    var a: [0]i64 = {F}\n    7\n",
    "let-untyped": "fn f() -> i64\n    let a = {F}\n    7\n",
    "let-inferred-length": "fn f() -> i64\n    let a: []i64 = {F}\n    7\n",
    "assign": "fn f() -> i64\n    var a: [0]i64 = []\n    a = {F}\n    7\n",
    "field": "struct H\n    xs: [0]i64\n    n: i64\n\nfn f() -> i64\n    let h = H { xs: {F}, n: 7 }\n    h.n\n",
    "payload": "fn f() -> i64\n    let o: Option<[0]i64> = Some({F})\n    7\n",
    "tail": "fn g() -> [0]i64\n    {F}\n\nfn f() -> i64\n    let a: [0]i64 = g()\n    7\n",
    "return": "fn g() -> [0]i64\n    return {F}\n\nfn f() -> i64\n    let a: [0]i64 = g()\n    7\n",
    "nested": "fn f() -> i64\n    let a: [2][0]i64 = [ {F}, [] ]\n    7\n",
    "nested-fill": "fn f() -> i64\n    let a: [2][0]i64 = [ {F}; 2 ]\n    7\n",
    "const": "const A: [0]i64 = {F}\n\nfn f() -> i64\n    7\n",
    "global": "var a: [0]i64 = {F}\n\nfn f() -> i64\n    7\n",
    "statement": "fn f() -> i64\n    {F}\n    7\n",
}

FILLS = {"zero": "^[0; 0]", "one": "^[1; 0]", "named": "^[1; NONE]"}

FILL_OF_NONE = "Array fill count must be positive"

# `@[]` where no slot names T has no type to be empty of.
UNTYPED_EMPTY = {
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


def _fill(site_src, element):
    ty, lit = ELEMENTS[element]
    return HEAD + site_src.replace("{T}", ty).replace("{L}", lit)


def _refusal_rows():
    return {f"bare_literal[{element}-{site}]":
            (_main(_fill(SITES[site], element), "    0\n"), LITERAL_SPAN_ESCAPES)
            for element in sorted(ELEMENTS) for site in sorted(SITES)}


def _run_rows():
    return {f"borrowed_literal[{element}-{site}]":
            (_main(_fill(BORROWED[site], element), "    f() as i32\n"), 2)
            for element in sorted(ELEMENTS) for site in sorted(BORROWED)}


def _fill_of_none_rows():
    return {f"fill_of_none[{fill}-{site}]":
            (_main("const NONE: i64 = 0\n\n" + src.replace("{F}", FILLS[fill]), "    f() as i32\n"), FILL_OF_NONE)
            for fill in sorted(FILLS) for site, src in sorted(FILL_SITES.items())}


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
def test_a_fill_of_none_is_refused_in_every_slot(tmp_path, compiler):
    assert_refusals(compiler, tmp_path, _fill_of_none_rows())


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_untyped_empty_literal_is_refused(tmp_path, compiler):
    assert_refusals(compiler, tmp_path, {f"untyped_empty[{site}]": (_main(src, "    f() as i32\n"), message)
                                         for site, (src, message) in UNTYPED_EMPTY.items()})
