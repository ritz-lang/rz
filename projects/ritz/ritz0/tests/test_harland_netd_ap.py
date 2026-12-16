"""netd pinned to a dedicated AP, polling the NIC (AGAST #4877, harland
docs/SMP_USER.md section 5, docs/RING2_NET.md "Polling on a dedicated
core").

The kernel spawns /bin/netd held (made, not started), grants it the NIC,
writes DriverBoot (its CPU and how long it polls), aims the NIC's MSI-X
entries at that CPU and only then starts it there, so netd never runs
before its link page exists, and its interrupt wakes it without a
cross-CPU IPI. With -smp 1 place_pinned answers the BSP and netd runs
exactly as before (poll_us 0: it parks after every pass).

The behaviour is tools/test_msix_boot.sh's vtd run (-smp 4: netd on cpu 3,
the busy-BSP echo window), host-tested in projects/ritz/tools/
test_ci_msix_boot.py. These checks pin the order and guards that run can't
observe.
"""

import re
from pathlib import Path

import pytest

RITZ0_DIR = Path(__file__).resolve().parents[1]
HARLAND = RITZ0_DIR.parent.parent / "harland"
KERNEL_SRC = HARLAND / "kernel" / "src"
MAIN = KERNEL_SRC / "main.ritz"
RING1 = KERNEL_SRC / "net" / "ring1.ritz"
PROCESS = KERNEL_SRC / "syscall" / "runtime" / "process.ritz"
NIC = KERNEL_SRC / "drivers" / "nic.ritz"
MSIX = KERNEL_SRC / "drivers" / "msix.ritz"
NETD = HARLAND / "system" / "src" / "netd.ritz"


def _code(path):
    return "\n".join(l.split("#", 1)[0].rstrip() for l in path.read_text().splitlines())


def _fn_body(src, name):
    m = re.search(rf"^(?:pub )?fn {name}(?:<[^>]*>)?\(.*?(?=^[^\s)])", src + "\nEND", re.M | re.S)
    assert m, f"no fn {name}"
    return m.group(0)


def _in_order(body, *needles):
    at = -1
    for n in needles:
        i = body.find(n, at + 1)
        assert i > at, f"{n!r} missing or out of order"
        at = i


@pytest.mark.unit
def test_netd_is_spawned_held_granted_aimed_then_started_on_its_home():
    # A pinned spawn starts the child at once on its AP (proc_start kicks it):
    # netd would fault reading DriverBoot before the grants. So it is spawned
    # held, granted, its MSI-X aimed at its home, then started.
    body = _fn_body(_code(RING1), "ring1_spawn_netd")
    _in_order(body, "place_pinned(", 'process_spawn_program_held("/bin/netd")',
              "ring1_grant_to(", "ring1_aim(g, home)", "process_start_on(pid, ")
    assert "process_spawn_program(" not in body
    aim = _fn_body(_code(RING1), "ring1_aim")
    _in_order(aim, "cpu_map_apic_id(home)", "nic_msix_aim(g.msix, g.vector, apic)")
    # A held child that is only marked never runs, so never exits: the failure
    # path marks it and starts it, and it exits on its way to user mode with
    # every grant.
    body = _fn_body(_code(RING1), "ring1_spawn_netd")
    fail = body[body.index("if not ring1_grant_to("):]
    _in_order(fail, "process_mark_exit(pid)", "process_start_on(pid, ")
    # netd on an AP runs beside pid 1: pid 1's yields return at once with
    # nothing else on the BSP, so a count of them is no wait at all.
    body = _fn_body(_code(RING1), "ring1_spawn_netd")
    assert "FIRST_PARK_YIELDS" not in body
    _in_order(body, "deadline_after_us(NETD_FIRST_PARK_US)", "ring1_parked(pid)",
              "deadline_passed(", "sched_yield()")
    body = _fn_body(_code(RING1), "net_netd_respawn")
    _in_order(body, 'process_spawn_program_held("/bin/netd")', "ring1_grant_to(",
              "netd_service_page(pid, @none)", "process_start_on(pid, ring1_home)")
    assert "process_spawn_program(" not in body
    body = _fn_body(_code(RING1), "ring1_grant_to")
    assert "boot.cpu = ring1_home as u32" in body
    # A netd the kernel pinned to the home polls there; one that took the
    # NIC with DeviceAssign runs on a shared CPU and never polls.
    assert "Home.Pinned => netd_poll_us(ring1_home as u32, ring1_spin)" in body
    assert "Home.Shared => 0" in body
    src = _code(PROCESS)
    held = _fn_body(src, "process_spawn_program_held")
    assert "spawn_stdio_inherit()" not in held
    assert re.search(
        r"spawn_process\(.*\bfalse, None(?:, spawn_caps_empty\(\), None)?\)", held), held
    start = _fn_body(src, "process_start_on")
    _in_order(start, "proc_set_home(", "proc_start(")
    spawn = _fn_body(src, "spawn_process")
    _in_order(spawn, "if start", "proc_set_home(slot, home)", "proc_start(slot)")
    body = _fn_body(_code(NIC), "nic_msix_aim")
    _in_order(body, "msix_set_entry_to(", "msix_entry_dest(")
    # An e1000e on plain MSI has one message: re-aimed at netd's
    # home through its IRTE, MSI off meanwhile, the destination read back.
    _in_order(aim, "NicIrq.Msix(_, _) => nic_msix_aim(g.msix, g.vector, apic)",
              "NicIrq.Msi(m) => nic_msi_aim(m, apic)")
    _in_order(_fn_body(_code(NIC), "nic_msi_aim"), "msi_retarget(m, apic)", "msi_dest(on) == apic")
    _in_order(_fn_body(_code(MSIX), "msi_retarget"), "m.irte == MSIX_NO_IRTE", "irq_route_dest(want)",
              "msi_off(m)", "ir_set(m.irte, m.vector, want, false, pci_dev_sid(m.dev))", "msi_on(m)")


@pytest.mark.unit
def test_the_busy_bsp_window_runs_before_the_restart_test_with_interrupts_off():
    # The restart test spends netd's restart budget and leaves the boot with
    # no netd, so the busy window comes first. The BSP spins with IF=0: no
    # kick, no forwarded syscall and no BSP-aimed interrupt is served, so only
    # an echo path that never touches the BSP answers.
    tail = _fn_body(_code(MAIN), "kernel_tail")
    _in_order(tail, "net_seat_handoff()", "net_busy_bsp_window(", "net_netd_restart_test(")
    body = _fn_body(_code(RING1), "net_busy_bsp_window")
    _in_order(body, 'latency_open("netd-busy"', "disable_interrupts()", "deadline_passed(",
              "enable_interrupts()", 'latency_close("netd-busy"')
    assert "sched_yield()" not in body[body.index("disable_interrupts()"):body.index("enable_interrupts()")]


@pytest.mark.unit
def test_netds_spin_makes_no_wait():
    # A poll's Spin arm posts the passes' app notifies (ShmNotify, SYS_LOCAL)
    # and pauses; only Check and Park wait.
    code = _code(NETD)
    body = _fn_body(code, "poll")
    spin = body[body.index("PollStep.Spin =>"):body.index("PollStep.Check =>")]
    assert "wait" not in spin
    assert "post_bits(" in spin and "cpu_relax()" in spin
    post = _fn_body(code, "post_bits")
    assert "shm_notify(" in post and "wait" not in post
    check = body[body.index("PollStep.Check =>"):body.index("PollStep.Park =>")]
    assert "wait_and_take(svc, 0)" in check


@pytest.mark.unit
def test_the_bsp_serves_and_returns_a_forwarded_netd_before_sched_start():
    # netd on its AP forwards its bring-up syscalls to the BSP before the
    # BSP's sched_start. A move that needed an idle context it did not have
    # was a no-op, so the return home never happened and netd stayed on the
    # BSP for good, its echo path with it (the busy-BSP window caught it).
    sched = _code(KERNEL_SRC / "proc" / "sched.ritz")
    body = _fn_body(sched, "sched_move")
    assert "sched_idle_made[cpu]" not in body
    _in_order(body, "if to != cpu and me >= 0", "sched_make_idle(cpu)", "sched_switch_to(-1)")
    # pid 1's kernel waits for netd yield; a FORWARD taken only at a block or
    # the idle loop would leave netd's forwarded syscalls unserved.
    sched = _code(KERNEL_SRC / "proc" / "sched.ritz")
    body = _fn_body(sched, "sched_yield")
    _in_order(body, "disable_interrupts()", "mbox_has_work(cpu_index())", "mbox_drain()", "proc_pick_next()")
