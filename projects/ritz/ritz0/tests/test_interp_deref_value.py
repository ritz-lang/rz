#!/usr/bin/env python3
"""`*x` on a value is refused inside a `{...}` placeholder too (AGAST #6718).

`*x` needs a pointer or a reference to follow (LANGUAGE_SPEC §13.3); a match
through `@E` binds a scalar payload as a copy ("Lending a Payload"), so `*uid`
on it has nothing to follow.  ritz1 refused that in a statement but let it
through in a placeholder, whose names it resolved but whose expression it
never judged; ritz0 refused it at 1:1, since a placeholder's own tokens were
numbered from the start of the placeholder's text.

Each row runs on ritz0, ritz1_bootstrap and ritz1, and all three must report
the same `line:col: message`, at the literal the placeholder is in, where
every other placeholder error is reported.
"""

import pytest

from test_ref_into_value import COMPILERS, _main
from test_table_rows import assert_refusals, assert_runs

pytestmark = pytest.mark.integration

NOT_A_POINTER = "`*x` needs `x` to be a pointer or a reference: this one is a value"

PAYLOAD = """\
import ritzlib.string
import ritzlib.fmt

enum RunUser
    Root
    Uid(u32)

fn f(user: @RunUser) -> i32
    match user
        Root => 0
        Uid(uid) =>
            var text: String = string_new()
            format_into(@&text, ^"{*uid}")
            1
"""

# A value of each kind the statement rule refuses: a sized scalar, a struct.
SCALAR = """\
fn f(n: i32) -> i32
    print(^"n={*n}\\n")
    0
"""

STRUCT = """\
struct S
    x: i32

fn f(s: S) -> i32
    eprint(^"x={(*s).x}\\n")
    0
"""

# Through a reference there is a value to read.
THROUGH = """\
fn f(p: @i32, q: @&i32) -> i32
    print("{*p} {*q}\\n")
    *p - 2
"""


def _refusal_rows():
    return {name: (_main(src, "    0\n"), NOT_A_POINTER)
            for name, src in (("payload_copy", PAYLOAD), ("scalar", SCALAR), ("struct", STRUCT))}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_deref_of_a_value_in_a_placeholder_is_refused_at_the_literal(tmp_path, compiler):
    assert_refusals(compiler, tmp_path, _refusal_rows())


@pytest.mark.parametrize("compiler", COMPILERS)
def test_deref_through_a_reference_in_a_placeholder_runs(tmp_path, compiler):
    entry = "    let n: i32 = 2\n    var m: i32 = 5\n    f(@n, @&m)\n"
    assert_runs(compiler, tmp_path, {"through": (_main(THROUGH, entry), 0)})
