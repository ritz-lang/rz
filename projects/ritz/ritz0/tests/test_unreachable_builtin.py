#!/usr/bin/env python3
"""`unreachable("why")` stops the program at a state that can't happen
(LANGUAGE_SPEC §19.2, AGAST #6288).

It writes `<file>:<line>:<col>: unreachable: <why>` to stderr and exits 1,
located at the call. It diverges like `return`: as a match or if arm it fits
any type, as a fn's tail it leaves no value gap, and a statement after it is
unreachable code. The message is optional and, as for `assert`, a `"..."`
literal.

Each row runs on ritz0, ritz1_bootstrap and ritz1, which must agree on the
exit status, the stderr and each refusal's `line:col: message`.
"""

import subprocess

import pytest

from test_ref_into_value import COMPILERS, _assert_refused, _compile, _link

pytestmark = pytest.mark.integration

# name: (source, exit status, stderr). `{B}` is the bool `main` passes in.
RUNS = {
    # A value match on an enum, the dead `_` arm of a dispatcher.
    "match_arm": ("""\
enum Family
    Text
    Tag
    Markup

fn text_only(f: Family) -> Option<i32>
    match f
        Family.Text => Some(7)
        _ => unreachable("not a text family")

pub fn main() -> i32
    let f = if {B} then Family.Text else Family.Tag
    match text_only(f)
        Some(n) => n
        None => 2
""", {True: (7, ""), False: (1, "main.ritz:9:14: unreachable: not a text family\n")}),
    # An if arm landing in a typed `let`.
    "if_arm": ("""\
pub fn main() -> i32
    let n: i32 = if {B} then 5 else unreachable("odd")
    n
""", {True: (5, ""), False: (1, "main.ritz:2:39: unreachable: odd\n")}),
    # An arm that stops adds no range: the other arm alone must fit the u8.
    "narrow_arm": ("""\
fn low_bits(b: bool, k: i64) -> u8
    let n: u8 = if b then (k & 7) else unreachable("b is set")
    n

pub fn main() -> i32
    low_bits({B}, 11) as i32
""", {True: (3, ""), False: (1, "main.ritz:2:40: unreachable: b is set\n")}),
    # The whole tail of a fn that declares a value: no value gap.
    "fn_tail": ("""\
fn never() -> i64
    unreachable()

pub fn main() -> i32
    if {B}
        return 3
    never() as i32
""", {True: (3, ""), False: (1, "main.ritz:2:5: unreachable\n")}),
    # An if/else tail whose arms both leave: no value gap after it.
    "if_else_tail": ("""\
fn pick(b: bool) -> i32
    if b
        return 6
    else
        unreachable("b is set")

pub fn main() -> i32
    pick({B})
""", {True: (6, ""), False: (1, "main.ritz:5:9: unreachable: b is set\n")}),
    # An if/else tail whose `else` stops: its phi takes the `then` value only.
    "if_value_tail": ("""\
fn pick(b: bool) -> i32
    if b
        6
    else
        unreachable("b is set")

pub fn main() -> i32
    pick({B})
""", {True: (6, ""), False: (1, "main.ritz:5:9: unreachable: b is set\n")}),
    # An if arm ending in a match whose arms all leave, one by stopping.
    "nested_match_tail": ("""\
fn pick(b: bool, c: bool) -> i32
    if b
        6
    else
        match c
            true => return 7
            false => unreachable("b or c is set")

pub fn main() -> i32
    pick({B}, false)
""", {True: (6, ""), False: (1, "main.ritz:7:22: unreachable: b or c is set\n")}),
    # A statement in a procedure, with an arm that diverges otherwise.
    "statement": ("""\
fn check(ok: bool)
    if not ok
        unreachable("check failed")

pub fn main() -> i32
    check({B})
    4
""", {True: (4, ""), False: (1, "main.ritz:3:9: unreachable: check failed\n")}),
}

# name: source with a `^` before what each compiler must name.
REFUSED = {
    "dead_after": ("""\
fn f() -> i32
    unreachable("gone")
    ^0

pub fn main() -> i32
    f()
""", "unreachable code"),
    "cstring_message": ("""\
pub fn main() -> i32
    if false
        unreachable(^c"gone")
    0
""", 'an unreachable message is a "..." literal: drop the `c`'),
    "message_not_literal": ("""\
pub fn main() -> i32
    let why = "gone"
    if false
        unreachable(^why)
    0
""", 'an unreachable message is a "..." literal'),
    "two_messages": ("""\
pub fn main() -> i32
    if false
        ^unreachable("a", "b")
    0
""", "unreachable takes at most one message"),
}


def _ids(table):
    return sorted(table)


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("reached", [True, False], ids=["reached", "passed"])
@pytest.mark.parametrize("name", _ids(RUNS))
def test_unreachable_runs(tmp_path, compiler, name, reached):
    template, outcomes = RUNS[name]
    src = template.replace("{B}", "false" if reached else "true")
    want_status, want_err = outcomes[not reached]
    comp, ll, work = _compile(compiler, tmp_path, name, src)
    out = comp.stdout + comp.stderr
    assert comp.returncode == 0 and ll.exists(), f"{compiler} refused {name}:\n{src}\n{out[-2000:]}"
    link, exe = _link(compiler, ll, work)
    assert link.returncode == 0, f"{compiler}: {name} would not link:\n{link.stderr[-2000:]}"
    run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    assert (run.returncode, run.stderr) == (want_status, want_err), f"{compiler}: {name}\n{src}"


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("name", _ids(REFUSED))
def test_unreachable_refused(tmp_path, compiler, name):
    marked, message = REFUSED[name]
    _assert_refused(compiler, tmp_path, name, marked, message)
