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
WINDOWS = KERNEL_SRC / "net" / "netd_windows.ritz"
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
              "ring1_grant_to(", "ring1_aim(devices.rows[i].hw, home)", "process_start_on(pid, ")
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
    _in_order(body, "deadline_after_us(NETD_FIRST_PARK_US)", "net_ring1_parked(pid)",
              "deadline_passed(", "sched_yield()")
    body = _fn_body(_code(RING1), "ring1_grant_to")
    assert "boot.cpu = home.cpu() as u32" in body
    # A netd on the CPU the kernel keeps for the NIC polls there; one on a
    # CPU it shares with other processes never polls.
    assert "Pinned(cpu) => netd_poll_us(cpu as u32, ring1_spin)" in body
    assert "Shared(_) => 0" in body
    src = _code(PROCESS)
    held = " ".join(_fn_body(src, "process_spawn_program_held").split())
    assert "spawn_stdio_inherit()" not in held
    assert "kernel_plan(PROC_BSP_CPU, false)" in held, held
    plan = _fn_body(src, "kernel_plan")
    assert "stdio: None, caps: spawn_caps_empty()" in plan and "start: start" in plan, plan
    start = _fn_body(src, "process_start_on")
    _in_order(start, "proc_set_home(", "proc_start(")
    spawn = _fn_body(src, "spawn_built")
    _in_order(spawn, "if plan.start", "proc_set_home(slot, service_home(plan.placement, child_pid, home))",
              "proc_start(slot)")
    body = _fn_body(_code(NIC), "nic_msix_aim")
    _in_order(body, "msix_set_entry_to(", "msix_entry_dest(")
    # An e1000e on plain MSI has one message: re-aimed at netd's
    # home through its IRTE, MSI off meanwhile, the destination read back.
    _in_order(aim, "DeviceIrq.Msix(_, _) => nic_msix_aim(g.msix, g.vector, apic)",
              "DeviceIrq.Msi(m) => nic_msi_aim(m, apic)")
    _in_order(_fn_body(_code(NIC), "nic_msi_aim"), "msi_retarget(m, apic)", "msi_dest(on) == apic")
    _in_order(_fn_body(_code(MSIX), "msi_retarget"), "m.irte == MSIX_NO_IRTE", "irq_route_dest(want)",
              "msi_off(m)", "ir_set(m.irte, m.vector, want, false, pci_dev_sid(m.dev))", "msi_on(m)")


@pytest.mark.unit
def test_the_busy_bsp_window_runs_after_the_handoff_with_interrupts_off():
    # The BSP spins with IF=0: no
    # kick, no forwarded syscall and no BSP-aimed interrupt is served, so only
    # an echo path that never touches the BSP answers.
    tail = _fn_body(_code(MAIN), "kernel_tail")
    _in_order(tail, "net_seat_handoff()", "net_netd_windows(netd_windows(boot_flags))", "run_init()")
    windows = _fn_body(_code(WINDOWS), "net_netd_windows")
    _in_order(windows, "net_busy_bsp_window(asked.busy)", "net_busy_taken_start(asked.busy)",
              "net_latency_netd_window(asked.latency)")
    assert 'busy_bsp("netd-busy", ' in _fn_body(_code(WINDOWS), "net_busy_bsp_window")
    body = _fn_body(_code(WINDOWS), "busy_bsp")
    _in_order(body, "latency_open(owner", "disable_interrupts()", "deadline_passed(",
              "enable_interrupts()", "latency_close(owner")
    assert "sched_yield()" not in body[body.index("disable_interrupts()"):body.index("enable_interrupts()")]


@pytest.mark.unit
def test_the_netd_that_takes_the_nic_over_keeps_its_pinned_cpu():
    # The CPU goes with the NIC: the kernel pins the NIC to its netd's home,
    # a marked service that may take the NIC is homed there, and the taker
    # on that CPU is granted the poll budget and the NIC's interrupt.
    spawn = _fn_body(_code(RING1), "ring1_spawn_netd")
    _in_order(spawn, "place_pinned(-1)", "place_pin_device(DevicePin {",
              'process_spawn_program_held("/bin/netd")')
    assert "place_reserve(" not in spawn
    take = _fn_body(_code(RING1), "ring1_take")
    _in_order(take, "devices.own(i, pid)", "taker_home(pid)", "ring1_grant_to(i, pid, false, home)",
              "ring1_aim(devices.rows[i].hw, home.cpu())", "net_service_take(")
    assert "Home.Shared" not in take
    home = _fn_body(_code(RING1), "taker_home")
    _in_order(home, "netd_cpu(pid)", "place_device_pin()", "pin.cpu == cpu", "Home.Pinned(cpu)")
    aim = _fn_body(_code(RING1), "ring1_aim")
    _in_order(aim, "if home == ring1_aimed", "return", "ring1_aimed = home")
    service = _fn_body(_code(PROCESS), "service_home")
    _in_order(service, "placement != Placement.Service", "place_device_pin()",
              "cap_device_covers(pid as u32, CAP_RIGHT_ASSIGN, pin.class, pin.sid)", "pin.cpu")
    start = _fn_body(_code(PROCESS), "sys_spawn_start_handler")
    assert "service_home(placement, rdi, spawn_home(false, placement))" in start
    # And the busy-BSP window opens again on that netd, from a BSP thread
    # that waits for it to be the leased, idle service.
    taken = _fn_body(_code(WINDOWS), "netd_taken")
    _in_order(taken, "pid != net_ring1_pid()", "net_addr_configured_by(pid as u32)", "netd_idle(pid)")
    main = _fn_body(_code(WINDOWS), "busy_taken_main")
    _in_order(main, "netd_taken()", 'busy_bsp("netd-busy-taken", pid, addr)')
    # The thread sleeps on its wait set, and a kernel thread has no pid: the
    # tick wakes it by its slot.
    tick = _fn_body(_code(KERNEL_SRC / "proc" / "waitset.ritz"), "waitset_tick")
    _in_order(tick, "if pid == 0", "proc_wake_kernel(slot, BLOCK_WAIT)", "proc_wake_pid(pid, TIMED_WAITS[i])")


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
    assert "sched_pick_again()" in _fn_body(sched, "sched_yield")
    body = _fn_body(sched, "sched_pick_again")
    _in_order(body, "disable_interrupts()", "mbox_has_work(cpu_index())", "mbox_drain()", "sched_pick(cpu_index())")
