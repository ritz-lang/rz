"""`match await f(..)`: an arm's binding has the payload's type.

The type checker leaves an await untyped, and typed the bindings of a
`match` over one by the enum's declaration alone: `conn` of `Ok(conn)` was
Result's own `T`.  A generic fn called on the binding then took `T` for its
type argument: "`T` doesn't implement `Stream`, which `S` of `Client`
requires", or with an unbounded parameter "can't infer `S`".  The bindings
are now typed at the type args of what the awaited call gives.

The rows, each calling a generic fn on the binding: in an ordinary fn and
in an async fn; a binding kept over a later await; an async method's
await; an Option; a poll source; a generic async fn; and the `Err`
payload.  ritz0 only.
"""

from __future__ import annotations

import os
import subprocess

import pytest

import fast_link
from ritz0_inproc import run_ritz0
from test_imported_async_fn import RITZ_ROOT

pytestmark = pytest.mark.integration

PROGRAM = """\
import ritzlib.errno { Errno }
import ritzlib.result { Result }

trait Stream
    fn peek(self: @Self) -> i32

struct Conn
    n: i32

impl Stream for Conn
    fn peek(self: @Conn) -> i32
        self.n

struct Client<S: Stream>
    stream: S

struct Pair<A, B>
    a: A
    b: B

fn client_new<S: Stream>(stream: S) -> Client<S>
    Client<S> { stream: stream }

fn pair_of<A, B>(a: A, b: B) -> Pair<A, B>
    Pair<A, B> { a: a, b: b }

fn same<T>(v: T) -> T
    v

struct Dialer
    base: i32

impl Dialer
    async fn dial(self: @Dialer, n: i32) -> Result<Conn, Errno>
        Ok(Conn { n: self.base + n })

async fn connect(n: i32) -> Result<Conn, Errno>
    Ok(Conn { n: n })

async fn find(n: i32) -> Option<Conn>
    if n < 0 then None else Some(Conn { n: n })

async fn wrapped<T>(v: T) -> Result<T, i32>
    Ok(v)

var g_polls: i32 = 0

fn settled(n: i32) -> Option<Result<Conn, i32>>
    g_polls += 1
    if g_polls % 2 != 0
        return None
    Some(Ok(Conn { n: n }))

# An ordinary fn: the await is driven in place.
fn in_a_plain_fn() -> i32
    match await connect(3)
        Ok(conn) =>
            var client = client_new(conn)
            client.stream.peek()
        Err(_) => 0

# An async fn: the binding lives in the future.
async fn in_an_async_fn() -> i32
    match await connect(4)
        Ok(conn) =>
            var client = client_new(conn)
            client.stream.peek()
        Err(_) => 0

# The binding is kept over a later await.
async fn kept_over_an_await() -> i32
    match await connect(5)
        Ok(conn) =>
            var client = client_new(conn)
            let more: i32 = match await find(1)
                Some(c) => same(c).n
                None => 0
            client.stream.peek() + more
        Err(_) => 0

async fn of_a_method(d: @Dialer) -> i32
    match await d.dial(2)
        Ok(conn) =>
            var client = client_new(conn)
            client.stream.peek()
        Err(_) => 0

fn of_an_option() -> i32
    match await find(8)
        Some(conn) =>
            let one: i32 = 1
            let p = pair_of(conn, one)
            p.a.n + p.b
        None => 0

async fn of_a_poll_source() -> i32
    match await settled(9)
        Ok(conn) => client_new(conn).stream.peek()
        Err(_) => 0

fn of_a_generic_async_fn() -> i32
    match await wrapped(Conn { n: 10 })
        Ok(conn) => client_new(conn).stream.peek()
        Err(_) => 0

fn the_error_too() -> i32
    let one: i32 = 1
    match await wrapped(one)
        Ok(n) => same(n)
        Err(e) => same(e)

fn main() -> i32
    if in_a_plain_fn() != 3
        return 1
    if await in_an_async_fn() != 4
        return 2
    if await kept_over_an_await() != 6
        return 3
    let d = Dialer { base: 10 }
    if await of_a_method(@d) != 12
        return 4
    if of_an_option() != 9
        return 5
    if await of_a_poll_source() != 9
        return 6
    if of_a_generic_async_fn() != 10
        return 7
    if the_error_too() != 1
        return 8
    0
"""


def test_a_generic_fn_takes_its_type_argument_from_an_arm_binding(tmp_path):
    (tmp_path / "main.ritz").write_text(PROGRAM)
    env = dict(os.environ, RITZ_PATH=f"{tmp_path}:{RITZ_ROOT}")
    ll = tmp_path / "main.ll"
    proc = run_ritz0(["main.ritz", "-o", str(ll)], cwd=tmp_path, env=env, timeout=300)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    exe = tmp_path / "main"
    link = fast_link.clang(["clang", "--target=x86_64-unknown-linux-gnu", str(ll),
                            "-o", str(exe), "-nostdlib", "-no-pie"], capture_output=True, text=True)
    assert link.returncode == 0, link.stderr[-3000:]
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran
