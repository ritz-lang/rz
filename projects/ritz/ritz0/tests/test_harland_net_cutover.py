"""The virtio-net cutover: a CPL-3 process owns the NIC's queues on every
boot that translates DMA (AGAST #4735, #4875; RING1_DRIVER.md sections 8-9
and PR 8, RING2_NET.md "Drivers inside netd (D9)", ring plan T29).

D7: the boot picks the owner, not a marker file. A boot with a virtio-net
and a translated DMA domain probes the NIC in the kernel (isolation, MSI-X
at the BSP, the windows recorded; no virtqueue, no DRIVER_OK), makes pid 1
(process_create_init), spawns /bin/netd (D9: the driver is a library in
it) on pid 1's kernel stack, yields to it until it parks with generation 2
published, and starts the scheduler once, all before postinit_diagnostics
and run_init. netdev_init then skips virtio_net_init; net_stack_init finds
the ring through the link snapshot. An untranslated boot keeps
virtio_net_init and spawns nothing.

The behaviour is tools/test_msix_boot.sh's vtd run (its verdicts are
host-tested in projects/ritz/tools/test_ci_msix_boot.py). These checks pin
the order and the guards that run can't observe.
"""

import re
from pathlib import Path

import pytest

RITZ0_DIR = Path(__file__).resolve().parents[1]
HARLAND = RITZ0_DIR.parent.parent / "harland"
KERNEL_SRC = HARLAND / "kernel" / "src"
MAIN = KERNEL_SRC / "main.ritz"
RING1 = KERNEL_SRC / "net" / "ring1.ritz"
STACK = KERNEL_SRC / "net" / "stack.ritz"
NETDEV = KERNEL_SRC / "drivers" / "netdev.ritz"
VNET = KERNEL_SRC / "drivers" / "virtio" / "net.ritz"
NIC = KERNEL_SRC / "drivers" / "nic.ritz"
PROCESS = KERNEL_SRC / "syscall" / "runtime" / "process.ritz"
POSTINIT = KERNEL_SRC / "postinit.ritz"
NVME = KERNEL_SRC / "drivers" / "nvme" / "nvme.ritz"
TABLE = KERNEL_SRC / "proc" / "table.ritz"
ERRNO = KERNEL_SRC / "syscall" / "errno.ritz"
DRIVER = KERNEL_SRC / "syscall" / "runtime" / "driver.ritz"
GRANTS = KERNEL_SRC / "syscall" / "runtime" / "device_grants.ritz"
RING = KERNEL_SRC / "net" / "ring.ritz"


def _code(path):
    return "\n".join(l.split("#", 1)[0].rstrip() for l in path.read_text().splitlines())


def _fn_body(src, name):
    m = re.search(rf"^(?:pub )?fn {name}\(.*?(?=^[^\s)])", src + "\nEND", re.M | re.S)
    assert m, f"no fn {name}"
    return m.group(0)


def _in_order(body, *needles):
    at = -1
    for n in needles:
        i = body.find(n, at + 1)
        assert i > at, f"{n!r} missing or out of order"
        at = i


@pytest.mark.unit
def test_netdev_init_leaves_a_ring1_nic_alone():
    """virtio_net_init runs only when the probe did not find the NIC on a
    translating boot: one owner per boot, never both."""
    body = _fn_body(_code(NETDEV), "netdev_init")
    guard = body.index("if not virtio_net_ring1_boot()")
    assert guard < body.index("virtio_net_init()")
    assert body.count("virtio_net_init()") == 1
    # ENA is still probed either way
    assert "ena_init()" in body


@pytest.mark.unit
def test_the_ring1_boot_is_chosen_by_translation_not_a_marker():
    probe = _fn_body(_code(VNET), "virtio_net_ring1_probe")
    assert "dma_translation_on()" in probe
    assert "net-selftest" not in probe and "boot_option" not in probe
    # it is the ring-1 boot from the moment the NIC is found on it
    assert probe.index("virtio_net_ring1 = true") < probe.index("vio_init_device_isolated(")


@pytest.mark.unit
def test_the_probe_arms_nothing_the_driver_owns():
    """The kernel isolates the NIC and programs MSI-X; it allocates no queue
    for the device and never sets DRIVER_OK (section 8, last paragraph)."""
    probe = _fn_body(_code(VNET), "virtio_net_ring1_probe")
    prepare = _fn_body(_code(VNET), "virtio_net_prepare")
    trust = _fn_body(_code(VNET), "virtio_net_trust")
    for body in (probe, prepare, trust):
        for forbidden in ("vio_device_ready(", "virtio_net_start_queue(", "virtq_add_buf(", "nic_pool_new("):
            assert forbidden not in body, forbidden
    prep = probe.index("virtio_net_prepare(pci_dev, vdev, mode)")
    assert prep < probe.index("nic_msix_bsp(pci_dev, @virtio_net_msix,")
    # legacy-only devices are not claimed
    assert probe.index("VIO_TRANSPORT_MMIO") < prep
    # Isolated where a unit translates; trusted where none does,
    # its reset read back before bus master.
    iso = prepare.index("virtio_net_isolate(")
    assert prepare.index("Isolated =>") < iso < prepare.index("net_ring1_allowed()") < prepare.index("Trusted =>")
    assert prepare.index("Trusted =>") < prepare.index("virtio_net_trust(")
    assert trust.index("virtio_net_reset_done(vdev)") < trust.index("pci_enable_bus_master(pci_dev)")

    # MSI-X is refused unless every entry is routed to the BSP:
    # drivers/nic.ritz, every ring NIC's.
    msix = _fn_body(_code(NIC), "device_msix_bsp")
    assert "let bsp: u32 = lapic_id()" in msix
    assert "msix_set_entry_to(info, e, vector, bsp) != 0 or msix_entry_dest(info, e) != bsp" in msix
    assert "return None" in msix and "return 0" not in msix


@pytest.mark.unit
def test_net_stack_init_prefers_a_netdevice_then_the_published_ring():
    body = _fn_body(_code(STACK), "net_stack_init")
    dev = body.index("match netdev_init()")
    ring = body.index("if ring_driver_published()")
    assert dev < ring < body.index('"[net] No network devices found!')
    dev_branch = body[dev:ring]
    assert "Some(dev) =>\n            host_start(Nic.Device(dev))" in dev_branch
    ring_branch = body[ring:]
    assert "host_start(Nic.Ring)" in ring_branch and "Nic.Device" not in ring_branch
    assert ring_branch.index("return true") < ring_branch.rindex("false")


@pytest.mark.unit
def test_kernel_main_runs_steps_1_to_4_before_the_diagnostics_and_init():
    main = _fn_body(_code(MAIN), "kernel_main")
    assert main.index("boot_process_tests(") < main.index("devices_boot(kernel_tail, nic_words(boot_flags))")
    assert "postinit_diagnostics(" not in main and "run_init()" not in main
    tail = _fn_body(_code(MAIN), "kernel_tail")
    assert tail.index("net_ring1_spawn(boot_option(HARLAND_BOOT_FLAG_NETD_SPIN))") < tail.index("postinit_diagnostics(") < tail.index("run_init()")


@pytest.mark.unit
def test_boot_runs_the_tail_on_pid_1s_stack_only_when_prepare_made_pid_1():
    """Step 1, then the tail on pid 1's kernel stack: the driver's page
    table lacks the boot stack. Without pid 1 the tail runs where it is."""
    body = _fn_body(_code(RING1), "net_ring1_boot")
    prep = body.index("net_ring1_prepare(words)")
    switch = body.index("kstack_call(tail as u64, kstack_top(proc_current_slot()))")
    assert prep < switch < body.index("        tail()")


@pytest.mark.unit
def test_run_init_keeps_an_existing_pid_1_and_the_driver():
    """No table reset (it would free the driver's slot) and no second
    sched_start when pid 1 already exists."""
    body = _fn_body(_code(MAIN), "run_init")
    assert body.index("process_enter_init()") < body.index("jump_to_userspace(")
    assert "proc_table_reset" not in body and "sched_start" not in body
    create = " ".join(_fn_body(_code(PROCESS), "process_create_init").split())
    guard = "if proc_current() != 0 as *Proc return"
    assert create.index(guard) < create.index("proc_table_reset()")
    start = " ".join(_fn_body(_code(KERNEL_SRC / "proc" / "sched.ritz"), "sched_start").split())
    assert start.index("if sched_running[cpu] return") < start.index("lapic_timer_start(")


@pytest.mark.unit
def test_prepare_makes_pid_1_only_after_the_probe_hands_the_nic_over():
    body = _fn_body(_code(RING1), "net_ring1_prepare")
    assert body.index("match ring_nic_probe(words)") < body.index("process_create_init()")
    assert "virtio_net_ring1_probe(trust_ok)" in _fn_body(_code(RING1), "ring_nic_probe")
    assert "None => return false" in body
    assert "sched_start" not in body


@pytest.mark.unit
def test_spawn_grants_before_netd_runs_and_starts_the_scheduler_once():
    """D9 (#4875): step 2 spawns /bin/netd, the NIC's driver and the stack
    in one process, with the device grants and the frame object."""
    body = _fn_body(_code(RING1), "net_ring1_spawn")
    assert "sched_is_running()" in body.split("\n", 2)[1]     # a second call does nothing
    netd = _fn_body(_code(RING1), "ring1_spawn_netd")
    # Held, granted, then started on its home; the first park is a
    # deadline (test_harland_netd_ap.py).
    spawn = netd.index('process_spawn_program_held("/bin/netd")')
    detach = netd.index("proc_detach(pid)")
    grant = netd.index("ring1_grant_to(i, pid, true, Home.Pinned(home))")
    start = netd.index("match process_start_on(pid, home)")
    yields = netd.index("while not net_ring1_parked(pid) and not deadline_passed(deadline)\n        sched_yield()")
    assert spawn < detach < netd.index("devices.own(i, pid)") < grant < start < yields
    assert "sched_start(" not in netd
    # Step 4 once, after steps 2-3 whatever they did: pid 1 exists, so
    # run_init starts no scheduler of its own (a boot with no
    # /bin/netd ran init with no tick).
    assert body.index("ring1_spawn_netd(nic)") < body.index("sched_start(proc_current_slot())") < body.rindex("None => return")
    assert body.count("sched_start(") == 1
    assert "/bin/netd pid " in body and "parked: generation 2 published" in body


@pytest.mark.unit
def test_the_link_page_is_netds_first_mapping_and_holds_the_record():
    """The link page maps first (DRV_RING_BASE, where netd finds DriverBoot),
    then the frame object only when the seat goes with the spawn; the record
    is written on the link page, the page every spawn of netd gets."""
    body = _fn_body(_code(RING1), "ring1_grant_to")
    _in_order(body, "CAP_RIGHT_PUBLISH", "device_boot_page(pid, rights)", "link.va != DRV_RING_BASE",
              "net_link_register(link.object_id)", "device_boot(g, @link)", "if with_seat",
              "ring_seat_open(pid)", "device_handles(pid, devices.rows[i].object_id, g, @&boot)",
              "device_boot_write(i, @link, @boot)")
    grants = _code(GRANTS)
    _in_order(_fn_body(grants, "device_boot_page"), "shm_create(1)", "CAP_TYPE_SHM", "shm_map(pid as u32")
    # A later owner's record names no frame object: only `with_seat` sets it.
    record = _fn_body(grants, "device_boot")
    assert "magic: DRIVER_BOOT_MAGIC" in record and "frame" not in record
    handles = _fn_body(grants, "device_handles")
    _in_order(handles, "CAP_TYPE_IRQ", "device_windows(")
    _in_order(_fn_body(grants, "device_windows"), "i >= DRIVER_BOOT_WINDOWS", "CAP_TYPE_MMIO")
    assert "driver_boot_at(phys_to_virt(shm_page(page.object_id, 0)))" in _fn_body(grants, "device_boot_write")


@pytest.mark.unit
def test_no_kernel_path_spawns_the_driver_binary():
    """D9: /bin/virtio-net is gone from the kernel, the system package and
    the image's package list."""
    for path in KERNEL_SRC.rglob("*.ritz"):
        assert '"/bin/virtio-net"' not in path.read_text(), path
    assert '"virtio-net"' not in (HARLAND / "system" / "ritz.toml").read_text()
    assert not (HARLAND / "system" / "src" / "virtio_net.ritz").exists()


# D9, one row per function: (why, file, fn, calls in order, calls
# absent).
D9_CUTOVER_ROWS = (
    ("netd's protocol timers ride on DrvIrqWait, which reads WaitRequest.deadline as ShmWait does",
     DRIVER, "drv_irq_wait",
     ("deadline_after_us(device_wait_ms(out.deadline_ms) * US_PER_MS)",),
     ("deadline_after_us(DEVICE_WAIT_MS",)),
    ("the deadline is capped at DEVICE_WAIT_MS", DRIVER, "device_wait_ms",
     ("if requested > DEVICE_WAIT_MS\n        return DEVICE_WAIT_MS",), ()),
    ("after the handoff netd revokes the frame object: NetPublish posts no LINK to anyone "
     "(RING2_NET.md \"Drivers inside netd (D9)\", Unchanged)",
     RING, "ring_seat_handoff", ("seat_close()", "net_frame_register(0, 0)"), ("net_frame_register(object_id",)),
)


@pytest.mark.unit
def test_d9_wait_deadline_and_handoff_rows():
    for why, path, fn, ordered, absent in D9_CUTOVER_ROWS:
        body = _fn_body(_code(path), fn)
        try:
            _in_order(body, *ordered)
        except AssertionError as e:
            raise AssertionError(f"{fn}: {why}: {e}") from None
        for a in absent:
            assert a not in body, f"{fn}: {why}: {a!r} present"


@pytest.mark.unit
def test_the_device_object_is_bound_to_the_domain_and_recorded_for_quiesce():
    """And a device whose windows were not all bound leaves no row to assign."""
    body = _fn_body(_code(DRIVER), "drv_device_record")
    _in_order(body, "irq_object_register(obj, g.vector)", "irq_object_bind_domain(obj, g.dom)",
              "devices.add(obj, g.sid(), class, g)", "vio_window_bind_device(g.window_ids[i], obj)",
              "devices.remove(obj)")
    prepare = _fn_body(_code(RING1), "net_ring1_prepare")
    _in_order(prepare, "ring1_record(g)", "process_create_init()")


@pytest.mark.unit
def test_a_kernel_spawned_program_inherits_no_capabilities():
    for fn, start in (("process_spawn_program", "true"), ("process_spawn_program_held", "false")):
        body = " ".join(_fn_body(_code(PROCESS), fn).split())
        assert (f"let plan: ChildPlan = kernel_plan(PROC_BSP_CPU, {start}) "
                "errno_result(spawn_process(path, @args, @plan))") in body, fn
    plan = " ".join(_fn_body(_code(PROCESS), "kernel_plan").split())
    assert "kind: ChildCaps.Kernel, stdio: None, caps: spawn_caps_empty(), job: ChildJob.Inherited" in plan, plan
    assert ("spawn_child_begin(parent_pid, plan.kind, plan.stdio, plan.caps, plan.job)"
            in _fn_body(_code(PROCESS), "spawn_built"))
    # sys_spawn's children still inherit (with an empty seed list)
    blocking = " ".join(_fn_body(_code(PROCESS), "spawn_and_block").split())
    assert ("kind: ChildCaps.Inherit, stdio: Some(spawn_stdio_inherit()), caps: spawn_caps_empty(), "
            "job: ChildJob.In(job)") in blocking, blocking


@pytest.mark.unit
def test_the_tx_burst_yields_to_the_driver_after_each_group():
    body = _fn_body(_code(POSTINIT), "network_tx_burst")
    group = body.index("sent = sent + group_sent")
    after = body[group:]
    assert after.index("if ring\n            sched_yield()") < after.index("while net_ping_reply_count()")
    # on the ring a poll waits for a frame (the driver runs); no fixed delay
    assert "if ring\n                burst_poll(true)\n            else\n                net_poll()\n                delay_us(50)" in after
    assert body.index("if ring\n        enable_interrupts()") < group
    assert "net_wait_rx(deadline_after_us(NET_BURST_WAIT_US))" in _fn_body(_code(POSTINIT), "burst_poll")


@pytest.mark.unit
def test_the_ring_owner_logs_its_parks_not_rx_halts():
    body = _fn_body(_code(POSTINIT), "network_dhcp_ping")
    ring = body.index("if net_on_ring()")
    assert ring < body.index("drv_irq_wait_park_count()") < body.index("else if virtio_net_msix_enabled()")
    assert "match net_ring1_vector()\n                Some(v) => klog_dec(msix_vector_count(v))" in body
    # The line names the NIC's kind.
    assert body.count("klog(net_ring1_nic_name())") == 2


@pytest.mark.unit
def test_the_nvme_idle_probe_never_parks():
    """With pid 1 made before the diagnostics, a parking wait would idle in
    sched_block, not in the hlt the probe counts."""
    body = _fn_body(_code(NVME), "nvme_irq_idle_probe")
    assert "irq_wait_vector(vec, msix_vector_count(vec), NVME_IRQ_WATCHDOG_TICKS, 1, false, @halts)" in body


@pytest.mark.unit
def test_the_driver_is_one_of_five_hundred_and_twelve_procs():
    assert re.search(r"^pub const MAX_PROCS: i32 = 512$", TABLE.read_text(), re.M)


@pytest.mark.unit
def test_errno_result_takes_only_a_positive_code_for_a_value():
    """A pid is above zero: 0, or a code no Errno names, is Errno.Inval,
    never Ok, so a failed spawn cannot be taken for pid 0 (REVIEW.md A5)."""
    body = _fn_body(_code(ERRNO), "errno_result")
    assert body.index("if raw > 0\n        return Ok(raw as u64)") < body.index("match Errno.from(raw)")
    assert "None => Err(Errno.Inval)" in body
