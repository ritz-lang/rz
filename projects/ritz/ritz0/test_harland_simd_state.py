"""Harland saves and restores a process's SIMD state across every boundary
(AGAST #5617, FDE E4: before the kernel may use AES-NI for disk keys).

The model is a boundary save/restore: every entry from ring 1 or 3 to the
kernel saves the interrupted process's x87/SSE/AVX area, and every exit back
to it restores that area. The kernel may then use SSE between those points
(the AES-NI path does) without the user's registers being lost, and a
preempted process reads back what it left. Until this ticket Harland never
set CR4.OSFXSR/OSXMMEXCPT and kept no area at all, so a switched process read
another's XMM registers and AES-NI was unusable.

The runtime proof is the boot gate (`make -C projects/harland test`): two
stubs each leave a known XMM lane set from the pid, the kernel seeds each
process's YMM0 high half, both are preempted and resumed and read their lanes
back, a deliberate #BP poisons the live registers and the exit restores them,
and a FIPS-197 AES-256 vector runs through cryptosec's AES-NI path. These are
the structural checks.
"""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

RITZ0_DIR = Path(__file__).resolve().parent
RITZ = RITZ0_DIR.parent
HARLAND = RITZ0_DIR.parents[1] / "harland"
KERNEL = HARLAND / "kernel"
SRC = KERNEL / "src"

IO = SRC / "io.ritz"
SIMD = SRC / "arch" / "x86_64" / "simd.ritz"
XSAVE = SRC / "arch" / "x86_64" / "xsave_area.ritz"
PERCPU = SRC / "arch" / "x86_64" / "percpu.ritz"
EXCEPTIONS = SRC / "arch" / "x86_64" / "exceptions.ritz"
SCHED = SRC / "proc" / "sched.ritz"
PROCESS = SRC / "syscall" / "runtime" / "process.ritz"
MAIN = SRC / "main.ritz"
POSTINIT = SRC / "postinit.ritz"

ENTRY_S = KERNEL / "syscall_entry.s"
ISR_S = KERNEL / "isr_stubs.s"
SWITCH_S = KERNEL / "proc_switch.s"
STUB_S = KERNEL / "driver_stub.s"

TIER1 = HARLAND / "tools" / "test_tier1_boot.sh"
BUILD = RITZ / "build_pipeline.py"


def _code(path):
    if path.suffix == ".py":
        return path.read_text()
    return "\n".join(line.split("#", 1)[0].rstrip() for line in path.read_text().splitlines())


def _body(code, name):
    m = re.search(rf"^(?:pub\s+)?fn {name}\(.*?(?=^\S)", code + "\nEND", re.M | re.S)
    assert m, f"fn {name} not found"
    return m.group(0)


def _region(code, start, end):
    assert start in code, f"{start} not found"
    begin = code.index(start)
    return code[begin:code.index(end, begin)]


# --- the instructions and the CPU bits ---------------------------------------

def test_io_has_the_control_register_and_xsave_instructions():
    code = _code(IO)
    assert "movq %cr4, %rax" in _body(code, "read_cr4")
    assert "movq %rax, %cr4" in _body(code, "write_cr4")
    assert "xgetbv" in _body(code, "xgetbv")
    assert "xsetbv" in _body(code, "xsetbv")


def test_the_cpu_enables_osfxsr_osxmmexcpt_and_osxsave_before_xcr0():
    code = _code(SIMD)
    assert "pub const CR4_OSFXSR: u64 = 1 << 9" in code
    assert "pub const CR4_OSXMMEXCPT: u64 = 1 << 10" in code
    assert "pub const CR4_OSXSAVE: u64 = 1 << 18" in code
    init = _body(code, "simd_cpu_init")
    assert "read_cr4()" in init and "write_cr4(cr4)" in init
    # OSXSAVE must be in CR4 before XSETBV executes, or it is #GP.
    assert init.index("write_cr4(cr4)") < init.index("xsetbv(0, xcr0)")
    assert "XCR0_X87_SSE" in init and "avx_supported()" in init
    # AVX is offered only with the CPUID XSAVE/AVX bits and XCR0's AVX bit.
    assert "pub const XCR0_X87_SSE: u64 = 3" in code
    assert "pub const XCR0_AVX: u64 = 7" in code


def test_the_area_is_sized_from_cpuid_after_xcr0_is_set():
    init = _body(_code(SIMD), "simd_init")
    # CPUID.0DH.0:EBX reports the size for the current XCR0, so XCR0 has to
    # be set first; a query before it under-sizes the area.
    assert init.index("simd_cpu_init()") < init.index("cpuid(0xD, 0)")
    assert "xsave_area_stride(cpuid(0xD, 0).ebx)" in init
    assert "pmm_alloc_contig(pages)" in init
    assert "phys_to_virt(phys)" in init
    xsave = _code(XSAVE)
    assert "pub const XSAVE_ALIGN: u64 = 64" in xsave
    assert "pub const XSAVE_HEADER_BYTES: u64 = 64" in xsave


def test_save_and_restore_use_xsave_when_it_is_available():
    code = _code(SIMD)
    # A process's slot and a vCPU's page are both a SimdArea: its save and
    # restore methods hold the instructions.
    area = _region(code, "impl SimdArea", "pub fn simd_trap_arm")
    save = _region(area, "pub fn save(", "pub fn restore(")
    restore = area[area.index("pub fn restore("):]
    for body, yes, fallback in ((save, "xsave64", "fxsave64"),
                                (restore, "xrstor64", "fxrstor64")):
        assert yes in body and fallback in body, body
    for name, method in (("simd_save_current", ".save()"),
                         ("simd_restore_current", ".restore()")):
        body = _body(code, name)
        assert "proc_current_slot()" in body
        assert "simd_slot_area(slot)" + method in body, body
    assert "pub fn simd_reset_slot" in code and "xsave_area_init(" in code


# --- every entry and exit ----------------------------------------------------

def test_exceptions_and_irqs_save_a_user_frame_and_restore_it_on_the_way_out():
    code = _code(ISR_S)
    for start, end, handler in (
        ("isr_common:", "\n.global irq_common", "call exception_handler"),
        ("irq_common:", "\n.macro ISR_NOERR num", "call irq_handler"),
    ):
        common = _region(code, start, end)
        assert common.index("call simd_save_current") < common.index(handler), start
        assert common.index("call simd_restore_current") > common.index("call reap_if_marked"), start
        assert common.index("call simd_restore_current") < common.index("popq %r15"), start
        # Both are for a frame from ring 1/3 only: a kernel-mode trap must
        # not overwrite the saved user's area with kernel state.
        assert re.search(r"testq \$3, 144\(%rsp\)\n\s+jz \w+\n\s+call simd_save_current", common), start
        assert common.count("testq $3, 144(%rsp)") == 2, start


def test_a_paranoid_nmi_saves_only_when_the_gs_was_the_users():
    body = _region(_code(ISR_S), ".macro PARANOID_BODY num", ".endm")
    assert body.index("call simd_save_current") < body.index("call cpu_event_handler")
    assert body.index("call simd_restore_current") > body.index("call cpu_event_handler")
    # %ebx (callee-saved through cpu_event_handler) is 1 only when the NMI
    # found the user's GS; saving otherwise would clobber the saved area.
    assert re.search(r"testl %ebx, %ebx\n\s+jz \w+\n\s+call simd_save_current", body)
    assert re.search(r"testl %ebx, %ebx\n\s+jz \w+\n\s+call simd_restore_current", body)


def test_syscalls_save_at_entry_and_restore_before_returning():
    entry = _region(_code(ENTRY_S), "syscall_entry:", "\n.size syscall_entry")
    assert entry.index("pushq %r15") < entry.index("call simd_save_current") < entry.index("\n    sti")
    assert entry.index("call reap_if_marked") < entry.index("call simd_restore_current")
    assert entry.index("call simd_restore_current") < entry.index("popq %r15")


def test_jumps_to_user_restore_after_the_iret_frame_is_built():
    code = _code(ENTRY_S)
    jump = _region(code, "jump_to_userspace:", "\n.size jump_to_userspace,")
    assert jump.index("pushq %rdi") < jump.index("call simd_restore_current")
    assert jump.index("call simd_restore_current") < jump.index("swapgs")
    wj = _region(code, "jump_to_userspace_with_args:", "\n.size jump_to_userspace_with_args,")
    # argc/argv ride in callee-saved registers across the restore call.
    assert "movq %rdx, %r12" in wj and "movq %rcx, %r13" in wj
    assert wj.index("call simd_restore_current") < wj.index("movq %r12, %rdi")
    assert wj.index("call simd_restore_current") < wj.index("xorq %r12")


def test_a_new_processes_first_entry_restores_its_initial_area():
    first = _region(_code(SWITCH_S), "proc_first_entry:", "\n.size proc_first_entry,")
    assert first.index("call reap_if_marked") < first.index("call simd_restore_current")
    assert first.index("call simd_restore_current") < first.index("popq %r15")


def test_fresh_processes_start_from_the_architectural_init_state():
    assert "simd_reset_slot(ctx.stack)" in _body(_code(SCHED), "sched_prepare_user")
    # init has no sched_prepare_user frame: run_init jumps straight to it.
    create = _body(_code(PROCESS), "process_create_init")
    assert "simd_reset_slot(proc_current_slot())" in create


def test_every_cpu_enables_simd_and_the_bsp_allocates_the_areas():
    assert "simd_cpu_init()" in _body(_code(PERCPU), "cpu_bringup")
    main = _code(MAIN)
    assert main.index("init_virtual_memory(boot_info_addr)") < main.index("simd_init()")
    assert main.index("simd_init()") < main.index("init_smp(boot_info_addr)")


# --- traps -------------------------------------------------------------------

def test_a_user_breakpoint_is_resumed_and_the_poisoned_registers_restored():
    handler = _body(_code(EXCEPTIONS), "exception_handler")
    assert "simd_trap_catch((*frame).vector, (*frame).cs)" in handler
    assert handler.index("simd_trap_catch") < handler.index("process_kill_current")
    code = _code(SIMD)
    for name in ("simd_trap_arm", "simd_trap_disarm", "simd_trap_catch"):
        assert f"pub fn {name}" in code
    # The handler writes values the stub cannot have left there.
    assert "pxor %xmm0, %xmm0" in code and "pcmpeqd %xmm1, %xmm1" in code


def test_the_kernel_seeds_and_reads_back_a_process_ymm_lane():
    code = _code(SIMD)
    for name in ("simd_seed_ymm", "simd_slot_word"):
        assert f"pub fn {name}" in code
    assert "g_simd_avx" in _body(code, "simd_seed_ymm")
    xsave = _code(XSAVE)
    for line in ("pub const XMM0_OFF: u64 = 160",
                 "pub const YMM0_HI_OFF: u64 = 576",
                 "pub const XSTATE_BV_OFF: u64 = FXSAVE_BYTES",
                 "pub const XSTATE_BV_YMM: u64 = 4"):
        assert line in xsave, line
    seed = _body(xsave, "xsave_seed_ymm")
    assert "YMM0_HI_OFF + YMM0_HI_BYTES" in seed      # an area without AVX room is left alone
    assert "XSTATE_BV_YMM" in seed
    post = _code(POSTINIT)
    assert "simd_area_matches(slot" in post
    assert "simd_avx_enabled()" in post
    assert "simd_seed_slot(first_slot" in post and "simd_seed_slot(second_slot" in post


# --- the boot gate -----------------------------------------------------------

def test_the_boot_gate_preempts_and_traps_a_simd_user_and_runs_aes_ni():
    post = _code(POSTINIT)
    assert 'boot_test_result("simd-preempt"' in post
    assert 'boot_test_result("simd-trap"' in post
    assert 'boot_test_result("aes-ni"' in post
    assert "DRIVER_STUB_SIMD_SPIN: u64 = 50" in post
    assert "DRIVER_STUB_SIMD_TRAP: u64 = 51" in post
    assert "aes256_encrypt_block_ni" in post and "cpu_has_aes_ni()" in post
    # FIPS-197 AES-256: key 00..1f, plaintext 00112233445566778899aabbccddeeff
    # encrypts to 8ea2b7ca516745bfeafc49904b496089.
    assert "0x8E, 0xA2, 0xB7, 0xCA, 0x51, 0x67, 0x45, 0xBF" in post
    assert "0xEA, 0xFC, 0x49, 0x90, 0x4B, 0x49, 0x60, 0x89" in post
    # The kernel's own SIMD use runs with interrupts disabled (simd.ritz).
    aes = _body(post, "aes_ni_self_test")
    assert aes.index("interrupts_enabled()") < aes.index("aes256_encrypt_block_ni")
    assert aes.index("disable_interrupts()") < aes.index("aes256_encrypt_block_ni")
    assert aes.index("aes256_encrypt_block_ni") < aes.index("enable_interrupts()")

    stub = _code(STUB_S)
    assert ".equ DRIVER_STUB_SIMD_SPIN, 50" in stub
    assert ".equ DRIVER_STUB_SIMD_TRAP, 51" in stub
    # razm assembles this file, so the stub stays inside its text dialect:
    # a 64-bit lane is set and read with movq, and the trap is int3. SSE/VEX
    # mnemonics are encoder-only and would fail the build.
    assert "movq %r8, %xmm0" in stub and "movq %xmm0, %rax" in stub
    assert "int3" in stub
    for outside in ("vinsertf128", "vextractf128", "punpcklqdq", "imulq"):
        assert outside not in stub, outside
    # The dialect admits %xmm as an operand of mov, the scalar square roots
    # and the kernel's poison pair (pxor, pcmpeqd), and of nothing else.
    parse = _code(HARLAND.parent / "razm" / "src" / "parse.ritz")
    assert "reg_from_encoder_name(name)" in parse
    assert 'base.eq("mov") or vector_of(base).is_some()' in parse
    assert "is not an operand of" in parse

    tier1 = TIER1.read_text()
    m = re.search(r"^BOOT_TESTS=\"([^\"]*)\"", tier1, re.M)
    assert m, "BOOT_TESTS"
    names = m.group(1).split()
    for name in ("simd-preempt", "simd-trap", "aes-ni"):
        assert name in names, name


def test_harland_compiles_aes_ni_in_but_keeps_generated_avx_out():
    build = _code(BUILD)
    assert 'clang_flags.append("-maes")' in build
    assert 'clang_flags.append("-mno-avx")' in build
    raw = BUILD.read_text()
    # The old comment said the kernel never sets OSXSAVE/XCR0; it does now.
    assert "never sets CR4.OSXSAVE" not in raw
    assert "XCR0" in raw
