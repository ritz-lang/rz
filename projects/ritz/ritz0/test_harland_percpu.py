"""Harland's per-CPU syscall stacks and the two-CPU boot proof (AGAST #4192).

Follow-up from #1877/#3629. Until this ticket syscall_entry.s kept one set of
user-frame globals (user_rsp_save, syscall_user_*), one kernel-stack pointer
(kstack_current_top) and one TSS (gdt.ritz tss, rsp0 + IST1-5 stacks). That
is safe only while the APs never leave the kernel: the BSP alone takes SYSCALL.
After this ticket the APs do enter ring 3 (for the self-test) and then idle in
the kernel with interrupts on, ready for #4220's AP-call IPIs.

This ticket makes the syscall machinery per CPU and proves it:

  * arch/x86_64/percpu.ritz gives every CPU a per-CPU area (syscall_entry.s
    percpu_areas, reached through GS with swapgs at entry/exit), four
    guard-paged kernel stacks in the kernel half (syscall, IST1-5), a TSS
    with those stacks, an IDT and its own SYSCALL MSRs.
  * arch/x86_64/cpu_smp.ritz runs after ap_boot_all: every CPU enters a
    ring-3 stub and SYSCALLs, the handler barriers until all of them are
    inside, and the BSP then checks the recorded kernel stacks and per-CPU
    areas are distinct. tools/test_tier1_boot.sh requires its verdict, and
    `make test-smp` runs the acceptance boot at -smp 2.

The runtime checks are the QEMU boots; these are the structural ones.
"""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

RITZ0_DIR = Path(__file__).resolve().parent
HARLAND = RITZ0_DIR.parents[1] / "harland"
KERNEL = HARLAND / "kernel"
SRC = KERNEL / "src"
ENTRY_S = KERNEL / "syscall_entry.s"
ISR_S = KERNEL / "isr_stubs.s"
GDT = SRC / "arch" / "x86_64" / "gdt.ritz"
PERCPU = SRC / "arch" / "x86_64" / "percpu.ritz"
CPU_SMP = SRC / "arch" / "x86_64" / "cpu_smp.ritz"
SCHED = SRC / "proc" / "sched.ritz"
APIC = SRC / "arch" / "x86_64" / "apic.ritz"
STACK = SRC / "syscall" / "stack.ritz"
MAIN = SRC / "main.ritz"
NUMBERS = RITZ0_DIR.parent / "ritzlib" / "harland" / "abi.ritz"
ENTRY = SRC / "syscall" / "runtime" / "entry.ritz"
TIER1 = HARLAND / "tools" / "test_tier1_boot.sh"


def _code(path):
    return "\n".join(line.split("#", 1)[0].rstrip() for line in path.read_text().splitlines())


def _body(code, name):
    m = re.search(rf"^(?:pub\s+)?fn {name}\(.*?(?=^\S)", code + "\nEND", re.M | re.S)
    assert m, f"fn {name} not found"
    return m.group(0)


# --- the per-CPU area and GS convention -------------------------------------

def test_per_cpu_area_is_gs_addressed_and_big_enough_for_max_cpus():
    asm = _code(ENTRY_S)
    assert re.search(r"^\.set PERCPU_SLOTS, (\d+)", asm, re.M)
    slots = int(re.search(r"^\.set PERCPU_SLOTS, (\d+)", asm, re.M).group(1))
    max_cpus = int(re.search(r"^pub const MAX_CPUS: i32 = (\d+)$",
                             (SRC / "arch/x86_64/cpu_map.ritz").read_text(), re.M).group(1))
    assert slots == max_cpus, "one per-CPU area per CPU index"
    assert re.search(r"^percpu_areas:\n\s+\.space PERCPU_SIZE \* PERCPU_SLOTS", asm, re.M)
    for off in ("PC_SELF", "PC_CPU_INDEX", "PC_KSTACK_TOP", "PC_USER_RSP",
                "PC_USER_RIP", "PC_USER_RFLAGS", "PC_USER_RAX"):
        assert re.search(rf"^\.global {off}$\n\.set {off},", asm, re.M), off


def test_syscall_entry_swaps_gs_and_uses_this_cpus_frame():
    asm = _code(ENTRY_S)
    entry = asm[asm.index("\nsyscall_entry:"):asm.index(".size syscall_entry")]
    # swapgs first: in ring 3 GS is the user's, in the kernel this CPU's area.
    assert entry.index("swapgs") < entry.index("movq %rsp, %gs:PC_USER_RSP")
    assert "movq %gs:PC_KSTACK_TOP, %rsp" in entry
    assert "pushq %gs:PC_USER_RSP" in entry
    # And back to the user's GS for the return.
    assert entry.rindex("swapgs") > entry.index("popq %rsp") > entry.index("swapgs")
    # The single-CPU globals must be gone, not merely unused.
    for gone in ("user_rsp_save", "syscall_user_rip", "syscall_user_rsp",
                 "syscall_user_rflags", "syscall_user_rax", "kstack_current_top"):
        assert not re.search(rf"^{gone}:", asm, re.M), f"{gone} is back"


def test_ring3_entries_and_interrupts_keep_the_gs_convention():
    asm = _code(ENTRY_S)
    for fn in ("jump_to_userspace", "jump_to_userspace_with_args"):
        body = asm[asm.index(f"\n{fn}:"):]
        body = body[:body.index(".size")]
        assert body.rindex("swapgs") < body.index("iretq"), fn
    isr = _code(ISR_S)
    # Every stub enters the kernel GS state only for a ring-3 frame, and the
    # common exits restore it only when returning to ring 3.
    assert ".macro SWAPGS_IF_USER_AT cs_off" in isr
    assert isr.count("SWAPGS_IF_USER") >= 3 + 2, "prologue and both exits"
    # An exception with a CPU-pushed error code has CS at 16, not 8: testing
    # 8 would read RIP and leave GS on the user's during the handler.
    err = isr[isr.index(".macro ISR_ERR num"):isr.index(".endm", isr.index(".macro ISR_ERR num"))]
    assert "SWAPGS_IF_USER_ERR" in err and "testq $3, 16(%rsp)" in isr
    for macro in (".macro ISR_NOERR num", ".macro IRQ_STUB num irq"):
        body = isr[isr.index(macro):isr.index(".endm", isr.index(macro))]
        assert "SWAPGS_IF_USER\n" in body, macro
    timer = isr[isr.index("\nirq_stub_timer:"):]
    assert timer.index("SWAPGS_IF_USER") < timer.index("movq %gs:PC_KSTACK_TOP")


# --- per-CPU TSS and stacks --------------------------------------------------

def test_gdt_has_one_tss_descriptor_per_cpu():
    gdt = GDT.read_text()
    max_cpus = int(re.search(r"^pub const MAX_CPUS: i32 = (\d+)$",
                             (SRC / "arch/x86_64/cpu_map.ritz").read_text(), re.M).group(1))
    assert "const GDT_ENTRIES: i32 = GDT_TSS_FIRST + 2 * MAX_CPUS\n" in gdt, "a 16-byte TSS descriptor per CPU"
    first = int(re.search(r"^const GDT_TSS_FIRST: i32 = (\d+)$", gdt, re.M).group(1))
    assert (first + 2 * max_cpus) * 8 <= 65536, "the GDT limit is 16 bits"
    assert "var gdt: [GDT_ENTRIES]GdtEntry" in gdt
    assert "var tsses: [MAX_CPUS]Tss" in gdt
    assert "fn tss_selector(cpu_idx: i32) -> u16" in gdt
    init = _body(gdt, "gdt_init_cpu")
    assert "tss_fill(cpu_idx, rsp0, ist1, ist2, ist3, ist4, ist5)" in init
    assert "set_tss_entry(GDT_TSS_FIRST + cpu_idx * 2" in init
    assert "tss_load(tss_selector(cpu_idx))" in init


def test_each_cpu_brings_up_its_own_state_before_use():
    percpu = PERCPU.read_text()
    bring = _body(percpu, "cpu_bringup")
    order = ["cpu_stack_alloc(cpu_idx)", "gdt_init_cpu(cpu_idx, ktop,",
             "idt_load_current()", "syscall_msr_init()", "kstack_set_current(ktop)"]
    idx = [bring.index(s) for s in order]
    assert idx == sorted(idx), bring
    # GS first, on its own: cpu_index reads it, and a spin lock calls
    # cpu_index, so nothing before it may take one. require_index stops the
    # kernel if cpu_index then names another CPU.
    gs = _body(percpu, "cpu_gs_init")
    assert gs.index("wrmsr(GS_BASE_MSR, area)") < gs.index("require_index(cpu_idx)")
    require = _body(percpu, "require_index")
    assert "cpu_index()" in require and "unreachable(" in require, require
    assert "wrmsr(GS_BASE_MSR" not in bring, "GS is set once, before the bring-up"
    # The GDT load in cpu_bringup reloads %gs, and in 64-bit mode that sets
    # the GS base from the descriptor, 0: gdt_flush keeps it, or every CPU's
    # cpu_index reads linear address 8 and an AP takes itself for the BSP.
    asm = "\n".join(line.split("#", 1)[0].rstrip() for line in ISR_S.read_text().splitlines())
    flush = asm[asm.index("gdt_flush:"):asm.index(".gdt_reload_cs:")]
    load_gs = flush.index("movw %ax, %gs")
    save = re.search(r"movl\s+\$MSR_GS_BASE, %ecx\s*\n\s*rdmsr", flush)
    restore = re.search(r"movl\s+\$MSR_GS_BASE, %ecx\s*\n(?:\s*movl\s+%\w+, %e[ad]x\s*\n)*\s*wrmsr",
                        flush[load_gs:])
    assert save and save.start() < load_gs, "gdt_flush never reads the GS base before reloading %gs"
    assert restore, "gdt_flush never writes the GS base back after reloading %gs"
    assert bring.index("gdt_init_cpu(") < bring.index("require_index(cpu_idx)"), \
        "cpu_bringup never checks its index after the GDT load"
    for code, name, cpu in ((APIC.read_text(), "ap_entry", "my_index"),
                            (MAIN.read_text(), "init_smp", "BSP_CPU")):
        body = _body(code, name)
        first = body.index(f"cpu_gs_init({cpu})")
        assert first < body.index(f"cpu_bringup({cpu})"), name
        for reach in ("spin_lock(", "cpu_index(", "klog(", "klog_dec(", "pmm_"):
            assert reach not in body[:first], f"{name}: {reach} before its GS"
    # The stacks are mapped in the kernel half: every user PML4 shares it.
    assert "CPU_STACK_VA_BASE: u64 = 0xFFFF960000000000" in percpu
    alloc = _body(percpu, "cpu_stack_alloc")
    assert "vmm_unmap_kernel_page(phys)" in alloc and "vmm_map_page(stack_va" in alloc
    assert "SYSCALL_STACK_SENTINEL" in alloc


# --- the boot-time two-CPU proof ---------------------------------------------

def test_stub_syscalls_and_the_handler_barriers():
    smp = CPU_SMP.read_text()
    stub = _body(smp, "stub_syscall") + _body(smp, "smp_write_stub")
    assert "Syscall.Smp as u64" in stub
    assert "((nr >> 8) & 0xFF) as u8" in stub and "((nr >> 24) & 0xFF) as u8" in stub
    assert "Syscall.Smp as u8" not in stub
    assert "0x0F" in stub and "0x05" in stub
    handler = _body(smp, "sys_smp_test_handler")
    assert handler.index("smp_seen_top[cpu] = cpu_kstack_top()") < \
        handler.index("atomic_fetch_add(@smp_in_syscall as *u32, 1)")
    assert "while atomic_load(@smp_in_syscall as *u32) < smp_expected" in handler
    run = _body(smp, "smp_syscall_selftest")
    assert "cpu_map_started(cpu)" in run, "every started AP participates"
    assert run.index("atomic_store(@smp_go as *u32, 1)") < \
        run.index("smp_test_enter_user(SMP_CODE_VA, bsp_stack)"), \
        "the BSP starts the APs before entering ring 3 itself"
    assert "distinct per-CPU stacks and frames" in run, "the boot tests' verdict string"
    assert "SMP_PHASE_DONE" in smp and "smp_test_resume_bsp()" in smp
    # The syscall is not a user ABI: outside the self-test the handler answers
    # ENOSYS (and idles an AP still finishing phase 2).
    assert "smp_bsp_inside == 0" in handler and "Errno.NoSys" in handler


def test_an_interrupt_that_woke_a_process_kicks_its_own_cpu_after_the_eoi():
    """A device's handler shares its stack with every other device's, so it
    cannot switch: once it has served and acknowledged the interrupt, it sends
    this CPU the kick whose safe point does."""
    exceptions = _code(SRC / "arch" / "x86_64" / "exceptions.ritz")
    handler = _body(exceptions, "irq_handler")
    order = [handler.index(s) for s in ("irq_serve(frame)", "(frame.cs & 3) != 0",
                                        "sched_user_irq_end()")]
    assert order == sorted(order), handler
    assert "lapic_eoi()" in _body(exceptions, "irq_serve")
    end = _body(_code(SCHED), "sched_user_irq_end")
    assert end.index("if proc_repick_asked(cpu)") < end.index("mbox_kick_self()")
    assert "sched_switch" not in end and "sched_yield" not in end


def test_a_cpu_that_blocks_or_returns_to_user_serves_its_mailbox():
    """A kick that lands in the kernel is spent there. A CPU that then ran a
    process with no system call in it would never answer, and whoever posted
    the request would wait for ever."""
    sched = _code(SCHED)
    block = _body(sched, "sched_block")
    assert "mbox_has_work(cpu) and sched_idle_made[cpu]" in block
    # The idle context drains: a CALL may park, and the caller is blocked.
    assert block.index("mbox_has_work(cpu)") < block.index("sched_switch_to(-1)") < block.index("sched_pick(cpu)")
    assert "mbox_drain" not in block
    end = _body(sched, "sched_user_irq_end")
    assert "proc_repick_asked(cpu) or mbox_has_work(cpu)" in end
    handler = _body(_code(SRC / "arch" / "x86_64" / "exceptions.ritz"), "exception_handler")
    assert handler.count("fault_served(frame)") == 3
    served = _body(_code(SRC / "arch" / "x86_64" / "exceptions.ritz"), "fault_served")
    assert "sched_user_irq_end()" in served and "from_process(frame.cs)" in served


def test_a_tick_takes_no_lock_for_a_process_nobody_profiles():
    """Every CPU ticks. One lock they all took there stopped a 96-CPU guest
    on 24 host CPUs: each hand-over waited for the next vCPU to be run."""
    sampler = _code(SRC / "prof" / "sampler.ritz")
    take = _body(sampler, "take_sample")
    assert take.index("pid != atomic_load(@g_prof_target)") < take.index("return") < take.index("spin_lock(")
    for name, value in (("prof_start", "target"), ("prof_stop", "0")):
        body = _body(sampler, name)
        store = body.index(f"atomic_store(@g_prof_target, {value})")
        assert body.index("spin_lock(") < store < body.index("spin_unlock(")


def test_finished_aps_stay_alive_for_the_ap_call_ipi():
    """#4220's AP-call IPI and CPU-local device interrupts need a live AP.

    The self-test must not halt an AP after phase 2, and its syscalls must run
    on a stack the idle/IRQ path can reuse: otherwise the AP is dead to the
    NVMe probe that #4220 runs through vector 240 after boot.
    """
    smp = CPU_SMP.read_text()
    assert "halt_loop" not in smp, "an AP that halts cannot answer an AP call"
    # The idle loop is the handshake (sync/idle.ritz): announce with
    # IF=0, re-check the mailbox and for a process, then drain it, run it
    # or sleep in sti;hlt. An AP runs it on its idle context,
    # the scheduler's (proc/sched.ritz), with its homed processes.
    assert "sched_ap_enter()" in _body(smp, "smp_ap_idle")
    sched = SCHED.read_text()
    enter = _body(sched, "sched_ap_enter")
    assert enter.index("disable_interrupts()") < enter.index("sched_make_idle(cpu)") < enter.index("sched_switch(")
    idle = _body(sched, "sched_idle_main")
    assert "while true" in idle
    # Poll unkicked (idle_take looks with idle_found), announce, recheck, then
    # sleep on a miss.
    order = [idle.index(s) for s in ("cpu_idle_poll()", "idle_take(cpu)", "cpu_idle_begin()",
                                     "idle_ready(cpu)", "cpu_idle_sleep()")]
    assert order == sorted(order), idle
    take = _body(sched, "idle_take")
    assert "idle_found(cpu)" in take
    # A guest is entered only once the sleep is announced: a poller is not kicked.
    assert "vm_runner_step" not in take and "vm_runner_waits(cpu)" in take
    assert "idle_found(cpu) or vm_runner_step(cpu)" in _body(sched, "idle_ready")
    ready = _body(sched, "idle_found")
    # The mailbox before the pick: a forwarded process is runnable before its
    # message is taken, so a CPU that always finds one would fill its ring.
    order = [ready.index(s) for s in ("mbox_has_work(cpu)", "cpu_idle_cancel()", "mbox_drain()",
                                      "sched_pick(cpu)", "sched_switch_to(next)")]
    assert order == sorted(order), ready
    run = _body(smp, "smp_ap_run")
    assert "kstack_set_current(cpu_stack_top(cpu_idx, CPU_IST1))" in run
    handler = _body(smp, "sys_smp_test_handler")
    # Both terminal AP paths (phase 2, and a late phase 2 after the BSP left)
    # idle, never return to ring 3 or halt.
    assert handler.count("smp_ap_idle()") == 2, handler
    assert run.index("kstack_set_current") < run.index("jump_to_userspace")


def test_the_verdict_is_wired_into_the_boot_suites():
    tier1 = TIER1.read_text()
    assert "smp_stacks()" in tier1
    for name in ("native", "grub", "grub-reboot"):
        assert f"smp_stacks {name} || rc=1" in tier1, name
    assert "[smp] syscall stacks OK: $SMP_NCPUS CPUs" in tier1
    makefile = (HARLAND / "Makefile").read_text()
    assert "test-smp:" in makefile
    assert "QEMU_SMP=2 ./tools/test_tier1_boot.sh native" in makefile


def test_smp_is_a_registered_syscall():
    assert re.search(r"^\s+Smp\s*=\s*0xF02\b", NUMBERS.read_text(), re.M)
    assert "syscall_register(Syscall.Smp, sys_smp_test_handler)" in ENTRY.read_text()
