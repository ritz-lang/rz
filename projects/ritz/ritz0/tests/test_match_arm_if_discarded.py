#!/usr/bin/env python3
"""AGAST #6344: a statement match's arm that ends in an if/else is discarded.

ritz1 accepted, and ritz0 refused with "cannot use bool as an integer",

    fn step(a: Act, t: bool)
        match a
            Act.Go =>
                if t
                    note()
                else
                    check()
            Act.Stop => pass

where `note()` is a unit call and `check()` returns a bool.  The last line
of a statement match arm, and of a statement `if` branch, is discarded
(LANGUAGE_SPEC §6, LARB R69), so the arms needn't agree on a type and all
three compilers accept it.  ritz0 emitted an indented arm's tail `if` as a
value, merging the unit call's dummy i32 with the bool; and a procedure's
tail match was emitted as a value as well.

Each program exits 0 only if every arm ran its side effect: `note` adds 1,
`check` 10, `main` takes away what they should have added.
"""

import pytest
from test_ref_into_value import COMPILERS
from test_table_rows import assert_runs

pytestmark = pytest.mark.integration

PRELUDE = """\
enum Act
    Go
    Stop

fn note(out: @&i32)
    *out = *out + 1

fn check(out: @&i32) -> bool
    *out = *out + 10
    true

"""

# The match, indented by `{ind}`, whose Go arm ends in the if/else.
MATCH = """\
{ind}match a
{ind}    Act.Go =>
{ind}        if t
{ind}            note(out)
{ind}        else
{ind}            check(out)
{ind}    Act.Stop => pass
"""


def _match(ind: str) -> str:
    return MATCH.format(ind=ind)


BODIES = {
    # The ticket's repro: the match is a procedure's tail.
    "tail": "fn step(a: Act, t: bool, out: @&i32)\n" + _match("    "),
    "void_tail": "fn step(a: Act, t: bool, out: @&i32) -> void\n" + _match("    "),
    # A statement with more after it.
    "mid": ("fn step(a: Act, t: bool, out: @&i32)\n" + _match("    ")
            + "    *out = *out + 100\n"),
    # A statement in a fn that returns a value.
    "valued": ("fn step(a: Act, t: bool, out: @&i32) -> i32\n" + _match("    ")
               + "    7\n"),
    # A loop body's tail, discarded too.
    "loop": ("fn step(a: Act, t: bool, out: @&i32)\n    var k: i32 = 0\n"
             "    while k < 1\n        k = k + 1\n" + _match("        ")),
    # The arm's tail is itself a statement match ending in the if/else.
    "nested": ("fn step(a: Act, t: bool, out: @&i32)\n    match a\n"
               "        Act.Stop => pass\n        _ =>\n" + _match("            ")),
    # The statement-position variant: the same if/else, no match around it.
    "statement_if": """\
fn step(a: Act, t: bool, out: @&i32)
    if t
        note(out)
    else
        check(out)
""",
}

# Go with t (note), Go without (check), Stop (nothing): 11, plus 100 for each
# of the three calls in `mid`.  `statement_if` reads only `t`: 12.
MAIN = """
pub fn main() -> i32
    var n: i32 = 0
    step(Act.Go, true, @&n)
    step(Act.Go, false, @&n)
    step(Act.Stop, true, @&n)
    n - {want}
"""

WANT = {"mid": 311, "statement_if": 12}

ROWS = {
    row: (PRELUDE + body + MAIN.format(want=WANT.get(row, 11)), 0)
    for row, body in BODIES.items()
}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_statement_match_arms_if_else_is_discarded(compiler, tmp_path):
    assert_runs(compiler, tmp_path, ROWS)
