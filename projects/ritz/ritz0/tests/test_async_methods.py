"""AGAST #7238: async methods, async trait methods, generic async (LANGUAGE_SPEC §16.4).

An `async fn` in an impl is an async fn whose first parameter is its receiver:
`recv.m(..)` builds `m`'s future, `await recv.m(..)` suspends on it inside an
async fn and drives it in place outside one, and a bare `recv.m(..)` is
refused as a bare call of any async fn is.  A trait may declare an `async fn`,
and an impl's method is async exactly when the trait's is.  A generic async
fn, and an async method of a generic impl, have one future per instantiation.
An async fn that awaits itself is refused at an `await` on the cycle.

Each row is `PRELUDE` and its own text.  ritz0 only: ritz1's half of the
feature has its own rows.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys

import pytest

import fast_link
from ritz0_inproc import run_ritz0
from test_imported_async_fn import RITZ_ROOT
from test_table_rows import Prefix, assert_refusals, assert_runs, ritzlib_build

pytestmark = pytest.mark.integration

# `tick` is a poll source: Pending twice, then Ready with the call count
# (3, 6, 9, ..).
PRELUDE = """\
var g_n: i32 = 0

fn tick() -> Option<i32>
    g_n = g_n + 1
    if g_n % 3 != 0
        return None
    Some(g_n)

struct Counter
    base: i32

impl Counter
    pub async fn bump(self: @&Counter, by: i32) -> i32
        let t: i32 = await tick()
        self.base += by
        self.base + t

    pub async fn twice(self: @&Counter, by: i32) -> i32
        let a: i32 = await self.bump(by)
        let b: i32 = await self.bump(by)
        a + b

    # A reading receiver, and no await in the body.
    pub async fn peek(self: @Counter) -> i32
        self.base

trait Source
    async fn next(self: @&Self) -> Option<i32>

struct Canned
    left: i32

impl Source for Canned
    async fn next(self: @&Canned) -> Option<i32>
        let t: i32 = await tick()
        if self.left == 0
            return None
        self.left -= 1
        Some(t)

struct Fixed
    value: i32
    given: bool

impl Source for Fixed
    async fn next(self: @&Fixed) -> Option<i32>
        if self.given
            return None
        self.given = true
        Some(self.value)

async fn drain<S: Source>(s: @&S) -> i32
    var total: i32 = 0
    var more: bool = true
    while more
        match await s.next()
            Some(v) =>
                total += v
            None =>
                more = false
    total

struct Wrap<S: Source>
    inner: S
    seen: i32

fn wrap<S: Source>(inner: S) -> Wrap<S>
    Wrap { inner: inner, seen: 0 }

impl<S: Source> Wrap<S>
    # Awaits an async trait method through a field of the receiver.
    pub async fn pull(self: @&Wrap<S>) -> i32
        let got: Option<i32> = await self.inner.next()
        match got
            Some(v) =>
                self.seen += 1
                return v
            None => pass
        0 - 1

async fn both<S: Source>(w: @&Wrap<S>) -> i32
    let a: i32 = await w.pull()
    let b: i32 = await w.pull()
    a + b

"""


def _rows(table: dict) -> dict:
    """`table` with `PRELUDE` before each row's program."""
    return {name: (PRELUDE + row[0], *row[1:]) for name, row in table.items()}


# ---- the acceptance rows: each exits 0 -------------------------------------

ACCEPTED = {
    # An async method awaited from an async fn, and one async method awaiting
    # another on `self`.
    "m01_inherent": ("""\
async fn run() -> i32
    var c: Counter = Counter { base: 1 }
    let v: i32 = await c.twice(2)
    let seen: i32 = await c.peek()
    v + seen

pub fn main() -> i32
    (await run()) - 22
""", 0),
    # Outside an async fn, `await recv.m(..)` drives the method's future in place.
    "m02_in_place": ("""\
pub fn main() -> i32
    var c: Counter = Counter { base: 1 }
    let v: i32 = await c.bump(4)
    v - 8
""", 0),
    # `var p = recv.m(..)` keeps the method's future; an executor polls it;
    # `await p` reads it.
    "m04_kept_future": ("""\
pub fn main() -> i32
    var c: Counter = Counter { base: 1 }
    var p = c.bump(4)
    var pending: i32 = 0
    while not future_poll(@&p)
        pending += 1
    let v: i32 = await p
    v - 8 + pending - 2
""", 0),
    # `?` on what an awaited method gives, and an awaited method as a match
    # scrutinee and a condition.
    "m05_try": ("""\
struct Gate
    limit: i32

impl Gate
    pub async fn admit(self: @Gate, n: i32) -> Result<i32, i32>
        let t: i32 = await tick()
        if n > self.limit
            return Err(n - self.limit)
        Ok(n + t)

async fn through(g: @Gate, n: i32) -> Result<i32, i32>
    let a: i32 = (await g.admit(n))?
    if (await g.admit(a)).is_err()
        return Err(0 - 1)
    Ok(a)

pub fn main() -> i32
    let g: Gate = Gate { limit: 10 }
    var total: i32 = 0
    match await through(@g, 2)
        Ok(v) =>
            total += v
        Err(_) =>
            total += 1000
    match await through(@g, 12)
        Ok(_) =>
            total += 1000
        Err(over) =>
            total += over
    total - 7
""", 0),
    # `?` on an await in place: a fn's, a method's, a generic fn's Result, and
    # an Option; an Err and a None leave the fn they are in.
    "m06_try_in_place": ("""\
struct Gate
    limit: i32

impl Gate
    pub async fn admit(self: @Gate, n: i32) -> Result<i32, i32>
        if n > self.limit
            return Err(n - self.limit)
        Ok(n)

async fn doubled(n: i32) -> Result<i32, i32>
    let t: i32 = await tick()
    Ok(n + n + t)

async fn first<S: Source>(s: @&S) -> Result<i32, i32>
    match await s.next()
        Some(v) => Ok(v)
        None => Err(70)

fn run(g: @Gate, n: i32) -> Result<i32, i32>
    var c: Fixed = Fixed { value: 5, given: false }
    let a: i32 = (await g.admit(n))?
    var kept = doubled(a)
    let b: i32 = (await kept)?
    let v: i32 = (await first<Fixed>(@&c))?
    Ok(b + v)

fn twice(c: @&Fixed) -> Option<i32>
    let a: i32 = (await c.next())?
    let b: i32 = (await c.next())?
    Some(a + b)

pub fn main() -> i32
    let g: Gate = Gate { limit: 10 }
    var total: i32 = 0
    match run(@g, 2)
        Ok(v) =>
            total += v
        Err(_) => return 1
    match run(@g, 12)
        Ok(_) => return 2
        Err(over) =>
            total += over
    var c: Fixed = Fixed { value: 5, given: false }
    if twice(@&c).is_some()
        return 3
    total - 14
""", 0),
    # An async method of a generic impl, awaiting an async trait method
    # through `self.inner`.
    "g01_generic_impl": ("""\
pub fn main() -> i32
    var w: Wrap<Canned> = wrap<Canned>(Canned { left: 1 })
    let v: i32 = await both<Canned>(@&w)
    var x: Wrap<Fixed> = wrap<Fixed>(Fixed { value: 5, given: false })
    let y: i32 = await x.pull()
    v - 2 + w.seen - 1 + y - 5
""", 0),
    # An array, a reference and a fn-typed local, each living across an await.
    "l01_array_local": ("""\
async fn f() -> i32
    var buf: [16]u8
    buf[3] = 5
    let t: i32 = await tick()
    let view: [u8] = @buf
    t + (buf[3] as i32) + (view.len as i32)

pub fn main() -> i32
    (await f()) - 24
""", 0),
    "l02_ref_local": ("""\
async fn f(c: @&Counter) -> i32
    let again: @&Counter = c
    let t: i32 = await tick()
    again.base = t
    again.base + c.base

pub fn main() -> i32
    var c: Counter = Counter { base: 1 }
    (await f(@&c)) - 6
""", 0),
    "l03_fn_local": ("""\
fn add_one(x: i32) -> i32
    x + 1

async fn f() -> i32
    let op: fn(i32) -> i32 = add_one
    let t: i32 = await tick()
    op(t)

pub fn main() -> i32
    (await f()) - 4
""", 0),
    # An `async fn` in a trait, awaited through a bound `S: Source`; the type
    # argument explicit and inferred.
    "t01_trait": ("""\
pub fn main() -> i32
    var c: Canned = Canned { left: 2 }
    let a: i32 = await drain<Canned>(@&c)
    var d: Canned = Canned { left: 1 }
    let b: i32 = await drain(@&d)
    a + b - 21
""", 0),
    # One generic async fn instantiated for two implementers: two futures,
    # each awaiting its own impl.
    "t02_two_impls": ("""\
async fn run() -> i32
    var c: Canned = Canned { left: 1 }
    var f: Fixed = Fixed { value: 40, given: false }
    let a: i32 = await drain(@&c)
    let b: i32 = await drain(@&f)
    a + b

pub fn main() -> i32
    (await run()) - 43
""", 0),
}


# The acceptance row p03, which stands alone (its `Counter` is its own): a
# poll source that is a method of a field, reached by a field path from a
# reference parameter, on a plain receiver type and on a generic one; as a
# `let` initialiser, a `match` scrutinee and a call argument.
P03 = """\
struct Counter
    polls: i32

impl Counter
    # Pending once, then Ready with how often it was asked.
    fn ticked(self: @&Counter) -> Option<i32>
        self.polls += 1
        if self.polls % 2 != 0
            return None
        Some(self.polls)

struct Slot<T>
    held: Option<T>
    asked: i32

impl<T> Slot<T>
    # Pending once, then Ready with what is held.
    pub fn given(self: @&Slot<T>) -> Option<Option<T>>
        self.asked += 1
        if self.asked % 2 != 0
            return None
        let item: Option<T> = self.held
        self.held = None
        Some(item)

struct Inner
    counter: Counter
    slot: Slot<i32>

struct Outer
    inner: Inner

fn or_zero(v: Option<i32>) -> i32
    v.unwrap_or(0)

async fn through_fields(o: @&Outer) -> i32
    let ticks: i32 = await o.inner.counter.ticked()
    var total: i32 = ticks
    match await o.inner.slot.given()
        Some(v) =>
            total += v
        None =>
            total += 1000
    total += or_zero(await o.inner.slot.given())
    total

pub fn main() -> i32
    var o: Outer = Outer { inner: Inner { counter: Counter { polls: 0 }, slot: Slot { held: Some(40), asked: 0 } } }
    (await through_fields(@&o)) - 42
"""

# The same path to an async method, from `self`, through a generic field.
ASYNC_THROUGH_A_PATH = PRELUDE + """\
struct Conn<T>
    sent: T
    count: i32

impl<T> Conn<T>
    pub async fn send(self: @&Conn<T>, x: T) -> i32
        let t: i32 = await tick()
        self.sent = x
        self.count += 1
        self.count + t

struct Link
    conn: Conn<i32>

struct Session
    inner: Link

impl Session
    pub async fn push(self: @&Session, x: i32) -> i32
        let a: i32 = await self.inner.conn.send(x)
        let b: i32 = await self.inner.conn.send(x + 1)
        a + b

pub fn main() -> i32
    var s: Session = Session { inner: Link { conn: Conn<i32> { sent: 0, count: 0 } } }
    let v: i32 = await s.push(5)
    v - 12 + s.inner.conn.sent - 6
"""


def test_the_acceptance_rows_run(tmp_path):
    rows = _rows(ACCEPTED)
    rows["p03_field_path_poll_source"] = (P03, 0)
    rows["async_method_through_a_field_path"] = (ASYNC_THROUGH_A_PATH, 0)
    assert_runs("ritz0", tmp_path, rows)


# ---- the acceptance rows: each is refused, at its `^` ----------------------

BARE = ("calling async fn `{0}` without `await` builds its future and drops it; "
        "its body never runs: write `await {1}(...)`")
SELF_AWAIT = "async fn `{0}` awaits itself{1}, so its future would contain itself"

REFUSED = {
    # The refusal a bare call of an async fn gets (§16.2), naming `bump`.
    "m03_bare_call": ("""\
pub fn main() -> i32
    var c: Counter = Counter { base: 1 }
    ^c.bump(4)
    0
""", BARE.format("bump", "c.bump")),
    "r01_self_await": ("""\
async fn f(n: i32) -> i32
    if n == 0
        return 0
    let t: i32 = ^await f(n - 1)
    t + 1

pub fn main() -> i32
    (await f(3)) - 3
""", SELF_AWAIT.format("f", "")),
    # Through another async fn and through an async method: reported at the
    # fn declared last on the cycle, the one whose await closes it.
    "r02_mutual_await": ("""\
struct Node
    depth: i32

impl Node
    pub async fn down(self: @Node, n: i32) -> i32
        if n == 0
            return self.depth
        await climb(self, n - 1)

async fn climb(node: @Node, n: i32) -> i32
    ^await node.down(n)

pub fn main() -> i32
    let node: Node = Node { depth: 2 }
    (await climb(@node, 3)) - 2
""", SELF_AWAIT.format("climb", " through `down`")),
    "t03_impl_not_async": ("""\
struct Dry
    n: i32

impl Source for Dry
    ^fn next(self: @&Dry) -> Option<i32>
        None

pub fn main() -> i32
    0
""", "`next` is an `async fn` in trait `Source`, so `Dry`'s must be too"),
    "t04_impl_async_trait_not": ("""\
trait Plain
    fn get(self: @Self) -> i32

struct One
    n: i32

impl Plain for One
    ^async fn get(self: @One) -> i32
        self.n

pub fn main() -> i32
    0
""", "`get` is not an `async fn` in trait `Plain`, so `One`'s can't be"),
}


def test_the_acceptance_rows_are_refused(tmp_path):
    assert_refusals("ritz0", tmp_path, _rows(REFUSED))


# ---- rule 1: an async method is an async fn whose first param is its receiver

METHODS = {
    # Each receiver whose type is told where it stands: a param by value, by
    # reference and behind a pointer, a field path, and a by-value `self`,
    # which moves into the future.  A borrowed receiver is the caller's place.
    "receivers": ("""\
struct Holder
    c: Counter

struct Outer
    h: Holder

impl Counter
    pub async fn into(self: Counter, by: i32) -> i32
        let t: i32 = await tick()
        self.base + by + t

async fn by_value(c: Counter) -> i32
    await c.peek()

async fn by_ref(c: @&Counter) -> i32
    await c.bump(1)

async fn by_ptr(c: *Counter) -> i32
    await (*c).peek()

async fn path(o: @&Outer) -> i32
    await o.h.c.bump(10)

pub fn main() -> i32
    var c: Counter = Counter { base: 1 }
    if (await by_value(c)) != 1
        return 1
    if (await by_ref(@&c)) != 5
        return 2
    if c.base != 2
        return 3
    if (await by_ptr(@c)) != 2
        return 4
    var o: Outer = Outer { h: Holder { c: Counter { base: 100 } } }
    if (await path(@&o)) != 116
        return 5
    if o.h.c.base != 110
        return 6
    if (await o.h.c.bump(1)) != 120
        return 7
    let moved: i32 = await c.into(5)
    if moved != 19
        return 8
    0
""", 0),
    # An `async fn` with no receiver in an impl: `await Type.f(..)`.
    "no_receiver": ("""\
impl Counter
    pub async fn make(base: i32) -> Counter
        let t: i32 = await tick()
        Counter { base: base + t }

async fn run() -> i32
    let c: Counter = await Counter.make(10)
    c.base

pub fn main() -> i32
    let c: Counter = await Counter.make(1)
    if c.base != 4
        return 1
    if (await run()) != 16
        return 2
    0
""", 0),
    # `await r.m(..)` is a poll source when `m` is a plain method returning
    # `Option<T>`, and a future when `m` is async, `Option<T>` or not; each
    # through a field path.
    "poll_source_beside_async_method": ("""\
struct Slow
    left: i32

impl Slow
    fn poll(self: @&Slow) -> Option<i32>
        if self.left > 0
            self.left -= 1
            return None
        Some(7)

struct Pair
    slow: Slow
    canned: Canned

async fn run(p: @&Pair) -> i32
    let a: i32 = await p.slow.poll()
    let b: Option<i32> = await p.canned.next()
    match b
        Some(v) => a + v
        None => 0 - 1

pub fn main() -> i32
    var p: Pair = Pair { slow: Slow { left: 2 }, canned: Canned { left: 1 } }
    (await run(@&p)) - 10
""", 0),
    # A method's future kept in a local of an async fn, then awaited.
    "kept_future_in_an_async_fn": ("""\
async fn run() -> i32
    var c: Counter = Counter { base: 1 }
    var p = c.bump(4)
    let v: i32 = await p
    v

pub fn main() -> i32
    (await run()) - 8
""", 0),
    # A unit async method: its await is a statement, in place and suspended.
    "unit_method": ("""\
var g_seen: i32 = 0

impl Counter
    pub async fn note(self: @Counter)
        let t: i32 = await tick()
        g_seen = self.base + t

async fn run(c: @Counter)
    await c.note()

pub fn main() -> i32
    let c: Counter = Counter { base: 4 }
    await c.note()
    if g_seen != 7
        return 1
    await run(@c)
    g_seen - 10
""", 0),
    # `self` lives in the method's future as any param does: read across a
    # loop, a `match`, a `defer` and a `?`.
    "self_across_every_state": ("""\
var g_closed: i32 = 0

struct Feed
    left: i32
    limit: i32

impl Feed
    pub async fn step(self: @&Feed) -> Result<i32, i32>
        let t: i32 = await tick()
        if self.left == 0
            return Err(t)
        self.left -= 1
        Ok(t)

    pub async fn run(self: @&Feed) -> Result<i32, i32>
        defer g_closed = g_closed + self.limit
        var total: i32 = 0
        while self.left > 0
            let got: i32 = (await self.step())?
            match got > self.limit
                true =>
                    return Err(got)
                false =>
                    total += got
        let last: i32 = (await self.step())?
        Ok(total + last)

pub fn main() -> i32
    var f: Feed = Feed { left: 2, limit: 100 }
    var code: i32 = 0
    match await f.run()
        Ok(_) =>
            code = 1
        Err(e) =>
            code = e - 9
    if g_closed != 100
        return 2
    var g: Feed = Feed { left: 3, limit: 4 }
    match await g.run()
        Ok(_) =>
            code = 3
        Err(e) =>
            code += e - 12
    if g_closed != 104
        return 4
    code
""", 0),
    # An enum's async method, and one generic impl's at two instantiations:
    # a future for each.
    "enum_receiver_and_two_instances": ("""\
enum Shape
    Dot
    Box(i32)

impl Shape
    pub async fn area(self: @Shape) -> i32
        let t: i32 = await tick()
        match *self
            Shape.Dot => t
            Shape.Box(w) => w + t

struct Pair<A, B>
    a: A
    b: B

impl<A, B> Pair<A, B>
    pub async fn first(self: @Pair<A, B>) -> A
        let t: i32 = await tick()
        self.a

async fn run(s: @Shape) -> i32
    await s.area()

pub fn main() -> i32
    let s: Shape = Shape.Box(4)
    if (await s.area()) != 7
        return 1
    if (await run(@s)) != 10
        return 2
    let p: Pair<i32, bool> = Pair<i32, bool> { a: 4, b: true }
    let q: Pair<i64, i32> = Pair<i64, i32> { a: 9, b: 1 }
    let x: i32 = await p.first()
    let y: i64 = await q.first()
    x + (y as i32) - 13
""", 0),
    # Rule 5 is judged per instantiation: `drive<Branch>` awaits
    # `Branch.step`, which awaits `drive<Leaf>`, another fn.
    "a_generic_awaited_through_itself_at_another_type": ("""\
trait Step
    async fn step(self: @&Self) -> i32

struct Leaf
    n: i32

struct Branch
    leaf: Leaf

async fn drive<S: Step>(s: @&S) -> i32
    await s.step()

impl Step for Leaf
    async fn step(self: @&Leaf) -> i32
        let t: i32 = await tick()
        self.n + t

impl Step for Branch
    async fn step(self: @&Branch) -> i32
        let below: i32 = await drive(@&self.leaf)
        below + 100

pub fn main() -> i32
    var b: Branch = Branch { leaf: Leaf { n: 1 } }
    (await drive(@&b)) - 104
""", 0),
}


def test_async_methods_run(tmp_path):
    assert_runs("ritz0", tmp_path, _rows(METHODS))


LET = ("`v` is declared `{0}` but `{1}(...)` is an async fn call, which without `await` "
       "is its future: write `await {1}(...)`")

METHOD_REFUSALS = {
    # A bare call is refused wherever it stands: in an async fn, on `self`,
    # and in a generic fn before any instance of it exists, where only the
    # trait says `next` is async.
    "bare_in_an_async_fn": ("""\
async fn run(c: @&Counter) -> i32
    ^c.bump(4)
    0

pub fn main() -> i32
    var c: Counter = Counter { base: 1 }
    await run(@&c)
""", BARE.format("bump", "c.bump")),
    "bare_on_self": ("""\
impl Counter
    pub async fn lazy(self: @&Counter) -> i32
        ^self.bump(1)
        0

pub fn main() -> i32
    0
""", BARE.format("bump", "self.bump")),
    "bare_through_a_bound_never_instantiated": ("""\
fn idle<S: Source>(s: @&S) -> i32
    ^s.next()
    0

pub fn main() -> i32
    0
""", BARE.format("next", "s.next")),
    "bare_through_a_bound_instantiated": ("""\
async fn idle<S: Source>(s: @&S) -> i32
    ^s.next()
    0

pub fn main() -> i32
    var c: Canned = Canned { left: 1 }
    await idle(@&c)
""", BARE.format("next", "s.next")),
    # What `await s.next()` gives is the trait's to say, before instantiation.
    "awaited_type_through_a_bound": ("""\
async fn first<S: Source>(s: @&S) -> i32
    ^let v: bool = await s.next()
    0

pub fn main() -> i32
    0
""", "cannot initialize bool with Option<i32>"),
    # A typed binding of the call is missing its `await`.
    "typed_let": ("""\
pub fn main() -> i32
    var c: Counter = Counter { base: 1 }
    ^let v: i32 = c.bump(4)
    v
""", LET.format("i32", "c.bump")),
    "typed_let_of_the_declared_result": ("""\
pub fn main() -> i32
    var c: Canned = Canned { left: 1 }
    ^let v: Option<i32> = c.next()
    0
""", LET.format("Option$i32", "c.next")),
    # A value use of the call is a use of its future, a struct, as a free
    # async fn's is (the type's name carries the method's symbol).
    "as_an_argument": ("""\
fn take(x: i32) -> i32
    x

pub fn main() -> i32
    var c: Counter = Counter { base: 1 }
    take(^c.bump(4))
""", Prefix("argument 1 of `take` has the wrong type: parameter `x` is declared `i32` "
            "but its argument is a `Counter_bump__")),
    "as_an_operand": ("""\
pub fn main() -> i32
    var c: Counter = Counter { base: 1 }
    ^c.bump(4) + 1
""", Prefix("calling async fn `bump` without `await` builds its future and drops it; "
            "its body never runs: write `await c.bump(...)`")),
    "returned": ("""\
fn f(c: @&Counter) -> i32
    return ^c.bump(4)

pub fn main() -> i32
    var c: Counter = Counter { base: 1 }
    f(@&c)
""", Prefix("the fn returns `i32`, but this is struct `Counter_bump__")),
    # A receiver the lowering cannot type is never taken for a poll source.
    "receiver_of_untold_type": ("""\
fn fresh() -> Counter
    Counter { base: 1 }

async fn run() -> i32
    ^await fresh().bump(4)

pub fn main() -> i32
    await run()
""", "`await` of `.bump(..)`: the receiver's type is not known here; bind the receiver to a "
     "typed local (`let r: T = ..`) and write `await r.bump(..)`"),
    # Rule 5: on `self`, through two others, per instantiation, and for a
    # future the fn keeps of itself.
    "method_awaits_itself": ("""\
struct Spin
    n: i32

impl Spin
    pub async fn turn(self: @Spin, n: i32) -> i32
        if n == 0
            return 0
        ^await self.turn(n - 1)

pub fn main() -> i32
    let s: Spin = Spin { n: 1 }
    await s.turn(2)
""", SELF_AWAIT.format("turn", "")),
    "through_two_others": ("""\
async fn a(n: i32) -> i32
    await b(n)

async fn b(n: i32) -> i32
    await c(n)

async fn c(n: i32) -> i32
    if n == 0
        return 0
    ^await a(n - 1)

pub fn main() -> i32
    await a(2)
""", SELF_AWAIT.format("c", " through `a` and `b`")),
    "an_instance_awaits_itself": ("""\
async fn walk<T>(x: T, n: i32) -> i32
    if n == 0
        return 0
    ^await walk<T>(x, n - 1)

pub fn main() -> i32
    await walk<i32>(1, 2)
""", SELF_AWAIT.format("walk", "")),
    "keeps_its_own_future": ("""\
async fn hold(n: i32) -> i32
    if n == 0
        return 0
    ^var p = hold(n - 1)
    await p

pub fn main() -> i32
    await hold(2)
""", SELF_AWAIT.format("hold", "")),
}


def test_async_method_refusals(tmp_path):
    assert_refusals("ritz0", tmp_path, _rows(METHOD_REFUSALS))


# ---- rule 7: a local the future holds is dropped where its block is left ----

# `Loud.drop` appends its id to DROPS as a decimal digit, so DROPS reads as
# the order the drops ran in.
_LOUD = """\
var DROPS: i32 = 0

struct Loud
    id: i32

impl Drop for Loud
    fn drop(self: @&Loud)
        DROPS = DROPS * 10 + self.id

fn consume(l: Loud) -> i32
    l.id

fn ran() -> i32
    let seen: i32 = DROPS
    DROPS = 0
    seen

"""

DROPS = {
    # The end of the block, in reverse declaration order, after the tail's
    # value is read; an early `return`; each pass of a loop, its `continue`
    # and its `break`; a block of a statement `if`.
    "at_every_exit": (_LOUD + """\
async fn hold(n: i32) -> i32
    let a: Loud = Loud { id: n }
    let t: i32 = await tick()
    let b: Loud = Loud { id: n + 1 }
    t + a.id + b.id

async fn early(n: i32) -> i32
    let a: Loud = Loud { id: n }
    let t: i32 = await tick()
    if t > 0
        return a.id
    let u: i32 = await tick()
    u

async fn loops(n: i32) -> i32
    var i: i32 = 0
    var s: i32 = 0
    while i < n
        i += 1
        let x: Loud = Loud { id: i }
        if i == 2
            continue
        let t: i32 = await tick()
        if i == 3
            break
        s += t
    s

async fn nested(c: bool) -> i32
    let t: i32 = await tick()
    if c
        let x: Loud = Loud { id: 4 }
        if t > 100
            return 1
    let y: Loud = Loud { id: 5 }
    t

pub fn main() -> i32
    let a: i32 = await hold(1)
    if ran() != 21
        return 1
    let b: i32 = await early(3)
    if ran() != 3 or b != 3
        return 2
    let c: i32 = await loops(5)
    if ran() != 123
        return 3
    let d: i32 = await nested(true)
    if ran() != 45
        return 4
    0
""", 0),
    # A moved local is not dropped: returned, passed on, on one branch only
    # (the other still drops it), in one arm of a `match` whose other arms
    # await or fall out.
    "not_when_moved": (_LOUD + """\
async fn give(n: i32) -> Loud
    let a: Loud = Loud { id: n }
    let t: i32 = await tick()
    let b: Loud = Loud { id: n + 1 }
    a

async fn maybe(a: Loud, c: bool) -> i32
    let t: i32 = await tick()
    if c
        return consume(a)
    t

enum Pick
    One
    Two
    Three

fn pick(k: i32) -> Pick
    if k == 1
        return Pick.One
    if k == 2
        return Pick.Two
    Pick.Three

async fn arms(a: Loud, k: i32) -> i32
    let b: Loud = Loud { id: 8 }
    match pick(k)
        Pick.One =>
            let t: i32 = await tick()
            return t
        Pick.Two =>
            pass
        Pick.Three =>
            return consume(a) + consume(b)
    0

pub fn main() -> i32
    if true
        let kept: Loud = await give(1)
        if ran() != 2
            return 1
    if ran() != 1
        return 2
    let m: i32 = await maybe(Loud { id: 3 }, true)
    if ran() != 3
        return 3
    let n: i32 = await maybe(Loud { id: 6 }, false)
    if ran() != 6
        return 4
    let p: i32 = await arms(Loud { id: 7 }, 1)
    if ran() != 87
        return 5
    let q: i32 = await arms(Loud { id: 7 }, 2)
    if ran() != 87
        return 6
    let r: i32 = await arms(Loud { id: 7 }, 3)
    if ran() != 78
        return 7
    0
""", 0),
    # A by-value param moves into the future and is the fn's to drop, once,
    # when the body ends: with an await in the body and with none.
    "an_owned_param": (_LOUD + """\
async fn take(a: Loud) -> i32
    let t: i32 = await tick()
    if ran() != 0
        return 100
    t + a.id

async fn straight(a: Loud, keep: bool) -> i32
    if keep
        return 7
    consume(a)

impl Loud
    pub async fn spend(self: Loud, by: i32) -> i32
        let t: i32 = await tick()
        self.id + by

pub fn main() -> i32
    let v: i32 = await take(Loud { id: 4 })
    if ran() != 4 or v != 7
        return 1
    let a: i32 = await straight(Loud { id: 1 }, true)
    if ran() != 1
        return 2
    let b: i32 = await straight(Loud { id: 2 }, false)
    if ran() != 2
        return 3
    let l: Loud = Loud { id: 5 }
    let c: i32 = await l.spend(1)
    if ran() != 5 or c != 6
        return 4
    0
""", 0),
}


def test_a_local_in_a_future_is_dropped_where_its_block_is_left(tmp_path):
    assert_runs("ritz0", tmp_path, _rows(DROPS))


# The acceptance row d01.  Its expected output said `drop 57` for the second
# local of `moved_out`; `tick` is Ready there with 15, its fifteenth call, so
# the local is `Loud { id: 50 + 15 }`.
D01 = "import ritzlib.io { prints }\n\n" + PRELUDE + """\
struct Loud
    id: i32

impl Drop for Loud
    fn drop(self: @&Loud)
        print("drop {self.id as i64}\\n")

async fn hold(n: i32) -> i32
    let a: Loud = Loud { id: n }
    let t: i32 = await tick()
    let b: Loud = Loud { id: n + 100 }
    t + a.id + b.id

async fn early(n: i32) -> Result<i32, i32>
    let a: Loud = Loud { id: n }
    let t: i32 = await tick()
    if t > 0
        return Err(n)
    let u: i32 = await tick()
    Ok(u + a.id)

async fn looped(n: i32) -> i32
    var total: i32 = 0
    for i in 0..n
        let x: Loud = Loud { id: 1000 + i }
        let t: i32 = await tick()
        total += t + x.id
    total

async fn moved_out(n: i32) -> Loud
    let a: Loud = Loud { id: n }
    let t: i32 = await tick()
    let b: Loud = Loud { id: n + t }
    a

pub fn main() -> i32
    let v: i32 = await hold(1)
    print("hold done\\n")
    match await early(2)
        Ok(_) => prints("ok\\n")
        Err(_) => prints("early err\\n")
    let w: i32 = await looped(2)
    print("looped done\\n")
    let kept: Loud = await moved_out(50)
    print("moved done {kept.id as i64}\\n")
    0
"""

D01_EXPECTED = """\
drop 101
drop 1
hold done
drop 2
early err
drop 1000
drop 1001
looped done
drop 65
moved done 50
drop 50
"""


def test_d01_drop_prints_each_drop_in_order(tmp_path):
    src = tmp_path / "main.ritz"
    src.write_text(D01)
    built, said, exe = ritzlib_build(None)("ritz0", src, tmp_path)
    assert built, said[-3000:]
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran
    assert ran.stdout == D01_EXPECTED


# ---- rule 6: across an import ----------------------------------------------

FEED = """\
var g_n: i32 = 0

fn tick() -> Option<i32>
    g_n = g_n + 1
    if g_n % 3 != 0
        return None
    Some(g_n)

pub trait Source
    async fn next(self: @&Self) -> Option<i32>

pub struct Canned
    left: i32

pub fn canned(left: i32) -> Canned
    Canned { left: left }

impl Source for Canned
    async fn next(self: @&Canned) -> Option<i32>
        let t: i32 = await tick()
        if self.left == 0
            return None
        self.left -= 1
        Some(t)

impl Canned
    pub async fn skip(self: @&Canned) -> i32
        let t: i32 = await tick()
        self.left -= 1
        t

pub async fn drain<S: Source>(s: @&S) -> i32
    var total: i32 = 0
    var more: bool = true
    while more
        match await s.next()
            Some(v) =>
                total += v
            None =>
                more = false
    total

# The generic at the type its importer uses it at too: each object's
# instance is its own.
pub async fn drain_own() -> i32
    var c: Canned = canned(1)
    await drain(@&c)
"""

# The acceptance row x01: the importer awaits an imported async method, and
# instantiates the imported generic async fn for the imported implementer and
# for one of its own.
X01_MAIN = """\
import feed { Source, Canned, canned, drain, drain_own }

struct Fixed
    value: i32
    given: bool

impl Source for Fixed
    async fn next(self: @&Fixed) -> Option<i32>
        if self.given
            return None
        self.given = true
        Some(self.value)

async fn run() -> i32
    var c: Canned = canned(3)
    let skipped: i32 = await c.skip()
    let a: i32 = await drain(@&c)
    var f: Fixed = Fixed { value: 40, given: false }
    let b: i32 = await drain(@&f)
    skipped + a + b

pub fn main() -> i32
    if (await run()) != 58
        return 1
    (await drain_own()) - 15
"""


def _package(tmp_path, cache=None):
    """x01's two modules compiled to `main.ll` and `feed.ll`, as ritz0 says."""
    (tmp_path / "feed.ritz").write_text(FEED)
    (tmp_path / "main.ritz").write_text(X01_MAIN)
    env = dict(os.environ, RITZ_PATH=f"{tmp_path}:{RITZ_ROOT}")
    if cache is not None:
        env["RITZ_CACHE_DIR"] = str(cache)
    lls = []
    for name, extra in (("main", ()), ("feed", ("--no-runtime",))):
        ll = tmp_path / f"{name}.ll"
        proc = run_ritz0([f"{name}.ritz", "-o", str(ll), *extra], cwd=tmp_path, env=env, timeout=300)
        assert proc.returncode == 0, proc.stderr + proc.stdout
        lls.append(ll)
    return lls


def _link_and_run(tmp_path, lls) -> int:
    exe = tmp_path / "main"
    link = fast_link.clang(["clang", "--target=x86_64-unknown-linux-gnu", *map(str, lls),
                            "-o", str(exe), "-nostdlib", "-no-pie"], capture_output=True, text=True)
    assert link.returncode == 0, link.stderr[-3000:]
    return subprocess.run([str(exe)], capture_output=True, timeout=60).returncode


def _heads(ir: str, symbol: str) -> list:
    """The `define` / `declare` lines of the fns whose names start `symbol`."""
    return [line for line in ir.splitlines()
            if line.startswith(("define", "declare")) and re.search(rf'@"?{symbol}', line)]


def test_x01_an_imported_async_method_trait_and_generic(tmp_path):
    main_ll, feed_ll = _package(tmp_path)
    main_ir = main_ll.read_text()
    # The importer declares the imported methods' constructors and polls,
    # which feed's object defines; its own implementer's it defines.  A
    # future's drop is each object's own that lays the future out.
    for method in ("Canned_next__", "Canned_skip__"):
        drops = _heads(main_ir, method + r"\w+\$Future_drop")
        assert len(drops) == 1 and drops[0].startswith("define internal"), drops
        heads = [h for h in _heads(main_ir, method) if h not in drops]
        assert len(heads) == 2 and all(h.startswith("declare") for h in heads), heads
        assert len(_heads(feed_ll.read_text(), method)) == 3
    assert all(h.startswith("define") for h in _heads(main_ir, "Fixed_next__"))
    # One future per instantiation (constructor, poll, drop), each object's own.
    for instance in (r"drain\$Canned", r"drain\$Fixed"):
        heads = _heads(main_ir, instance)
        assert len(heads) == 3 and all(h.startswith("define internal") for h in heads), heads
    assert _link_and_run(tmp_path, [main_ll, feed_ll]) == 0


def test_an_async_trait_method_mismatch_is_refused_across_an_import(tmp_path):
    (tmp_path / "feed.ritz").write_text(FEED)
    (tmp_path / "main.ritz").write_text("""\
import feed { Source }

struct Dry
    n: i32

impl Source for Dry
    fn next(self: @&Dry) -> Option<i32>
        None

pub fn main() -> i32
    0
""")
    env = dict(os.environ, RITZ_PATH=f"{tmp_path}:{RITZ_ROOT}")
    proc = run_ritz0(["main.ritz", "-o", str(tmp_path / "main.ll")], cwd=tmp_path, env=env, timeout=300)
    assert proc.returncode != 0
    assert ("main.ritz:7:5: `next` is an `async fn` in trait `Source`, so `Dry`'s must be too"
            in proc.stdout + proc.stderr)


def _subprocess_package(tmp_path, cache, out_dir):
    """x01 compiled by ritz0 as its own process, against the sig cache `cache`."""
    env = dict(os.environ, RITZ_PATH=f"{tmp_path}:{RITZ_ROOT}", RITZ_CACHE_DIR=str(cache))
    out_dir.mkdir()
    lls = []
    for name, extra in (("main", ()), ("feed", ("--no-runtime",))):
        ll = out_dir / f"{name}.ll"
        proc = subprocess.run(
            [sys.executable, str(RITZ_ROOT / "ritz0" / "ritz0.py"), f"{name}.ritz", "-o", str(ll), *extra],
            cwd=tmp_path, env=env, capture_output=True, text=True, timeout=300)
        assert proc.returncode == 0, proc.stderr + proc.stdout
        lls.append(ll)
    return lls


def test_a_warm_cache_compiles_async_methods_as_a_cold_one_does(tmp_path):
    (tmp_path / "feed.ritz").write_text(FEED)
    (tmp_path / "main.ritz").write_text(X01_MAIN)
    cache = tmp_path / "sigcache"
    cold = _subprocess_package(tmp_path, cache, tmp_path / "cold")
    warm = _subprocess_package(tmp_path, cache, tmp_path / "warm")
    for a, b in zip(cold, warm):
        assert a.read_text() == b.read_text(), f"{b.name}: the warm compile's IR differs"
    assert _link_and_run(tmp_path, warm) == 0
