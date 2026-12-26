"""A match arm that leaves by `return`, beside an arm that awaits.

The arm with the `await` splits the match over the future's states; an arm
without one is emitted whole.  When that arm never gets past its `return`
(`Reply(n) => return Ok(n)`), nothing follows it: the transform went on to
place the jump to the state after the match, after the return, and with an
owned scrutinee the jump carries the scrutinee's drop, which the emitter
then built in a block the return had already ended (an llvmlite assertion,
`not self.block.is_terminated`).

The rows: the arm that awaits is `(await call(..))?`, in a `loop`, outside
one, as a `let`'s value, and with a `defer` in scope.  Each counts the drops
of the scrutinee's payload: once per match, on the path that returns from
the `?` too.  The last row is the other values emitted whole that never
complete: an `if` returning on both sides, a `match` whose every arm
returns, a `loop` left only by `return`.  ritz0 only.
"""

from __future__ import annotations

import subprocess

import pytest

from test_table_rows import ritzlib_build

pytestmark = pytest.mark.integration

HEAD = """\
var g_drops: i32 = 0
var g_ran: i32 = 0
var g_heard: i32 = 0
var g_n: i32 = 0

struct Tracked
    id: i32

impl Drop for Tracked
    fn drop(self: @&Tracked)
        g_drops += 1

enum Heard
    Reply(i32)
    Asked(Tracked)
    Other

fn tick() -> Option<i32>
    g_n += 1
    if g_n % 2 != 0
        return None
    Some(1)

# Asked(1), Other, Asked(0), Reply(7): the third's send fails.
fn hear() -> Heard
    g_heard += 1
    if g_heard == 1
        return Heard.Asked(Tracked { id: 1 })
    if g_heard == 2
        return Heard.Other
    if g_heard == 3
        return Heard.Asked(Tracked { id: 0 })
    Heard.Reply(7)

async fn send(id: i32) -> Result<(), i32>
    let t: i32 = await tick()
    if id == 0 then Err(t) else Ok(())

fn failed(r: Result<i32, i32>) -> i32
    match r
        Ok(v) => 100 + v
        Err(e) => e

"""

PROGRAMS = {
"reported": """\
import ritzlib.result { Result }
import ritzlib.string { String, string_from }
import ritzlib.strview { StrView }

enum Heard
    Reply(i32)
    Asked(String)
    Other

var g_heard: i32 = 0

fn hear() -> Heard
    g_heard += 1
    if g_heard == 1
        return Heard.Asked(string_from("no"))
    if g_heard == 2
        return Heard.Other
    Heard.Reply(7)

async fn send(text: StrView) -> Result<(), i32>
    if text.is_empty() then Err(1) else Ok(())

async fn request() -> Result<i32, i32>
    loop
        match hear()
            Heard.Reply(n) => return Ok(n)
            Heard.Asked(refusal) => (await send(refusal.as_view()))?
            Heard.Other => pass

fn main() -> i32
    match await request()
        Ok(n) => n - 7
        Err(_) => 1
""",
"in_a_loop": HEAD + """\
# The arm's value is a `?` of an await, in a loop.
async fn in_a_loop(stop_at: i32) -> Result<i32, i32>
    loop
        if g_heard == stop_at
            return Ok(0)
        match hear()
            Heard.Reply(n) => return Ok(n)
            Heard.Asked(refusal) => (await send(refusal.id))?
            Heard.Other => pass

fn main() -> i32
    # Asked(1) is sent, Other passes, then the loop stops.
    if failed(await in_a_loop(2)) != 100
        return 1
    if g_drops != 1
        return 10 + g_drops
    # Asked(0): the send fails, and the arm's `?` returns its error.
    if failed(await in_a_loop(9)) != 1
        return 2
    if g_drops != 2
        return 20 + g_drops
    0
""",
"once": HEAD + """\
# Outside a loop.
async fn once() -> Result<i32, i32>
    match hear()
        Heard.Reply(n) => return Ok(n)
        Heard.Asked(refusal) => (await send(refusal.id))?
        Heard.Other => pass
    Ok(50)

fn main() -> i32
    if failed(await once()) != 150
        return 3
    if failed(await once()) != 150
        return 4
    if failed(await once()) != 1
        return 5
    if failed(await once()) != 107
        return 6
    if g_drops != 2
        return 60 + g_drops
    0
""",
"as_a_value": HEAD + """\
# As a `let`'s value.
async fn as_a_value() -> Result<i32, i32>
    let got: i32 = match hear()
        Heard.Reply(n) => n
        Heard.Asked(refusal) =>
            (await send(refusal.id))?
            refusal.id + 20
        Heard.Other => 30
    Ok(got)

fn main() -> i32
    if failed(await as_a_value()) != 121
        return 7
    if failed(await as_a_value()) != 130
        return 8
    if failed(await as_a_value()) != 1
        return 9
    if g_drops != 2
        return 90 + g_drops
    0
""",
"deferred": HEAD + """\
# With a `defer` in scope.
async fn deferred() -> Result<i32, i32>
    defer g_ran += 1
    loop
        match hear()
            Heard.Reply(n) => return Ok(n)
            Heard.Asked(refusal) => (await send(refusal.id))?
            Heard.Other => pass

fn main() -> i32
    if failed(await deferred()) != 1
        return 11
    if g_ran != 1 or g_drops != 2
        return 12
    if failed(await deferred()) != 107
        return 13
    if g_ran != 2
        return 14
    0
""",
"whole_values_that_never_complete": """\
var g_n: i32 = 0

enum Kind
    A
    B(i32)

fn tick() -> Option<i32>
    g_n += 1
    if g_n % 2 != 0
        return None
    Some(1)

fn kind(n: i32) -> Kind
    if n > 0 then Kind.B(n) else Kind.A

# Both branches return, after an await.
async fn both(n: i32) -> i32
    let t: i32 = await tick()
    if n > 0
        return t + n
    else
        return t - 1

# Every arm returns.
async fn arms(n: i32) -> i32
    let t: i32 = await tick()
    match kind(n)
        Kind.A => return t
        Kind.B(v) => return t + v

# A loop with no way out but `return`.
async fn spins(n: i32) -> i32
    var i: i32 = await tick()
    loop
        i += 1
        if i > n
            return i

# An arm that returns from an `if` on both sides, beside one that awaits.
async fn mixed(n: i32) -> i32
    var total: i32 = 0
    var i: i32 = 0
    while i < 3
        match kind(n - i)
            Kind.A =>
                if total > 5
                    return total
                else
                    return 0 - total
            Kind.B(v) =>
                let t: i32 = await tick()
                total += t + v
        i += 1
    total

fn main() -> i32
    if await both(2) != 3
        return 1
    if await both(0) != 0
        return 2
    if await arms(0) != 1
        return 3
    if await arms(4) != 5
        return 4
    if await spins(3) != 4
        return 5
    # 2 - 0 = B(2): 3; 2 - 1 = B(1): 5; 2 - 2 = A: total 5, not over 5
    if await mixed(2) != -5
        return 6
    if await mixed(9) != 27
        return 7
    0
""",
}


@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_a_returning_arm_beside_an_awaiting_one(name, tmp_path):
    src = tmp_path / "main.ritz"
    src.write_text(PROGRAMS[name])
    built, said, exe = ritzlib_build(None)("ritz0", src, tmp_path)
    assert built, said[-3000:]
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran
