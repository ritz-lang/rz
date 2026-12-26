"""Who owns what an `await` gives (LANGUAGE_SPEC §16.5).

The value of an `await` is nobody's until something takes it, as a call's
is: an async fn's or method's result, the result of a future kept in a local,
or the `T` a poll source hands over.  Moved on, it is its new owner's; taken
by nothing, it is a temporary and dropped once.  An argument of an awaited
call moves into the future as into any call.  The rows count the drops of a
`Tracked`: each value is dropped once, and not while an owner still holds it.

`v01`, `v02` and `v03` are the acceptance rows: move-only values (`String`,
a `Vec`'s elements) through awaits.  ritz0 only.
"""

from __future__ import annotations

import subprocess

import pytest

from test_table_rows import Prefix, assert_refusals, assert_runs, ritzlib_build

pytestmark = pytest.mark.integration

# `tick` and `handed` are poll sources, Pending every other call.  `check`
# compares a case's answer and the drops run by the time it returned.
PRELUDE = """\
var g_drops: i32 = 0
var g_n: i32 = 0

struct Tracked
    id: i32

impl Drop for Tracked
    fn drop(self: @&Tracked)
        g_drops += 1

struct Box
    held: i32

impl Box
    pub async fn make(self: @&Box) -> Tracked
        let t: i32 = await tick()
        self.held += t
        Tracked { id: self.held }

fn tick() -> Option<i32>
    g_n = g_n + 1
    if g_n % 2 != 0
        return None
    Some(1)

# A poll source handing over a move-only value.
fn handed() -> Option<Option<Tracked>>
    g_n = g_n + 1
    if g_n % 2 != 0
        return None
    Some(Some(Tracked { id: g_n }))

async fn make() -> Tracked
    let t: i32 = await tick()
    Tracked { id: t }

fn consume(t: Tracked) -> i32
    t.id

fn peek(t: @Tracked) -> i32
    t.id

fn both(a: Tracked, b: Tracked) -> i32
    a.id + b.id

async fn eat(t: Tracked) -> i32
    let n: i32 = await tick()
    t.id + n

async fn a_returned() -> Tracked
    await make()

fn check(got: i32, want: i32, drops: i32, code: i32) -> i32
    if got != want
        return code
    if g_drops != drops
        return code + 1
    g_drops = 0
    0

"""

RUNS = {
    # Suspended in an async fn.  Each case's answer is `drops so far * 10 +
    # what it read`, taken as its last statement begins.
    "in_an_async_fn": (PRELUDE + """\
# Each returns the drops that had run when its last statement began.
async fn a_match_untaken() -> i32
    var seen: i32 = 0
    match await handed()
        Some(_) =>
            seen = 1
        None =>
            seen = 2
    g_drops * 10 + seen

async fn a_field_of_temp() -> i32
    let id: i32 = (await make()).id
    let n: i32 = await tick()
    g_drops * 10 + id

async fn a_borrowed_temp() -> i32
    let id: i32 = peek(@(await make()))
    let n: i32 = await tick()
    g_drops * 10 + id

async fn a_discarded() -> i32
    await make()
    await handed()
    var b: Box = Box { held: 0 }
    await b.make()
    let n: i32 = await tick()
    g_drops

async fn a_untyped_let_moved() -> i32
    let x = await make()
    let n: i32 = await tick()
    let id: i32 = consume(x)
    g_drops * 10 + id

async fn a_untyped_let_kept() -> i32
    let x = await make()
    let n: i32 = await tick()
    g_drops * 10 + x.id

async fn a_two_nested() -> i32
    let sum: i32 = both(await make(), await make())
    g_drops * 10 + sum

async fn a_passed_on() -> i32
    let t: Tracked = await a_returned()
    let n: i32 = await eat(t)
    g_drops * 10 + n

async fn a_method_temp() -> i32
    var b: Box = Box { held: 4 }
    let id: i32 = (await b.make()).id
    let n: i32 = await tick()
    g_drops * 10 + id

async fn in_async() -> i32
    var bad: i32 = check(await a_match_untaken(), 11, 1, 10)
    if bad != 0
        return bad
    bad = check(await a_field_of_temp(), 11, 1, 20)
    if bad != 0
        return bad
    bad = check(await a_borrowed_temp(), 11, 1, 30)
    if bad != 0
        return bad
    bad = check(await a_discarded(), 3, 3, 40)
    if bad != 0
        return bad
    bad = check(await a_untyped_let_moved(), 11, 1, 50)
    if bad != 0
        return bad
    bad = check(await a_untyped_let_kept(), 1, 1, 60)
    if bad != 0
        return bad
    bad = check(await a_two_nested(), 22, 2, 70)
    if bad != 0
        return bad
    bad = check(await a_passed_on(), 12, 1, 80)
    if bad != 0
        return bad
    check(await a_method_temp(), 15, 1, 90)

pub fn main() -> i32
    await in_async()
""", 0),
    # The same forms driven in place by a plain fn.
    "driven_in_place": (PRELUDE + """\
async fn make_opt() -> Option<Tracked>
    let t: i32 = await tick()
    Some(Tracked { id: t })

fn p_match_awaited(take: bool) -> i32
    var seen: i32 = 0
    match await make_opt()
        Some(t) =>
            if take
                seen = consume(t)
            else
                seen = 2
        None =>
            seen = 3
    g_drops * 10 + seen

fn p_match(take: bool) -> i32
    var seen: i32 = 0
    let opt: Option<Tracked> = Some(await make())
    match opt
        Some(t) =>
            if take
                seen = consume(t)
            else
                seen = 2
        None =>
            seen = 3
    g_drops * 10 + seen

fn p_field_of_temp() -> i32
    let id: i32 = (await make()).id
    g_drops * 10 + id

fn p_discarded() -> i32
    await make()
    var b: Box = Box { held: 0 }
    await b.make()
    g_drops

fn p_untyped_let_moved() -> i32
    let x = await make()
    let id: i32 = consume(x)
    g_drops * 10 + id

fn p_nested() -> i32
    let sum: i32 = both(await make(), await make())
    g_drops * 10 + sum

fn p_passed_on() -> i32
    let t: Tracked = await a_returned()
    let n: i32 = await eat(t)
    g_drops * 10 + n

fn in_place() -> i32
    var bad: i32 = check(p_match_awaited(true), 11, 1, 90)
    if bad != 0
        return bad
    bad = check(p_match_awaited(false), 12, 1, 100)
    if bad != 0
        return bad
    bad = check(p_match(true), 11, 1, 110)
    if bad != 0
        return bad
    bad = check(p_match(false), 12, 1, 120)
    if bad != 0
        return bad
    bad = check(p_field_of_temp(), 11, 1, 130)
    if bad != 0
        return bad
    bad = check(p_discarded(), 2, 2, 150)
    if bad != 0
        return bad
    bad = check(p_untyped_let_moved(), 11, 1, 160)
    if bad != 0
        return bad
    bad = check(p_nested(), 22, 2, 170)
    if bad != 0
        return bad
    check(p_passed_on(), 12, 1, 180)

pub fn main() -> i32
    in_place()
""", 0),
    # An awaited temporary in a condition, evaluated once per pass; a match on
    # an awaited value whose arm awaits; and an early `return` past a local.
    "in_conditions_and_awaiting_arms": ("""\
var g_drops: i32 = 0
var g_n: i32 = 0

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

fn handed() -> Option<Option<Tracked>>
    g_n = g_n + 1
    if g_n % 2 != 0
        return None
    Some(Some(Tracked { id: 1 }))

async fn make() -> Tracked
    let t: i32 = await tick()
    Tracked { id: t }

async fn eat(t: Tracked) -> i32
    let n: i32 = await tick()
    t.id + n

struct Shelf
    a: Option<Tracked>
    n: i32

# The arm awaits, so the match is lowered: the payload moves on once.
async fn arm_awaits(shelf: @&Shelf) -> i32
    match await handed()
        Some(item) =>
            shelf.n = await eat(item)
        None =>
            shelf.n = 0
    g_drops * 10 + shelf.n

async fn in_a_condition() -> i32
    var n: i32 = 0
    if (await make()).id > 0
        n = await tick()
    g_drops * 10 + n

async fn in_a_loop_condition() -> i32
    var n: i32 = 0
    while (await make()).id + n < 3
        n += await tick()
    g_drops * 10 + n

async fn early_out(stop: bool) -> i32
    let kept: Tracked = await make()
    if stop
        return (await make()).id
    let n: i32 = await tick()
    kept.id + n

fn check(got: i32, want: i32, drops: i32, code: i32) -> i32
    if got != want
        return code
    if g_drops != drops
        return code + 1
    g_drops = 0
    0

async fn run() -> i32
    var shelf: Shelf = Shelf { a: None, n: 0 }
    var bad: i32 = check(await arm_awaits(@&shelf), 12, 1, 10)
    if bad != 0
        return bad
    bad = check(await in_a_condition(), 11, 1, 20)
    if bad != 0
        return bad
    bad = check(await in_a_loop_condition(), 32, 3, 30)
    if bad != 0
        return bad
    bad = check(await early_out(true), 1, 2, 40)
    if bad != 0
        return bad
    check(await early_out(false), 2, 1, 50)

pub fn main() -> i32
    await run()
""", 0),
    # A poll source's value moved on in a loop: the answer that carried it is
    # not dropped as well.
    "a_poll_result_moved_on_in_a_loop": ("""\
var g_drops: i32 = 0

struct Tracked
    id: i32

impl Drop for Tracked
    fn drop(self: @&Tracked)
        g_drops += 1

struct Source
    polls: i32

fn handed(s: @&Source) -> Option<Option<Tracked>>
    s.polls += 1
    if s.polls % 2 != 0
        return None
    Some(Some(Tracked { id: s.polls }))

struct Shelf
    a: Option<Tracked>
    b: Option<Tracked>
    n: i32

fn put(shelf: @&Shelf, t: Tracked)
    if shelf.n == 0
        shelf.a = Some(t)
    else
        shelf.b = Some(t)
    shelf.n += 1

async fn keeps_two(s: @&Source, kept: @&Shelf) -> i32
    var taken: i32 = 0
    while taken < 2
        match await handed(s)
            Some(item) =>
                put(kept, item)
                taken += 1
            None =>
                taken = 2
    g_drops

fn run() -> i32
    var s: Source = Source { polls: 0 }
    var kept: Shelf = Shelf { a: None, b: None, n: 0 }
    let early: i32 = await keeps_two(@&s, @&kept)
    var bad: i32 = 0
    if early != 0
        bad += 1
    if g_drops != 0
        bad += 2
    if kept.n != 2
        bad += 4
    bad

pub fn main() -> i32
    let bad: i32 = run()
    if g_drops != 2
        return bad + 8
    bad
""", 0),
    # A local moved into an awaited call is the callee's: dropped once, there.
    "moved_into_an_awaited_call": ("""\
var g_drops: i32 = 0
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

async fn consume(g: Guard) -> i32
    let t: i32 = await tick()
    g.id + t

async fn outer() -> i32
    let g: Guard = Guard { id: 1 }
    let n: i32 = await tick()
    let v: i32 = await consume(g)
    v + n

fn direct() -> i32
    let h: Guard = Guard { id: 2 }
    await consume(h)

fn main() -> i32
    let a: i32 = await outer()
    if g_drops != 1
        return 10 + g_drops
    let b: i32 = direct()
    if g_drops != 2
        return 20 + g_drops
    a + b - 6
""", 0),
    # A future kept in a local: its result is read where the future is, a
    # copy type as often as it is awaited, a move-only one once.
    "a_kept_future": ("""\
var g_drops: i32 = 0
var g_n: i32 = 0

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

async fn make() -> Tracked
    let t: i32 = await tick()
    Tracked { id: t }

async fn count() -> i32
    let t: i32 = await tick()
    t + 1

fn consume(t: Tracked) -> i32
    t.id

async fn kept_in_async() -> i32
    var p = make()
    var c = count()
    let n: i32 = await tick()
    let id: i32 = (await p).id
    let twice: i32 = (await c) + (await c)
    g_drops * 100 + id * 10 + twice

fn kept_in_place() -> i32
    var p = make()
    while not future_poll(@&p)
        g_n += 0
    let t: Tracked = await p
    g_drops * 10 + consume(t)

pub fn main() -> i32
    if (await kept_in_async()) != 114
        return 1
    if g_drops != 1
        return 2
    g_drops = 0
    if kept_in_place() != 1
        return 3
    if g_drops != 1
        return 4
    0
""", 0),
    # An awaited call holds an operand while a later one can still leave
    # through `?` (§13.6), as any call does, and has it once the future is
    # built: the callee drops it then, the caller if `?` left first.
    "handed_to_an_awaited_call_beside_a_try": ("""\
var g_drops: i32 = 0
var g_n: i32 = 0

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

fn count(fail: bool) -> Result<i32, i32>
    if fail
        return Err(9)
    Ok(1)

fn make() -> Tracked
    Tracked { id: 1 }

async fn temporary_to_a_fn(fail: bool) -> Result<i32, i32>
    let n: i32 = await tick()
    Ok(await send_fn(make(), count(fail)?))

async fn temporary_to_a_method(c: @&Conn, fail: bool) -> Result<i32, i32>
    let n: i32 = await tick()
    Ok(await c.send(Tracked { id: 1 }, count(fail)?))

fn local_in_place(fail: bool) -> Result<i32, i32>
    let t: Tracked = make()
    Ok(await send_fn(t, count(fail)?))

fn temporary_in_place(fail: bool) -> Result<i32, i32>
    Ok(await send_fn(make(), count(fail)?))

fn method_in_place(c: @&Conn, fail: bool) -> Result<i32, i32>
    let t: Tracked = make()
    Ok(await c.send(t, count(fail)?))

# The answer, and one drop: the callee's when the call was made, the
# caller's when `?` left before it.
fn check(r: Result<i32, i32>, fail: bool, code: i32) -> i32
    let got: i32 = match r
        Ok(v) => v
        Err(e) => 40 + e
    var want: i32 = 3
    if fail
        want = 49
    if got != want
        return code
    if g_drops != 1
        return code + 1 + g_drops
    g_drops = 0
    0

async fn run() -> i32
    var c: Conn = Conn { sent: 0 }
    var bad: i32 = 0
    var i: i32 = 0
    while i < 2 and bad == 0
        let fail: bool = i == 1
        bad = check(await temporary_to_a_fn(fail), fail, 10 + 100 * i)
        if bad == 0
            bad = check(await temporary_to_a_method(@&c, fail), fail, 20 + 100 * i)
        if bad == 0
            bad = check(local_in_place(fail), fail, 30 + 100 * i)
        if bad == 0
            bad = check(temporary_in_place(fail), fail, 40 + 100 * i)
        if bad == 0
            bad = check(method_in_place(@&c, fail), fail, 50 + 100 * i)
        i += 1
    bad

pub fn main() -> i32
    await run()
""", 0),
}


def test_an_awaited_value_is_owned_and_dropped_once(tmp_path):
    assert_runs("ritz0", tmp_path, RUNS)


# ---- a value that moved through an await is gone ---------------------------

REFUSAL_HEAD = """\
var g_drops: i32 = 0

struct Tracked
    id: i32

impl Drop for Tracked
    fn drop(self: @&Tracked)
        g_drops += 1

async fn make() -> Tracked
    Tracked { id: 1 }

async fn eat(t: Tracked) -> i32
    t.id

fn consume(t: Tracked) -> i32
    t.id

"""

REFUSALS = {
    "after_an_awaited_call_took_it": (REFUSAL_HEAD + """\
async fn twice() -> i32
    let t: Tracked = Tracked { id: 1 }
    let a: i32 = await eat(t)
    a + consume(^t)

pub fn main() -> i32
    await twice()
""", Prefix("use of moved value: `t`")),
    "after_an_awaited_call_took_it_in_a_plain_fn": (REFUSAL_HEAD + """\
pub fn main() -> i32
    let t: Tracked = Tracked { id: 1 }
    let a: i32 = await eat(t)
    a + ^t.id
""", Prefix("use of moved value: `t`")),
    # An untyped `let` of an await is typed by what the await gives.
    "an_awaited_value_moved_twice": (REFUSAL_HEAD + """\
async fn twice() -> i32
    let t = await make()
    let a: i32 = consume(t)
    a + consume(^t)

pub fn main() -> i32
    await twice()
""", Prefix("use of moved value: `t`")),
    "a_kept_futures_move_only_result_awaited_twice": (REFUSAL_HEAD + """\
pub fn main() -> i32
    var p = make()
    let a: Tracked = await p
    let b: Tracked = await ^p
    a.id + b.id
""", Prefix("use of moved value: `p`")),
}


def test_a_value_moved_through_an_await_is_gone(tmp_path):
    assert_refusals("ritz0", tmp_path, REFUSALS)


# ---- the acceptance rows, which import ritzlib -----------------------------

# One such await in each async fn: bound to a `let`, nested in a `let`'s
# call, nested in a field assignment, and a String carried across an await.
V01 = """\
import ritzlib.option { Option }
import ritzlib.string { String, string_from, string_new }

struct Counter
    polls: i32

# Pending once, then Ready with a name.
fn named(c: @&Counter) -> Option<Option<String>>
    c.polls += 1
    if c.polls % 2 != 0
        return None
    Some(Some(string_from("one")))

fn text_of(v: Option<String>) -> String
    match v
        Some(s) => s
        None => string_new()

struct Seen
    a: String
    b: String
    c: String
    d: String

# a: the await's value bound to a let, then moved into a call.
async fn bound_then_moved(seen: @&Seen, c: @&Counter) -> i32
    let got: Option<String> = await named(c)
    let text: String = text_of(got)
    seen.a = text
    0

# b: the await nested in a call argument, bound to a let.
async fn nested_in_let(seen: @&Seen, c: @&Counter) -> i32
    let text: String = text_of(await named(c))
    seen.b = text
    0

# c: the await nested in a call argument, assigned straight to a field.
async fn nested_in_assignment(seen: @&Seen, c: @&Counter) -> i32
    seen.c = text_of(await named(c))
    0

# d: a String local that lives across an await, then moved out.
async fn moved_after_await(seen: @&Seen, c: @&Counter) -> i32
    var text: String = string_from("o")
    let got: Option<String> = await named(c)
    text.push_str("ne")
    seen.d = text
    if got.is_some() then 0 else 1

pub fn main() -> i32
    var c: Counter = Counter { polls: 0 }
    var seen: Seen = Seen { a: string_new(), b: string_new(), c: string_new(), d: string_new() }
    var bad: i32 = 0
    bad += await bound_then_moved(@&seen, @&c)
    bad += await nested_in_let(@&seen, @&c)
    bad += await nested_in_assignment(@&seen, @&c)
    bad += await moved_after_await(@&seen, @&c)
    if not seen.a.as_view().eq("one")
        bad += 10
    if not seen.b.as_view().eq("one")
        bad += 20
    if not seen.c.as_view().eq("one")
        bad += 40
    if not seen.d.as_view().eq("one")
        bad += 80
    bad
"""

# Two awaits in one async fn, each nested in a call argument.
V02 = """\
import ritzlib.option { Option }
import ritzlib.string { String, string_from, string_new }

struct Counter
    polls: i32

# Pending once, then Ready with a name that counts the asks.
fn named(c: @&Counter) -> Option<Option<String>>
    c.polls += 1
    if c.polls % 2 != 0
        return None
    if c.polls == 2
        return Some(Some(string_from("one")))
    Some(Some(string_from("two")))

fn text_of(v: Option<String>) -> String
    match v
        Some(s) => s
        None => string_new()

struct Seen
    first: String
    second: String

async fn fills(seen: @&Seen, c: @&Counter) -> i32
    seen.first = text_of(await named(c))
    let second: String = text_of(await named(c))
    seen.second = second
    0

pub fn main() -> i32
    var c: Counter = Counter { polls: 0 }
    var seen: Seen = Seen { first: string_new(), second: string_new() }
    var bad: i32 = await fills(@&seen, @&c)
    if not seen.first.as_view().eq("one")
        bad += 1
    if not seen.second.as_view().eq("two")
        bad += 2
    bad
"""

# A poll source's move-only value kept in a Vec: no drop runs while the Vec
# holds it, and each is dropped once when the Vec goes.
V03 = """\
import ritzlib.gvec { Vec, vec_new }
import ritzlib.option { Option }

var g_drops: i32 = 0

struct Tracked
    id: i32

impl Drop for Tracked
    fn drop(self: @&Tracked)
        g_drops += 1

struct Source
    polls: i32

# Pending once, then Ready with a new Tracked.
fn handed(s: @&Source) -> Option<Option<Tracked>>
    s.polls += 1
    if s.polls % 2 != 0
        return None
    Some(Some(Tracked { id: s.polls }))

# Take two from `s` into `kept`: how many drops had run by the time both were kept.
async fn keeps_two(s: @&Source, kept: @&Vec<Tracked>) -> i32
    var taken: i32 = 0
    while taken < 2
        match await handed(s)
            Some(item) =>
                kept.push(item)
                taken += 1
            None =>
                taken = 2
    g_drops

fn run() -> i32
    var s: Source = Source { polls: 0 }
    var kept: Vec<Tracked> = vec_new<Tracked>()
    let early: i32 = await keeps_two(@&s, @&kept)
    var bad: i32 = 0
    if early != 0
        bad += 1
    if g_drops != 0
        bad += 2
    if kept.len() != 2
        bad += 4
    bad

pub fn main() -> i32
    let bad: i32 = run()
    if g_drops != 2
        return bad + 8
    bad
"""


@pytest.mark.parametrize("name, program", [
    ("v01_move_only_values", V01),
    ("v02_two_nested_awaits", V02),
    ("v03_poll_result_owned_once", V03),
])
def test_a_move_only_value_through_an_await(name, program, tmp_path):
    src = tmp_path / "main.ritz"
    src.write_text(program)
    built, said, exe = ritzlib_build(None)("ritz0", src, tmp_path)
    assert built, said[-3000:]
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, (name, ran)
