"""When a future drops what it holds (LANGUAGE_SPEC §16.5).

A local that lives in a future is dropped when the same code without its
`await`s would drop it: at each exit of its block, unless it has been moved
out.  Whether it has is known only as the code runs (it is moved on one
branch, assigned again, handed to a call beside an operand that then leaves
through `?`), so the rows drive each path and count the drops of a `Tracked`:
one for each value, on every path.  ritz0 only.
"""

from __future__ import annotations

import os
import re
import subprocess

import pytest

import fast_link
from ritz0_inproc import run_ritz0
from test_imported_async_fn import RITZ_ROOT
from test_table_rows import assert_refusals, assert_runs

pytestmark = pytest.mark.integration

# `tick` is a poll source, Pending every other call.  `check` compares a
# case's answer and the drops run by the time it returned.
PRELUDE = """\
var g_drops: i32 = 0
var g_n: i32 = 0

struct Tracked
    id: i32

impl Drop for Tracked
    fn drop(self: @&Tracked)
        g_drops += 1

enum Fault
    Other
    Held(Tracked)

fn tick() -> Option<i32>
    g_n = g_n + 1
    if g_n % 2 != 0
        return None
    Some(1)

async fn make() -> Tracked
    let t: i32 = await tick()
    Tracked { id: t }

async fn fallible(fail: bool) -> Result<Tracked, Tracked>
    let t: i32 = await tick()
    if fail
        return Err(Tracked { id: 7 })
    Ok(Tracked { id: t })

fn consume(t: Tracked) -> i32
    t.id

fn check(got: i32, want: i32, drops: i32, code: i32) -> i32
    if got != want
        return code
    if g_drops != drops
        return code + 1
    g_drops = 0
    0

"""

LOCALS = {
    # What an arm of a `match` on an awaited value binds and does not move:
    # in a match kept whole, and in one lowered to states (its arm awaits).
    "bound_by_a_match_arm_and_not_moved": (PRELUDE + """\
# The arm binds `e` and leaves without moving it.
async fn arm_returns(fail: bool) -> Result<i32, Fault>
    match await fallible(fail)
        Ok(t) => Ok(consume(t))
        Err(e) => return Err(Fault.Other)

# The same, with an await in the arm: the match is lowered to states.
async fn awaiting_arm_returns(fail: bool) -> Result<i32, Fault>
    match await fallible(fail)
        Ok(t) =>
            let n: i32 = await tick()
            Ok(consume(t) + n)
        Err(e) =>
            let n: i32 = await tick()
            return Err(Fault.Other)

# An awaiting arm that binds and falls out of the match without moving.
async fn awaiting_arm_keeps(fail: bool) -> i32
    var seen: i32 = 0
    match await fallible(fail)
        Ok(t) =>
            seen = await tick()
        Err(e) =>
            seen = e.id + await tick()
    g_drops * 10 + seen

fn code_of(r: Result<i32, Fault>) -> i32
    match r
        Ok(v) => v
        Err(_) => 50

async fn run() -> i32
    var bad: i32 = check(code_of(await arm_returns(true)), 50, 1, 10)
    if bad != 0
        return bad
    bad = check(code_of(await arm_returns(false)), 1, 1, 20)
    if bad != 0
        return bad
    bad = check(code_of(await awaiting_arm_returns(true)), 50, 1, 30)
    if bad != 0
        return bad
    bad = check(code_of(await awaiting_arm_returns(false)), 2, 1, 40)
    if bad != 0
        return bad
    bad = check(await awaiting_arm_keeps(true), 18, 1, 60)
    if bad != 0
        return bad
    check(await awaiting_arm_keeps(false), 11, 1, 70)

pub fn main() -> i32
    await run()
""", 0),
    "moved_on_one_branch_only": (PRELUDE + """\
# Moved on one branch only: dropped at the end on the other.
async fn one_branch(take: bool) -> i32
    let g: Tracked = await make()
    var got: i32 = 0
    if take
        got = consume(g)
    let n: i32 = await tick()
    g_drops * 10 + got + n

# Moved in one arm of a match.
async fn one_arm(which: i32) -> i32
    let g: Tracked = await make()
    var got: i32 = 0
    match which
        0 =>
            got = consume(g)
        _ =>
            got = 5
    let n: i32 = await tick()
    g_drops * 10 + got + n

# Moved on one branch, then an early return on the other.
async fn branch_then_return(take: bool) -> i32
    let g: Tracked = await make()
    if take
        return consume(g) + await tick()
    let n: i32 = await tick()
    n + 4

async fn run() -> i32
    var bad: i32 = check(await one_branch(true), 12, 1, 10)
    if bad != 0
        return bad
    bad = check(await one_branch(false), 1, 1, 20)
    if bad != 0
        return bad
    bad = check(await one_arm(0), 12, 1, 30)
    if bad != 0
        return bad
    bad = check(await one_arm(1), 6, 1, 40)
    if bad != 0
        return bad
    bad = check(await branch_then_return(true), 2, 1, 50)
    if bad != 0
        return bad
    check(await branch_then_return(false), 5, 1, 60)

pub fn main() -> i32
    await run()
""", 0),
    "assigned_again": (PRELUDE + """\
# Assigned again: the old value is dropped at the assignment.
async fn reassigned() -> i32
    var g: Tracked = await make()
    let n: i32 = await tick()
    g = await make()
    let m: i32 = await tick()
    g_drops * 10 + g.id + n + m

# Assigned from a plain value, with no await in the statement.
async fn reassigned_plainly() -> i32
    var g: Tracked = await make()
    g = Tracked { id: 5 }
    let n: i32 = await tick()
    g_drops * 10 + g.id + n

# Moved out and filled again on each pass of a loop.
async fn refilled() -> i32
    var g: Tracked = await make()
    var sum: i32 = 0
    var i: i32 = 0
    while i < 3
        sum += consume(g)
        g = await make()
        i += 1
    g_drops * 10 + sum

# Declared without a value, written on one branch only.
async fn written_later(write: bool) -> i32
    var g: Tracked
    let n: i32 = await tick()
    if write
        g = await make()
    let m: i32 = await tick()
    g_drops * 10 + n + m

async fn run() -> i32
    var bad: i32 = check(await reassigned(), 13, 2, 10)
    if bad != 0
        return bad
    bad = check(await reassigned_plainly(), 16, 2, 20)
    if bad != 0
        return bad
    bad = check(await refilled(), 33, 4, 30)
    if bad != 0
        return bad
    bad = check(await written_later(true), 2, 1, 40)
    if bad != 0
        return bad
    check(await written_later(false), 2, 0, 50)

pub fn main() -> i32
    await run()
""", 0),
    # A local of a block that holds no `await`, a loop body's, and one a
    # short-circuit operand moves only when it runs.
    "declared_in_a_block_of_its_own": (PRELUDE + """\
# Declared in an arm that does not await, of a match kept whole.
async fn in_a_plain_arm(which: i32) -> i32
    var got: i32 = 0
    match which
        0 =>
            let g: Tracked = Tracked { id: 3 }
            got = g.id
        _ =>
            got = 5
    let n: i32 = await tick()
    g_drops * 10 + got + n

# Declared in a `for` body that does not await.
async fn in_a_for_body() -> i32
    var got: i32 = 0
    for i in 0..3
        let g: Tracked = Tracked { id: i as i32 }
        got += g.id
    let n: i32 = await tick()
    g_drops * 10 + got + n

# Declared in a loop body that awaits: one per pass.
async fn in_an_awaiting_loop() -> i32
    var got: i32 = 0
    var i: i32 = 0
    while i < 3
        let g: Tracked = await make()
        if i == 1
            got += consume(g)
        i += await tick()
    g_drops * 10 + got

# A short-circuit operand moves it only when it runs.
async fn short_circuit(run: bool) -> i32
    let g: Tracked = await make()
    let n: i32 = await tick()
    let hit: bool = run && consume(g) > 0
    let m: i32 = await tick()
    g_drops * 10 + n + m

async fn run() -> i32
    var bad: i32 = check(await in_a_plain_arm(0), 14, 1, 10)
    if bad != 0
        return bad
    bad = check(await in_a_for_body(), 34, 3, 20)
    if bad != 0
        return bad
    bad = check(await in_an_awaiting_loop(), 31, 3, 30)
    if bad != 0
        return bad
    bad = check(await short_circuit(true), 12, 1, 40)
    if bad != 0
        return bad
    check(await short_circuit(false), 2, 1, 50)

pub fn main() -> i32
    await run()
""", 0),
    # A local a `match` takes by value is the match's from there; and bodies
    # the checker sees only as instances, or that hold no `await`.
    "matched_by_value_generic_and_without_an_await": (PRELUDE + """\
# A local matched by value: the arm taken moves what it binds, or does not.
async fn matched_local(fail: bool) -> i32
    let r: Result<Tracked, Tracked> = await fallible(fail)
    let n: i32 = await tick()
    var got: i32 = 0
    match r
        Ok(t) =>
            got = consume(t)
        Err(e) =>
            got = e.id
    g_drops * 10 + got + n

# The same with an arm that awaits.
async fn matched_local_awaiting(fail: bool) -> i32
    let r: Result<Tracked, Tracked> = await fallible(fail)
    var got: i32 = 0
    match r
        Ok(t) =>
            got = consume(t) + await tick()
        Err(e) =>
            got = e.id + await tick()
    g_drops * 10 + got

async fn hand<T>(t: T) -> T
    let n: i32 = await tick()
    t

async fn keep<T>(t: T) -> i32
    let n: i32 = await tick()
    g_drops * 10 + n

async fn no_await(t: Tracked) -> i32
    t.id

async fn no_await_moves(t: Tracked) -> i32
    consume(t)

async fn generic_rows() -> i32
    let back: Tracked = await hand<Tracked>(Tracked { id: 4 })
    if g_drops != 0
        return 1
    let n: i32 = await keep<Tracked>(back)
    if n != 1 or g_drops != 1
        return 2
    g_drops = 0
    let a: i32 = await no_await(Tracked { id: 5 })
    if a != 5 or g_drops != 1
        return 3
    g_drops = 0
    let b: i32 = await no_await_moves(Tracked { id: 6 })
    if b != 6 or g_drops != 1
        return 4
    g_drops = 0
    0

async fn run() -> i32
    var bad: i32 = check(await matched_local(false), 12, 1, 10)
    if bad != 0
        return bad
    bad = check(await matched_local(true), 18, 1, 20)
    if bad != 0
        return bad
    bad = check(await matched_local_awaiting(false), 12, 1, 30)
    if bad != 0
        return bad
    bad = check(await matched_local_awaiting(true), 18, 1, 40)
    if bad != 0
        return bad
    let g: i32 = await generic_rows()
    if g != 0
        return 60 + g
    0

pub fn main() -> i32
    await run()
""", 0),
    "left_by_try_past_a_defer_and_by_a_loop_jump": (PRELUDE + """\
# `?` leaves with locals live.
async fn try_after(fail: bool) -> Result<i32, Tracked>
    let g: Tracked = await make()
    let v: Tracked = (await fallible(fail))?
    let n: i32 = await tick()
    Ok(consume(v) + g.id + n)

fn settle(r: Result<i32, Tracked>) -> i32
    match r
        Ok(v) => v
        Err(e) => 40 + e.id

# A `defer` reads a local that the exits then drop; one exit moves another.
async fn with_defer(early: bool) -> i32
    let a: Tracked = await make()
    let b: Tracked = await make()
    defer g_n = g_n + a.id - a.id
    if early
        return consume(b) + g_drops * 10
    let n: i32 = await tick()
    n + g_drops * 10

# `break` and `continue` out of an arm that binds, in a loop that awaits.
async fn loop_arms() -> i32
    var i: i32 = 0
    var got: i32 = 0
    while i < 4
        i += 1
        match await fallible(i == 2)
            Ok(t) =>
                if i == 3
                    got += consume(t)
                    continue
                got += await tick()
            Err(e) =>
                got += 100
                if i == 2
                    continue
                break
    got + g_drops * 1000

async fn run() -> i32
    var bad: i32 = check(settle(await try_after(false)), 3, 2, 10)
    if bad != 0
        return bad
    bad = check(settle(await try_after(true)), 47, 2, 20)
    if bad != 0
        return bad
    bad = check(await with_defer(true), 11, 2, 30)
    if bad != 0
        return bad
    bad = check(await with_defer(false), 1, 2, 40)
    if bad != 0
        return bad
    check(await loop_arms(), 4103, 4, 50)

pub fn main() -> i32
    await run()
""", 0),
    "declared_in_a_branch_of_a_value": (PRELUDE + """\
# Declared in a branch of an `if` used as a value, which holds no `await`.
async fn in_a_value_if(big: bool) -> i32
    let got: i32 = if big
        let g: Tracked = Tracked { id: 3 }
        g.id
    else
        5
    let n: i32 = await tick()
    g_drops * 10 + got + n

# Declared in an arm of a `match` used as a value.
async fn in_a_value_match(which: i32) -> i32
    var got: i32 = 0
    got = match which
        0 =>
            let h: Tracked = Tracked { id: 3 }
            h.id
        _ => 5
    let n: i32 = await tick()
    g_drops * 10 + got + n

# Declared in the body of a `for` that awaits: one per pass.
async fn in_an_awaiting_for() -> i32
    var got: i32 = 0
    for i in 0..3
        let k: Tracked = await make()
        if i == 1
            got += consume(k)
    g_drops * 10 + got

async fn run() -> i32
    var bad: i32 = check(await in_a_value_if(true), 14, 1, 10)
    if bad != 0
        return bad
    bad = check(await in_a_value_if(false), 6, 0, 20)
    if bad != 0
        return bad
    bad = check(await in_a_value_match(0), 14, 1, 30)
    if bad != 0
        return bad
    check(await in_an_awaiting_for(), 31, 3, 40)

pub fn main() -> i32
    await run()
""", 0),
    # A statement that leaves from inside itself, through a `?`: a local
    # handed to a call that is not complete yet is still the fn's (§13.6),
    # and so is one the statement moves only later.
    "handed_on_beside_an_operand_that_exits": (PRELUDE + """\
fn take_first(t: Tracked, n: i32) -> i32
    t.id + n

fn take_second(n: i32, t: Tracked) -> i32
    t.id + n

async fn count(fail: bool) -> Result<i32, i32>
    let t: i32 = await tick()
    if fail
        return Err(9)
    Ok(t)

fn sync_count(fail: bool) -> Result<i32, i32>
    if fail
        return Err(9)
    Ok(1)

# A local the future holds, beside an operand that exits through `?`.
async fn local_then_exit(fail: bool) -> Result<i32, i32>
    let g: Tracked = await make()
    let n: i32 = await tick()
    Ok(take_first(g, (await count(fail))?))

async fn exit_then_local(fail: bool) -> Result<i32, i32>
    let g: Tracked = await make()
    let n: i32 = await tick()
    Ok(take_second((await count(fail))?, g))

# The same with a `?` that awaits nothing.
async fn local_then_sync_exit(fail: bool) -> Result<i32, i32>
    let g: Tracked = await make()
    let n: i32 = await tick()
    Ok(take_first(g, sync_count(fail)?))

# An awaited value, and a call's, beside an operand that exits.
async fn awaited_then_exit(fail: bool) -> Result<i32, i32>
    Ok(take_first(await make(), (await count(fail))?))

async fn temporary_then_exit(fail: bool) -> Result<i32, i32>
    let n: i32 = await tick()
    Ok(take_first(Tracked { id: 4 }, (await count(fail))?))

# The answer, and one drop, whichever way the fn was left.
fn once(r: Result<i32, i32>, fail: bool, want: i32, code: i32) -> i32
    let got: i32 = match r
        Ok(v) => v
        Err(e) => 40 + e
    if fail and got != 49
        return code
    if not fail and got != want
        return code + 1
    if g_drops != 1
        return code + 2 + g_drops
    g_drops = 0
    0

async fn run() -> i32
    var bad: i32 = 0
    var i: i32 = 0
    while i < 2 and bad == 0
        let fail: bool = i == 1
        bad = once(await local_then_exit(fail), fail, 2, 10 + 100 * i)
        if bad == 0
            bad = once(await exit_then_local(fail), fail, 2, 20 + 100 * i)
        if bad == 0
            bad = once(await local_then_sync_exit(fail), fail, 2, 30 + 100 * i)
        if bad == 0
            bad = once(await awaited_then_exit(fail), fail, 2, 40 + 100 * i)
        if bad == 0
            bad = once(await temporary_then_exit(fail), fail, 5, 50 + 100 * i)
        i += 1
    bad

pub fn main() -> i32
    await run()
""", 0),
    "moved_after_an_exit_in_the_same_statement": (PRELUDE + """\
fn sync_idx(fail: bool) -> Result<i64, i32>
    if fail
        return Err(9)
    Ok(0)

fn settle(r: Result<i32, i32>) -> i32
    match r
        Ok(v) => v
        Err(e) => 40 + e

# An exit in an assignment's target, a move in its value.
async fn target_exit(fail: bool) -> Result<i32, i32>
    let g: Tracked = await make()
    var slots: [2]i32 = [0, 0]
    let n: i32 = await tick()
    slots[sync_idx(fail)?] = consume(g)
    Ok(slots[0])

# An exit on the left of `+`, a move on its right.
async fn left_exit(fail: bool) -> Result<i32, i32>
    let g: Tracked = await make()
    let n: i32 = await tick()
    let i: i64 = sync_idx(fail)? + consume(g) as i64
    Ok(i as i32)

async fn run() -> i32
    let a: i32 = settle(await target_exit(true))
    let da: i32 = g_drops
    g_drops = 0
    let b: i32 = settle(await target_exit(false))
    let db: i32 = g_drops
    g_drops = 0
    let c: i32 = settle(await left_exit(true))
    let dc: i32 = g_drops
    g_drops = 0
    let d: i32 = settle(await left_exit(false))
    let dd: i32 = g_drops
    if a != 49 or b != 1 or c != 49 or d != 1
        return 99
    if da != 1 or db != 1 or dc != 1 or dd != 1
        return da * 64 + db * 16 + dc * 4 + dd
    0

pub fn main() -> i32
    await run()
""", 0),
    "handed_to_an_awaited_call_or_a_literal_beside_an_exit": (PRELUDE + """\
struct Conn
    sent: i32

impl Conn
    async fn send(self: @&Conn, t: Tracked, n: i32) -> i32
        let k: i32 = await tick()
        self.sent += 1
        t.id + n + k

async fn send_fn(t: Tracked, n: i32) -> i32
    let k: i32 = await tick()
    t.id + n + k

fn sync_count(fail: bool) -> Result<i32, i32>
    if fail
        return Err(9)
    Ok(1)

# The call that takes the local is itself awaited.
async fn method_taker(c: @&Conn, fail: bool) -> Result<i32, i32>
    let g: Tracked = await make()
    let n: i32 = await tick()
    Ok(await c.send(g, sync_count(fail)?))

async fn fn_taker(fail: bool) -> Result<i32, i32>
    let g: Tracked = await make()
    let n: i32 = await tick()
    Ok(await send_fn(g, sync_count(fail)?))

# A variant and a struct literal take it.
struct Held
    t: Tracked
    n: i32

async fn literal_taker(fail: bool) -> Result<i32, i32>
    let g: Tracked = await make()
    let n: i32 = await tick()
    let h: Held = Held { t: g, n: sync_count(fail)? }
    Ok(h.n + h.t.id)

# The answer, and one drop, whichever way the fn was left.
fn once(r: Result<i32, i32>, fail: bool, want: i32, code: i32) -> i32
    let got: i32 = match r
        Ok(v) => v
        Err(e) => 40 + e
    if fail and got != 49
        return code
    if not fail and got != want
        return code + 1
    if g_drops != 1
        return code + 2 + g_drops
    g_drops = 0
    0

async fn run() -> i32
    var c: Conn = Conn { sent: 0 }
    var bad: i32 = 0
    var i: i32 = 0
    while i < 2 and bad == 0
        let fail: bool = i == 1
        bad = once(await method_taker(@&c, fail), fail, 3, 10 + 100 * i)
        if bad == 0
            bad = once(await fn_taker(fail), fail, 3, 20 + 100 * i)
        if bad == 0
            bad = once(await literal_taker(fail), fail, 2, 30 + 100 * i)
        i += 1
    bad

pub fn main() -> i32
    await run()
""", 0),
    "what_a_try_gives_is_held_or_a_temporary": (PRELUDE + """\
fn take_first(t: Tracked, n: i32) -> i32
    t.id + n

fn count(fail: bool) -> Result<i32, i32>
    if fail
        return Err(9)
    Ok(1)

fn made(fail: bool) -> Result<Tracked, i32>
    if fail
        return Err(8)
    Ok(Tracked { id: 1 })

# What a `?` gives, handed on beside another `?`; and given to nobody.
async fn tried_then_exit(fail: bool) -> Result<i32, i32>
    let n: i32 = await tick()
    Ok(take_first(made(false)?, count(fail)?))

async fn tried_and_dropped(fail: bool) -> Result<i32, i32>
    let n: i32 = await tick()
    made(fail)?
    Ok(2)

async fn awaitless_tried_then_exit(fail: bool) -> Result<i32, i32>
    Ok(take_first(made(false)?, count(fail)?))

fn plain_tried_then_exit(fail: bool) -> Result<i32, i32>
    Ok(take_first(made(false)?, count(fail)?))

# The answer, and one drop, whichever way the fn was left.
fn once(r: Result<i32, i32>, fail: bool, want: i32, code: i32) -> i32
    let got: i32 = match r
        Ok(v) => v
        Err(e) => 40 + e
    if fail and got != 49
        return code
    if not fail and got != want
        return code + 1
    if g_drops != 1
        return code + 2 + g_drops
    g_drops = 0
    0

async fn run() -> i32
    var bad: i32 = 0
    var i: i32 = 0
    while i < 2 and bad == 0
        let fail: bool = i == 1
        bad = once(await tried_then_exit(fail), fail, 2, 10 + 100 * i)
        if bad == 0
            bad = once(await awaitless_tried_then_exit(fail), fail, 2, 20 + 100 * i)
        if bad == 0
            bad = once(plain_tried_then_exit(fail), fail, 2, 30 + 100 * i)
        i += 1
    # Given to nobody: dropped where its statement ends.
    if settled(await tried_and_dropped(false)) != 2 or g_drops != 1
        return 40
    g_drops = 0
    if settled(await tried_and_dropped(true)) != 48 or g_drops != 0
        return 41
    bad

fn settled(r: Result<i32, i32>) -> i32
    match r
        Ok(v) => v
        Err(e) => 40 + e

pub fn main() -> i32
    await run()
""", 0),
    "a_try_in_an_operand_runs_the_defers": (PRELUDE + """\
fn count(fail: bool) -> Result<i32, i32>
    if fail
        return Err(9)
    Ok(1)

async fn acount(fail: bool) -> Result<i32, i32>
    let t: i32 = await tick()
    if fail
        return Err(9)
    Ok(t)

fn wrap(n: i32) -> i32
    n + 1

fn take_first(t: Tracked, n: i32) -> i32
    t.id + n

var g_deferred: i32 = 0

# A `?` inside an operand, under a defer: the defer runs on that exit too.
async fn deferred(fail: bool) -> Result<i32, i32>
    let n: i32 = await tick()
    defer g_deferred += 1
    let m: i32 = wrap(count(fail)?)
    Ok(n + m)

async fn deferred_awaiting(fail: bool) -> Result<i32, i32>
    let g: Tracked = await make()
    defer g_deferred += 10
    let m: i32 = take_first(g, (await acount(fail))?)
    Ok(m + 1)

fn settle(r: Result<i32, i32>) -> i32
    match r
        Ok(v) => v
        Err(e) => 40 + e

async fn run() -> i32
    if settle(await deferred(false)) != 3 or g_deferred != 1
        return 1
    if settle(await deferred(true)) != 49 or g_deferred != 2
        return 2
    if g_drops != 0
        return 3
    if settle(await deferred_awaiting(false)) != 3 or g_deferred != 12
        return 4
    if g_drops != 1
        return 5
    g_drops = 0
    if settle(await deferred_awaiting(true)) != 49 or g_deferred != 22
        return 6
    if g_drops != 1
        return 7
    0

pub fn main() -> i32
    await run()
""", 0),
    # A `defer` of the block that returns reads a local of the fn.
    "an_inner_blocks_defer_runs_before_the_return_drops": (PRELUDE + """\
var g_seen: i32 = 0

# The value's id, and how many drops had run when the `defer` read it.
fn note(t: @Tracked)
    g_seen = g_drops * 10 + t.id

# The block that returns holds a `defer` of its own, which reads a local of
# the fn: it runs before the return drops the local.
async fn inner_defer(early: bool) -> i32
    let t: Tracked = await make()
    let n: i32 = await tick()
    if early
        defer note(@t)
        return n + 1
    n

# The same from a loop that awaits nothing.
async fn inner_defer_in_a_loop() -> i32
    let t: Tracked = await make()
    var i: i32 = 0
    while i < 3
        defer note(@t)
        i += 1
        if i == 2
            return i
    0

async fn run() -> i32
    var bad: i32 = check(await inner_defer(true), 2, 1, 10)
    if bad != 0
        return bad
    if g_seen != 1
        return 1
    bad = check(await inner_defer(false), 1, 1, 20)
    if bad != 0
        return bad
    g_seen = 0
    bad = check(await inner_defer_in_a_loop(), 2, 1, 30)
    if bad != 0
        return bad
    if g_seen != 1
        return 2
    0

pub fn main() -> i32
    await run()
""", 0),
    "a_kept_future_takes_its_operands_when_built": (PRELUDE + """\
async fn send_fn(t: Tracked, n: i32) -> i32
    let k: i32 = await tick()
    t.id + n + k

fn count(fail: bool) -> Result<i32, i32>
    if fail
        return Err(9)
    Ok(1)

fn sync_make() -> Tracked
    Tracked { id: 1 }

# A future kept in a local takes its operands when it is built.
fn kept_in_place(fail: bool) -> Result<i32, i32>
    let t: Tracked = sync_make()
    var p = send_fn(t, count(fail)?)
    Ok(await p)

async fn kept_in_async(fail: bool) -> Result<i32, i32>
    let t: Tracked = await make()
    var p = send_fn(t, count(fail)?)
    let n: i32 = await tick()
    Ok(await p)

async fn kept_temporary(fail: bool) -> Result<i32, i32>
    var p = send_fn(sync_make(), count(fail)?)
    let n: i32 = await tick()
    Ok(await p)

# The answer, and one drop, whichever way the fn was left.
fn once(r: Result<i32, i32>, fail: bool, want: i32, code: i32) -> i32
    let got: i32 = match r
        Ok(v) => v
        Err(e) => 40 + e
    if fail and got != 49
        return code
    if not fail and got != want
        return code + 1
    if g_drops != 1
        return code + 2 + g_drops
    g_drops = 0
    0

async fn run() -> i32
    var bad: i32 = 0
    var i: i32 = 0
    while i < 2 and bad == 0
        let fail: bool = i == 1
        bad = once(kept_in_place(fail), fail, 3, 10 + 100 * i)
        if bad == 0
            bad = once(await kept_in_async(fail), fail, 3, 20 + 100 * i)
        if bad == 0
            bad = once(await kept_temporary(fail), fail, 3, 30 + 100 * i)
        i += 1
    bad

pub fn main() -> i32
    await run()
""", 0),
    # What ritz0 leaves undropped (§16.5) it never drops twice.
    "what_stays_undropped_is_not_dropped_twice": (PRELUDE + """\
struct Pair
    a: Tracked
    b: Tracked

enum Both
    Two(Tracked, Tracked)
    None_

async fn both() -> Both
    let t: i32 = await tick()
    Both.Two(Tracked { id: 1 }, Tracked { id: 2 })

# One name, declared in two blocks.
async fn declared_twice(c: bool) -> i32
    if c
        let g: Tracked = await make()
        let n: i32 = await tick()
    else
        let g: Tracked = await make()
        let n: i32 = await tick()
    g_drops

# A field moved out of a local.
async fn partly_moved() -> i32
    let p: Pair = Pair { a: Tracked { id: 1 }, b: Tracked { id: 2 } }
    let n: i32 = await tick()
    let got: i32 = consume(p.a)
    let m: i32 = await tick()
    got + g_drops * 10

# An awaiting arm that binds two parts and moves one.
async fn one_of_two() -> i32
    var got: i32 = 0
    match await both()
        Both.Two(x, y) =>
            got = consume(x) + await tick()
        Both.None_ =>
            got = 9
    got + g_drops * 10

async fn run() -> i32
    let a: i32 = await declared_twice(true)
    let da: i32 = g_drops
    g_drops = 0
    let b: i32 = await partly_moved()
    let db: i32 = g_drops
    g_drops = 0
    let c: i32 = await one_of_two()
    let dc: i32 = g_drops
    # Without the awaits these drop 1, 2 and 2: never more.
    if da > 1
        return 1
    if db > 2
        return 2
    if dc > 2
        return 3
    0

pub fn main() -> i32
    await run()
""", 0),
}


@pytest.mark.parametrize("name", sorted(LOCALS))
def test_a_local_the_future_holds_is_dropped_whichever_way_control_went(name, tmp_path):
    assert_runs("ritz0", tmp_path, {name: LOCALS[name]})


# A `defer` runs before the drops of the blocks around its own.  A block that
# is a statement is lowered, so it does; one that is an operand has no state
# of its own, and its `return` is refused rather than run in the wrong order.
REFUSALS = {
    "a_return_after_a_defer_in_an_operand": (PRELUDE + """\
var g_seen: i32 = 0

fn note(t: @Tracked)
    g_seen = g_drops * 10 + t.id

async fn operand(c: bool) -> i32
    let t: Tracked = await make()
    let n: i32 = await tick()
    let v: i32 = n + match c
        true =>
            defer note(@t)
            ^return 5
        false => 1
    v

pub fn main() -> i32
    await operand(true)
""",
                                             "a `return` after a `defer` of its own block, inside an expression "
                                             "of an async fn that awaits, is not supported yet: make the block a "
                                             "statement"),
}


def test_a_return_that_would_run_a_defer_out_of_order_is_refused(tmp_path):
    assert_refusals("ritz0", tmp_path, REFUSALS)


# A local of a loop pass that no later state reads stays the poll's own, and
# is declared later than what the future holds beside it: it is dropped
# first, at the end of the pass, at a jump and at a `return`.  Each drop
# appends its digit to `g_order`: 1 for an owner, 2 for a guard of one.
ORDER_PRELUDE = """\
var g_n: i32 = 0
var g_order: i32 = 0

struct Owner
    id: i32

impl Drop for Owner
    fn drop(self: @&Owner)
        g_order = g_order * 10 + 1

struct Guard
    id: i32

impl Drop for Guard
    fn drop(self: @&Guard)
        g_order = g_order * 10 + 2

fn tick() -> Option<i32>
    g_n = g_n + 1
    if g_n % 2 != 0
        return None
    Some(1)

fn own(id: i32) -> Owner
    Owner { id: id }

fn guard(o: @Owner) -> Guard
    Guard { id: o.id }

"""

ORDER = {
    "a_guard_of_the_pass_before_the_owner_the_future_holds": (ORDER_PRELUDE + """\
fn fresh() -> Option<Owner>
    g_n = g_n + 1
    if g_n % 2 != 0
        return None
    Some(Owner { id: g_n })

# Each pass awaits an owner, which the future holds, then guards it with a
# local of the pass: the guard goes first, at the end of the pass.
async fn passes() -> i32
    var i: i32 = 0
    var got: i32 = 0
    while i < 2
        let m: Owner = await fresh()
        let g: Guard = guard(@m)
        got += g.id - m.id
        i += 1
    got

# The same where the pass is left by `continue`.
async fn jumped() -> i32
    var i: i32 = 0
    var got: i32 = 0
    while i < 2
        let m: Owner = await fresh()
        let g: Guard = guard(@m)
        i += 1
        if i == 1
            continue
        got += g.id - m.id
    got

# The owner is the fn's, the guard a local of the pass that returns.
async fn early(stop: i32) -> i32
    let m: Owner = own(7)
    var i: i32 = 0
    while i < 3
        let g: Guard = guard(@m)
        if i == stop
            return g.id
        i += await tick()
    0

# A branch that awaits, and code after it in the same block.
async fn branched(c: bool) -> i32
    var got: i32 = 0
    if c
        let m: Owner = await fresh()
        let g: Guard = guard(@m)
        got += g.id - m.id
    got += g_order
    got

# The same for a block that is not a branch.
async fn blocked() -> i32
    var got: i32 = 0
    unsafe
        let m: Owner = await fresh()
        let g: Guard = guard(@m)
        got += g.id - m.id
    got += g_order
    got

fn order_was(want: i32) -> bool
    let was: i32 = g_order
    g_order = 0
    was == want

pub fn main() -> i32
    if (await passes()) != 0 or not order_was(2121)
        return 1
    if (await jumped()) != 0 or not order_was(2121)
        return 2
    # first pass: the guard; second pass: the guard, then the owner
    if (await early(1)) != 7 or not order_was(221)
        return 3
    # both are gone by the line after the branch
    if (await branched(true)) != 21 or not order_was(21)
        return 4
    if (await blocked()) != 21 or not order_was(21)
        return 5
    0
""", 0),
}


def test_the_polls_own_locals_are_dropped_before_what_the_future_holds(tmp_path):
    assert_runs("ritz0", tmp_path, ORDER)


# Every value by name: a drop of one that is not alive is counted, and
# `alive()` says how many were never dropped.
EVERY_PRELUDE = """\
var g_live: [256]i32
var g_next: i32 = 0
var g_twice: i32 = 0
var g_n: i32 = 0

struct Tracked
    id: i32

impl Drop for Tracked
    fn drop(self: @&Tracked)
        if g_live[self.id] != 1
            g_twice += 1
        g_live[self.id] = 0

fn fresh() -> Tracked
    let id: i32 = g_next
    g_next += 1
    g_live[id] = 1
    Tracked { id: id }

# How many values are still alive.
fn alive() -> i32
    var n: i32 = 0
    var i: i32 = 0
    while i < g_next
        n += g_live[i]
        i += 1
    n

fn tick() -> Option<i32>
    g_n = g_n + 1
    if g_n % 2 != 0
        return None
    Some(1)

async fn make() -> Tracked
    let t: i32 = await tick()
    fresh()

async fn fallible(fail: bool) -> Result<Tracked, Tracked>
    let t: i32 = await tick()
    if fail
        return Err(fresh())
    Ok(fresh())

fn count(fail: bool) -> Result<i32, i32>
    if fail
        return Err(9)
    Ok(1)

fn consume(t: Tracked) -> i32
    t.id - t.id + 1

async fn eat(t: Tracked) -> i32
    let n: i32 = await tick()
    t.id - t.id + n

fn peek(t: @Tracked) -> i32
    t.id - t.id + 1

"""

EVERY = {
    "loops_a_by_value_self_generics_and_defers": (EVERY_PRELUDE + """\
# A loop that awaits: locals refilled, moved on some passes, left by break and continue.
async fn loops(n: i32) -> i32
    var kept: Tracked = await make()
    var got: i32 = 0
    var i: i32 = 0
    while i < n
        i += 1
        let a: Tracked = await make()
        if i % 3 == 0
            got += consume(a)
            continue
        let b: Tracked = fresh()
        if i % 3 == 1
            kept = a
            got += await eat(b)
            if i > 4
                break
            continue
        got += peek(@a) + peek(@b)
        match await fallible(i % 2 == 0)
            Ok(t) =>
                if i == 2
                    kept = t
                else
                    got += await tick()
            Err(e) =>
                got += await eat(e)
    got + peek(@kept)

struct Pool
    spare: Tracked
    n: i32

impl Pool
    # By-value self, moved on one path only.
    async fn drain(self: Pool, keep: bool) -> i32
        let t: i32 = await tick()
        if keep
            return self.n + t
        let p: Pool = self
        let m: i32 = await tick()
        p.n + m

async fn generic<T>(t: T, u: T, first: bool) -> T
    let n: i32 = await tick()
    if first
        return t
    let m: i32 = await tick()
    u

# Defers and owned locals leaving a nested loop early.
async fn deferred(stop: i32) -> Result<i32, i32>
    let a: Tracked = await make()
    defer g_n += 0
    var i: i32 = 0
    var c: i32 = 0
    while i < 3
        let b: Tracked = await make()
        defer g_n += 0
        if i == stop
            c = count(true)?
        if i == stop - 10
            return Ok(consume(b) + peek(@a))
        i += await tick()
    Ok(consume(a))

async fn run() -> i32
    var code: i32 = 0
    let a: i32 = await loops(7)
    if alive() != 0 or g_twice != 0
        return 10 + alive()
    let p1: Pool = Pool { spare: fresh(), n: 1 }
    let b: i32 = await p1.drain(true)
    let p2: Pool = Pool { spare: fresh(), n: 1 }
    let c: i32 = await p2.drain(false)
    if alive() != 0 or g_twice != 0
        return 30 + alive()
    let d: Tracked = await generic<Tracked>(fresh(), fresh(), true)
    let e: Tracked = await generic<Tracked>(fresh(), fresh(), false)
    if alive() != 2 or g_twice != 0
        return 40 + alive()
    let f: i32 = consume(d) + consume(e)
    var s: i32 = 0
    while s < 14
        match await deferred(s)
            Ok(v) =>
                code += 0
            Err(x) =>
                code += 0
        if alive() != 0 or g_twice != 0
            return 60 + alive()
        s += 1
    0

pub fn main() -> i32
    let r: i32 = await run()
    if g_twice != 0
        return 200 + g_twice
    r
""", 0),
    "nested_matches_parts_and_short_circuits": (EVERY_PRELUDE + """\
enum Both
    Two(Tracked, Tracked)
    One(Tracked)
    Zero

async fn both(k: i32) -> Both
    let t: i32 = await tick()
    if k == 2
        return Both.Two(fresh(), fresh())
    if k == 1
        return Both.One(fresh())
    Both.Zero

struct Pair
    a: Tracked
    b: Tracked

# Shapes ritz0 may leave undropped: never dropped twice.
async fn nested(k: i32, inner_fail: bool) -> i32
    var got: i32 = 0
    match await both(k)
        Both.Two(x, y) =>
            got += consume(x) + await tick()
        Both.One(x) =>
            match await fallible(inner_fail)
                Ok(t) =>
                    got += await eat(t)
                    got += peek(@x)
                Err(e) =>
                    got += await eat(x)
        Both.Zero =>
            got += 1
    got

async fn parts() -> i32
    let p: Pair = Pair { a: fresh(), b: fresh() }
    let n: i32 = await tick()
    let got: i32 = consume(p.a)
    let m: i32 = await tick()
    got + n + m

async fn twice_named(c: bool) -> i32
    if c
        let g: Tracked = await make()
        let n: i32 = await tick()
        return consume(g)
    else
        let g: Tracked = await make()
        let n: i32 = await tick()
    0

# Short-circuit operands and awaited conditions.
async fn conditions(a: bool, b: bool) -> i32
    let g: Tracked = await make()
    let h: Tracked = await make()
    var got: i32 = 0
    if a and consume(g) > 0 and b and (await eat(h)) > 0
        got = 1
    let n: i32 = await tick()
    got + n

async fn run() -> i32
    var k: i32 = 0
    while k < 3
        let x: i32 = await nested(k, false)
        let y: i32 = await nested(k, true)
        k += 1
    let leaked_nested: i32 = alive()
    if g_twice != 0
        return 1
    let p: i32 = await parts()
    let q: i32 = await twice_named(true)
    let r: i32 = await twice_named(false)
    if g_twice != 0
        return 2
    let before: i32 = alive()
    var m: i32 = 0
    while m < 4
        let c: i32 = await conditions(m % 2 == 1, m / 2 == 1)
        m += 1
    if g_twice != 0
        return 3
    if alive() != before
        return 4
    # At most what ritz0 leaves undropped: one of two bound parts from each
    # nested(2, _), one field from parts(), twice_named(false)'s local.
    if alive() > 4
        return 5
    0

pub fn main() -> i32
    let r: i32 = await run()
    if g_twice != 0
        return 200 + g_twice
    r
""", 0),
}


@pytest.mark.parametrize("name", sorted(EVERY))
def test_every_value_a_future_held_is_dropped_at_most_once(name, tmp_path):
    assert_runs("ritz0", tmp_path, {name: EVERY[name]})


# ritz0 keeps a flag in the future beside each local it owns.  A module that
# imports the async fn lays the future out too, from the fn's text alone, so
# both must come to the same fields.
HOLD = """\
pub var g_drops: i32 = 0
var g_n: i32 = 0

pub struct Tracked
    id: i32

impl Drop for Tracked
    fn drop(self: @&Tracked)
        g_drops += 1

fn tick() -> Option<i32>
    g_n = g_n + 1
    if g_n % 2 != 0
        return None
    Some(1)

pub async fn make() -> Tracked
    let t: i32 = await tick()
    Tracked { id: t }

pub fn consume(t: Tracked) -> i32
    t.id

async fn fallible(fail: bool) -> Result<Tracked, Tracked>
    let t: i32 = await tick()
    if fail
        return Err(Tracked { id: 7 })
    Ok(Tracked { id: t })

# A local moved on one branch only, and a match arm that awaits: both have a
# live flag in the future, which an importer lays out too.
pub async fn held(take: bool, fail: bool) -> i32
    let g: Tracked = await make()
    var got: i32 = 0
    if take
        got = consume(g)
    match await fallible(fail)
        Ok(t) =>
            got += await tick()
        Err(e) =>
            got += e.id + await tick()
    got + (await make()).id
"""

HOLD_MAIN = """\
import hold { g_drops, held, make, consume, Tracked }

# `held`'s future is a field of this one.
async fn through(take: bool, fail: bool) -> i32
    let before: Tracked = await make()
    let n: i32 = await held(take, fail)
    n + consume(before)

fn check(got: i32, want: i32, drops: i32, code: i32) -> i32
    if got != want
        return code
    if g_drops != drops
        return code + 1
    g_drops = 0
    0

pub fn main() -> i32
    var bad: i32 = check(await through(true, false), 4, 4, 10)
    if bad != 0
        return bad
    bad = check(await through(false, true), 10, 4, 20)
    if bad != 0
        return bad
    check(await held(false, false), 2, 3, 30)
"""


def test_an_importer_lays_a_future_out_as_its_definer_does(tmp_path):
    (tmp_path / "hold.ritz").write_text(HOLD)
    (tmp_path / "main.ritz").write_text(HOLD_MAIN)
    env = dict(os.environ, RITZ_PATH=f"{tmp_path}:{RITZ_ROOT}")
    lls = []
    for name, extra in (("main", ()), ("hold", ("--no-runtime",))):
        ll = tmp_path / f"{name}.ll"
        proc = run_ritz0([f"{name}.ritz", "-o", str(ll), *extra], cwd=tmp_path, env=env, timeout=300)
        assert proc.returncode == 0, proc.stderr + proc.stdout
        lls.append(ll)
    layouts = [re.findall(r'^%"struct[^"]*held\$Future" = type .*$', ll.read_text(), re.MULTILINE) for ll in lls]
    assert len(layouts[0]) == 1 and layouts[0] == layouts[1], layouts
    exe = tmp_path / "main"
    link = fast_link.clang(["clang", "--target=x86_64-unknown-linux-gnu", *map(str, lls),
                            "-o", str(exe), "-nostdlib", "-no-pie"], capture_output=True, text=True)
    assert link.returncode == 0, link.stderr[-3000:]
    assert subprocess.run([str(exe)], capture_output=True, timeout=60).returncode == 0
