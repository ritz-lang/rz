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


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_bare_literal_is_refused_at_the_literal(tmp_path, compiler):
    assert_refusals(compiler, tmp_path, _refusal_rows())


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_borrowed_literal_runs(tmp_path, compiler):
    assert_runs(compiler, tmp_path, _run_rows())
