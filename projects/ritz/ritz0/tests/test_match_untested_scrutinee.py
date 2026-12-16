"""AGAST #6553: a `match` on a value no pattern tests (LANGUAGE_SPEC §8.2).

    match p         # p: S, a struct
        _ => 0

`_` matches anything and a name binds anything, so they take a struct, a
pointer, a float or a tuple. ritz0 had a match for an enum, an integer and a
StrView only, and crashed on every other scrutinee: "NotImplementedError:
Match on type %struct.S not yet supported". ritz1 ran `_`, but bound a name
over a struct as an i64 (so `q.a` was "unhandled EXPR_MEMBER") and emitted
a literal or variant arm on one as IR clang refused.

RUNS: each row is one scrutinee kind or one arm shape. REFUSALS: a pattern
that tests is refused at the pattern, in the words it gets on a StrView.
"""

from __future__ import annotations

import pytest

from test_ref_into_value import COMPILERS
from test_table_rows import assert_refusals, assert_runs

_S = "struct S\n    a: i32\n    b: i32\n\n"
_P = "    let p = S { a: 3, b: 4 }\n"


def _main(body: str) -> str:
    return _S + "fn main() -> i32\n" + body


# name -> (program, exit code)
RUNS = {
    "wildcard_on_a_struct_local": (_main(_P + "    match p\n        _ => 7\n"), 7),
    "wildcard_on_a_struct_param": (
        _S + "fn f(p: S) -> i32\n    match p\n        _ => 7\n\n"
        "fn main() -> i32\n    f(S { a: 3, b: 4 })\n", 7),
    "a_name_binds_the_struct": (_main(_P + "    match p\n        q => q.a + q.b\n"), 7),
    "a_name_binds_the_struct_behind_a_ref": (
        _S + "fn f(r: @S) -> i32\n    match *r\n        q => q.a + q.b\n\n"
        "fn main() -> i32\n    let p = S { a: 3, b: 4 }\n    f(@p)\n", 7),
    "a_statement_arm": (_main(_P + "    var r: i32 = 0\n    match p\n        _ =>\n"
                              "            r = p.a + 4\n    r\n"), 7),
    "wildcard_on_a_pointer": (_main("    var p = S { a: 3, b: 4 }\n    let q: *S = @p\n"
                                    "    match q\n        _ => 7\n"), 7),
    "wildcard_on_a_float": (_main("    let x: f64 = 2.5\n    match x\n        _ => 7\n"), 7),
    "wildcard_on_a_tuple": (_main("    let t = (3, 4)\n    match t\n        _ => 7\n"), 7),
}

# name -> (program with `^` where the error is reported, message)
REFUSALS = {
    "a_literal_on_a_struct": (_main(_P + "    match p\n        ^0 => 1\n        _ => 7\n"),
                              "a literal pattern needs an integer scrutinee"),
    "an_or_pattern_on_a_struct": (_main(_P + "    match p\n        ^0 | 1 => 1\n        _ => 7\n"),
                                  "a literal pattern needs an integer scrutinee"),
    "a_variant_on_a_struct":(_main(_P + "    match p\n        ^Some(v) => 1\n        _ => 7\n"),
                              "a variant pattern needs an enum scrutinee"),
    "an_arm_after_the_catch_all": (_main(_P + "    match p\n        _ => 7\n        ^q => 1\n"),
                                   "unreachable match arm: the arm at line 8 covers it"),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_catch_all_takes_a_value_no_pattern_tests(compiler, tmp_path):
    assert_runs(compiler, tmp_path, RUNS)


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_pattern_that_tests_is_refused_on_a_struct(compiler, tmp_path):
    assert_refusals(compiler, tmp_path, REFUSALS)
