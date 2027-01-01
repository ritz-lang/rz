"""AGAST #3606: async's generated `$Future` / `$poll` are compiler internals.

`async fn fetch` becomes a struct `fetch$Future` and a fn `fetch$poll`.  `$`
is not an identifier character (lexer: DOLLAR_OUTSIDE_ASM), so no Ritz
source can spell either: a user's `fn fetch_poll` and `struct fetch_Future`
can sit beside `async fn fetch` without clashing, and writing `fetch_poll(..)`
or `fetch_Future` yourself is an ordinary undefined name.

Before #3606 the generated names were `fetch_Future` / `fetch_poll`, which any
user could spell: a user struct of that name collided with the generated one
(ritz0 crashed defining two `fetch_Future`s), and the resolver and checker
carried #2229's findings recognising the `_Future` suffix.

All three compilers must agree.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

import fast_link
from ritz0_inproc import run_ritz0
from test_table_rows import assert_runs, ritzlib_build

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BIN = RITZ_ROOT / "ritz1" / "build" / "ritz1_bootstrap"
RITZ1_SELFHOSTED_BIN = RITZ_ROOT / "ritz1" / "build" / "ritz1"
RITZ_START = RITZ_ROOT / "runtime" / "ritz_start.x86_64.o"

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

pytestmark = pytest.mark.integration


def _compile(compiler: str, tmp_path: Path, src: str, name: str = "t"):
    path = tmp_path / f"{name}.ritz"
    path.write_text(src)
    ll = tmp_path / f"{name}.ll"
    if ll.exists():
        ll.unlink()
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    if compiler == "ritz0":
        return run_ritz0([str(path), "-o", str(ll)], cwd=tmp_path, env=env, timeout=300)
    binary = RITZ1_SELFHOSTED_BIN if compiler == "ritz1" else RITZ1_BIN
    return subprocess.run([str(binary), str(path), "-o", str(ll)], cwd=tmp_path,
                          env=env, capture_output=True, text=True, timeout=300, check=False)


def _ir(compiler: str, tmp_path: Path, src: str) -> str:
    proc = _compile(compiler, tmp_path, src)
    assert proc.returncode == 0 and (tmp_path / "t.ll").exists(), (
        f"{compiler} failed:\n{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}")
    return (tmp_path / "t.ll").read_text()


def _run(compiler: str, tmp_path: Path, src: str) -> int:
    _ir(compiler, tmp_path, src)
    exe = tmp_path / f"t_{compiler}"
    cmd = ["clang", "--target=x86_64-unknown-linux-gnu", "-O0", str(tmp_path / "t.ll"), "-o", str(exe),
           "-nostdlib", "-no-pie"]
    if compiler in ("ritz1_bootstrap", "ritz1"):
        cmd.insert(1, str(RITZ_START))
    link = fast_link.clang(cmd, cwd=tmp_path, capture_output=True, text=True)
    assert link.returncode == 0, f"{compiler} IR did not link:\n{link.stderr[-2000:]}"
    return subprocess.run([str(exe)], capture_output=True, timeout=60).returncode


# The user's own `fn fetch_poll` and `struct fetch_Future` beside `async fn
# fetch`: 5 (the struct's field) + 6 (the user fn) + 11 (the awaited future).
CLASH = """\
async fn fetch(x: i32) -> i32
    x + 1

struct fetch_Future
    tag: i32

fn fetch_poll(x: i32) -> i32
    x * 2

pub fn main() -> i32
    let a: fetch_Future = fetch_Future { tag: 5 }
    let b: i32 = fetch_poll(3)
    let r: i32 = await fetch(10)
    a.tag + b + r
"""


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_user_name_cannot_clash_with_the_generated_ones(compiler, tmp_path):
    assert _run(compiler, tmp_path, CLASH) == 22


_PLAIN = """\
async fn fetch(x: i32) -> i32
    x + 1

pub fn main() -> i32
    let r: i32 = await fetch(10)
    r
"""


@pytest.mark.parametrize("compiler", COMPILERS)
def test_the_generated_names_are_unspellable(compiler, tmp_path):
    ir = _ir(compiler, tmp_path, _PLAIN)
    assert re.search(r"fetch\$Future", ir), (
        "the generated future type should be `fetch$Future`")
    assert re.search(r"fetch\$poll", ir), "the generated poll fn should be `fetch$poll`"
    assert not re.search(r"fetch_Future", ir), "the old, spellable future name survived"
    assert not re.search(r"fetch_poll\b(?!_)", ir), (
        "the old, spellable poll name survived as a generated fn")


# Without a user declaration, the old spellable names name nothing.
_UNDEFINED_POLL = """\
async fn fetch(x: i32) -> i32
    x + 1

pub fn main() -> i32
    fetch_poll(0)
"""

_UNDEFINED_FUTURE = """\
async fn fetch(x: i32) -> i32
    x + 1

pub fn main() -> i32
    var p: fetch_Future = fetch(41)
    0
"""


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_undeclared_poll_is_an_undefined_name(compiler, tmp_path):
    proc = _compile(compiler, tmp_path, _UNDEFINED_POLL)
    assert proc.returncode != 0, f"{compiler} accepted `fetch_poll`: {proc.stderr[-2000:]}"
    out = proc.stdout + proc.stderr
    assert re.search(r"(undefined function|Unknown function): fetch_poll", out), out[-2000:]


@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_undeclared_future_type_is_an_unknown_name(compiler, tmp_path):
    proc = _compile(compiler, tmp_path, _UNDEFINED_FUTURE)
    assert proc.returncode != 0, f"{compiler} accepted `fetch_Future`: {proc.stderr[-2000:]}"
    out = proc.stdout + proc.stderr
    assert "fetch_Future" in out, out[-2000:]


# An async method's generated names are the same two suffixes on the method's
# flattened fn name, the symbol its constructor has (LANGUAGE_SPEC §16.4):
# `Counter_bump__<key>$Future` and `Counter_bump__<key>$poll`.  A user's own
# `Counter_bump_poll` beside it is another name.  ritz0's row: ritz1's half of
# async methods has its own.
_METHOD = """\
struct Counter
    base: i32

impl Counter
    pub async fn bump(self: @&Counter, by: i32) -> i32
        self.base += by
        self.base

trait Source
    async fn next(self: @&Self) -> i32

impl Source for Counter
    async fn next(self: @&Counter) -> i32
        self.base

fn Counter_bump_poll(x: i32) -> i32
    x * 2

pub fn main() -> i32
    var c: Counter = Counter { base: 1 }
    let a: i32 = await c.bump(4)
    let b: i32 = await c.next()
    a + b + Counter_bump_poll(3)
"""


def test_a_methods_generated_names_are_on_its_flattened_fn(tmp_path):
    assert _run("ritz0", tmp_path, _METHOD) == 16
    ir = (tmp_path / "t.ll").read_text()
    for flat in (r"Counter_bump__[0-9a-f]{16}", r"Counter_next__[0-9a-f]{16}"):
        ctor = re.search(rf'define [^@]*@"({flat})"\(', ir)
        assert ctor, f"no constructor named {flat}"
        name = re.escape(ctor.group(1))
        assert re.search(rf'define [^@]*@"{name}\$poll"\(', ir), f"no {ctor.group(1)}$poll"
        assert re.search(rf'{name}\$Future" = type', ir), f"no {ctor.group(1)}$Future"


# An instance's symbols keep their first `$` and join the rest by `_`
# (LANGUAGE_SPEC §11.4).  What is generated for an instance's async method, or
# for an instance held in a future, still can't be one of the names here, each
# a method of the instance or a type argument.
_INSTANCE = """\
var g_n: i32 = 0

# Pending every other call.
fn tick() -> Option<i32>
    g_n += 1
    if g_n % 2 != 0
        return None
    Some(1)

var g_drops: i32 = 0

struct Loud
    id: i32

impl Drop for Loud
    fn drop(self: @&Loud)
        g_drops += self.id

struct W<T>
    v: T

impl<T> W<T>
    async fn get(self: @W<T>) -> i32
        let t: i32 = await tick()
        t + 4

    async fn outer(self: @W<T>) -> i32
        await self.get()

    async fn loud(self: @W<T>, l: Loud) -> Loud
        let t: i32 = await tick()
        Loud { id: l.id + t }

"""


def _instance_method(name: str, awaits: str) -> tuple:
    """`awaits`, which gives 5, beside a call of `W<T>.<name>`, which gives 7."""
    return (_INSTANCE + f"    fn {name}(self: @W<T>) -> i32\n        7\n\n"
            "fn main() -> i32\n    let w: W<u8> = W<u8> { v: 1 }\n"
            f"    let plain: i32 = w.{name}()\n" + awaits + "    got * 10 + plain\n", 57)


def _instance_of(name: str, awaits: str = "w.get()") -> tuple:
    return (_INSTANCE + f"struct {name}\n    a: i32\n\nfn main() -> i32\n    let w: W<u8> = W<u8> {{ v: 1 }}\n"
            f"    let z: W<{name}> = W<{name}> {{ v: {name} {{ a: 7 }} }}\n"
            f"    let got: i32 = await {awaits}\n    got * 10 + z.v.a\n", 57)


_GET = "    let got: i32 = await w.get()\n"
_HELD_LOUD = ("    let p = w.loud(Loud { id: 4 })\n    let l: Loud = await p\n    let got: i32 = l.id\n")
# The future dropped half-run drops the argument it holds.
_DROPPED = ("    if true\n        var p = w.loud(Loud { id: 5 })\n        let done: bool = future_poll(@&p)\n"
            "    let got: i32 = g_drops\n")

_INSTANCE_RUNS = {
    "poll": _instance_method("get_poll", _GET),
    "held": _instance_method("get_held", _GET),
    "drive": _instance_method("loud_drive", _HELD_LOUD),
    "future_drop": _instance_method("loud_Future_drop", _DROPPED),
    # A held future's result moves out of it once: no drop is run twice.
    "held_across_an_await": (_INSTANCE + """\
async fn go(w: @W<u8>) -> i32
    let p = w.loud(Loud { id: 4 })
    let t: i32 = await tick()
    let l: Loud = await p
    l.id + t

fn main() -> i32
    let w: W<u8> = W<u8> { v: 1 }
    let got: i32 = await go(@w)
    got * 10 + g_drops
""", 69),
    "future_type": _instance_of("u8_get_Future"),
    "awaited_type": _instance_of("u8_outer_Awaited", "w.outer()"),
    "block_type": ("import ritzlib.async.boxed { box_future }\n" + _instance_of("u8_get_Block")[0].replace(
        "await w.get()", "await box_future(w.get()).finish()"), 57),
    "lift_and_refill": (_INSTANCE.replace("struct W<T>", """\
struct L<T>
    v: T
    d: i32

impl<T> Drop for L<T>
    fn drop(self: @&L<T>)
        g_drops += 1

impl<T> L<T>
    fn lift(self: @L<T>) -> i32
        7

    fn refill(self: @L<T>) -> i32
        8

struct Pair
    a: L<u8>
    b: L<u8>

fn eat(l: L<u8>) -> i32
    l.d

struct W<T>""") + """\
async fn go() -> i32
    var h: Pair = Pair { a: L<u8> { v: 1, d: 2 }, b: L<u8> { v: 1, d: 3 } }
    let t: i32 = await tick()
    let x: i32 = eat(h.a)
    let u: i32 = await tick()
    h.a = L<u8> { v: 1, d: 4 }
    let v: i32 = await tick()
    x * 10 + h.a.d + h.b.d + h.a.lift() + h.a.refill()

fn main() -> i32
    await go()
""", 42),
}


def test_an_instances_generated_names_are_its_own(tmp_path):
    for compiler in COMPILERS[:2]:
        work = tmp_path / compiler
        work.mkdir()
        assert_runs(compiler, work, _INSTANCE_RUNS, build=ritzlib_build(RITZ1_BIN))
    # Both compilers spell the poll as §16.4 does, on the instance's own symbol.
    for compiler in COMPILERS[:2]:
        ir = _ir(compiler, tmp_path, _INSTANCE_RUNS["poll"][0])
        assert re.search(r'^define [^@]*@"?W\$u8_get(__[0-9a-f]{16})?\$poll(__[0-9a-f]{16})?"?\(', ir, re.M), compiler
