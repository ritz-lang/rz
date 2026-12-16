"""An inline match arm takes an expression or a plain `=` (AGAST #6453).

A compound assignment (`+=`, `-=`, ...) or more than one statement goes in a
block arm (.claude/skills/ritz/syntax.md, match).  ritz0 refused
`0 => n += 1` at the `+=`; ritz1 and ritz1_bootstrap took it as a statement
arm and compiled it.  All three now refuse it at the operator, in one wording,
whatever the target: a local, an element or a field.
"""

import pytest

from test_ref_into_value import COMPILERS
from test_table_rows import assert_refusals, assert_runs

MESSAGE = "a compound assignment goes in a block arm: put it on its own line under the arm"

POINT = "struct P\n    f: i64\n\n"


def _program(arm, setup="    var n: i64 = 0\n", result="n"):
    return POINT + (
        "fn bump(k: i64) -> i64\n"
        f"{setup}"
        "    match k\n"
        f"        0 => {arm}\n"
        "        _ => pass\n"
        f"    {result}\n\n"
        "pub fn main() -> i32\n"
        "    if bump(0) == 1 then 0 else 1\n")


REFUSED = {
    "plus": (_program("n ^+= 1"), MESSAGE),
    "minus": (_program("n ^-= 1"), MESSAGE),
    "star": (_program("n ^*= 1"), MESSAGE),
    "slash": (_program("n ^/= 1"), MESSAGE),
    "plus_wrap": (_program("n ^+%= 1"), MESSAGE),
    "minus_wrap": (_program("n ^-%= 1"), MESSAGE),
    "star_wrap": (_program("n ^*%= 1"), MESSAGE),
    "index": (_program("a[0] ^+= 1", "    var a: [1]i64 = [0]\n", "a[0]"), MESSAGE),
    "field": (_program("p.f ^+= 1", "    var p = P { f: 0 }\n", "p.f"), MESSAGE),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_compound_assignment_as_an_inline_arm_is_refused(compiler, tmp_path):
    assert_refusals(compiler, tmp_path, REFUSED)


# Control: a plain `=` is an inline arm's one statement form.
ACCEPTED = {
    "plain_assign": (_program("n = n + 1"), 0),
}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_plain_assignment_as_an_inline_arm_runs(compiler, tmp_path):
    assert_runs(compiler, tmp_path, ACCEPTED)
