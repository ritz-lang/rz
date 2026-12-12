"""The Harland kernel image holds no AVX instruction (AGAST #6326).

The kernel runs with AVX off (CR4.OSXSAVE/XCR0 are set per process, not for
the kernel's own code), and any host it is built on must produce the same
image. A bare-metal `-none-elf` target once compiled with `-march=native`;
at -O1 LLVM then wrote `vxorps`/`vmovups %ymm0` into vm_alloc and the kernel
took #UD at boot. rz now gives such targets the fixed Harland baseline
(`-march=x86-64-v2 -mno-avx`); this test reads the built image and fails on
any `%ymm` operand or VEX-encoded `v*` mnemonic.

Needs `build/debug/harland.elf` (`./rz build harland`); skipped without it.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ELF = Path(__file__).resolve().parents[3] / "harland" / "build" / "debug" / "harland.elf"

# `v`-prefixed mnemonics that are VMX/SVM or segment checks, not VEX.
NOT_VEX = re.compile(
    r"(vmread|vmwrite|vmlaunch|vmresume|vmptrld|vmptrst|vmclear|vmxon|vmxoff"
    r"|vmcall|vmfunc|vmrun|vmload|vmsave|vmmcall|verr|verw)[bwlq]?"
)


def _avx_lines(disassembly: str) -> list[str]:
    hits = []
    for line in disassembly.splitlines():
        if "%ymm" in line or "%zmm" in line:
            hits.append(line)
            continue
        m = re.match(r"\s*[0-9a-f]+:\s+(?:rex[.A-Z]*\s+)?(v[a-z0-9]+)\b", line)
        if m and not NOT_VEX.fullmatch(m.group(1)):
            hits.append(line)
    return hits


@pytest.mark.unit
def test_the_guard_flags_vex_and_spares_vmx():
    assert _avx_lines("  ffff:\tvxorps %xmm0,%xmm0,%xmm0")
    assert _avx_lines("  ffff:\tvmovups %ymm0,0x30(%r13)")
    assert _avx_lines("  ffff:\tvmulps %xmm1,%xmm0,%xmm0")
    assert not _avx_lines("  ffff:\tvmread %rax,%rcx")
    assert not _avx_lines("  ffff:\tvmrun  %rax")
    assert not _avx_lines("  ffff:\tvmwriteq\t%rdx, %rax")
    assert not _avx_lines("  ffff:\tmovups %xmm0,0x30(%r13)")


@pytest.mark.integration
@pytest.mark.skipif(not ELF.exists(), reason="harland.elf not built")
def test_kernel_image_has_no_avx_instruction():
    tool = shutil.which("llvm-objdump") or shutil.which("objdump")
    if tool is None:
        pytest.skip("no objdump")
    out = subprocess.run(
        [tool, "-d", "--no-show-raw-insn", str(ELF)],
        capture_output=True, text=True, check=True,
    ).stdout
    hits = _avx_lines(out)
    assert not hits, "AVX in the kernel image:\n" + "\n".join(hits[:10])
