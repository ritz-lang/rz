#!/usr/bin/env python3
"""float .floor()/.ceil()/.round() must not require libm (AGAST #1321).

Ritz links no libc. `llvm.floor.f32` & friends lower to `floorf`/`ceilf`/
`roundf` *libcalls* on baseline x86-64 (no SSE4.1 assumed), so angelo's
rasterizer died at link with `undefined reference to floorf` — the first
corpus user of these methods (zero prior usage; the intrinsic path had
never survived to a link).

The emitter lowers them, and `.trunc()`, inline: an i64 round trip below
2^52, a pass-through above, and `llvm.copysign` for the sign
(LANGUAGE_SPEC §7.11). `.abs()` stays on `llvm.fabs`. fabs and copysign
lower to bit masks, never a libcall.
"""

import subprocess
import sys

import pytest

from ritz0_inproc import run_ritz0

# Every test compiles with ritz0 (AGAST #1805).
pytestmark = pytest.mark.integration


def _compile(tmp_path, source):
    src = tmp_path / "unit.ritz"
    src.write_text(source)
    return run_ritz0(
        [str(src),
         "-o", str(tmp_path / "unit.ll"), "--no-runtime"],
    )


FLOAT_METHODS = """\
fn main() -> i32
    let a: f32 = 2.5
    let b: f64 = -2.5
    let r = a.floor() + a.ceil() + a.round() + a.trunc()
    let s = b.floor() + b.ceil() + b.round() + b.trunc()
    let t = b.abs()
    if r > 0.0 and s < 0.0 and t > 0.0
        0
    else
        1
"""


def test_floor_ceil_round_emit_no_intrinsic_libcalls(tmp_path):
    result = _compile(tmp_path, FLOAT_METHODS)
    assert result.returncode == 0, (
        f"float method fixture failed to compile:\n{result.stderr}"
    )
    ll = (tmp_path / "unit.ll").read_text()
    for bad in ("llvm.floor", "llvm.ceil", "llvm.round", "llvm.trunc"):
        assert bad not in ll, (
            f"{bad} intrinsic still emitted — lowers to a libm libcall "
            "on baseline x86-64 and ritz links no libc"
        )
    # fabs is fine: it lowers to an and-mask, not a libcall.
    verify = subprocess.run(
        [sys.executable, "-c",
         "import sys; import llvmlite.binding as llvm; "
         "llvm.parse_assembly(open(sys.argv[1]).read())",
         str(tmp_path / "unit.ll")],
        capture_output=True, text=True)
    assert verify.returncode == 0, f"invalid IR: {verify.stderr}"
