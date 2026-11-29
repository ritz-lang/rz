"""AGAST #5038: rllvm compiles what ritz0 emits for a freestanding target.

THE DEFECT

ritz0 writes LLVM IR through llvmlite, whose text is LLVM's typed-pointer
dialect: `%"struct.ritz_module_1.StrView"*`, function pointers as
`i64 (i64, i64)*`, quoted names, `llvm.dbg.declare(metadata ...)` in every
module with locals, a `switch` for `match`, `llvm.memset.p0i8.i64` for a
large zeroed local. rllvm took only ritz1's opaque-pointer IR, so every
ritz0 freestanding module (indium's userspace, rzsh, prism, harland/system:
~70 in one `make shell-image`) printed `compiled by clang` and fell back.

THE FIX

rllvm reads the dialect (projects/razm/DESIGN.md "LLVM IR subset"); its own
tests hold frozen ritz0 output (projects/rllvm/tests/corpus/ritz0/). This
pin is the live half: today's ritz0 compiles one program that reaches each
construct, the IR is checked to still contain them, and rllvm must compile
it with exit 0. A ritz0 emitter change that writes something rllvm refuses
fails here, not as a fallback notice in a build log.
"""

import subprocess
import sys
from pathlib import Path

import pytest
from ritz0_inproc import run_ritz0

RITZ_ROOT = Path(__file__).resolve().parents[2]
if str(RITZ_ROOT) not in sys.path:
    sys.path.insert(0, str(RITZ_ROOT))

import producers

# Spawns rllvm (producers.tool builds it when missing).
pytestmark = pytest.mark.integration

PROGRAM = """\
extern fn rt_tick(n: i64) -> i64

enum Shape
    Dot
    Line(i64)
    Box(i64, i64)

struct Ops
    apply: fn(i64, i64) -> i64

var g_name: StrView = "dialect"

fn mul(a: i64, b: i64) -> i64
    a * b

fn area(s: Shape) -> i64
    match s
        Dot => 0
        Line(n) => n
        Box(w, h) => w * h

pub fn main() -> i32
    var buf: [2048]u8 = [0; 2048]
    buf[3] = 7
    let ops = Ops { apply: mul }
    let total: i64 = ops.apply(area(Box(3, 4)), g_name.len) + buf[3] as i64
    rt_tick(total) as i32
"""

# What PROGRAM makes ritz0 write, each a construct rllvm refused before
# #5038. If ritz0 stops writing one, the program needs a new line for it,
# not a shorter list.
DIALECT = [
    '%"struct.',  # a typed pointer to a named struct
    "i64 (i64, i64)*",  # a typed function pointer
    '@"llvm.smul.with.overflow.i64"',  # a quoted intrinsic name
    'declare void @"llvm.dbg.declare"(metadata',
    "switch i",  # `match` on the tag
    '@"llvm.memset.p0i8.i64"',  # the zeroed [2048]u8
    "bitcast (",  # the string's address, retyped
    "getelementptr inbounds",
    "declare external",
]


def test_rllvm_compiles_ritz0_freestanding_ir(tmp_path):
    src = tmp_path / "dialect.ritz"
    src.write_text(PROGRAM)
    ll = tmp_path / "dialect.ll"
    r = run_ritz0(
        [src, "-o", ll, "--no-runtime", "--target", "x86_64-unknown-none"], cwd=tmp_path
    )
    assert r.returncode == 0, r.stderr
    ir = ll.read_text()
    assert [c for c in DIALECT if c not in ir] == []
    # The flags a small-PIC freestanding module is compiled with. Exit 2
    # (outside the subset) is the fallback this pins against.
    rllvm = producers.tool("rllvm")
    out = subprocess.run(
        [
            str(rllvm),
            "-c",
            "-ffreestanding",
            "-fno-builtin",
            "-fPIC",
            "--target=x86_64-unknown-none",
            str(ll),
            "-o",
            str(tmp_path / "d.o"),
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert out.returncode == 0, out.stderr
    assert (tmp_path / "d.o").stat().st_size > 0
