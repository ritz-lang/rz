"""A future is built where it is kept: no frame holds a second copy.

An async fn's future holds every child's future by value, so it is as large
as everything under it.  Three places built one in a frame of their own and
copied it to where it lives: the constructor (a local, copied to the
caller's slot), the poll fn at each await (the child, in a temporary, copied
into its field), and a plain fn's `await f(..)` (a temporary beside the slot
it polls).  A poll fn's frame was then about the size of the futures under
it, and a chain of polls, each small enough for the frame check alone,
overflowed the stack.

Now the constructor writes the caller's slot, a child's constructor writes
its field, and a plain fn's await has the one slot.  The program is a chain
three futures deep, each keeping a 64 KiB buffer: 192 KiB in all.  Checked:
no poll fn and no constructor has an alloca of a future; each fn that holds
or awaits the root has exactly one; no poll fn's or constructor's frame in
the object is over 4 KiB; and the program runs in a 256 KiB stack.
"""

from __future__ import annotations

import os
import re
import resource
import shutil
import subprocess

import pytest

import fast_link
from ritz0_inproc import run_ritz0
from test_imported_async_fn import RITZ_ROOT

pytestmark = pytest.mark.integration

PROGRAM = """\
var g_n: i32 = 0

fn tick() -> Option<i32>
    g_n += 1
    if g_n % 2 != 0
        return None
    Some(1)

async fn leaf(seed: i32) -> i32
    var buf: [65536]u8 = [0; 65536]
    buf[0] = seed as u8
    buf[65535] = 2
    let t: i32 = await tick()
    t + (buf[0] as i32) + (buf[65535] as i32)

async fn middle(seed: i32) -> i32
    var buf: [65536]u8 = [0; 65536]
    buf[7] = 1
    let a: i32 = await leaf(seed)
    a + (buf[7] as i32)

async fn root(seed: i32) -> i32
    var buf: [65536]u8 = [0; 65536]
    buf[9] = 1
    let a: i32 = await middle(seed)
    a + (buf[9] as i32)

struct Args
    n: i32

async fn run(args: Args) -> Result<i32, i32>
    let got: i32 = await root(args.n)
    if got == 6 then Ok(got) else Err(got)

struct Sink
    n: i32

impl Sink
    async fn fill(self: @&Sink, seed: i32) -> i32
        let got: i32 = await root(seed)
        self.n += got
        got

# An async method's future, awaited in a plain fn and in an async fn.
fn method() -> i32
    var s: Sink = Sink { n: 0 }
    (await s.fill(1)) - s.n

async fn via_method(seed: i32) -> i32
    var s: Sink = Sink { n: 0 }
    let got: i32 = await s.fill(seed)
    got - s.n

fn nested() -> i32
    await via_method(1)

fn direct() -> i32
    (await root(1)) - 6

fn matched() -> i32
    match await run(Args { n: 1 })
        Ok(_) => 0
        Err(e) => e

fn held() -> i32
    var running = run(Args { n: 1 })
    match await running
        Ok(_) => 0
        Err(e) => e

fn main() -> i32
    direct() + matched() + held() + method() + nested()
"""

HOLDERS = ("direct", "matched", "held", "method", "nested")
FRAME_LIMIT = 4096
STACK = 256 * 1024


def _future_allocas(ll: str) -> dict:
    """Each defined fn's allocas of a future held by value."""
    found, fn = {}, None
    for line in ll.splitlines():
        m = re.match(r'define .*@"([^"]+)"\(', line)
        if m:
            fn = m.group(1)
            found[fn] = []
        elif fn is not None and re.search(r'= alloca %"[^"]*\$Future"(,|$)', line):
            found[fn].append(line.strip())
    return found


def _frames(obj) -> dict:
    """Each fn's `sub $N, %rsp`, from the object's disassembly."""
    out = subprocess.run(["objdump", "-d", str(obj)], capture_output=True, text=True, check=True).stdout
    frames, fn = {}, None
    for line in out.splitlines():
        m = re.match(r"[0-9a-f]+ <(.+)>:$", line)
        if m:
            fn = m.group(1)
        m = re.search(r"sub\s+\$0x([0-9a-f]+),%rsp", line)
        if m and fn is not None:
            frames[fn] = max(frames.get(fn, 0), int(m.group(1), 16))
    return frames


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("frames")
    (tmp / "main.ritz").write_text(PROGRAM)
    ll = tmp / "main.ll"
    proc = run_ritz0(["main.ritz", "-o", str(ll)], cwd=tmp,
                     env=dict(os.environ, RITZ_PATH=str(RITZ_ROOT)), timeout=300)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    return tmp, ll


def test_no_poll_fn_or_constructor_has_a_future_in_its_frame(built):
    allocas = _future_allocas(built[1].read_text())
    assert any(fn.endswith("$poll") for fn in allocas)
    for fn, lines in allocas.items():
        if fn not in HOLDERS:
            assert lines == [], (fn, lines)


def test_a_fn_that_awaits_or_holds_a_future_has_one_copy(built):
    allocas = _future_allocas(built[1].read_text())
    for fn in HOLDERS:
        assert len(allocas[fn]) == 1, (fn, allocas[fn])


@pytest.mark.skipif(shutil.which("objdump") is None, reason="needs objdump")
def test_poll_frames_are_small_in_the_object(built):
    tmp, ll = built
    obj = tmp / "main.o"
    made = fast_link.clang(["clang", "--target=x86_64-unknown-linux-gnu", "-O0", "-c", str(ll),
                            "-o", str(obj)], capture_output=True, text=True)
    assert made.returncode == 0, made.stderr[-3000:]
    frames = _frames(obj)
    polls = {fn: n for fn, n in frames.items() if fn.endswith("$poll")}
    assert {"leaf$poll", "middle$poll", "root$poll", "run$poll"} <= set(polls)
    for fn in list(polls) + ["leaf", "middle", "root", "run", "via_method"]:
        assert frames.get(fn, 0) <= FRAME_LIMIT, (fn, frames[fn])
    # A holder's frame is the root future and little else.
    for fn in HOLDERS:
        assert 3 * 65536 <= frames[fn] <= 3 * 65536 + FRAME_LIMIT, (fn, frames[fn])


def test_the_chain_runs_in_a_small_stack(built):
    tmp, ll = built
    exe = tmp / "main"
    link = fast_link.clang(["clang", "--target=x86_64-unknown-linux-gnu", str(ll), "-o", str(exe),
                            "-nostdlib", "-no-pie"], capture_output=True, text=True)
    assert link.returncode == 0, link.stderr[-3000:]
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60,
                         preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_STACK, (STACK, STACK)))
    assert ran.returncode == 0, ran
