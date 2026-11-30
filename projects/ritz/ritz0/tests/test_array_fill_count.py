#!/usr/bin/env python3
"""An array fill's count is a constant integer expression, as an array type's
length is (LANGUAGE_SPEC §3.3): `[0; N]` beside `[N]u8` keeps the length in
one place.

Both compilers took only an integer literal, so `[0; PASS_MAX]` for a
`[PASS_MAX]u8` field did not parse. The count folds as the type's length
does, and a count that is no constant is refused at the count, in the same
words.
"""

import pytest

from array_rules import literal_length
from test_ref_into_value import COMPILERS, _assert_refused, _ids, _main, _run

# AGAST #2806: each test's rows share one compile (batching.py).
pytestmark = [pytest.mark.integration, pytest.mark.batched]

PRELUDE = """\
pub fn memset(dest: *u8, c: u8, n: i64) -> *u8
    var i: i64 = 0
    while i < n
        *(dest + i) = c
        i = i + 1
    dest

const N: i64 = 4
const HALF: i64 = 2

struct Secret
    bytes: [N]u8
    len: i64

"""

# Each fills with 3 and returns the last element, so 3 means every slot took it.
FITS = {
    "named": "fn f() -> i32\n    let b: [N]i64 = [3; N]\n    b[N - 1] as i32\n",
    "expression": "fn f() -> i32\n    let b: [N]i64 = [3; HALF * 2]\n    b[3] as i32\n",
    "cast": "fn f() -> i32\n    let b: [4]i64 = [3; N as i64]\n    b[3] as i32\n",
    "field": ("fn f() -> i32\n    let s: Secret = Secret { bytes: [3; N], len: 0 }\n"
              "    s.bytes[N - 1] as i32\n"),
    "nested": "fn f() -> i32\n    var m: [HALF][N]i64 = [ [3; N]; HALF]\n    m[1][3] as i32\n",
    "argument": ("fn last(b: [N]i64) -> i32\n    b[N - 1] as i32\n\n"
                 "fn f() -> i32\n    last([3; N])\n"),
}


@pytest.mark.parametrize("name", _ids(FITS))
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_fill_count_may_be_a_constant_expression(tmp_path, compiler, name):
    assert _run(compiler, tmp_path, name, _main(PRELUDE + FITS[name], "    f()\n")) == 3


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_count_that_is_no_constant_is_refused_at_the_count(tmp_path, compiler):
    src = PRELUDE + "fn f(n: i64) -> i32\n    let b: [4]i64 = [0; ^n]\n    0\n"
    _assert_refused(compiler, tmp_path, "variable", _main(src, "    f(4)\n"),
                    "array length is not a constant integer expression")


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_folded_count_is_held_to_the_slot_length(tmp_path, compiler):
    src = PRELUDE + "fn f() -> i32\n    let b: [3]i64 = ^[0; N]\n    0\n"
    _assert_refused(compiler, tmp_path, "long", _main(src, "    0\n"), literal_length(4, "[3]i64"))
