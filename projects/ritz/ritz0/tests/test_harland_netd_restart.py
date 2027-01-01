"""netd's exit or fault, and the netd that takes the NIC next (harland
docs/RING2_NET.md "Drivers inside netd (D9)", "Frame seat" and "Service
binary and respawn", docs/RING1_DRIVER.md "Driver death").

Under D9 netd is the NIC's driver too: its exit or fault quiesces the NIC
first (driver_quiesce: MSI-X masked, virtio status 0 read back, its DMA out
of the domain, NetInfo NoDev), then invalidates the address snapshot
(NetAddr is NoDev), retires every shm object it held (each app exchange
gets DRIVER_GONE, which wakes it), and unregisters it. The kernel starts no
other. svcd does, on its restart policy, and DeviceAssign gives that netd
the NIC only if every quiesce left it fit (reset read back, no quarantined
run): a new IRQ-owner record with the MSI-X entries unmasked, the MMIO
windows, a new link page and a new address page as ATTACH.

The behaviour is tools/test_netd_crash_boot.sh's, and on every NIC kind
tools/test_msix_boot.sh's shell boots'. These checks pin the order and the
guards those runs can't observe.
"""

import re
from pathlib import Path

import pytest

from harland_proc_modules import bsp_exit

RITZ0_DIR = Path(__file__).resolve().parents[1]
HARLAND = RITZ0_DIR.parent.parent / "harland"
KERNEL_SRC = HARLAND / "kernel" / "src"
RING1 = KERNEL_SRC / "net" / "ring1.ritz"
NET_RT = KERNEL_SRC / "syscall" / "runtime" / "net.ritz"
PROCESS = KERNEL_SRC / "syscall" / "runtime" / "process.ritz"
PROC_TABLE = KERNEL_SRC / "proc" / "table.ritz"
DRIVER_RT = KERNEL_SRC / "syscall" / "runtime" / "driver.ritz"
DEVICE_RT = KERNEL_SRC / "syscall" / "runtime" / "device.ritz"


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
def test_a_death_invalidates_then_unregisters_the_service_and_its_frame_object():
    body = _fn_body(_code(NET_RT), "net_service_exited")
    _in_order(body, "addr_generation = LINK_SEQ_UNPUBLISHED", "net_addr_object = 0", "net_service = 0")
    # The dead service is not the frame object's consumer: no LINK
    # post reaches its pid.
    assert "net_frame_consumer == pid as u64" in body and "net_frame_register(0, 0)" in body


@pytest.mark.unit
def test_exit_resets_the_nic_then_retires_then_frees_it_for_the_next_owner():
    """The NIC is quiet before anything of netd is freed; apps see
    PEER_CLOSE (cap_retire_held_shm) and NetAddr is NoDev; the device is
    without an owner, so DeviceAssign may give it away, only once the dead
    netd's DMA runs are out of its domain; its frames are freed after that."""
    _in_order(bsp_exit(), "driver_quiesce(", "cap_retire_held_shm(", "cap_table_free_pid(", "net_service_exited(",
              "drv_dma_process_end(", "device_owner_exited(me.pid)", "vmm_load_kernel_pml4()",
              "space_release(slot)", "proc_exit_begin(")
    # It has left the space before the free: a switch back to it meanwhile
    # loads the kernel's page table, not the one being freed.
    _in_order(_fn_body(_code(PROCESS), "space_release"), "proc_leave_space(slot)", "space_free(slot, pml4)")


@pytest.mark.unit
def test_the_kernel_starts_no_netd_after_the_boot_one():
    """One restart policy, svcd's: /bin/netd is spawned at step 2 alone, and
    an exit spawns nothing."""
    spawns = [p for p in KERNEL_SRC.rglob("*.ritz") if '"/bin/netd"' in _code(p)]
    assert spawns == [RING1]
    assert _code(RING1).count('"/bin/netd"') == _fn_body(_code(RING1), "ring1_spawn_netd").count('"/bin/netd"')
    for body in (_fn_body(_code(PROCESS), "sys_exit_impl"), bsp_exit(), _fn_body(_code(PROCESS), "netd_died")):
        assert "spawn" not in body


@pytest.mark.unit
def test_a_kernel_spawn_takes_no_stdio_from_the_running_process():
    """A kernel spawn runs as whichever process is current, so it must not
    hand the child that process's fds 0-2. kernel_plan, every kernel spawn's,
    has no map; spawn_child_begin hands over stdio only for Some(map). The child's slot goes
    along: a served stdio file is shared onto the child's own exchange."""
    src = _code(PROCESS)
    plan = _fn_body(src, "kernel_plan")
    assert "stdio: None, caps: spawn_caps_empty()" in plan and "job: ChildJob.Inherited" in plan
    for name in ("process_spawn_program", "process_spawn_program_on", "process_spawn_program_held"):
        body = _fn_body(src, name)
        assert "let plan: ChildPlan = kernel_plan(" in body and "spawn_process(path, @args, @plan)" in body, name
    image = " ".join(_fn_body(src, "spawn_image").split())
    assert re.search(r"spawn_child_begin\(.*\bgift_stdio\(gift\), spawn_caps_empty\(\), ChildJob\.Inherited\)", image), image
    # A boot test's image may get an end the test names, and nothing else does.
    assert "ImageGift.Nothing" in _fn_body(src, "process_spawn_image")
    assert "spawn_stdio_inherit()" not in _fn_body(src, "gift_stdio")
    begin = _fn_body(_code(PROCESS), "spawn_child_begin")
    assert "stdio: Option<SpawnStdio>" in begin
    _in_order(begin, "match stdio", "Some(map)", "fs_process_give_stdio(child_pid, slot, map)")


@pytest.mark.unit
def test_kernel_spawned_netd_leaves_no_zombie():
    """Nobody waits for the kernel's netd: its exit frees its slot."""
    assert "proc_detach(" in _fn_body(_code(RING1), "ring1_spawn_netd")
    body = _fn_body(_code(PROC_TABLE), "proc_detach")
    assert "detach_locked(p)" in body
    detach = _fn_body(_code(PROC_TABLE), "detach_locked")
    assert "detached = true" in detach and "parent = -1" in detach
    finish = _fn_body(_code(PROC_TABLE), "proc_exit_finish")
    _in_order(finish, "let waited_for: bool = not p.detached", "else\n        set_state(slot, PROC_FREE)")


# netd's loop publishes, logs the lease, then parks: a window that waits for
# the configured publish and the park (netd_leased) opens after the line.
NETD = HARLAND / "system" / "src" / "netd.ritz"


@pytest.mark.unit
def test_netd_logs_its_lease_after_the_publish_and_before_it_parks():
    # Every pass's publish is after_pass, which both the park and a
    # poll pass run before they wait.
    after = _fn_body(_code(NETD), "after_pass")
    _in_order(after, "net_publish_async(g_addr)", "log_address(svc)")
    park = _fn_body(_code(NETD), "park")
    _in_order(park, "svc.service()", "after_pass(svc)", "wait_and_take(")
    _in_order(_fn_body(_code(NETD), "wait_and_take"), "wait_once(")


@pytest.mark.unit
def test_the_address_snapshot_remembers_its_publisher():
    publish = _fn_body(_code(NET_RT), "net_publish_for")
    _in_order(publish, "addr_publish_page(page)", "addr_publisher = pid")
    exited = _fn_body(_code(NET_RT), "net_service_exited")
    _in_order(exited, "disable_interrupts()", "addr_generation = LINK_SEQ_UNPUBLISHED",
              "addr_publisher = 0", "enable_interrupts()")
    by = _fn_body(_code(NET_RT), "net_addr_configured_by")
    assert "addr_publisher == pid" in by and "net_addr_configured()" in by


# D9: what a new owner's grant, the handoff and netd's drain must call, in
# order, and must not. One row per function: (why, file, fn or None for the
# whole file, calls in order, calls absent).
D9_RESTART_ROWS = (
    ("a new owner: the old one gone, then the NIC's fitness, then its MSI-X entries unmasked "
     "and the grants",
     DEVICE_RT, "device_assign",
     ("devices.plan(i, pid, mode)", "Unfit => Err(AssignError.Unfit)", "evict(i, owner, pid)",
      "Fresh => take_fresh(i, pid)"),
     ("process_spawn", "net_frame_replace")),
    ("a new owner: isolated still or trusted (#7327), its MSI-X entries unmasked, then the grants",
     DEVICE_RT, "take_fresh",
     ("is_fit_for_dma(@devices.rows[i].hw)", "Err(AssignError.Unfit)",
      "drv_device_unmask(devices.rows[i].object_id)", "net_device_take(i, pid)"), ()),
    ("fitness is sticky: a quiesce that did not read status 0 back clears it",
     DRIVER_RT, "driver_quiesce", ("quiesce_device(", "devices.quiesced(i, clean)"), ()),
    ("a device is fit only with its reset read back and no run on dma_quarantine",
     DRIVER_RT, "quiesce_device", ("irq_quiet(dev.hw.irq)", "reset_ok and quarantined == 0"), ()),
    ("DeviceAssign asks the device record", DRIVER_RT, "drv_device_fit", ("devices.rows[i].fit",), ()),
    ("a new owner unmasks what the quiesce masked", DRIVER_RT, "drv_device_unmask", ("msix_unmask_entries(",), ()),
    ("the address page is granted, not mapped", NET_RT, "net_service_page",
     ("shm_create(1)", "CAP_RIGHT_PUBLISH"), ("shm_map(",)),
    ("a fresh ServiceBoot for each netd", NET_RT, "net_service_boot",
     ("seat_rx_read = 0", "seat_tx_write = 0"), ()),
    ("its handle is netd's first ATTACH", NET_RT, "net_service_attach_page",
     ("disable_interrupts()", "waitset_inbox_post(", "EVENT_ATTACH", "enable_interrupts()"), ()),
    ("the page is made, written and registered before it is attached", RING1, "netd_service_page",
     ("net_service_page(", "net_service_boot(", "net_service_handed(", "net_addr_register(",
      "net_service_attach_page("), ()),
    ("no install path is left", NET_RT, None, (), ("net_service_install",)),
    ("the handoff spawns nothing", RING1, "net_seat_handoff",
     ("netd_service_page(pid, @none)", "net_service_take(", "net_handoff_arm(", "ring_seat_handoff(",
      "seat -> netd pid ", "net_handoff_done()"),
     ("process_spawn_program",)),
    ("the handoff is the frame object's last use: netd drains it through its stack and drops it",
     HARLAND / "system" / "src" / "netd.ritz", "take_over",
     ("net_publish(g_addr)", "seat_hand_over(", "cap_revoke(g_seat.handle)", "svc.set_link("), ()),
)


@pytest.mark.unit
def test_d9_new_owner_handoff_and_drain_rows():
    for why, path, fn, ordered, absent in D9_RESTART_ROWS:
        body = _code(path) if fn is None else _fn_body(_code(path), fn)
        try:
            _in_order(body, *ordered)
        except AssertionError as e:
            raise AssertionError(f"{fn}: {why}: {e}") from None
        for a in absent:
            assert a not in body, f"{fn}: {why}: {a!r} present"
