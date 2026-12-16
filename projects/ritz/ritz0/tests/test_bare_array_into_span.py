#!/usr/bin/env python3
"""A bare array literal doesn't fit a `[T]` slot (LANGUAGE_SPEC §13.4, AGAST #6549).

A `[T]` is a `Span<T>`, a reference to elements somewhere else, and an array
literal is a value: `[1, 2]` doesn't fit, `@[1, 2]` does.  ritz0 said so for
every element type; ritz1 only refused some, in its own words, and passed a
`[StrView]` literal's address where the Span goes, which clang then refused.

Each row runs on ritz0, ritz1_bootstrap and ritz1, and all three must report
the same `line:col: message`, whatever the element type.
"""

import pytest

from ref_rules import VALUE_INTO_SHARED_REF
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
    "argument": "fn count(xs: [{T}]) -> i64\n    xs.len\n\nfn f() -> i64\n    count(^{L})\n",
    "let": "fn f() -> i64\n    let xs: [{T}] = ^{L}\n    xs.len\n",
    "field": "struct H\n    xs: [{T}]\n\nfn f() -> i64\n    let h = H { xs: ^{L} }\n    h.xs.len\n",
    "tail": "fn f() -> [{T}]\n    ^{L}\n",
}

# What does fit: `@` of the literal straight into a call, or of a local holding
# it (a `let` of `@[..]` would outlive the literal's temporary).
BORROWED = {
    "argument": "fn count(xs: [{T}]) -> i64\n    xs.len\n\nfn f() -> i64\n    count(@{L})\n",
    "let": "fn f() -> i64\n    let a: [2]{T} = {L}\n    let xs: [{T}] = @a\n    xs.len\n",
}


def _fill(site_src, element):
    ty, lit = ELEMENTS[element]
    return HEAD + site_src.replace("{T}", ty).replace("{L}", lit)


def _refusal_rows():
    return {f"bare_literal[{element}-{site}]":
            (_main(_fill(SITES[site], element), "    0\n"), VALUE_INTO_SHARED_REF)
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
