"""The futures an async fn awaits share one place in its own future.

An async fn is inside one await at a time, so the children it builds are never
alive together: each `__future_K` starts where the others do, in the field
`__awaited` of the generated type `<fn>$Awaited`, which is as large as the
largest of them.  A future then weighs its deepest chain of awaits, not the sum
of every await under it.

One child's bytes lie under the next one's, so a future dropped while it is
suspended must drop the child of the await it is suspended at and no other.
Checked on ritz0 and ritz1: sizes, which both lay out alike, and what runs.
"""

from __future__ import annotations

import os
import re
import subprocess

import pytest

from ritz0_inproc import run_ritz0
from test_ritz1_async_fn import RITZ1_BIN, RITZ_ROOT
from test_table_rows import assert_runs

pytestmark = pytest.mark.integration

COMPILERS = ("ritz0", "ritz1_bootstrap")

TICK = """\
var g_n: i32 = 0

fn tick() -> Option<i32>
    g_n += 1
    if g_n % 2 != 0
        return None
    Some(1)

"""

SIZES = TICK + """\
async fn small(n: i32) -> i32
    var buf: [64]u8 = [1; 64]
    let t: i32 = await tick()
    n + t + (buf[63] as i32)

async fn large(n: i32) -> i32
    var buf: [4096]u8 = [2; 4096]
    let t: i32 = await tick()
    n + t + (buf[4095] as i32)

async fn one(n: i32) -> i32
    await large(n)

async fn in_sequence(n: i32) -> i32
    let a: i32 = await large(n)
    let b: i32 = await small(a)
    let c: i32 = await large(b)
    await small(c)

async fn in_branches(n: i32) -> i32
    if n > 2
        return await large(n)
    match n
        0 => await large(1)
        1 => await small(1)
        _ => await large(2)

async fn in_a_loop(n: i32) -> i32
    var sum: i32 = 0
    for i in 0..n
        sum += await large(i)
        sum += await small(i)
    sum

async fn as_an_argument(n: i32) -> i32
    await large(await small(await large(n)))

struct Counter
    n: i32

impl Counter
    async fn add(self: @&Counter, by: i32) -> i32
        self.n += await large(by)
        self.n

async fn by_method(n: i32) -> i32
    var c: Counter = Counter { n: n }
    let a: i32 = await c.add(1)
    let b: i32 = await c.add(a)
    a + b

fn main() -> i32
    let a: i32 = (await one(1)) + (await in_sequence(1)) + (await in_branches(1))
    let b: i32 = (await in_a_loop(2)) + (await as_an_argument(1)) + (await by_method(1))
    (a + b) % 100
"""

CALLERS = ("one", "in_sequence", "in_branches", "in_a_loop", "as_an_argument")


def _sizes(compiler, tmp_path) -> dict:
    """Each async fn's future size in `SIZES`, by the fn's name."""
    (tmp_path / "main.ritz").write_text(SIZES)
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT), RITZ_FUTURE_SIZES="1", RITZ1_FUTURE_SIZES="1")
    args = ["main.ritz", "-o", str(tmp_path / f"{compiler}.ll")]
    if compiler == "ritz0":
        proc = run_ritz0(args, cwd=tmp_path, env=env, timeout=300)
        found = re.findall(r"^future-size: (\d+) (\S+) ", proc.stderr, re.M)
    else:
        proc = subprocess.run([str(RITZ1_BIN), *args], cwd=tmp_path, env=env,
                              capture_output=True, text=True, timeout=300, check=False)
        found = [(n, fn) for fn, n in re.findall(r"^future (\S+)\$Future (\d+)$", proc.stderr, re.M)]
    assert proc.returncode == 0, proc.stderr + proc.stdout
    # ritz0 names a method's future with its type's key (`Counter_add__<key>`).
    return {re.sub(r"__[0-9a-f]{16}$", "", fn): int(n) for n, fn in found}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_future_weighs_its_largest_child_not_their_sum(compiler, tmp_path):
    sizes = _sizes(compiler, tmp_path)
    for fn in CALLERS:
        assert sizes["large"] < sizes[fn] < sizes["large"] + 128, (fn, sizes)
    assert sizes["Counter_add"] < sizes["by_method"] < sizes["Counter_add"] + 128, sizes


def test_both_compilers_give_each_future_one_size(tmp_path):
    ritz0, ritz1 = (_sizes(compiler, tmp_path) for compiler in COMPILERS)
    assert ritz0 == ritz1


# `Loud` notes its id as it drops; `check` compares the notes, in order.
LOUD = TICK + """\
struct Loud
    id: i32

var g_log: i64 = 0

fn note(d: i32)
    g_log = g_log * 10 + (d as i64)

impl Drop for Loud
    fn drop(self: @&Loud)
        note(self.id)

fn check(log: i64, code: i32) -> i32
    let same: bool = g_log == log
    g_log = 0
    g_n = 0
    if same then 0 else code

# Holds a `Loud` across its await.
async fn keeps(id: i32) -> i32
    let l: Loud = Loud { id: id }
    let t: i32 = await tick()
    t

# Owns nothing, and leaves no byte of its future zero.
async fn fills(n: i32) -> i32
    var buf: [256]u8 = [255; 256]
    let t: i32 = await tick()
    t + (buf[n as i64] as i32)

# Holds its argument across its await, then gives it back.
async fn passes(l: Loud) -> Loud
    let t: i32 = await tick()
    l

async fn outer(id: i32) -> i32
    let n: i32 = await fills(id)
    await keeps(id)

"""

# A suspended future is dropped after `polls` steps; the notes it leaves.
RUNS = {
    "sizes_program_runs": (SIZES, 57),
    "dropped_at_each_await": (LOUD + """\
async fn go() -> i32
    let a: i32 = await keeps(1)
    let b: i32 = await fills(3)
    let c: Loud = await passes(Loud { id: 2 })
    note(8)
    let d: i32 = await outer(3)
    let e: i32 = await keeps(4)
    a + b + d + e

fn cut(polls: i32)
    var p = go()
    for i in 0..polls
        let done: bool = future_poll(@&p)

fn main() -> i32
    cut(0)
    if check(0, 1) != 0
        return 1
    cut(1)                          # in keeps(1)
    if check(1, 1) != 0
        return 2
    cut(2)                          # in fills, over keeps' bytes
    if check(1, 1) != 0
        return 3
    cut(3)                          # in passes, holding its argument
    if check(12, 1) != 0
        return 4
    cut(4)                          # in outer's fills
    if check(182, 1) != 0
        return 5
    cut(5)                          # in outer's keeps
    if check(1832, 1) != 0          # the child's, then the locals
        return 6
    0
""", 0),
    "a_loop_goes_back_to_an_earlier_child": (LOUD + """\
async fn go(n: i32) -> i32
    var sum: i32 = 0
    for i in 0..n
        let l: Loud = await passes(Loud { id: i + 1 })
        sum += await fills(i)
        sum += await keeps(i + 5)
    sum

fn main() -> i32
    let r: i32 = await go(2)
    if r != 514
        return 1
    check(5162, 2)
""", 0),
    "a_result_nobody_takes_is_dropped_once": (LOUD + """\
async fn go() -> i32
    await passes(Loud { id: 1 })
    note(8)
    await passes(Loud { id: 2 })
    await fills(0)

fn main() -> i32
    let r: i32 = await go()
    if r != 256
        return 1
    check(182, 2)
""", 0),
    "a_held_future_keeps_its_own_place": (LOUD + """\
async fn go() -> i32
    var p = passes(Loud { id: 1 })
    let started: bool = future_poll(@&p)
    let n: i32 = await fills(0)
    let m: i32 = await keeps(2)
    let l: Loud = await p
    note(8)
    n + m + l.id

fn main() -> i32
    let r: i32 = await go()
    if r != 258
        return 1
    check(281, 2)
""", 0),
    "a_child_aligned_past_a_word": (LOUD + """\
fn splat(n: i64) -> v4i64
    let from: [4]i64 = [n; 4]
    let v: v4i64 = simd_loadu(@from[0])
    v

fn last(v: v4i64) -> i64
    var to: [4]i64 = [0; 4]
    simd_storeu(@to[0], v)
    to[3]

async fn lanes(n: i64) -> i64
    let v: v4i64 = splat(n)
    let t: i32 = await tick()
    last(v)

async fn go() -> i32
    let a: i32 = await keeps(1)
    let b: i64 = await lanes(40)
    a + (b as i32)

fn main() -> i32
    (await go()) - 41
""", 0),
}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_children_sharing_a_place_run_and_drop_as_their_own(compiler, tmp_path):
    assert_runs(compiler, tmp_path, RUNS)
