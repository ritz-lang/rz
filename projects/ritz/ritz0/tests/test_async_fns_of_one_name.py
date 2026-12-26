"""An awaited fn is the one its own file sees.

A private fn is in its own file's namespace only, and two of one name
coexist (LANGUAGE_SPEC §15.3).  A module that imports an async fn lays its
future out from what its body awaits, so it reads that body: the fn the
body awaits by name must be its own file's, not another module's fn of the
name that the merged program happened to keep.  A private `async fn dial`
awaited in its own file was taken for another module's ordinary `dial`, and
refused as no poll source.  ritz0 only.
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
    # A private async fn, and another module's `pub` ordinary fn.
    "a_private_async_fn_and_a_pub_ordinary_fn": {
    "main.ritz": """\
import lib.phone { dial }
import lib.tcp { connect }

fn main() -> i32
    let a: i32 = dial(2)
    let b: i32 = await connect(3)
    a + b - 8
""",
    "lib/phone.ritz": """\
pub fn dial(number: i32) -> i32
    number * 2
""",
    "lib/tcp.ritz": """\
pub async fn connect(port: i32) -> i32
    await dial(port, 1)

async fn dial(port: i32, tries: i32) -> i32
    port + tries
""",
},
    # Two private async fns, of different signatures, each awaited at home.
    "two_private_async_fns": {
    "main.ritz": """\
import lib.left { left }
import lib.right { right }

fn main() -> i32
    let a: i32 = await left(2)
    let b: i64 = await right(4)
    (a as i64 + b - 43) as i32
""",
    "lib/left.ritz": """\
var g_n: i32 = 0

fn tick() -> Option<i32>
    g_n += 1
    if g_n % 2 != 0
        return None
    Some(1)

pub async fn left(n: i32) -> i32
    await step(n)

async fn step(n: i32) -> i32
    let t: i32 = await tick()
    n + t
""",
    "lib/right.ritz": """\
pub async fn right(n: i64) -> i64
    let v: i64 = await step(n, 10)
    v

async fn step(n: i64, by: i64) -> i64
    n * by
""",
},
    # A private poll source, and another module's `pub` async fn.
    "a_private_poll_source_and_a_pub_async_fn": {
    "main.ritz": """\
import lib.gate { through_gate }
import lib.flag { ready }

fn main() -> i32
    let a: i32 = await through_gate()
    let b: i32 = await ready(4)
    a + b - 18
""",
    "lib/flag.ritz": """\
pub async fn ready(n: i32) -> i32
    n * 3
""",
    "lib/gate.ritz": """\
var g_n: i32 = 0

# A poll source, private: Pending once, then 5.
fn ready() -> Option<i32>
    g_n += 1
    if g_n < 2
        return None
    Some(5)

pub async fn through_gate() -> i32
    let v: i32 = await ready()
    v + 1
""",
},
}


@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_an_await_means_the_fn_of_its_own_file(name, tmp_path):
    files = PROGRAMS[name]
    for path, text in files.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text)
    env = dict(os.environ, RITZ_PATH=f"{tmp_path}:{RITZ_ROOT}")
    lls = []
    for path in files:
        ll = tmp_path / (path.replace("/", "_") + ".ll")
        extra = () if path == "main.ritz" else ("--no-runtime",)
        proc = run_ritz0([path, "-o", str(ll), *extra], cwd=tmp_path, env=env, timeout=300)
        assert proc.returncode == 0, (path, proc.stderr + proc.stdout)
        lls.append(str(ll))
    exe = tmp_path / "main"
    link = fast_link.clang(["clang", "--target=x86_64-unknown-linux-gnu", *lls,
                            "-o", str(exe), "-nostdlib", "-no-pie"], capture_output=True, text=True)
    assert link.returncode == 0, link.stderr[-3000:]
    assert subprocess.run([str(exe)], capture_output=True, timeout=60).returncode == 0
