"""`RITZ_FUTURE_SIZES`: the size of each async fn's future, on stderr.

A future holds by value every local kept across an await and, in one place,
whichever future it is awaiting, so the future of a program's outermost async
fn is as large as the deepest chain of awaits under it, and the first sign is a refused stack frame in
whoever holds it.  With the variable set, ritz0 prints one line per async fn
of the file it emits, largest first:

    future-size: <bytes> <fn> (<field> <bytes>, ..)

naming the three largest fields, each awaited future (`__future_K`) at its
own size.  Unset, it prints nothing.
"""

from __future__ import annotations

import os
import re

import pytest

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

async fn leaf() -> i32
    var buf: [256]u8 = [0; 256]
    buf[0] = 1
    let t: i32 = await tick()
    t + (buf[0] as i32)

async fn twice() -> i32
    let a: i32 = await leaf()
    let b: i32 = await leaf()
    a + b

fn main() -> i32
    (await twice()) - 4
"""


def _sizes(tmp_path, env):
    (tmp_path / "main.ritz").write_text(PROGRAM)
    proc = run_ritz0(["main.ritz", "-o", str(tmp_path / "main.ll")], cwd=tmp_path,
                     env=dict(env, RITZ_PATH=str(RITZ_ROOT)), timeout=300)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    return re.findall(r"^future-size: (\d+) (\S+) \((.*)\)$", proc.stderr, re.M)


def test_each_future_is_listed_largest_first(tmp_path):
    lines = _sizes(tmp_path, dict(os.environ, RITZ_FUTURE_SIZES="1"))
    assert [name for _, name, _ in lines] == ["twice", "leaf"]
    twice, leaf = (int(size) for size, _, _ in lines)
    # `leaf` keeps its 256-byte buffer; `twice` holds one `leaf` at a time.
    assert leaf >= 256 and leaf < twice < 2 * leaf
    assert lines[1][2].startswith("buf 256")
    assert lines[0][2].startswith(f"__future_1 {leaf}, __future_0 {leaf}")


def test_nothing_is_printed_without_the_variable(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "RITZ_FUTURE_SIZES"}
    assert _sizes(tmp_path, env) == []
