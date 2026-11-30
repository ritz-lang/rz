"""Checked and overflowing integer ops lower to LLVM's intrinsics.

ritzlib.int_ops wraps the `__ritz_*_overflows` builtins (the flag of
`llvm.{s,u}{add,sub,mul}.with.overflow`) into `Option<T>` and `(T, bool)`.
The wrappers are Ritz, but the flag must come from the intrinsic, not from a
widened compare written in Ritz; this file pins that on every compiler, and
compiles the same code freestanding (no runtime, no syscalls) so a kernel can
use it.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

from ritz0_inproc import run_ritz0

RITZ_ROOT = Path(__file__).resolve().parents[2]
SELFHOSTED = RITZ_ROOT / "ritz1" / "build" / "ritz1_selfhosted"

pytestmark = pytest.mark.integration

# One generic exercise instantiates the three intrinsic-bearing wrappers for
# every integer type it is called with, so the IR must hold all 24 names.
SOURCE = """\
import ritzlib.int_ops {
    checked_add, checked_sub, checked_mul,
    overflowing_add, overflowing_sub, overflowing_mul,
}

fn exercise<T>(a: T, b: T) -> i64
    var n: i64 = 0
    match checked_add(a, b)
        Some(_) => n = n + 1
        None => pass
    match checked_sub(a, b)
        Some(_) => n = n + 1
        None => pass
    match checked_mul(a, b)
        Some(_) => n = n + 1
        None => pass
    let (_, o1) = overflowing_add(a, b)
    if o1
        n = n + 1
    let (_, o2) = overflowing_sub(a, b)
    if o2
        n = n + 1
    let (_, o3) = overflowing_mul(a, b)
    if o3
        n = n + 1
    n

fn all_types() -> i64
    var n: i64 = 0
    n = n + exercise(200 as u8, 100 as u8)
    n = n + exercise(60000 as u16, 10000 as u16)
    n = n + exercise(4000000000 as u32, 1000000000 as u32)
    n = n + exercise(18000000000000000000 as u64, 1000000000000000000 as u64)
    n = n + exercise(100 as i8, 100 as i8)
    n = n + exercise(30000 as i16, 30000 as i16)
    n = n + exercise(2000000000 as i32, 2000000000 as i32)
    n = n + exercise(9000000000000000000 as i64, 9000000000000000000 as i64)
    n

pub fn main() -> i32
    all_types() as i32
"""

INTRINSICS = [
    f"llvm.{sign}{op}.with.overflow.i{width}"
    for sign in ("u", "s")
    for op in ("add", "sub", "mul")
    for width in (8, 16, 32, 64)
]


def _missing(ir_text):
    return [name for name in INTRINSICS if name not in ir_text]


def _compile_ritz0(tmp_path, args):
    src = tmp_path / "unit.ritz"
    src.write_text(SOURCE)
    out = tmp_path / "unit.ll"
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    proc = run_ritz0([str(src), "-o", str(out), *args], env=env, timeout=300)
    assert proc.returncode == 0, f"ritz0 refused:\n{proc.stdout}\n{proc.stderr}"
    return out.read_text()


def test_ritz0_emits_with_overflow_at_every_width_and_sign(tmp_path):
    ir = _compile_ritz0(tmp_path, ["--no-runtime"])
    assert not _missing(ir), f"missing intrinsics: {_missing(ir)}"


def test_ritz0_freestanding_uses_no_syscall(tmp_path):
    """No runtime, no syscalls: the flag is inline IR, not a libcall."""
    ir = _compile_ritz0(tmp_path, ["--no-runtime"])
    assert not re.search(r"\b(sys_(write|read|exit)|call .*@write)\b", ir), (
        "a freestanding module reached a syscall"
    )


@pytest.mark.parametrize("compiler", ["ritz1", "ritz1_selfhosted"])
def test_every_compiler_emits_the_same_intrinsics(compiler, request, tmp_path):
    binary = (request.getfixturevalue("ritz1_bin") if compiler == "ritz1"
              else request.getfixturevalue("ritz1_selfhosted"))
    if compiler == "ritz1_selfhosted":
        assert binary == SELFHOSTED
        assert binary.exists(), f"{binary} missing; run `make -C ritz1 bootstrap`"
    work = tmp_path / compiler
    work.mkdir()
    src = work / "unit.ritz"
    src.write_text(SOURCE)
    out = work / "unit.ll"
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    proc = subprocess.run([str(binary), str(src), "-o", str(out)],
                          capture_output=True, text=True, timeout=300, env=env)
    assert proc.returncode == 0, (
        f"{compiler} refused:\n{proc.stdout}\n{proc.stderr}"
    )
    ir = out.read_text()
    assert not _missing(ir), f"{compiler} missing: {_missing(ir)}"
