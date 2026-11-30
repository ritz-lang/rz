"""A module `const` of array type is a value.

`const ALL_NODES_MAC: [6]u8 = [...]` is usable anywhere a `[6]u8` value is:
as an argument, in a comparison, as an assignment's source and as a struct
literal's field.

The program returns 3 when every read is right and a distinct code otherwise,
so a const that resolves to the wrong data (a null base, a scalar's folded
value) still fails.  The three-compiler half of the rule is
test_diff_const_array_value.ritz, run by the matrix.
"""

import os
import subprocess
from pathlib import Path

import pytest

import fast_link
from ritz0_inproc import run_ritz0

pytestmark = pytest.mark.integration

RITZ_ROOT = Path(__file__).resolve().parents[2]

PROGRAM = """\
const ALL_NODES_MAC: [6]u8 = [0x33, 0x33, 0x00, 0x00, 0x00, 0x01]
const SMALL: [3]i64 = [7, 11, 13]

struct Frame
    dst: [6]u8
    tag: i64

fn mac_eq(a: [6]u8, b: [6]u8) -> bool
    for i in 0..6
        if a[i] != b[i]
            return false
    true

fn sum3(xs: [3]i64) -> i64
    xs[0] + xs[1] + xs[2]

pub fn main() -> i32
    # Argument.
    if not mac_eq(ALL_NODES_MAC, ALL_NODES_MAC) or sum3(SMALL) != 31
        return 1
    # Assignment's source.
    let m: [6]u8 = ALL_NODES_MAC
    var v: [6]u8 = [0, 0, 0, 0, 0, 0]
    v = ALL_NODES_MAC
    if not mac_eq(v, m) or m[0] != 0x33
        return 2
    let s: [3]i64 = SMALL
    if s[0] != 7 or s[1] != 11 or s[2] != 13
        return 3
    # Comparison's operand.
    if s[2] != SMALL[2] or m[5] != ALL_NODES_MAC[5]
        return 4
    # Struct literal field.
    let f: Frame = Frame { dst: ALL_NODES_MAC, tag: 9 }
    if not mac_eq(f.dst, ALL_NODES_MAC) or f.tag != 9
        return 5
    # The result is a copy of read-only data.
    v[0] = 0
    if ALL_NODES_MAC[0] != 0x33
        return 6
    3
"""


def test_array_const_is_a_value_in_ritz0(tmp_path: Path) -> None:
    src = tmp_path / "unit.ritz"
    src.write_text(PROGRAM)
    ll = tmp_path / "unit.ll"
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    comp = run_ritz0([str(src), "-o", str(ll)], cwd=tmp_path, env=env, timeout=300)
    out = comp.stdout + comp.stderr
    assert comp.returncode == 0 and ll.exists(), (
        f"ritz0 refused an array const used as a value:\n{out[-2000:]}"
    )
    exe = tmp_path / "unit"
    link = fast_link.clang(
        ["clang", str(ll), "-o", str(exe), "-nostdlib"],
        cwd=tmp_path, capture_output=True, text=True,
    )
    assert link.returncode == 0, f"ritz0 emitted IR that would not link:\n{link.stderr[-2000:]}"
    rc = subprocess.run([str(exe)], capture_output=True, timeout=60).returncode
    assert rc == 3, f"array const read wrong data at run time (exit {rc}, want 3)"
