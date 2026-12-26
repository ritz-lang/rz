"""A lending match whose arms await, in an async fn.

`match @&place` lends each payload to its arm: a binding is a reference into
the place, not a copy (LANGUAGE_SPEC §8.2, "Lending a Payload").  An arm that
awaits runs in several states, and a later state binds the arm's names again
by matching what the future kept.  For a lending match that is the borrow:
the future's field is the reference to the place, and each state lends the
place again through it, taking its arm untested: the arm may have given the
place another variant since.  The place's type is read from declarations, as
a method receiver's is: a local or a parameter, a dereference of one, a field
path from one.  An arm's payload binding is typed by its variant's field, so
it is a receiver, and a place, like a typed local.

Such a match was refused, "cannot infer the type of the `match`'s scrutinee":
`@&place` is no value a typed local can stand in for.  ritz0 only.
"""

from __future__ import annotations

import os
import re
import subprocess

import pytest

import fast_link
from async_transform_v2 import lent_place_untyped
from ritz0_inproc import run_ritz0
from test_imported_async_fn import RITZ_ROOT
from test_table_rows import assert_refusals, assert_runs, ritzlib_build

pytestmark = pytest.mark.integration

# An enum of streams, each read through the payload its arm was lent.
ENUM_OF_STREAMS = """\
import ritzlib.errno { Errno }
import ritzlib.result { Result }

trait Stream
    async fn read(self: @&Self, n: i64) -> Result<i64, Errno>

struct A
    k: i64

impl Stream for A
    async fn read(self: @&A, n: i64) -> Result<i64, Errno>
        self.k += 1
        Ok(n + self.k)

enum Conn
    Plain(A)
    Closed

impl Stream for Conn
    async fn read(self: @&Conn, n: i64) -> Result<i64, Errno>
        match @&*self
            Plain(a) =>
                let plain: @&A = a
                await plain.read(n)
            Closed => Err(Errno.Inval)

# The same match where it is accepted: an ordinary fn.
fn read_in_place(conn: @&Conn, n: i64) -> Result<i64, Errno>
    match @&*conn
        Plain(a) => await a.read(n)
        Closed => Err(Errno.Inval)

fn main() -> i32
    var c: Conn = Conn.Plain(A { k: 0 })
    let first: i64 = read_in_place(@&c, 1).unwrap_or(0)
    let second: i64 = (await c.read(1)).unwrap_or(0)
    (first + second - 5) as i32
"""


def _built(program: str, tmp_path):
    src = tmp_path / "main.ritz"
    src.write_text(program)
    built, said, exe = ritzlib_build(None)("ritz0", src, tmp_path)
    assert built, said[-3000:]
    return subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)


def test_an_enum_of_streams_reads_through_the_variant_it_holds(tmp_path):
    ran = _built(ENUM_OF_STREAMS, tmp_path)
    assert ran.returncode == 0, ran


# `tick` is a poll source, Pending every other call; each drop of a `Tracked`
# is counted.  `A.read` is an async method that writes its receiver.
PRELUDE = """\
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

struct A
    k: i64

impl A
    async fn read(self: @&A, n: i64) -> i64
        let t: i32 = await tick()
        self.k += t as i64
        n + self.k

enum Conn
    Plain(A)
    Pair(A, A)
    Closed

struct Holder
    conn: Conn
    seen: i64

"""

RUNS = {
    "the_place_behind_a_parameter": (PRELUDE + """\
impl Conn
    # The tail of the fn: each arm awaits through the payload it was lent.
    async fn read(self: @&Conn, n: i64) -> i64
        match @&*self
            Plain(a) =>
                let plain: @&A = a
                await plain.read(n)
            Pair(a, b) =>
                let first: @&A = a
                let second: @&A = b
                let u: i64 = await first.read(n)
                let v: i64 = await second.read(n)
                u * 10 + v
            Closed => 0 - 1

    # A statement: the binding is written after each await.
    async fn bump(self: @&Conn)
        match @&*self
            Plain(a) =>
                let t: i32 = await tick()
                a.k += t as i64
                let u: i32 = await tick()
                a.k += (u * 10) as i64
            Pair(a, b) =>
                let t: i32 = await tick()
                b.k += t as i64
                a.k += 5
            Closed =>
                pass

fn k_of(c: @Conn) -> i64
    match c
        Plain(a) => a.k
        Pair(a, b) => a.k * 100 + b.k
        Closed => 0 - 1

pub fn main() -> i32
    var c: Conn = Conn.Plain(A { k: 0 })
    let r1: i64 = await c.read(1)
    if r1 != 2
        return 1
    let r2: i64 = await c.read(1)
    if r2 != 3
        return 2
    if k_of(@c) != 2
        return 3
    await c.bump()
    if k_of(@c) != 13
        return 4
    var p: Conn = Conn.Pair(A { k: 0 }, A { k: 0 })
    let r3: i64 = await p.read(1)
    if r3 != 22
        return 5
    await p.bump()
    if k_of(@p) != 602
        return 6
    var z: Conn = Conn.Closed
    let r4: i64 = await z.read(1)
    if r4 != 0 - 1
        return 7
    await z.bump()
    0
""", 0),
    "a_local_and_a_field_path": (PRELUDE + """\
# A local of the fn, lent: the future holds it, and the reference to it.
async fn local_place(n: i64) -> i64
    var c: Conn = Conn.Plain(A { k: n })
    match @&c
        Plain(a) =>
            let t: i32 = await tick()
            a.k += t as i64
        _ =>
            pass
    match @&c
        Plain(a) => a.k
        _ => 0 - 1

impl Holder
    # A field of the receiver.
    async fn through_self(self: @&Holder) -> i64
        match @&self.conn
            Plain(a) =>
                let t: i32 = await tick()
                a.k += t as i64
                self.seen += 1
            _ =>
                pass
        self.seen

# A field of a parameter, as a value.
async fn through_param(h: @&Holder) -> i64
    let v: i64 = match @&h.conn
        Plain(a) =>
            let plain: @&A = a
            await plain.read(10)
        _ => 0
    v + h.seen

pub fn main() -> i32
    let a: i64 = await local_place(4)
    if a != 5
        return 1
    var h: Holder = Holder { conn: Conn.Plain(A { k: 0 }), seen: 0 }
    let b: i64 = await h.through_self()
    if b != 1
        return 2
    let c: i64 = await through_param(@&h)
    if c != 13
        return 3
    match @h.conn
        Plain(x) =>
            if x.k != 2
                return 4
        _ =>
            return 5
    0
""", 0),
    "a_move_only_payload_stays_its_owners_and_a_loop_is_left_and_reentered": (PRELUDE + """\
enum Slot
    Full(Tracked)
    Empty

# The payload is lent, not taken: its owner drops it, once.
async fn touch(s: @&Slot) -> i32
    match @&*s
        Full(t) =>
            let n: i32 = await tick()
            t.id += n
            let m: i32 = await tick()
            t.id += m
        Empty =>
            pass
    g_drops

# In a loop, left by `break` and re-entered by `continue`.
async fn spin(c: @&Conn) -> i64
    var passes: i64 = 0
    while true
        passes += 1
        match @&*c
            Plain(a) =>
                let t: i32 = await tick()
                a.k += t as i64
                if a.k < 3
                    continue
                break
            _ =>
                break
    passes

fn held() -> i32
    var s: Slot = Slot.Full(fresh(5))
    let before: i32 = await touch(@&s)
    if before != 0
        return 100
    match @s
        Full(t) => t.id
        Empty => 0

fn fresh(id: i32) -> Tracked
    Tracked { id: id }

pub fn main() -> i32
    let id: i32 = held()
    if id != 7
        return 1
    if g_drops != 1
        return 2
    var c: Conn = Conn.Plain(A { k: 0 })
    let passes: i64 = await spin(@&c)
    if passes != 3
        return 3
    0
""", 0),
    "a_lent_payload_lent_again_through_a_typed_local": (PRELUDE + """\
enum Outer
    Has(Conn)
    Nothing

# A lent payload lent again: the inner place is a typed local.
async fn nested(o: @&Outer) -> i64
    match @&*o
        Has(c) =>
            let inner: @&Conn = c
            match @&*inner
                Plain(a) =>
                    let t: i32 = await tick()
                    a.k += t as i64
                    a.k
                _ => 0 - 1
        Nothing => 0 - 2

pub fn main() -> i32
    var o: Outer = Outer.Has(Conn.Plain(A { k: 6 }))
    let v: i64 = await nested(@&o)
    if v != 7
        return 1
    let w: i64 = await nested(@&o)
    if w != 8
        return 2
    0
""", 0),
    "an_element_through_a_typed_local_and_arms_that_bind_nothing": (PRELUDE + """\
struct Rack
    conns: [2]Conn
    seen: i64

# An element's reference bound to a typed local, then lent.
async fn element(r: @&Rack, i: i64) -> i64
    let at: @&Conn = @&r.conns[i]
    match @&*at
        Plain(a) =>
            let t: i32 = await tick()
            a.k += t as i64
            a.k
        _ => 0 - 1

# No arm binds a name: nothing is kept, whatever the place.
async fn bindless(r: @&Rack, i: i64) -> i64
    match @&r.conns[i]
        Plain(_) =>
            let t: i32 = await tick()
            r.seen + t as i64
        _ => 0 - 1

pub fn main() -> i32
    var r: Rack = Rack { conns: [Conn.Plain(A { k: 4 }), Conn.Closed], seen: 8 }
    let a: i64 = await element(@&r, 0)
    if a != 5
        return 1
    let b: i64 = await element(@&r, 1)
    if b != 0 - 1
        return 2
    let c: i64 = await bindless(@&r, 0)
    if c != 9
        return 3
    let d: i64 = await bindless(@&r, 1)
    if d != 0 - 1
        return 4
    0
""", 0),
    "an_arm_that_awaits_nothing_drops_the_local_it_declares": (PRELUDE + """\
fn fresh(id: i32) -> Tracked
    Tracked { id: id }

fn peek(t: @Tracked) -> i32
    t.id

# No arm awaits; one declares a local the future owns.
async fn hold(s: @&Conn) -> i32
    let n: i32 = await tick()
    match @&*s
        Plain(a) =>
            let t: Tracked = fresh(n)
            a.k += peek(@t) as i64
        _ =>
            pass
    let m: i32 = await tick()
    g_drops * 10 + m

pub fn main() -> i32
    var c: Conn = Conn.Plain(A { k: 0 })
    let v: i32 = await hold(@&c)
    if v != 11
        return 50 + v
    if g_drops != 1
        return 2
    0
""", 0),
    "a_lent_payload_lent_again_as_it_is_bound": (PRELUDE + """\
enum Outer
    Has(Conn)
    Nothing

async fn nested(o: @&Outer) -> i64
    match @&*o
        Has(c) =>
            match @&*c
                Plain(a) =>
                    let t: i32 = await tick()
                    a.k += t as i64
                    a.k
                _ => 0 - 1
        Nothing => 0 - 2

pub fn main() -> i32
    var o: Outer = Outer.Has(Conn.Plain(A { k: 6 }))
    let v: i64 = await nested(@&o)
    (v - 7) as i32
""", 0),
    "an_await_straight_on_a_binding_typed_by_its_variant": (PRELUDE + """\
struct B
    k: i64

impl B
    async fn read(self: @&B, n: i64) -> i64
        let t: i32 = await tick()
        self.k += 10 * t as i64
        n + self.k

enum Either
    Left(A)
    Right(B)

impl Conn
    # Straight on the binding, lent.
    async fn read(self: @&Conn, n: i64) -> i64
        match @&*self
            Plain(a) => await a.read(n)
            Pair(a, b) => (await a.read(n)) * 10 + await b.read(n)
            Closed => 0 - 1

# One name, a type per arm.
async fn either(e: @&Either, n: i64) -> i64
    match @&*e
        Left(s) => await s.read(n)
        Right(s) => await s.read(n)

# A payload copied out of a value, and of an Option and a Result.
async fn by_value(c: Conn, n: i64) -> i64
    match c
        Plain(a) =>
            var mine: A = a
            await mine.read(n)
        _ => 0 - 1

async fn of_option(o: Option<A>, n: i64) -> i64
    var got: i64 = 0
    match o
        Some(a) =>
            var mine: A = a
            got = await mine.read(n)
        None =>
            pass
    got

async fn of_result(r: @&Result<A, B>, n: i64) -> i64
    match @&*r
        Ok(a) => await a.read(n)
        Err(b) => await b.read(n)

# An untyped local takes the awaited method's result type.
async fn untyped(c: @&Conn, n: i64) -> i64
    match @&*c
        Plain(a) =>
            let v = await a.read(n)
            let w = await a.read(v)
            v + w
        _ => 0

pub fn main() -> i32
    var c: Conn = Conn.Plain(A { k: 0 })
    if (await c.read(1)) != 2
        return 1
    var p: Conn = Conn.Pair(A { k: 0 }, A { k: 5 })
    if (await p.read(1)) != 27
        return 2
    var l: Either = Either.Left(A { k: 0 })
    var r: Either = Either.Right(B { k: 0 })
    if (await either(@&l, 1)) != 2
        return 3
    if (await either(@&r, 1)) != 11
        return 4
    if (await by_value(Conn.Plain(A { k: 3 }), 1)) != 5
        return 5
    if (await of_option(Some(A { k: 3 }), 1)) != 5
        return 6
    var ok: Result<A, B> = Ok(A { k: 1 })
    var bad: Result<A, B> = Err(B { k: 1 })
    if (await of_result(@&ok, 1)) != 3
        return 7
    if (await of_result(@&bad, 1)) != 12
        return 8
    var u: Conn = Conn.Plain(A { k: 0 })
    if (await untyped(@&u, 1)) != 6
        return 9
    0
""", 0),
    "an_arm_done_with_its_payload_gives_the_place_another_variant_and_awaits_again": (PRELUDE + """\
fn k_of(c: @Conn) -> i64
    match c
        Plain(a) => a.k
        Pair(a, b) => a.k * 100 + b.k
        Closed => 0 - 1

# An arm that is done with its payload gives the place another variant, and
# awaits again.
async fn close(c: @&Conn) -> i64
    match @&*c
        Plain(a) =>
            let t: i32 = await tick()
            let k: i64 = a.k + t as i64
            *c = Conn.Closed
            let u: i32 = await tick()
            k + u as i64
        Pair(a, b) =>
            let first: @&A = a
            let k: i64 = await first.read(0)
            *c = Conn.Plain(A { k: k + b.k })
            let u: i32 = await tick()
            k + u as i64
        Closed => 0 - 1

pub fn main() -> i32
    var c: Conn = Conn.Pair(A { k: 2 }, A { k: 30 })
    let first: i64 = await close(@&c)
    if first != 4
        return 1
    if k_of(@c) != 33
        return 2
    let second: i64 = await close(@&c)
    if second != 35
        return 3
    if k_of(@c) != 0 - 1
        return 4
    let third: i64 = await close(@&c)
    if third != 0 - 1
        return 5
    0
""", 0),
}


@pytest.mark.parametrize("name", sorted(RUNS))
def test_an_awaiting_arm_is_lent_the_place(name, tmp_path):
    assert_runs("ritz0", tmp_path, {name: RUNS[name]})


# The future's field is a reference to the place, so the place's type must be
# told before emission.  An element's is not read from the declarations.
REFUSALS = {
    "a_place_the_declarations_do_not_type": (PRELUDE + """\
struct Rack
    conns: [2]Conn

async fn element(r: @&Rack, i: i64) -> i64
    match ^@&r.conns[i]
        Plain(a) =>
            let t: i32 = await tick()
            a.k += t as i64
            a.k + 1
        _ => 0 - 1

pub fn main() -> i32
    var r: Rack = Rack { conns: [Conn.Plain(A { k: 4 }), Conn.Closed] }
    let v: i64 = await element(@&r, 0)
    (v - 6) as i32
""", lent_place_untyped("element")),
}


def test_a_lent_place_of_no_declared_type_is_refused(tmp_path):
    assert_refusals("ritz0", tmp_path, REFUSALS)


# A module that imports the async fn lays its future out too, from the fn's
# text and the declarations: both must come to the same reference field.
LEND = """\
var g_n: i32 = 0

pub struct A
    k: i64

pub enum Conn
    Plain(A)
    Closed

pub struct Holder
    conn: Conn
    seen: i64

fn tick() -> Option<i32>
    g_n = g_n + 1
    if g_n % 2 != 0
        return None
    Some(1)

# The place is a field of what `h` refers to: its type is the field's.
pub async fn lent(h: @&Holder) -> i64
    match @&h.conn
        Plain(a) =>
            let t: i32 = await tick()
            a.k += t as i64
            h.seen += 1
            a.k
        Closed => 0 - 1
"""

LEND_MAIN = """\
import lend { A, Conn, Holder, lent }

# `lent`'s future is a field of this one.
async fn through(h: @&Holder) -> i64
    let first: i64 = await lent(h)
    let second: i64 = await lent(h)
    first * 10 + second

pub fn main() -> i32
    var h: Holder = Holder { conn: Conn.Plain(A { k: 4 }), seen: 0 }
    let v: i64 = await through(@&h)
    if v != 56
        return 1
    if h.seen != 2
        return 2
    h.conn = Conn.Closed
    let w: i64 = await lent(@&h)
    if w != 0 - 1
        return 3
    0
"""


def test_an_importer_keeps_the_same_borrow_in_the_future(tmp_path):
    (tmp_path / "lend.ritz").write_text(LEND)
    (tmp_path / "main.ritz").write_text(LEND_MAIN)
    env = dict(os.environ, RITZ_PATH=f"{tmp_path}:{RITZ_ROOT}")
    lls = []
    for name, extra in (("main", ()), ("lend", ("--no-runtime",))):
        ll = tmp_path / f"{name}.ll"
        proc = run_ritz0([f"{name}.ritz", "-o", str(ll), *extra], cwd=tmp_path, env=env, timeout=300)
        assert proc.returncode == 0, proc.stderr + proc.stdout
        lls.append(ll)
    layouts = [re.findall(r'^%"struct[^"]*lent\$Future" = type .*$', ll.read_text(), re.MULTILINE) for ll in lls]
    assert len(layouts[0]) == 1 and layouts[0] == layouts[1], layouts
    exe = tmp_path / "main"
    link = fast_link.clang(["clang", "--target=x86_64-unknown-linux-gnu", *map(str, lls),
                            "-o", str(exe), "-nostdlib", "-no-pie"], capture_output=True, text=True)
    assert link.returncode == 0, link.stderr[-3000:]
    assert subprocess.run([str(exe)], capture_output=True, timeout=60).returncode == 0
