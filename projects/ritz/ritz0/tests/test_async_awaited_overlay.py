"""The futures an async fn awaits share one place in its own future.

An async fn is inside one await at a time, so the children it builds are never
alive together: each `__future_K` starts where the others do, in the field
`__awaited` of the generated type `<fn>$Awaited`, which is as large as the
largest of them.  A future then weighs its deepest chain of awaits, not the sum
of every await under it.

One child's bytes lie under the next one's, so a future dropped while it is
suspended must drop the child of the await it is suspended at and no other.
A tuple an await gives, which a `let (a, b)` takes apart, and an array of any
rank are held and dropped the same way.  Checked on ritz0 and ritz1: sizes, which both lay out alike, and what runs.
"""

from __future__ import annotations

import os
import re
import subprocess

import pytest

from ritz0_inproc import run_ritz0
from test_ritz1_async_fn import RITZ1_BIN, RITZ_ROOT
from test_table_rows import Whole, assert_refusals, assert_runs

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
    "a_tuple_let_takes_an_await_apart": (LOUD + """\
struct Box
    n: i32

impl Box
    async fn get(self: @Box) -> i32
        let t: i32 = await tick()
        self.n * t

async fn three(n: i32) -> (Loud, Loud, Loud)
    let t: i32 = await tick()
    (Loud { id: n + t }, Loud { id: 4 }, Loud { id: 5 })

type Ints = (i32, bool)

async fn ints(n: i32) -> Ints
    (n, true)

fn eat(l: Loud)
    note(9)

fn loud(id: i32) -> Loud
    Loud { id: id }

fn box(n: i32) -> Box
    Box { n: n }

fn boxes(n: i32) -> (Box, i32)
    (box(n), 2)

# `_` keeps its part to the block's end; `a` moves on the second pass.
async fn passes_of_a_loop()
    for i in 0..2
        let (a, _, b) = await three(i as i32)
        let t: i32 = await tick()
        if i == 1
            eat(a)
        note(3 + b.id)

async fn of_a_literal() -> i32
    let (_, b) = (loud(1), loud(2))
    let (n, yes) = (await ints(3), true)
    let (m, no) = n
    let t: i32 = await tick()
    note(8)
    if no and yes then m + b.id else 0

async fn of_a_param(p: (Loud, i32)) -> i32
    let (l, n) = p
    let t: i32 = await tick()
    l.id + n

async fn a_receiver() -> i32
    let (b, k) = (box(4), 2)
    (await b.get()) + k as i32

fn in_a_sync_fn() -> i32
    let (a, b) = await ints(6)
    let (x, _, z) = await three(0)
    let whole = await three(6)
    let (c, k) = boxes(5)
    if b then a + x.id + whole.2.id + (await c.get()) * k else 0

fn main() -> i32
    await passes_of_a_loop()
    if check(854192854, 1) != 0
        return 1
    if await of_a_literal() != 5 or check(821, 1) != 0
        return 2
    if await of_a_param((Loud { id: 7 }, 1)) != 8 or check(7, 1) != 0
        return 3
    if await a_receiver() != 6
        return 4
    g_n = 0
    if in_a_sync_fn() != 22 or check(745541, 1) != 0
        return 5
    0
""", 0),
    "an_array_of_arrays": (LOUD + """\
struct Crate
    g: [2][2]Loud
    one: Loud

fn four(n: i32) -> [2][2]Loud
    [ [Loud { id: n }, Loud { id: n + 1 }], [Loud { id: n + 2 }, Loud { id: n + 3 }] ]

async fn gives_back(v: [2][2]Loud) -> [2][2]Loud
    let t: i32 = await tick()
    v

async fn at_once<T>(v: T) -> T
    v

async fn stops(v: [2][2]Loud, stop: bool) -> i32
    if stop
        return 1
    let t: i32 = await tick()
    2

async fn keeps_four() -> i32
    var x: [2][2]Loud = four(1)
    let t: i32 = await tick()
    x = four(5)
    note(9)
    let u: i32 = await tick()
    let y: [2][2]Loud = x
    let w: i32 = await tick()
    y[1][1].id

async fn takes_a_part(c: Crate) -> i32
    let o: Loud = c.one
    let t: i32 = await tick()
    o.id

fn main() -> i32
    if true
        let a: [2][2]Loud = await gives_back(four(1))
        let b: [2][2]Loud = await at_once<[2][2]Loud>(four(5))
        note(9)
    if check(956781234, 1) != 0
        return 1
    if await stops(four(1), true) + await stops(four(5), false) != 3 or check(12345678, 1) != 0
        return 2
    if await keeps_four() != 8 or check(123495678, 1) != 0
        return 3
    if await takes_a_part(Crate { g: four(1), one: Loud { id: 7 } }) != 7 or check(71234, 1) != 0
        return 4
    0
""", 0),
}

_ASKS = (TICK + "struct Two\n    x: i32\n    y: i32\n\nstruct Holds\n    p: (i32, i32)\n\n"
         "fn holds() -> Holds\n    Holds { p: (1, 2) }\n\n"
         "async fn two() -> Two\n    Two { x: 1, y: 2 }\n\n"
         "async fn one() -> i32\n    1\n\n"
         "async fn pair() -> (i32, i32)\n    (1, 2)\n\n")


def _takes(pattern: str, value: str) -> str:
    return (_ASKS + f"async fn go() -> i32\n    {pattern} = {value}\n    let t: i32 = await tick()\n    t\n\n"
            "fn main() -> i32\n    await go()\n")


REFUSED = {
    "a_struct": (_takes("let ^(a, b)", "await two()"), Whole("`Two` is a struct, not a tuple: read its fields")),
    "no_tuple": (_takes("let ^(a, b)", "await one()"),
                 Whole("`let (..) = ..` destructures a tuple, and this value is not one")),
    "another_arity": (_takes("^let (a, b, c)", "await pair()"),
                      Whole("Tuple destructuring mismatch: expected 2 elements, got 3 names")),
    "no_type_told": (_takes("^let (a, b)", "holds().p"),
                     Whole("cannot infer the type of the tuple `let (..) = ..` destructures, which `go`'s future "
                           "holds across an `await`: bind it to a typed local first (`let t: (A, B) = ..`)")),
}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_children_sharing_a_place_run_and_drop_as_their_own(compiler, tmp_path):
    assert_runs(compiler, tmp_path, RUNS)
    assert_refusals(compiler, tmp_path, REFUSED)
