#!/usr/bin/env python3
"""A match whose value nothing reads has no value, so its arms needn't agree
(AGAST #4928).

rzsh's `on_history_down` ended a fn with no return type in a match whose
arms were a `Result<(), Errno>` call and an `i64` one. ritz0 ran it; ritz1
built a phi over the arms anyway, typed by the first (`phi %Result$unit_Errno
[ %.11 ... ]` over an i64), which clang refused. The value of a match that is
a statement (one not last in its block) or the tail of a fn with no return
type is read by nothing: ritz1 now joins its arms with no phi, as it does
for a void-call arm (AGAST #1654). So is the last statement of a loop's
body: ssh's event loop ended a `for`/`loop` body in such a match.

AGAST #5479: a match ending a construct that is itself discarded has no
value either -- an arm of a statement `if`, or a block arm of a discarded
match. So is a statement before a block arm's detached value tail, whose
`next` the detach cut: with the tail gone it read as a value tail. ritz1
joined those arms (a `phi %P [ i64 ... ]`); ritz0 already did not.

AGAST #5497: the same holds for an inline `if` expression whose value
nothing reads -- a match arm's body, a loop body's last statement, a
statement, the tail of a fn with no return type.

An arm that assigns has no value either (AGAST #5493): ritz0 joined the
assigned values, refusing a bool beside an integer. Nor do a statement
match's arms of a bool and an integer join: ritz0 took both for integers.

Every row runs on ritz0, ritz1_bootstrap and ritz1.
"""

import os
import subprocess
from pathlib import Path

import pytest

import fast_link

from ritz0_inproc import run_ritz0

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BUILD = RITZ_ROOT / "ritz1" / "build"
RITZ_START = RITZ_ROOT / "runtime" / "ritz_start.x86_64.o"
COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

PRELUDE = (
    "struct P\n    a: i64\n    b: i64\n"
    "var g: i64 = 0\n"
    "fn pair() -> P\n    g = g + 1\n    P { a: 1, b: 2 }\n"
    "fn num() -> i64\n    g = g + 10\n    3\n"
)

# name -> (source, exit code)
ROWS = {
    # The tail of a fn with no return type.
    "void_fn_tail": (
        PRELUDE
        + "fn f(c: i32)\n    match c\n        0 => pair()\n        _ => num()\n"
        "fn main() -> i32\n    f(0)\n    f(1)\n    g as i32\n", 11),
    # ...of a method with none.
    "void_method_tail": (
        PRELUDE
        + "struct S\n    k: i32\n"
        "impl S\n    fn f(self: @S)\n        match self.k\n"
        "            0 => pair()\n            _ => num()\n"
        "fn main() -> i32\n    let s: S = S { k: 0 }\n    s.f()\n"
        "    let t: S = S { k: 1 }\n    t.f()\n    g as i32\n", 11),
    # A match statement with a statement after it, in a fn with a value.
    "statement_before_tail": (
        PRELUDE
        + "fn f(c: i32) -> i32\n    match c\n        0 => pair()\n        _ => num()\n"
        "    7\n"
        "fn main() -> i32\n    f(0) + f(1) + g as i32\n", 25),
    # The last statement of a `for` body, in a fn with a value.
    "for_body_tail": (
        PRELUDE
        + "fn main() -> i32\n    for c in 0..2\n        match c\n"
        "            0 => pair()\n            _ => num()\n    g as i32\n", 11),
    # ...of a `while` body.
    "while_body_tail": (
        PRELUDE
        + "fn main() -> i32\n    var c: i32 = 0\n    while c < 2\n        c += 1\n"
        "        match c\n            1 => pair()\n            _ => num()\n    g as i32\n", 11),
    # AGAST #5479: the last statement of a discarded statement `if`'s arm.
    "if_arm_tail": (
        PRELUDE
        + "fn f(c: i32) -> i32\n    if c > 0\n        match c\n"
        "            0 => pair()\n            _ => num()\n    7\n"
        "fn main() -> i32\n    f(0) + f(1) + g as i32\n", 24),
    # ...of a block arm of a match whose own value nothing reads.
    "discarded_match_arm_tail": (
        PRELUDE
        + "fn f(c: i32) -> i32\n    match c\n        0 =>\n            match c\n"
        "                0 => pair()\n                _ => num()\n        _ => pass\n    7\n"
        "fn main() -> i32\n    f(0) + f(1) + g as i32\n", 15),
    # A block arm's leading statement, before the value its detached tail
    # gives: its own value is unread even when the match's is used.
    "arm_block_before_tail_if": (
        PRELUDE
        + "fn f(c: i32, d: bool) -> i64\n    match c\n        0 =>\n"
        "            if d\n                pair()\n            else\n                num()\n"
        "            num()\n        _ => 5\n"
        "fn main() -> i32\n    f(0, true) as i32 + g as i32\n", 14),
    "arm_block_before_tail_match": (
        PRELUDE
        + "fn f(c: i32, d: i32) -> i64\n    match c\n        0 =>\n"
        "            match d\n                0 => pair()\n                _ => num()\n"
        "            num()\n        _ => 5\n"
        "fn main() -> i32\n    f(0, 0) as i32 + g as i32\n", 14),
    # AGAST #5497: an inline `if` expression whose value nothing reads
    # joins its arms with no phi either -- as a match arm's body...
    "if_expr_match_arm": (
        PRELUDE
        + "fn f(c: i32, d: bool) -> i32\n    match c\n"
        "        0 => if d then pair() else num()\n        _ => pass\n    7\n"
        "fn main() -> i32\n    f(0, true) + f(0, false) + f(1, true) + g as i32\n", 32),
    # ...as the last statement of a loop's body...
    "if_expr_for_body_tail": (
        PRELUDE
        + "fn main() -> i32\n    for c in 0..2\n"
        "        if c > 0 then pair() else num()\n    g as i32\n", 11),
    # ...as a statement before a fn's tail...
    "if_expr_statement": (
        PRELUDE
        + "fn f(d: bool) -> i32\n    if d then pair() else num()\n    7\n"
        "fn main() -> i32\n    f(true) + f(false) + g as i32\n", 25),
    # ...and as the tail of a fn with no return type.
    "if_expr_void_fn_tail": (
        PRELUDE
        + "fn f(d: bool)\n    if d then pair() else num()\n"
        "fn main() -> i32\n    f(true)\n    f(false)\n    g as i32\n", 11),
    # An arm of a match ending a statement `if`'s arm, or a loop's body.
    "if_expr_arm_of_if_arm_tail": (
        PRELUDE
        + "fn f(c: i32, d: bool) -> i32\n    if c >= 0\n        match c\n"
        "            0 => if d then pair() else num()\n            _ => pass\n    7\n"
        "fn main() -> i32\n    f(0, true) + f(0, false) + f(1, true) + g as i32\n", 32),
    "if_expr_arm_of_loop_tail": (
        PRELUDE
        + "fn main() -> i32\n    for c in 0..2\n        match c\n"
        "            0 => if c > 0 then pair() else num()\n            _ => pass\n"
        "    g as i32\n", 10),
    # AGAST #5493: arms that assign, an integer field beside a bool one
    # (rdb's DWARF line machine). An assignment is a statement: the arm has
    # no value, as a `pass` arm has none. ritz0 merged the assigned values.
    "assignment_arms": (
        "struct M\n    n: i64\n    flag: bool\n"
        "fn f(m: @&M, c: i32) -> i32\n    match c\n        0 => m.n = 7\n"
        "        _ => m.flag = not m.flag\n    0\n"
        "fn main() -> i32\n    var m = M { n: 0, flag: false }\n    f(@&m, 0)\n"
        "    f(@&m, 1)\n    if m.flag\n        return m.n as i32\n    1\n", 7),
    # ...and arms that call, a bool fn beside an integer one (rdb's
    # `describe`: `format_into` beside `push_str`). ritz0 took bool and i64
    # for integers it could join, then refused the bool.
    "bool_call_beside_int_call": (
        PRELUDE
        + "fn yes() -> bool\n    g = g + 100\n    true\n"
        "fn f(c: i32) -> i32\n    match c\n        0 => num()\n        _ => yes()\n    7\n"
        "fn main() -> i32\n    f(0) + f(1) + g as i32\n", 124),
}


def _compile(request, compiler, tmp_path, source):
    src = tmp_path / "unit.ritz"
    src.write_text(source)
    ll = tmp_path / "unit.ll"
    env = dict(os.environ, RITZ_PATH=f"{RITZ_ROOT}:{tmp_path}")
    if compiler == "ritz0":
        proc = run_ritz0([str(src), "-o", str(ll)], cwd=tmp_path, env=env, timeout=300)
    else:
        request.getfixturevalue("ritz1_bin")
        binary = RITZ1_BUILD / compiler
        # Never skip (#1327): the gate builds both ritz1 binaries before pytest.
        assert binary.exists(), f"{binary} missing; run `make -C ritz1 bootstrap`"
        proc = subprocess.run([str(binary), str(src), "-o", str(ll)], cwd=tmp_path, env=env,
                              capture_output=True, text=True, timeout=300)
    return proc, ll


# ROWS are table rows of one test per compiler (the suite's case cap,
# docs/TESTING.md): every row runs, and each failing row is named.
@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_discarded_match_needs_no_common_arm_type(request, tmp_path, compiler):
    failed = []
    for name in sorted(ROWS):
        source, code = ROWS[name]
        work = tmp_path / name
        work.mkdir()
        proc, ll = _compile(request, compiler, work, source)
        if proc.returncode != 0:
            failed.append(f"{name}: refused:\n{(proc.stdout + proc.stderr)[-800:]}")
            continue
        exe = work / "unit"
        link = ["clang", "-w", str(ll), "-o", str(exe), "-nostdlib"]
        if compiler != "ritz0":
            link.insert(3, str(RITZ_START))
        linked = fast_link.clang(link, capture_output=True, text=True)
        if linked.returncode != 0:
            failed.append(f"{name}: clang refused:\n{linked.stderr[-800:]}")
            continue
        got = subprocess.run([str(exe)], timeout=60).returncode
        if got != code:
            failed.append(f"{name}: exit {got}, want {code}")
    assert failed == [], f"{compiler}:\n" + "\n".join(failed)
