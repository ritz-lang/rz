"""`let _ = v` in an async fn: `_` binds nothing (LANGUAGE_SPEC §4.3).

The future holds no field for it, so it needs no type, wherever it stands
relative to an `await`; and nothing can name the value, so it is dropped
where the statement ends.  A `let _` after an `await` was a local like any
other: refused when the transform could not tell its type ("cannot infer the
type of `_`"), and otherwise one field for every `let _` of the fn.

`u01` is the acceptance row.  ritz0 only.
"""

from __future__ import annotations

import subprocess

import pytest

from test_table_rows import assert_runs, ritzlib_build

pytestmark = pytest.mark.integration

U01 = """\
import ritzlib.errno { Errno }
import ritzlib.result { Result }

struct Sink
    n: i32

impl Sink
    fn put(self: @&Sink, v: i32) -> Result<(), Errno>
        self.n += v
        Ok(())

var g_polls: i32 = 0

fn tick() -> Option<i32>
    g_polls += 1
    if g_polls < 2
        return None
    Some(3)

async fn discard(s: @&Sink)
    let t: i32 = await tick()
    let _ = s.put(t)

fn main() -> i32
    var s: Sink = Sink { n: 0 }
    await discard(@&s)
    s.n - 3
"""


def test_u01_a_discarded_let_after_an_await_needs_no_type(tmp_path):
    src = tmp_path / "main.ritz"
    src.write_text(U01)
    built, said, exe = ritzlib_build(None)("ritz0", src, tmp_path)
    assert built, said[-3000:]
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran


# `tick` is a poll source, Pending every other call; each drop of a `Tracked`
# is counted.
RUNS = {
    "an_owned_value_is_dropped_at_the_statement": ("""\
var g_drops: i32 = 0
var g_n: i32 = 0
var g_ran: i32 = 0
var g_seen: i32 = 0

struct Tracked
    id: i32

impl Drop for Tracked
    fn drop(self: @&Tracked)
        g_drops += 1

fn tick() -> Option<i32>
    g_n = g_n + 1
    if g_n % 2 != 0
        return None
    Some(1)

fn fresh(id: i32) -> Tracked
    Tracked { id: id }

fn peek(t: @Tracked) -> i32
    t.id

fn add(a: i32, b: i32) -> i32
    a + b

async fn make() -> Tracked
    let t: i32 = await tick()
    Tracked { id: t }

# The value is nobody's: it is dropped where the statement ends.
async fn discards() -> i32
    let n: i32 = await tick()
    let _ = fresh(n)
    let at_call: i32 = g_drops
    let _ = await make()
    let at_await: i32 = g_drops
    var i: i32 = 0
    while i < 2
        let _ = fresh(i)
        i += await tick()
    at_call * 100 + at_await * 10 + g_drops

# A local moved to `_` is gone, and dropped there.
async fn moved_to_nothing() -> i32
    let t: Tracked = await make()
    let n: i32 = await tick()
    let _ = t
    g_drops * 10 + n

# `_` in an arm and as a `for`'s variable, across an await.
async fn unnamed(r: Result<i32, i32>) -> i32
    var got: i32 = 0
    for _ in 0..2
        got += await tick()
    match r
        Ok(_) =>
            got += await tick()
        _ =>
            got += 10
    got

pub fn main() -> i32
    let a: i32 = await discards()
    if a != 124
        return 1
    g_drops = 0
    let b: i32 = await moved_to_nothing()
    if b != 11
        return 2
    if g_drops != 1
        return 3
    let c: i32 = (await unnamed(Ok(1))) * 100 + await unnamed(Err(1))
    if c != 312
        return 4
    0
""", 0),
}


def test_a_discarded_let_drops_its_value_where_the_statement_ends(tmp_path):
    assert_runs("ritz0", tmp_path, RUNS)
