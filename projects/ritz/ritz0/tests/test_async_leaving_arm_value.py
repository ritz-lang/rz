"""A `let`'s value that is a match of an await, with an arm that leaves.

    let piece: i32 = match await next_chunk()
        Ok(next) =>
            match next
                Some(p) => p
                None => break
        Err(e) => return Err(e)

The inner `break` makes the lowering split the outer match over the
future's states, each arm delivering its value to `piece`.  The `Err` arm
has no await and no jump of the loop's, so it is emitted whole, and it never
completes: there is no value to deliver, yet the transform stored "its
value" in the local's field, and the emitter crashed on the store
(`'_Undefined' object has no attribute 'type'`).

The rows: the reported program; `break`, `continue` and `return` in the
inner match; the inner match as a statement; an owned scrutinee.  The owned
row checks values only: the payload an inner `match next` takes out of the
outer arm's binding is not dropped when the scrutinee is an await's result,
in a match emitted whole as well as in a lowered one.  ritz0 only.
"""

from __future__ import annotations

import subprocess

import pytest

from test_table_rows import ritzlib_build

pytestmark = pytest.mark.integration

PROGRAMS = {
"reported": """\
import ritzlib.option { Option }
import ritzlib.result { Result }

var g_left: i32 = 3

async fn next_chunk() -> Result<Option<i32>, i32>
    if g_left == 0
        return Ok(None)
    g_left -= 1
    Ok(Some(g_left))

async fn receive() -> Result<i32, i32>
    var sum: i32 = 0
    loop
        let piece: i32 = match await next_chunk()
            Ok(next) =>
                match next
                    Some(p) => p
                    None => break
            Err(e) => return Err(e)
        sum += piece
    Ok(sum)

fn main() -> i32
    match await receive()
        Ok(sum) => sum - 3
        Err(_) => 1
""",
"jumps_in_the_inner_match": """\
var g_left: i32 = 0
var g_drops: i32 = 0
var g_n: i32 = 0

struct Tracked
    id: i32

impl Drop for Tracked
    fn drop(self: @&Tracked)
        g_drops += 1

fn tick() -> Option<i32>
    g_n += 1
    if g_n % 2 != 0
        return None
    Some(0)

# 3, 2, 1, then None; an Err when `fail_at` is reached.
async fn next_chunk(fail_at: i32) -> Result<Option<i32>, i32>
    let t: i32 = await tick()
    if g_left == fail_at
        return Err(40 + t)
    if g_left == 0
        return Ok(None)
    g_left -= 1
    Ok(Some(g_left + 1))

async fn owned_chunk(fail_at: i32) -> Result<Option<Tracked>, i32>
    let t: i32 = await tick()
    if g_left == fail_at
        return Err(40 + t)
    if g_left == 0
        return Ok(None)
    g_left -= 1
    Ok(Some(Tracked { id: g_left + 1 }))

# `break` in the inner match of a `let`'s value.
async fn breaks(fail_at: i32) -> Result<i32, i32>
    var sum: i32 = 0
    loop
        let piece: i32 = match await next_chunk(fail_at)
            Ok(next) =>
                match next
                    Some(p) => p
                    None => break
            Err(e) => return Err(e)
        sum += piece
    Ok(sum)

# `continue`: the 2 is skipped; the loop ends on None.
async fn continues(fail_at: i32) -> Result<i32, i32>
    var sum: i32 = 0
    var live: bool = true
    while live
        let piece: i32 = match await next_chunk(fail_at)
            Ok(next) =>
                match next
                    Some(p) =>
                        if p == 2
                            continue
                        p
                    None =>
                        live = false
                        continue
            Err(e) => return Err(e)
        sum += piece
    Ok(sum)

# `return` in place of `break`.
async fn returns(fail_at: i32) -> Result<i32, i32>
    var sum: i32 = 0
    loop
        let piece: i32 = match await next_chunk(fail_at)
            Ok(next) =>
                match next
                    Some(p) => p
                    None => return Ok(sum + 100)
            Err(e) => return Err(e)
        sum += piece

# The inner match as a statement.
async fn statement(fail_at: i32) -> Result<i32, i32>
    var sum: i32 = 0
    loop
        match await next_chunk(fail_at)
            Ok(next) =>
                match next
                    Some(p) =>
                        sum += p
                    None => break
            Err(e) => return Err(e)
    Ok(sum)

# An owned scrutinee.
async fn owned(fail_at: i32) -> Result<i32, i32>
    var sum: i32 = 0
    loop
        let piece: i32 = match await owned_chunk(fail_at)
            Ok(next) =>
                match next
                    Some(t) => t.id
                    None => break
            Err(e) => return Err(e)
        sum += piece
    Ok(sum)

fn got(r: Result<i32, i32>) -> i32
    match r
        Ok(v) => v
        Err(e) => 0 - e

fn run(which: i32, fail_at: i32) -> i32
    g_left = 3
    if which == 0
        return got(await breaks(fail_at))
    if which == 1
        return got(await continues(fail_at))
    if which == 2
        return got(await returns(fail_at))
    if which == 3
        return got(await statement(fail_at))
    got(await owned(fail_at))

fn main() -> i32
    if run(0, -1) != 6 or run(0, 1) != -40
        return 1
    if run(1, -1) != 4 or run(1, 1) != -40
        return 2
    if run(2, -1) != 106 or run(2, 1) != -40
        return 3
    if run(3, -1) != 6 or run(3, 1) != -40
        return 4
    if run(4, -1) != 6 or run(4, 1) != -40
        return 5
    0
""",
}


@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_an_arm_that_leaves_delivers_no_value(name, tmp_path):
    src = tmp_path / "main.ritz"
    src.write_text(PROGRAMS[name])
    built, said, exe = ritzlib_build(None)("ritz0", src, tmp_path)
    assert built, said[-3000:]
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran
