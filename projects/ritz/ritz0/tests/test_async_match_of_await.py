"""`match await f(..)`: the patterns name the variants of what `f` gives.

The type checker leaves an await of a fn call untyped, so it looked a
pattern's variant up by name alone, among every enum of the program: with
an enum declaring a unit `Ok` anywhere in it, `Ok(inner)` of an awaited
Result was that enum's `Ok`, bound nothing, and the arm's use of `inner`
was "undefined variable: inner".  The patterns of an awaited scrutinee now
resolve in the enum the awaited fn declares.

The rows: a Result, an Option and a user enum, each beside an enum that
declares variants of the same names later in the file; the `?` of an await;
a poll source's Result; a generic async fn; and a generic fn of one file instantiated from another,
the shape it was found in.  ritz0 only.
"""

from __future__ import annotations

import os
import subprocess

import pytest

import fast_link
from ritz0_inproc import run_ritz0
from test_imported_async_fn import RITZ_ROOT

pytestmark = pytest.mark.integration

PROGRAMS = {
"one_file": {"main.ritz": """\
# Enums whose variants have the names of another's: each declared after
# the one the awaited fns give, so a look-up by name alone finds these.
enum Heard
    Reply(i32)
    Silence

enum Verdict
    Ok
    Err
    Some
    Reply

async fn connect(n: i32) -> Result<i32, i32>
    if n < 0 then Err(0 - n) else Ok(n)

async fn find(n: i32) -> Option<i32>
    if n < 0 then None else Some(n)

async fn hear(n: i32) -> Heard
    if n < 0 then Heard.Silence else Heard.Reply(n)

var g_polls: i32 = 0

# A poll source: Pending once, then its Result.
fn settled(n: i32) -> Option<Result<i32, i32>>
    g_polls += 1
    if g_polls % 2 != 0
        return None
    if n < 0 then Some(Err(0 - n)) else Some(Ok(n))

async fn polled(n: i32) -> i32
    match await settled(n)
        Ok(v) => v
        Err(e) => 0 - e

async fn wrapped<T>(v: T) -> Result<T, i32>
    Ok(v)

async fn carried(n: i32) -> Result<i32, i32>
    let v: i32 = (await connect(n))?
    Ok(v + 1)

async fn through<T>(v: T) -> Result<T, i32>
    match await wrapped(v)
        Ok(inner) => Ok(inner)
        Err(e) => Err(e)

fn verdict(n: i32) -> Verdict
    if n == 0
        return Verdict.Ok
    if n == 1
        return Verdict.Err
    if n == 2
        return Verdict.Some
    Verdict.Reply

fn rank(v: Verdict) -> i32
    match v
        Ok => 1
        Err => 2
        Some => 3
        Reply => 4

fn main() -> i32
    let a: i32 = match await connect(7)
        Ok(inner) => inner
        Err(e) => 0 - e
    if a != 7
        return 1
    let b: i32 = match await connect(-3)
        Ok(inner) => inner
        Err(e) => 100 + e
    if b != 103
        return 2
    let c: i32 = match await find(5)
        Some(got) => got
        None => 0
    if c != 5
        return 3
    let d: i32 = match await hear(9)
        Reply(n) => n
        Silence => 0
    if d != 9
        return 4
    let e: i32 = match await carried(4)
        Ok(v) => v
        Err(_) => 0
    if e != 5
        return 5
    let f: i32 = match await through(a - 1)
        Ok(v) => v
        Err(_) => 0
    if f != 6
        return 6
    if await polled(8) != 8
        return 8
    if await polled(-2) != -2
        return 9
    if rank(verdict(0)) + rank(verdict(1)) * 10 + rank(verdict(2)) * 100 + rank(verdict(3)) * 1000 != 4321
        return 7
    0
"""},
"instantiated_from_an_importing_file": {
"main.ritz": """\
import lib { Stream, Conn, secure }

struct Sock
    n: i32

impl Stream for Sock
    fn get(self: @Sock) -> i32
        self.n

fn hop<S: Stream>(stream: S) -> Result<i32, i32>
    let conn: Conn<S> = match await secure(stream)
        Ok(value) => value
        Err(why) => return Err(why)
    Ok(conn.inner.inner.get())

fn main() -> i32
    match hop(Sock { n: 7 })
        Ok(n) => n - 7
        Err(_) => 1

enum Verdict
    Ok
    Bad
""",
"lib.ritz": """\
pub trait Stream
    fn get(self: @Self) -> i32

pub struct Wrapped<S>
    inner: S

pub struct Conn<S>
    inner: Wrapped<S>

pub async fn connect<S: Stream>(stream: S) -> Result<Wrapped<S>, i32>
    Ok(Wrapped<S> { inner: stream })

pub async fn secure<S: Stream>(stream: S) -> Result<Conn<S>, i32>
    match await connect(stream)
        Ok(inner) => Ok(Conn<S> { inner: inner })
        Err(e) => Err(e)
"""},
}


@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_an_awaited_scrutinee_names_its_own_variants(name, tmp_path):
    files = PROGRAMS[name]
    for path, text in files.items():
        (tmp_path / path).write_text(text)
    env = dict(os.environ, RITZ_PATH=f"{tmp_path}:{RITZ_ROOT}")
    lls = []
    for path in files:
        ll = tmp_path / (path + ".ll")
        extra = () if path == "main.ritz" else ("--no-runtime",)
        proc = run_ritz0([path, "-o", str(ll), *extra], cwd=tmp_path, env=env, timeout=300)
        assert proc.returncode == 0, (path, proc.stderr + proc.stdout)
        lls.append(str(ll))
    exe = tmp_path / "main"
    link = fast_link.clang(["clang", "--target=x86_64-unknown-linux-gnu", *lls,
                            "-o", str(exe), "-nostdlib", "-no-pie"], capture_output=True, text=True)
    assert link.returncode == 0, link.stderr[-3000:]
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran
