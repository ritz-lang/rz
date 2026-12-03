"""AGAST #5545: a `*T` deref of a call or method loads T, not i64.

Sema leaves `*(f())` — a deref of a call or method returning `*T` —
unannotated, and `emit_unary_deref` took its i64 default.  On a
`Span<f32>` the IR was `load i64`, so storing the value into an f32 slot
was clang's error:

    '%.N' defined with type 'i64' but expected 'float'

which is what DOOM's textured raster tripped (the `*(buf.depth.get_ptr(i))`
read).  The emitter now resolves the callee's return pointee through
`ptr_root_pointee`.  These tests compile the minimal program with both
ritz1 binaries and require a `load float` plus a clang-accepted module.

The suite lives in ritz1/tools because it drives the built compiler, which
`make ritz1-tools-unit` builds first (as it does for test_debug_info.py).
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parent
RITZ = TOOLS.parents[1]
COMPILERS = (
    RITZ / "ritz1" / "build" / "ritz1_bootstrap",
    RITZ / "ritz1" / "build" / "ritz1",
)

# A generic `get_ptr` over an f32 span: the method-call deref that loaded i64.
SOURCE = """import ritzlib.span { Span, span_from_ptr }

pub fn main() -> i32
    var data: [2]f32 = [1.5, 2.5]
    let s: Span<f32> = span_from_ptr((@&data[0]) as *f32, 2)
    let v: f32 = *(s.get_ptr(0))
    if v > 0.0 then 0 else 1
"""


def compiler_names() -> list[str]:
    return [p.name for p in COMPILERS]


def compile_ir(compiler: Path, tmp_path: Path) -> Path:
    if not compiler.exists():
        pytest.fail(f"no {compiler.name} at {compiler}; "
                    f"run `make -C {RITZ} ritz1-bootstrap`")
    src = tmp_path / "deref_call.ritz"
    src.write_text(SOURCE)
    ll = tmp_path / f"{compiler.name}.ll"
    env = {"RITZ_PATH": str(RITZ), "PATH": "/usr/bin:/bin"}
    r = subprocess.run([str(compiler), str(src), "-o", str(ll)],
                       capture_output=True, text=True, timeout=120, env=env)
    assert r.returncode == 0, r.stderr
    return ll


@pytest.mark.parametrize("compiler", COMPILERS, ids=compiler_names())
def test_deref_of_a_generic_pointer_getter_loads_float(compiler: Path,
                                                       tmp_path: Path):
    ir = compile_ir(compiler, tmp_path).read_text()
    assert "call ptr @Span$f32_get_ptr" in ir, "the getter must stay a pointer"
    assert "load float, ptr" in ir, (
        "the Span<f32> deref must load float; an i64 load stores an i64 "
        "into an f32 slot, which clang rejects")


@pytest.mark.parametrize("compiler", COMPILERS, ids=compiler_names())
def test_clang_accepts_the_deref_module(compiler: Path, tmp_path: Path):
    ll = compile_ir(compiler, tmp_path)
    obj = tmp_path / (ll.stem + ".o")
    r = subprocess.run(
        ["clang", "-c", "--target=x86_64-unknown-linux-gnu", "-O0",
         str(ll), "-o", str(obj)],
        capture_output=True, text=True, timeout=120,
    )
    assert r.returncode == 0, r.stderr
