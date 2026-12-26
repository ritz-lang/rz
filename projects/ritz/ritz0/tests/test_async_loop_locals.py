"""A loop body's local that a later state reads lives in the future.

A local declared in a loop body of an async fn stays a local of the poll
while every use of it runs in the state that declares it: the emitter drops
it there, once per pass.  A statement that is lowered ends that state, and
not only at an `await`: a `return` that runs a `defer` on its way out is a
state edge, and so is a `break` or `continue` of a loop that is lowered.  A
local read past such an edge was still a poll local: its value was read in
a block its definition did not reach, an owned one after the emitter had
dropped it, and a `let` whose value was lowered stored into a field the
future did not have.  ritz0 only.
"""

from __future__ import annotations

import pytest

from test_table_rows import assert_refusals, assert_runs

pytestmark = pytest.mark.integration

# `tick` is a poll source, Pending every other call.
PRELUDE = """\
var g_drops: i32 = 0
var g_n: i32 = 0
var g_ran: i32 = 0

struct Tracked
    id: i32

impl Drop for Tracked
    fn drop(self: @&Tracked)
        g_drops += 1

struct Limit
    n: i32

fn tick() -> Option<i32>
    g_n = g_n + 1
    if g_n % 2 != 0
        return None
    Some(1)

fn count(fail: bool) -> Result<i32, i32>
    if fail
        return Err(9)
    Ok(1)

fn fresh(id: i32) -> Tracked
    Tracked { id: id }

fn peek(t: @Tracked) -> i32
    t.id

# A value's id, and how many drops had run when it was read.
fn seen(t: @Tracked) -> i32
    g_drops * 100 + t.id

fn add(a: i32, b: i32) -> i32
    a + b

"""

RUNS = {
    # The `?` is a `return` in the value: under the `defer` it is lowered.
    "its_value_leaves_through_a_try_under_a_defer": (PRELUDE + """\
async fn go(fail: bool) -> Result<i32, i32>
    var got: i32 = 0
    var i: i32 = 0
    defer g_ran += 1
    while i < 2
        let c: i32 = count(fail)?
        got += c
        i += await tick()
    Ok(got)

pub fn main() -> i32
    let a: i32 = match await go(false)
        Ok(v) => v
        Err(e) => 100 + e
    let b: i32 = match await go(true)
        Ok(v) => v
        Err(e) => 100 + e
    if a != 2
        return 1
    if b != 109
        return 2
    if g_ran != 2
        return 3
    0
""", 0),
    "read_after_an_early_return_under_a_defer": (PRELUDE + """\
async fn go(limit: i32) -> Result<i32, i32>
    var got: i32 = 0
    var i: i32 = 0
    defer g_ran += 1
    while i < 2
        let c: i32 = i + 1
        if c > limit
            return Err(c)
        got += c
        i += await tick()
    Ok(got)

pub fn main() -> i32
    let a: i32 = match await go(5)
        Ok(v) => v
        Err(e) => 100 + e
    let b: i32 = match await go(1)
        Ok(v) => v
        Err(e) => 100 + e
    if a != 3
        return 1
    if b != 102
        return 2
    if g_ran != 2
        return 3
    0
""", 0),
    # Dropped at the end of the pass that made it, and not before the read.
    "an_owned_one_read_after_an_early_return_under_a_defer": (PRELUDE + """\
async fn go(limit: i32) -> Result<i32, i32>
    var got: i32 = 0
    var i: i32 = 0
    defer g_ran += 1
    while i < 2
        let t: Tracked = fresh(i + 1)
        if peek(@t) > limit
            return Err(seen(@t))
        got += seen(@t)
        i += await tick()
    Ok(got)

pub fn main() -> i32
    let a: i32 = match await go(5)
        Ok(v) => v
        Err(e) => 1000 + e
    # 1 with no drop run yet, then 2 with one
    if a != 103
        return 1
    if g_drops != 2
        return 10 + g_drops
    g_drops = 0
    let b: i32 = match await go(1)
        Ok(v) => v
        Err(e) => 1000 + e
    if b != 1102
        return 2
    if g_drops != 2
        return 20 + g_drops
    if g_ran != 2
        return 3
    0
""", 0),
    "its_value_jumps": (PRELUDE + """\
async fn go() -> i32
    var got: i32 = 0
    var i: i32 = 0
    while i < 3
        i += await tick()
        let c: i32 = if i == 2
            continue
        else
            i * 10
        got += c
    got

pub fn main() -> i32
    let a: i32 = await go()
    if a != 40
        return 1
    0
""", 0),
    "read_by_the_tail_of_its_block_after_an_await": (PRELUDE + """\
async fn go() -> i32
    var i: i32 = 0
    var got: i32 = 0
    while i < 2
        let y: i32 = if i >= 0
            let c: i32 = i + 5
            add(c, await tick())
        else
            0
        got += y
        i += 1
    got

pub fn main() -> i32
    let a: i32 = await go()
    if a != 13
        return 1
    0
""", 0),
    # The inner loop awaits nothing, and is lowered for the owned local it
    # holds across its `continue`; so is the loop around it.
    "its_value_jumps_in_a_loop_that_awaits_nothing": (PRELUDE + """\
async fn go() -> i32
    var got: i32 = 0
    var i: i32 = 0
    while i < 2
        var j: i32 = 0
        while j < 3
            let t: Tracked = fresh(j)
            j += 1
            let c: i32 = if j == 2
                continue
            else
                peek(@t)
            got += c + peek(@t)
        i += await tick()
    got

pub fn main() -> i32
    let a: i32 = await go()
    if a != 8
        return 1
    if g_drops != 6
        return 10 + g_drops
    0
""", 0),
    "read_after_a_loop_that_awaits_nothing_and_holds_an_owned_local": (PRELUDE + """\
async fn go() -> i32
    var got: i32 = 0
    var i: i32 = 0
    while i < 2
        let c: i32 = i + 1
        var k: i32 = 0
        while k < 2
            var j: i32 = 0
            while j < 3
                let t: Tracked = fresh(j)
                j += 1
                if j == 2
                    continue
                got += peek(@t)
            k += 1
        got += c
        i += await tick()
    got

pub fn main() -> i32
    let a: i32 = await go()
    if a != 11
        return 1
    if g_drops != 12
        return 20 + g_drops
    0
""", 0),
}


@pytest.mark.parametrize("name", sorted(RUNS))
def test_a_loop_local_read_in_a_later_state_is_the_futures(name, tmp_path):
    assert_runs("ritz0", tmp_path, {name: RUNS[name]})


# A local the future holds needs a type the transform can tell before
# emission: one a later state reads is asked for it like any other.
REFUSALS = {
    "an_untyped_one_read_after_an_early_return_under_a_defer": (PRELUDE + """\
async fn go(limit: *Limit) -> Result<i32, i32>
    var got: i32 = 0
    var i: i32 = 0
    defer g_ran += 1
    while i < 2
        ^let c = limit.n
        if i > c
            return Err(c)
        got += c
        i += await tick()
    Ok(got)

pub fn main() -> i32
    var limit: Limit = Limit { n: 5 }
    match await go(@limit)
        Ok(v) => v - 10
        Err(e) => e
""", "cannot infer the type of `c`, which `go`'s future holds across an `await`: "
     "give `c` a type (`let c: T = ...`)"),
}


def test_an_untyped_loop_local_read_in_a_later_state_is_refused(tmp_path):
    assert_refusals("ritz0", tmp_path, REFUSALS)
