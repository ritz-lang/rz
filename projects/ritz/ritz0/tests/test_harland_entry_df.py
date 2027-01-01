"""Every interrupt and exception entry of the kernel clears RFLAGS.DF and AC.

The CPU leaves DF as the interrupted code had it, and ring 3 may set it. The
kernel's compiled code copies and fills with `rep movsq` and `rep stos`, which
write downward over other memory while DF is set. So each stub in
isr_stubs.s must run `cld` before its first call, whichever common path it
takes there. AC opens user pages to ring 0 (CR4.SMAP), so each stub runs
`clac` there too. SYSCALL clears both through SFMASK instead.
"""

import re
import subprocess
from pathlib import Path

import pytest

KERNEL = Path(__file__).resolve().parents[4] / "projects" / "harland" / "kernel"
STUB = re.compile(r"(?:isr|irq)_stub_\w+")


@pytest.fixture(scope="module")
def code(tmp_path_factory) -> dict[str, list[str]]:
    """Each symbol of the assembled isr_stubs.s, and its instructions."""
    tmp = tmp_path_factory.mktemp("isr")
    subprocess.run(["as", "-o", str(tmp / "isr.o"), str(KERNEL / "isr_stubs.s")], check=True)
    subprocess.run(["ld", "--unresolved-symbols=ignore-all", "-e", "0", "-o", str(tmp / "isr"), str(tmp / "isr.o")],
                   check=True)
    dis = subprocess.run(["objdump", "-d", "--no-show-raw-insn", str(tmp / "isr")],
                         capture_output=True, text=True, check=True).stdout
    out: dict[str, list[str]] = {}
    for body in dis.split("\n\n"):
        m = re.search(r"^[0-9a-f]+ <(.+)>:$", body, re.M)
        if m:
            out[m.group(1)] = [" ".join(line.split("\t")[1].split())
                               for line in body[m.end():].splitlines() if "\t" in line]
    return out


def before_first_call(code: dict[str, list[str]], stub: str) -> list[str]:
    """`stub`'s instructions up to its first call, through its jump to a common path."""
    ran: list[str] = []
    for insn in code[stub]:
        if insn.startswith("call"):
            return ran
        tail = re.fullmatch(r"jmp [0-9a-f]+ <(\w+)>", insn)
        if tail and tail.group(1) in code:
            return ran + before_first_call(code, tail.group(1))
        ran.append(insn)
    raise AssertionError(f"{stub} calls nothing")


@pytest.mark.integration
def test_every_stub_clears_df_and_ac_before_it_calls(code):
    stubs = [name for name in code if STUB.fullmatch(name)]
    assert len(stubs) == 83
    assert [s for s in stubs if "cld" not in before_first_call(code, s)] == []
    assert [s for s in stubs if "clac" not in before_first_call(code, s)] == []


@pytest.mark.unit
def test_syscall_entry_masks_the_direction_flag():
    asm = (KERNEL / "syscall_entry.s").read_text()
    init = asm[asm.index("\nsyscall_msr_init:"):asm.index(".size syscall_msr_init")]
    assert re.search(r"movl \$MSR_SFMASK, %ecx\s+movl \$\([^)]*RFLAGS_DF[^)]*\), %eax", init)
