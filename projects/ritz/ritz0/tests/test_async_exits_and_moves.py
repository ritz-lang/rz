"""Paths that end, and moves along them, in an async fn.

An async fn drops and moves exactly as the same code without awaits (§16.5).
A `?` is a `return` wherever it stands, in a statement that awaits nothing
too: the locals the future owns are dropped there, once, and the `defer`s
run.  A local moved on a path that ends (`return`, `break`) is not moved on
the paths that go on; one moved before a `continue` is moved at the loop's
head.  A held future whose result is move-only is awaited once, and an
async method is not awaited on a call's result (§16.4).  ritz0 only.
"""

from __future__ import annotations

import pytest

from async_transform_v2 import receiver_untyped
from test_table_rows import Prefix, assert_refusals, assert_runs

pytestmark = pytest.mark.integration

# `tick` is a poll source, Pending every other call; each drop of a `Guard`
# is counted.  `spend` takes its `Guard`, across an await; `spend_now` is its
# twin with none.
PRELUDE = """\
var g_drops: i32 = 0
var g_ran: i32 = 0
var g_n: i32 = 0

struct Guard
    id: i32

impl Drop for Guard
    fn drop(self: @&Guard)
        g_drops += 1

fn tick() -> Option<i32>
    g_n = g_n + 1
    if g_n % 2 != 0
        return None
    Some(1)

async fn idle() -> i32
    await tick()

async fn spend(g: Guard) -> i32
    let t: i32 = await tick()
    g.id + t - 1

fn spend_now(g: Guard) -> i32
    g.id

fn check(t: i32) -> Result<i32, i32>
    if t > 0
        return Err(t)
    Ok(t)

fn add(a: i32, b: i32) -> i32
    a + b

"""

RUNS = {
    "a_try_in_a_statement_that_awaits_nothing": (PRELUDE + """\
# The reviewer's program: a `?` in a statement that awaits nothing.
async fn step() -> Result<i32, i32>
    let g: Guard = Guard { id: 1 }
    let t: i32 = await idle()
    let v: i32 = check(t)?
    Ok(v + g.id)

# Its twin with no await.
fn step_now() -> Result<i32, i32>
    let g: Guard = Guard { id: 1 }
    let v: i32 = check(1)?
    Ok(v + g.id)

async fn step_deferred() -> Result<i32, i32>
    defer g_ran += 1
    let t: i32 = await idle()
    let v: i32 = check(t)?
    Ok(v)

async fn step_both() -> Result<i32, i32>
    let g: Guard = Guard { id: 1 }
    defer g_ran += 10
    let t: i32 = await idle()
    let v: i32 = add(check(t)?, g.id)
    Ok(v)

# In a loop that awaits, and as a statement of its own.
async fn step_looped() -> Result<i32, i32>
    var i: i32 = 0
    while i < 3
        let g: Guard = Guard { id: i }
        i += await idle()
        check(i - 1)?
    Ok(i)

async fn serve() -> i32
    var errs: i32 = 0
    for i in 0..3
        let r: Result<i32, i32> = await step()
        match r
            Ok(_) =>
                pass
            Err(e) =>
                errs += e
    errs

fn failed(r: Result<i32, i32>) -> i32
    match r
        Ok(_) => 0
        Err(e) => e

pub fn main() -> i32
    let errs: i32 = await serve()
    if errs != 3
        return 1
    if g_drops != 3
        return 10 + g_drops
    g_drops = 0
    if failed(step_now()) != 1
        return 2
    if g_drops != 1
        return 20 + g_drops
    g_drops = 0
    if failed(await step_deferred()) != 1
        return 3
    if g_ran != 1
        return 30 + g_ran
    g_ran = 0
    if failed(await step_both()) != 1
        return 4
    if g_drops != 1
        return 40 + g_drops
    if g_ran != 10
        return 5
    g_drops = 0
    # passes: i = 1 (check(0) is Ok), i = 2 (check(1) is Err(1))
    if failed(await step_looped()) != 1
        return 6
    if g_drops != 2
        return 60 + g_drops
    0
""", 0),
    "a_branch_that_moves_and_returns_and_a_move_before_a_break": (PRELUDE + """\
# The reviewer's program 2: a branch that moves and then returns.
async fn pick(g: Guard, limit: i32) -> i32
    let t: i32 = await idle()
    if t > limit
        let n: i32 = await spend(g)
        return n
    g.id

# A move followed by `break`: no second pass follows it.
async fn once(n: i32) -> i32
    let g: Guard = Guard { id: 5 }
    var got: i32 = 0
    var i: i32 = 0
    while i < n
        i += 1
        got = await spend(g)
        break
    got

pub fn main() -> i32
    let a: i32 = await pick(Guard { id: 7 }, 0)
    if a != 7
        return 1
    if g_drops != 1
        return 10 + g_drops
    let b: i32 = await pick(Guard { id: 8 }, 3)
    if b != 8
        return 2
    if g_drops != 2
        return 20 + g_drops
    let c: i32 = await once(3)
    if c != 5
        return 3
    if g_drops != 3
        return 30 + g_drops
    0
""", 0),
}


@pytest.mark.parametrize("name", sorted(RUNS))
def test_a_path_that_ends_drops_once_and_moves_nothing_past_itself(name, tmp_path):
    assert_runs("ritz0", tmp_path, {name: RUNS[name]})


# Each with its twin that awaits nothing: refused at the same use, in the
# same words.
MOVED = Prefix("use of moved value: `g`")

MOVE_REFUSALS = {
    "moved_before_a_continue_then_a_second_pass": (PRELUDE + """\
# The reviewer's program 1: moved before a `continue`, a new value after it.
async fn work(n: i32) -> i32
    var g: Guard = Guard { id: 1 }
    var i: i32 = 0
    while i < n
        i += 1
        let k: i32 = await spend(^g)
        if k > 0
            continue
        g = Guard { id: 2 }
    0

pub fn main() -> i32
    let r: i32 = await work(2)
    r + g_drops
""", MOVED),
    "moved_before_a_continue_then_a_second_pass_with_no_await": (PRELUDE + """\
# Program 1 with no await.
fn work(n: i32) -> i32
    var g: Guard = Guard { id: 1 }
    var i: i32 = 0
    while i < n
        i += 1
        let k: i32 = spend_now(^g)
        if k > 0
            continue
        g = Guard { id: 2 }
    0

pub fn main() -> i32
    let r: i32 = work(2)
    r + g_drops
""", MOVED),
    "moved_before_a_break_then_used_after_the_loop": (PRELUDE + """\
# Its `break` form: moved before a `break`, used after the loop.
async fn work(n: i32) -> i32
    var g: Guard = Guard { id: 1 }
    var i: i32 = 0
    while i < n
        i += 1
        let k: i32 = await spend(g)
        if k > 0
            break
        g = Guard { id: 2 }
    await spend(^g)

pub fn main() -> i32
    let r: i32 = await work(2)
    r + g_drops
""", MOVED),
    "moved_before_a_break_then_used_after_the_loop_with_no_await": (PRELUDE + """\
fn work(n: i32) -> i32
    var g: Guard = Guard { id: 1 }
    var i: i32 = 0
    while i < n
        i += 1
        let k: i32 = spend_now(g)
        if k > 0
            break
        g = Guard { id: 2 }
    spend_now(^g)

pub fn main() -> i32
    let r: i32 = work(2)
    r + g_drops
""", MOVED),
}


@pytest.mark.parametrize("name", sorted(MOVE_REFUSALS))
def test_a_local_moved_before_a_jump_is_moved_where_the_jump_goes(name, tmp_path):
    assert_refusals("ritz0", tmp_path, {name: MOVE_REFUSALS[name]})


# The result is the future's until an `await` takes it: a second `await` of
# the same future would take the same bytes.
AWAITED_TWICE = {
    "in_an_ordinary_fn": (PRELUDE + """\
async fn make() -> Guard
    Guard { id: 7 }

pub fn main() -> i32
    var p = make()
    let a: Guard = await p
    let b: Guard = await ^p
    a.id + b.id - 14
""",
                          Prefix("use of moved value: `p`")),
    "in_an_async_fn": (PRELUDE + """\
async fn make() -> Guard
    let t: i32 = await tick()
    Guard { id: 6 + t }

async fn twice() -> i32
    var p = make()
    let a: Guard = await p
    let b: Guard = await ^p
    a.id + b.id - 14

pub fn main() -> i32
    await twice()
""",
                       Prefix("use of moved value: `p`")),
}


def test_a_held_future_of_a_move_only_result_is_awaited_once(tmp_path):
    assert_refusals("ritz0", tmp_path, AWAITED_TWICE)


# The receiver would be a temporary of one poll, and the future keeps a
# reference to it across the next.
ON_A_CALLS_RESULT = {
    "an_async_method_awaited_on_a_calls_result": ("""\
var g_n: i32 = 0

fn tick() -> Option<i32>
    g_n += 1
    if g_n < 2
        return None
    Some(g_n)

struct Counter
    base: i32

impl Counter
    pub async fn peek(self: @Counter) -> i32
        let t: i32 = await tick()
        self.base + t

fn fresh() -> Counter
    Counter { base: 40 }

async fn run() -> i32
    ^await fresh().peek()

fn main() -> i32
    (await run()) - 42
""", receiver_untyped("peek")),
}


def test_an_async_method_is_not_awaited_on_a_calls_result(tmp_path):
    assert_refusals("ritz0", tmp_path, ON_A_CALLS_RESULT)
