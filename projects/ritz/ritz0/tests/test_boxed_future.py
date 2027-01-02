"""`box_future(f(args))`: an async fn's future in a heap block, as the type
`BoxFuture<T>` (LANGUAGE_SPEC §16.6, ritzlib/async/boxed.ritz).

What runs and what is refused, on ritz0 and ritz1 alike.  Each table is one
pytest case per compiler: the suite's count is capped.
"""

from __future__ import annotations

import os
import subprocess

import pytest

import test_ritz1_for_header as for_header
from test_ritz1_async_fn import RITZ1_BIN
from test_table_rows import Prefix, assert_refusals, assert_runs, ritzlib_build

pytestmark = pytest.mark.integration

ROOT = RITZ1_BIN.parents[2]
COMPILERS = ("ritz0", "ritz1_bootstrap")

IMPORTS = """\
import ritzlib.async.boxed { BoxFuture, box_future }
"""

TICK = """\
var g_n: i32 = 0

# Pending every other call.
fn tick() -> Option<i32>
    g_n += 1
    if g_n % 2 != 0
        return None
    Some(1)

"""

# `Loud` notes its id as it drops; `check` compares the notes, in order.
LOUD = IMPORTS + TICK + """\
struct Loud
    id: i32

var g_log: i64 = 0

fn note(d: i32)
    g_log = g_log * 10 + (d as i64)

impl Drop for Loud
    fn drop(self: @&Loud)
        note(self.id)

fn check(log: i64) -> bool
    let same: bool = g_log == log
    g_log = 0
    g_n = 0
    same

fn polled(b: @&BoxFuture<i32>, times: i32) -> bool
    var done: bool = false
    for i in 0..times
        done = future_poll(b.future())
    done

# Holds its argument and a local across its await.
async fn holds(a: Loud, id: i32) -> i32
    let l: Loud = Loud { id: id }
    let t: i32 = await tick()
    a.id + l.id + t

async fn gives(id: i32) -> Loud
    let t: i32 = await tick()
    Loud { id: id }

"""

RUNS = {
    "what_a_box_can_hold": (IMPORTS + "import ritzlib.strview { StrView }\n" + TICK + """\
async fn add(a: i32, b: i32) -> i32
    let t: i32 = await tick()
    a + b + t

async fn nothing(n: @&i32)
    let t: i32 = await tick()
    *n += t

async fn at_once(n: i32) -> i64
    (n as i64) * 2

async fn same<T>(v: T) -> T
    let t: i32 = await tick()
    v

struct Counter
    n: i32

impl Counter
    async fn bump(self: @&Counter, by: i32) -> i32
        let t: i32 = await tick()
        self.n += by * t
        self.n

struct Pair<T>
    a: T
    b: T

impl<T> Pair<T>
    async fn second(self: Pair<T>) -> T
        let t: i32 = await tick()
        self.b

trait Reader
    async fn read(self: @&Self) -> i32

impl Reader for Counter
    async fn read(self: @&Counter) -> i32
        let t: i32 = await tick()
        self.n * 10

async fn through<R: Reader>(r: @&R) -> i32
    let b: BoxFuture<i32> = box_future(r.read())
    await b.finish()

fn main() -> i32
    let b: BoxFuture<i32> = box_future(add(40, 2))
    if await b.finish() != 43
        return 1
    var n: i32 = 4
    let u = box_future(nothing(@&n))
    await u.finish()
    if n != 5
        return 2
    let w: BoxFuture<i64> = box_future(at_once(21))
    if await w.finish() != 42
        return 3
    let g = box_future(same("hey"))
    let s: StrView = await g.finish()
    if not s.eq("hey")
        return 4
    let e = box_future(same<i64>(9))
    if await e.finish() != 9
        return 5
    var c: Counter = Counter { n: 1 }
    let m: BoxFuture<i32> = box_future(c.bump(6))
    if await m.finish() != 7
        return 6
    let p: Pair<i32> = Pair<i32> { a: 1, b: 8 }
    let q: BoxFuture<i32> = box_future(p.second())
    if await q.finish() != 8
        return 7
    if await through(@&c) != 70
        return 8
    0
""", 0),
    "results_named_by_more_than_a_word": (IMPORTS + """\
import ritzlib.result { Result }
import ritzlib.strview { StrView }

struct P
    n: i32

fn twice(n: i32) -> i32
    n * 2

async fn a_fn() -> fn(i32) -> i32
    twice

async fn a_ref<T>(n: @T) -> @T
    n

async fn to_write(p: @&P) -> @&P
    p

async fn to_array(a: @[3]u8) -> @[3]u8
    a

async fn pointer(a: *[3]u8) -> *[3]u8
    a

async fn pair() -> (i32, StrView)
    (3, "ab")

async fn nested(n: i32) -> Result<Option<i32>, StrView>
    Ok(Some(n))

async fn grid() -> [2][3]u8
    [ [1, 2, 3], [4, 5, 6] ]

async fn twice_pointed(p: **u8) -> **u8
    p

fn main() -> i32
    let f: fn(i32) -> i32 = await box_future(a_fn()).finish()
    let n: i32 = 6
    let r: @i32 = await box_future(a_ref<i32>(@n)).finish()
    if f(4) != 8 or *r != 6
        return 1
    var p = P { n: 1 }
    let q: @&P = await box_future(to_write(@&p)).finish()
    q.n = 20
    let a: [3]u8 = [1, 2, 3]
    let b: @[3]u8 = await box_future(to_array(@a)).finish()
    let c: *[3]u8 = await box_future(pointer(@a)).finish()
    if p.n != 20 or b[2] != 3 or (*c)[1] != 2
        return 2
    let both = await box_future(pair()).finish()
    let (x, s) = both
    if x != 3 or not s.eq("ab")
        return 3
    let g: [2][3]u8 = await box_future(grid()).finish()
    var byte: u8 = 7
    var at: *u8 = @&byte
    let held: **u8 = await box_future(twice_pointed(@&at)).finish()
    if g[1][2] != 6 or **held != 7
        return 6
    match await box_future(nested(2)).finish()
        Ok(o) => if o.unwrap_or(0) == 2 then 0 else 4
        Err(_) => 5
""", 0),
    "an_async_fn_awaits_itself": (IMPORTS + TICK + """\
async fn depth(n: i32) -> i32
    if n == 0
        return 0
    let t: i32 = await tick()
    let deeper: BoxFuture<i32> = box_future(depth(n - 1))
    t + await deeper.finish()

async fn even(n: i32) -> bool
    if n == 0
        return true
    await odd(n - 1)

async fn odd(n: i32) -> bool
    if n == 0
        return false
    let rest = box_future(even(n - 1))
    await rest.finish()

fn main() -> i32
    if await depth(60) != 60
        return 1
    if await even(7)
        return 2
    if not (await even(10))
        return 3
    0
""", 0),
    "a_field_an_element_a_result": (LOUD.replace(
        "import", "import ritzlib.gvec { Vec, vec_new }\nimport", 1) + """\
struct Job
    turn: BoxFuture<i32>
    at: i32

fn started(id: i32) -> BoxFuture<i32>
    box_future(holds(Loud { id: id }, 1))

fn main() -> i32
    let job: Job = Job { turn: started(4), at: 1 }
    if await job.turn.finish() != 6 or not check(14)
        return 1
    var all: Vec<BoxFuture<i32>> = vec_new<BoxFuture<i32>>()
    for i in 0..3
        all.push(started((i + 5) as i32))
    for i in 0..all.len()
        g_n = 0
        let done: bool = future_poll(all[i].future())
    var sum: i32 = 0
    let first: BoxFuture<i32> = all.remove(0)
    sum += await first.finish()
    if sum != 7 or not check(15)
        return 2
    all.clear()
    if check(1617) then 0 else 3
""", 0),
    "dropped_at_each_point": (LOUD + """\
fn cut(polls: i32)
    var b: BoxFuture<i32> = box_future(holds(Loud { id: 2 }, 1))
    let done: bool = polled(@&b, polls)

fn cut_result(polls: i32)
    var b: BoxFuture<Loud> = box_future(gives(3))
    for i in 0..polls
        let done: bool = future_poll(b.future())

async fn nested() -> i32
    let own: Loud = Loud { id: 9 }
    let inner: BoxFuture<i32> = box_future(holds(Loud { id: 2 }, 1))
    await inner.finish()

async fn nest(n: i32) -> i32
    let own: Loud = Loud { id: n }
    if n == 1
        return await tick()
    let inner: BoxFuture<i32> = box_future(nest(n - 1))
    await inner.finish()

fn main() -> i32
    cut(0)
    if not check(2)                 # its argument alone
        return 1
    cut(1)
    if not check(12)                # the local, then the argument
        return 2
    cut(3)
    if not check(12)                # both, as it ran to its end
        return 3
    cut_result(1)
    if not check(0)
        return 4
    cut_result(2)
    if not check(3)                 # the result nobody took
        return 5
    if true
        let l: Loud = await box_result()
        note(8)
    if not check(83)
        return 6
    if true
        var b: BoxFuture<i32> = box_future(nested())
        let done: bool = polled(@&b, 1)
    if not check(129)               # the box's future, then its own local
        return 7
    if true
        var b: BoxFuture<i32> = box_future(nest(4))
        let done: bool = polled(@&b, 1)
    if not check(1234)
        return 8
    var b: BoxFuture<i32> = box_future(nest(3))
    if not polled(@&b, 2) or not check(123)
        return 9
    if await b.finish() != 1 or not check(0)
        return 10
    0

async fn box_result() -> Loud
    let b: BoxFuture<Loud> = box_future(gives(3))
    await b.finish()
""", 0),
    "stored_over_and_finished_on_one_path": (LOUD + """\
async fn maybe(take: bool) -> i32
    var b: BoxFuture<i32> = box_future(holds(Loud { id: 2 }, 1))
    let done: bool = polled(@&b, 1)
    b = box_future(holds(Loud { id: 4 }, 3))
    note(8)
    if take
        return await b.finish()
    let t: i32 = await tick()
    t

fn main() -> i32
    if await maybe(true) != 8 or not check(12834)
        return 1
    if await maybe(false) != 1 or not check(1284)
        return 2
    0
""", 0),
    # 32 MB of future on an 8 MB stack: built, polled and dropped in its block.
    "never_on_the_stack": (LOUD + """\
async fn wide(l: Loud) -> i32
    var buf: [33554432]u8 = [1; 33554432]
    let t: i32 = await tick()
    (buf[33554431] as i32) + l.id + t

fn main() -> i32
    var cut: BoxFuture<i32> = box_future(wide(Loud { id: 1 }))
    let done: bool = polled(@&cut, 1)
    g_n = 0
    let b: BoxFuture<i32> = box_future(wide(Loud { id: 2 }))
    if await b.finish() != 4
        return 1
    if check(2) then 0 else 2
""", 0),
    "out_of_memory": (LOUD.replace(
        "import", "import ritzlib.sys { syscall2 }\nimport", 1) + """\
async fn huge(l: Loud) -> i32
    var buf: [1073741824]u8 = [1; 1073741824]
    let t: i32 = await tick()
    (buf[5] as i32) + l.id + t

fn attempt() -> bool
    let b: BoxFuture<i32> = box_future(huge(Loud { id: 2 }))
    b.valid()

fn main() -> i32
    var limit: [2]i64 = [268435456, 268435456]
    if syscall2(160, 9, @limit as i64) != 0       # setrlimit(RLIMIT_AS)
        return 1
    if attempt()
        return 2
    if not check(2)                 # the argument, which no future took
        return 3
    let small: BoxFuture<i32> = box_future(holds(Loud { id: 1 }, 1))
    if small.valid() then 0 else 4
""", 0),
    "a_generic_a_method_a_trait": (IMPORTS + """\
trait Source
    async fn next(self: @&Self) -> i32

struct Up
    n: i32

struct Tens
    n: i32

impl Up
    async fn made(n: i32) -> i32
        n

impl Source for Up
    async fn next(self: @&Up) -> i32
        self.n += 1
        self.n

impl Source for Tens
    async fn next(self: @&Tens) -> i32
        self.n * 10

async fn through<S: Source>(s: @&S) -> i32
    let b: BoxFuture<i32> = box_future(s.next())
    await b.finish()

async fn same<T>(x: T) -> T
    x

async fn three() -> [3]u8
    [1, 2, 3]

struct Holder<T>
    v: T

impl<T> Holder<T>
    async fn get(self: @Holder<T>) -> i32
        5

    fn get_boxed(self: @Holder<T>) -> i32
        6

fn main() -> i32
    var up: Up = Up { n: 1 }
    var tens: Tens = Tens { n: 2 }
    if await box_future(through(@&up)).finish() != 2 or await box_future(through(@&tens)).finish() != 20
        return 1
    let small: BoxFuture<u16> = box_future(same<u16>(9))
    let told = box_future(same(true))
    if await small.finish() != 9 or not await told.finish()
        return 2
    let bytes: [3]u8 = await box_future(three()).finish()
    if bytes[2] != 3
        return 3
    let h: Holder<u8> = Holder<u8> { v: 1 }
    let got = box_future(h.get())
    if await got.finish() != 5 or h.get_boxed() != 6
        return 4
    let b = box_future(Up.made(3))
    if await b.finish() == 3 then 0 else 5
""", 0),
    "driven_by_a_runtime": (LOUD.replace(
        "import", "import ritzlib.async.runtime { Runtime, deadline_in, reached }\nimport ritzlib.instant { Instant }\n"
        "import ritzlib.time { duration_ms }\nimport", 1)
        + """\
async fn waits(l: Loud, until: Instant) -> i32
    await reached(until)
    note(7)
    l.id

fn main() -> i32
    var rt: Runtime = Runtime.new()
    let sooner: Instant = deadline_in(duration_ms(1))
    let later: Instant = sooner.saturating_add(duration_ms(19))
    var a: BoxFuture<i32> = box_future(waits(Loud { id: 1 }, later))
    var b: BoxFuture<i32> = box_future(waits(Loud { id: 2 }, sooner))
    rt.spawn(a.future())
    rt.spawn(b.future())
    let moved: BoxFuture<i32> = a       # the future stays where it was spawned
    match rt.run_spawned()
        Ok(_) => pass
        Err(_) => return 1
    if not check(7271)
        return 2
    if await moved.finish() != 1 or await b.finish() != 2
        return 3
    if check(0) then 0 else 4
""", 0),
}

WORK = IMPORTS + TICK + """\
async fn add(a: i32, b: i32) -> i32
    let t: i32 = await tick()
    a + b + t

async fn reads(n: @i32) -> i32
    let t: i32 = await tick()
    *n + t

fn plain(n: i32) -> i32
    n

"""

WORK += """\
async fn adds(n: @&i32)
    *n += await tick()

async fn text(s: StrView) -> i32
    s.len as i32 + await tick()

async fn same<T>(n: i32) -> i32
    n

struct Counter
    n: i32

impl Counter
    async fn next(self: @&Counter) -> i32
        self.n += await tick()
        self.n

"""
WORK = "import ritzlib.string { String, string_from }\nimport ritzlib.strview { StrView }\n" + WORK

NOT_ASYNC = ("`box_future` takes a call of an async fn, `box_future(f(..))`: "
             "it builds that call's future on the heap")

DISCARDED = "result of [[must_use]] fn 'box_future' is discarded"
LOCAL = "cannot return a view of local `{}`: it ends with the fn; return an owned value"


def _main(*lines: str) -> str:
    return WORK + "fn main() -> i32\n" + "".join(f"    {line}\n" for line in lines) + "    0\n"


def _leaks(result: str, *lines: str) -> str:
    """A fn `-> result` whose body is `lines`."""
    return WORK + f"fn leak() -> {result}\n" + "".join(f"    {line}\n" for line in lines)


REFUSED = {
    # `finish` takes the box, so a result is taken once.
    "finished_twice": (_main(
        "let b: BoxFuture<i32> = box_future(add(1, 2))",
        "let v: i32 = await b.finish()",
        "let w: i32 = await ^b.finish()"), Prefix("use of moved value: `b`")),
    "finished_twice_in_an_async_fn": (WORK + """\
async fn go() -> i32
    let b: BoxFuture<i32> = box_future(add(1, 2))
    let v: i32 = await b.finish()
    v + await ^b.finish()
""", Prefix("use of moved value: `b`")),
    "its_future_used_after_finish": (_main(
        "var b: BoxFuture<i32> = box_future(add(1, 2))",
        "let f: @&Future = b.future()",
        "let v: i32 = await b.finish()",
        "let done: bool = future_poll(^f)"), Prefix("`f` borrows from `b`, which is moved at")),
    # Only an async fn's call can be boxed.
    "a_plain_fn": (_main("let b = ^box_future(plain(1))"), NOT_ASYNC),
    "a_held_future": (_main("var p = add(1, 2)", "let b = ^box_future(p)"), NOT_ASYNC),
    "two_arguments": (_main("let b = ^box_future(add(1, 2), 3)"), NOT_ASYNC),
    "a_local_named_as_an_async_fn": (WORK + """\
fn through(add: fn(i32, i32) -> i32)
    let b = ^box_future(add(1, 2))
""", NOT_ASYNC),
    "a_value": (_main("let b = ^box_future"), "`box_future` is generic, so it can't be used as a value: call it"),
    # The boxed call is checked as any call, under the name the source wrote.
    "too_few_arguments": (_main("let b = box_future(^add(1))"),
                          "`add` called with 1 argument(s) but defined with 2"),
    "a_wrong_argument": (_main("let b = box_future(add(^Counter { n: 1 }, 2))"),
                         Prefix("argument 1 of `add` has the wrong type")),
    "no_type_argument": (_main("let b = box_future(^same(2))"),
                         "can't infer `T` for `same`: write `same<T>(...)`"),
    "discarded": (_main("box_future(^add(1, 2))"), DISCARDED),
    "a_method_discarded": (_main("var c: Counter = Counter { n: 1 }", "box_future(^c.next())"), DISCARDED),
    # A box borrows what its call was lent.
    "leaks_a_local": (_leaks("BoxFuture<i32>", "let n: i32 = 4", "box_future(reads(@^n))"),
                      LOCAL.format("n")),
    "leaks_a_local_through_a_let": (_leaks(
        "BoxFuture<i32>", "let n: i32 = 4",
        "let b: BoxFuture<i32> = box_future(reads(@^n))", "b"), LOCAL.format("n")),
    "leaks_a_local_lent_to_write": (_leaks("BoxFuture<()>", "var n: i32 = 4", "box_future(adds(@&^n))"),
                                    LOCAL.format("n")),
    "leaks_a_locals_text": (_leaks(
        "BoxFuture<i32>", 'let s: String = string_from("a")', "box_future(text(^s.as_view()))"),
        LOCAL.format("s")),
    "leaks_a_receiver": (_leaks(
        "BoxFuture<i32>", "var c: Counter = Counter { n: 1 }", "box_future(^c.next())"), LOCAL.format("c")),
    "leaks_a_local_in_a_struct": (WORK + """\
struct Job
    b: BoxFuture<i32>

fn leak() -> Job
    let n: i32 = 4
    Job { b: box_future(reads(@^n)) }
""", LOCAL.format("n")),
    "outlives_a_block": (_main(
        "var b: BoxFuture<i32> = box_future(add(1, 2))", "if true", "    let n: i32 = 4",
        "    b = box_future(reads(@n))", "let v: i32 = await ^b.finish()"),
        Prefix("`b` borrows from `n`, which is dropped at")),
    "outlives_what_moved": (WORK + """\
fn eat(s: String)
    pass

""" + _main(
        'let s: String = string_from("a")', "let b = box_future(text(s.as_view()))", "eat(s)",
        "let v: i32 = await ^b.finish()")[len(WORK):], Prefix("`b` borrows from `s`, which is moved at")),
}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_what_a_box_runs(compiler, tmp_path):
    assert_runs(compiler, tmp_path, RUNS, build=ritzlib_build(RITZ1_BIN))
    if compiler != "ritz0":
        # ritzlib as the dependency `rz` passes, whose files are `ritzlib/./..`.
        src = tmp_path / "as_dependency.ritz"
        src.write_text(RUNS["an_async_fn_awaits_itself"][0])
        built = subprocess.run([str(RITZ1_BIN), str(src), "-o", str(tmp_path / "dep.ll"),
                                "--dep", f"ritzlib={ROOT}/ritzlib/."],
                               capture_output=True, text=True, env=dict(os.environ, RITZ_PATH=""))
        assert built.returncode == 0, built.stdout + built.stderr


@pytest.mark.parametrize("compiler", COMPILERS)
def test_what_a_box_refuses(compiler, tmp_path):
    assert_refusals(compiler, tmp_path, REFUSED, compile=for_header.batch_compile(RITZ1_BIN))
