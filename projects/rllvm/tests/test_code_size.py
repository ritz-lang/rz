"""Code size: rllvm's -O0 must stay within 1.5x clang -O0's (../razm/DESIGN.md
"Optimization bar").

AGAST #5055: harland's kernel boots on rllvm objects only once their code is
close enough to clang -O0's in instruction count, because the native TCG boot
spent 1.55x clang's guest ticks when every SSA value lived in a stack slot
(`sha256_transform_soft` was 3.6x clang's instruction count). The lowerer now
assigns each value a register for its whole live range (`src/lower.ritz`),
folds ritz1's constant-arithmetic idiom, gives an insertvalue chain read only
field by field no bytes at all, fuses an `icmp` used only by a branch into a
compare-and-branch, compares a constant right operand as an immediate, and
emits a stack-protector canary only where clang's `sspstrong` does (an array
or dynamic alloca, not a struct).

The frozen kernel fixtures are the regression: both modules are held to
1.5x clang -O0's instruction count, the ticket's bar. They were 2.7x before
the allocator and 1.8-1.9x after the first pass. Padding between functions is
not counted: clang pads with `nopl`, rllvm with `nop`, and neither is code.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

import corpus as c
from conftest import run

FIXTURES = Path(__file__).resolve().parent / "fixtures"
KERNEL_FLAGS = c.PROFILE_FLAGS["kernel"]
PADDING = {"nop", "nopl", "nopw", "int3"}
BOUND = 1.5


def instructions(obj: Path) -> dict[str, int]:
    """Each function's instruction count, padding excluded."""
    dis = subprocess.run(["objdump", "-d", "--no-show-raw-insn", str(obj)],
                         capture_output=True, text=True, check=True).stdout
    out: dict[str, int] = {}
    for body in dis.split("\n\n"):
        m = re.search(r"^[0-9a-f]+ <(.+)>:$", body, re.M)
        if not m:
            continue
        n = 0
        for line in body[m.end():].splitlines():
            ins = re.match(r"^\s+[0-9a-f]+:\t(\S+)", line)
            if ins and ins.group(1) not in PADDING:
                n += 1
        out[m.group(1)] = n
    return out


def compile_with(tool: str, src: Path, obj: Path) -> Path:
    p = run([tool, *KERNEL_FLAGS, str(src), "-o", str(obj)])
    assert p.returncode == 0, p.stderr
    return obj


@pytest.mark.parametrize("module", ["kernel_klog", "kernel_fmt"])
def test_kernel_code_size_within_ticket_bar(rllvm_bin, tmp_path, module):
    src = FIXTURES / f"{module}.ll"
    ours = instructions(compile_with(rllvm_bin, src, tmp_path / "r.o"))
    oracle = instructions(compile_with("clang", src, tmp_path / "c.o"))
    total, oracle_total = sum(ours.values()), sum(oracle.values())
    assert total <= BOUND * oracle_total, (
        f"{module}: {total} instructions against clang -O0's {oracle_total} "
        f"({total / oracle_total:.2f}x, bar {BOUND}x)")
