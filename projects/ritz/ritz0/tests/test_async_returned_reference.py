"""A call that returns a reference, passed to an `@T` parameter in an async fn.

`why(reply.stream(), e)`, where `stream` returns an `@S`: the emitter asks
the typing pass whether an argument for an `@T` parameter is a reference
already.  An async fn's body is rebuilt on its way to the poll fn (its `?`
lowered, its locals read from the future), and the rebuilt expressions had no
entry in the typing pass's table: the call's value, a reference, was taken
for a value, spilled, and its slot's address passed ("its argument is a
`**Conn`").  Each rebuilt expression now has its original's type.

The rows: the reported shape, a payload binding of `match @&place`; the
call before the await and after it; the binding's field borrowed and read
after the await; `match @place` and `match @*c`, the shared borrow, whose
scrutinee the future now holds as the reference to its place; receivers
that are a parameter and a typed local of a plain async fn; and a free fn
whose result borrows from `@local`, a local the future keeps, with the
result used directly, through `?`, bound to a `let`, passed on to another
fn, and read again after a later await.  ritz0 only.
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

struct Conn
    failed: i32

struct Reply<S>
    conn: S
    left: i32

impl<S> Reply<S>
    async fn next(self: @&Reply<S>) -> Result<i32, i32>
        if self.left == 0
            return Err(1)
        self.left -= 1
        Ok(self.left)

    fn stream(self: @Reply<S>) -> @S
        @self.conn

struct Messages
    reply: Option<Reply<Conn>>

fn why(conn: @Conn, error: i32) -> i32
    conn.failed + error

impl Messages
    async fn next_chunk(self: @&Messages) -> Result<i32, i32>
        match @&self.reply
            Some(reply) =>
                match await reply.next()
                    Ok(piece) => Ok(piece)
                    Err(e) => Err(why(reply.stream(), e))
            None => Ok(0)

fn main() -> i32
    var m: Messages = Messages { reply: Some(Reply<Conn> { conn: Conn { failed: 2 }, left: 0 }) }
    match await m.next_chunk()
        Ok(_) => 1
        Err(code) => code - 3
""",
"method_before_the_await": """\
# ritz0: in an async fn, a method returning a borrow (`fn stream(self: @Reply<S>)
# -> @S`) called on a `Some(reply)` binding of `match @&self.reply`, after an
# await on that binding, is typed `**Conn` instead of `@Conn`:
#
#   argument 1 of `why` has the wrong type: parameter `conn` is declared
#   `@Conn` but its argument is a `**Conn`
#
# The same fn without `async`/`await` compiles; ritz1 compiles this. In
# steven: lib/harland_https.ritz Messages.next_chunk (line 133).

import ritzlib.option { Option }
import ritzlib.result { Result }

struct Conn
    failed: i32

struct Reply<S>
    conn: S
    left: i32

impl<S> Reply<S>
    async fn next(self: @&Reply<S>) -> Result<i32, i32>
        if self.left == 0
            return Err(1)
        self.left -= 1
        Ok(self.left)

    fn stream(self: @Reply<S>) -> @S
        @self.conn

struct Messages
    reply: Option<Reply<Conn>>

fn why(conn: @Conn, error: i32) -> i32
    conn.failed + error

impl Messages
    async fn next_chunk(self: @&Messages) -> Result<i32, i32>
        match @&self.reply
            Some(reply) =>
                let before: i32 = why(reply.stream(), 0)
                match await reply.next()
                    Ok(piece) => Ok(piece + before)
                    Err(e) => Err(e + before)
            None => Ok(0)

fn main() -> i32
    var m: Messages = Messages { reply: Some(Reply<Conn> { conn: Conn { failed: 2 }, left: 0 }) }
    match await m.next_chunk()
        Ok(_) => 1
        Err(code) => code - 3
""",
"method_after_the_await": """\
# ritz0: in an async fn, a method returning a borrow (`fn stream(self: @Reply<S>)
# -> @S`) called on a `Some(reply)` binding of `match @&self.reply`, after an
# await on that binding, is typed `**Conn` instead of `@Conn`:
#
#   argument 1 of `why` has the wrong type: parameter `conn` is declared
#   `@Conn` but its argument is a `**Conn`
#
# The same fn without `async`/`await` compiles; ritz1 compiles this. In
# steven: lib/harland_https.ritz Messages.next_chunk (line 133).

import ritzlib.option { Option }
import ritzlib.result { Result }

struct Conn
    failed: i32

struct Reply<S>
    conn: S
    left: i32

impl<S> Reply<S>
    async fn next(self: @&Reply<S>) -> Result<i32, i32>
        if self.left == 0
            return Err(1)
        self.left -= 1
        Ok(self.left)

    fn stream(self: @Reply<S>) -> @S
        @self.conn

struct Messages
    reply: Option<Reply<Conn>>

fn why(conn: @Conn, error: i32) -> i32
    conn.failed + error

impl Messages
    async fn next_chunk(self: @&Messages) -> Result<i32, i32>
        match @&self.reply
            Some(reply) =>
                let got: Result<i32, i32> = await reply.next()
                match got
                    Ok(piece) => Ok(piece)
                    Err(e) => Err(why(reply.stream(), e))
            None => Ok(0)

fn main() -> i32
    var m: Messages = Messages { reply: Some(Reply<Conn> { conn: Conn { failed: 2 }, left: 0 }) }
    match await m.next_chunk()
        Ok(_) => 1
        Err(code) => code - 3
""",
"borrowed_field_after_the_await": """\
# ritz0: in an async fn, a method returning a borrow (`fn stream(self: @Reply<S>)
# -> @S`) called on a `Some(reply)` binding of `match @&self.reply`, after an
# await on that binding, is typed `**Conn` instead of `@Conn`:
#
#   argument 1 of `why` has the wrong type: parameter `conn` is declared
#   `@Conn` but its argument is a `**Conn`
#
# The same fn without `async`/`await` compiles; ritz1 compiles this. In
# steven: lib/harland_https.ritz Messages.next_chunk (line 133).

import ritzlib.option { Option }
import ritzlib.result { Result }

struct Conn
    failed: i32

struct Reply<S>
    conn: S
    left: i32

impl<S> Reply<S>
    async fn next(self: @&Reply<S>) -> Result<i32, i32>
        if self.left == 0
            return Err(1)
        self.left -= 1
        Ok(self.left)

    fn stream(self: @Reply<S>) -> @S
        @self.conn

struct Messages
    reply: Option<Reply<Conn>>

fn why(conn: @Conn, error: i32) -> i32
    conn.failed + error

impl Messages
    async fn next_chunk(self: @&Messages) -> Result<i32, i32>
        match @&self.reply
            Some(reply) =>
                match await reply.next()
                    Ok(piece) => Ok(piece)
                    Err(e) => Err(why(@reply.conn, e))
            None => Ok(0)

fn main() -> i32
    var m: Messages = Messages { reply: Some(Reply<Conn> { conn: Conn { failed: 2 }, left: 0 }) }
    match await m.next_chunk()
        Ok(_) => 1
        Err(code) => code - 3
""",
"field_read_after_the_await": """\
# ritz0: in an async fn, a method returning a borrow (`fn stream(self: @Reply<S>)
# -> @S`) called on a `Some(reply)` binding of `match @&self.reply`, after an
# await on that binding, is typed `**Conn` instead of `@Conn`:
#
#   argument 1 of `why` has the wrong type: parameter `conn` is declared
#   `@Conn` but its argument is a `**Conn`
#
# The same fn without `async`/`await` compiles; ritz1 compiles this. In
# steven: lib/harland_https.ritz Messages.next_chunk (line 133).

import ritzlib.option { Option }
import ritzlib.result { Result }

struct Conn
    failed: i32

struct Reply<S>
    conn: S
    left: i32

impl<S> Reply<S>
    async fn next(self: @&Reply<S>) -> Result<i32, i32>
        if self.left == 0
            return Err(1)
        self.left -= 1
        Ok(self.left)

    fn stream(self: @Reply<S>) -> @S
        @self.conn

struct Messages
    reply: Option<Reply<Conn>>

fn why(conn: @Conn, error: i32) -> i32
    conn.failed + error

impl Messages
    async fn next_chunk(self: @&Messages) -> Result<i32, i32>
        match @&self.reply
            Some(reply) =>
                match await reply.next()
                    Ok(piece) => Ok(piece)
                    Err(e) => Err(reply.conn.failed + e)
            None => Ok(0)

fn main() -> i32
    var m: Messages = Messages { reply: Some(Reply<Conn> { conn: Conn { failed: 2 }, left: 0 }) }
    match await m.next_chunk()
        Ok(_) => 1
        Err(code) => code - 3
""",
"shared_match": """\
import ritzlib.option { Option }
import ritzlib.result { Result }

struct Conn
    failed: i32

struct Reply<S>
    conn: S
    left: i32

impl<S> Reply<S>
    async fn peek(self: @Reply<S>) -> Result<i32, i32>
        if self.left == 0
            return Err(1)
        Ok(self.left)

    fn stream(self: @Reply<S>) -> @S
        @self.conn

struct Messages
    reply: Option<Reply<Conn>>

fn why(conn: @Conn, error: i32) -> i32
    conn.failed + error

impl Messages
    # `match @place`: the binding is a shared reference.
    async fn peek_chunk(self: @Messages) -> Result<i32, i32>
        match @self.reply
            Some(reply) =>
                match await reply.peek()
                    Ok(piece) => Ok(piece)
                    Err(e) => Err(why(reply.stream(), e))
            None => Ok(0)

# `match @*c` on a reference held in a typed local.
async fn through(c: @Option<Reply<Conn>>) -> Result<i32, i32>
    match @*c
        Some(reply) =>
            let before: i32 = why(reply.stream(), 0)
            match await reply.peek()
                Ok(piece) => Ok(piece + before)
                Err(e) => Err(why(reply.stream(), e) + before + reply.conn.failed)
        None => Ok(0)

fn main() -> i32
    let m: Messages = Messages { reply: Some(Reply<Conn> { conn: Conn { failed: 2 }, left: 0 }) }
    let got: i32 = match await m.peek_chunk()
        Ok(_) => 0
        Err(code) => code
    if got != 3
        return 1
    let again: i32 = match await through(@m.reply)
        Ok(_) => 0
        Err(code) => code
    if again != 7
        return 2
    0
""",
"param_and_local_receivers": """\
struct Conn
    failed: i32

struct Reply
    conn: Conn
    left: i32

impl Reply
    fn stream(self: @Reply) -> @Conn
        @self.conn

var g_n: i32 = 0

fn tick() -> Option<i32>
    g_n += 1
    if g_n % 2 != 0
        return None
    Some(1)

fn why(conn: @Conn, error: i32) -> i32
    conn.failed + error

async fn param(r: @Reply) -> i32
    let t: i32 = await tick()
    why(r.stream(), t)

async fn local(r: @Reply) -> i32
    let q: @Reply = r
    let t: i32 = await tick()
    why(q.stream(), t)

async fn before(r: @Reply) -> i32
    let a: i32 = why(r.stream(), 0)
    let t: i32 = await tick()
    a + t

fn main() -> i32
    let r: Reply = Reply { conn: Conn { failed: 2 }, left: 0 }
    if await param(@r) != 3
        return 1
    if await local(@r) != 3
        return 2
    if await before(@r) != 3
        return 3
    0
""",
"free_fn_borrowing_a_kept_local": """\
import ritzlib.result { Result }

struct Json
    n: i32
    inner: i32

var g_n: i32 = 0

fn tick() -> Option<i32>
    g_n += 1
    if g_n % 2 != 0
        return None
    Some(1)

async fn request(n: i32) -> Result<Json, i32>
    let t: i32 = await tick()
    if n < 0
        return Err(t)
    Ok(Json { n: n, inner: n + t })

# The result borrows from the argument.
fn result_of(reply: @Json) -> Result<@Json, i32>
    if reply.n == 0
        return Err(9)
    Ok(reply)

fn whole(reply: @Json) -> @Json
    reply

fn text(result: @Json) -> i32
    result.inner

fn twice(result: @Json) -> i32
    text(result) * 2

# Used directly, through `?`.
async fn through_try(n: i32) -> Result<i32, i32>
    let reply: Json = (await request(n))?
    Ok(text(result_of(@reply)?))

# Used directly, no `?`.
async fn direct(n: i32) -> Result<i32, i32>
    let reply: Json = (await request(n))?
    Ok(text(whole(@reply)))

# Bound to a `let`.
async fn bound(n: i32) -> Result<i32, i32>
    let reply: Json = (await request(n))?
    let result: @Json = result_of(@reply)?
    let again: @Json = whole(@reply)
    Ok(text(result) + text(again))

# Passed on to another fn, which passes it on.
async fn passed_on(n: i32) -> Result<i32, i32>
    let reply: Json = (await request(n))?
    Ok(twice(whole(result_of(@reply)?)))

# With an await after the borrow's use.
async fn then_awaits(n: i32) -> Result<i32, i32>
    let reply: Json = (await request(n))?
    let a: i32 = text(result_of(@reply)?)
    let t: i32 = await tick()
    Ok(a + t + text(whole(@reply)))

fn got(r: Result<i32, i32>) -> i32
    match r
        Ok(v) => v
        Err(e) => 0 - e

fn main() -> i32
    if got(await through_try(4)) != 5
        return 1
    if got(await through_try(0)) != -9
        return 2
    if got(await through_try(-1)) != -1
        return 3
    if got(await direct(4)) != 5
        return 4
    if got(await bound(4)) != 10
        return 5
    if got(await passed_on(4)) != 10
        return 6
    if got(await then_awaits(4)) != 11
        return 7
    0
""",
}


@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_a_returned_reference_is_passed_as_it_is(name, tmp_path):
    src = tmp_path / "main.ritz"
    src.write_text(PROGRAMS[name])
    built, said, exe = ritzlib_build(None)("ritz0", src, tmp_path)
    assert built, said[-3000:]
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran
