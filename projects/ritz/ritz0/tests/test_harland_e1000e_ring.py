"""The e1000e as netd's NIC: the kernel's probe, grant and quiesce, and
netd's one match on the kind (AGAST #4893; harland docs/E1000E.md "Shape:
one netd, chosen at boot", "Kernel side").

A translating boot hands /bin/netd one NIC: a virtio-net, else an e1000e
(8086:10d3, QEMU's 82574L; 8086:15a1, the X99's I218-V). The e1000e probe
turns bus master off, makes the NIC's private domain and only then sets bus
master, runs the fault probe, aims MSI-X entries 0-2 at one vector on the
BSP and records BAR0, whole, as the one CAP_TYPE_MMIO window: never BAR3,
the MSI-X table. DriverBoot.nic names the kind, and netd runs its generic
loop on VirtioNic or E1000eNic. netd's death resets the e1000e (IMC, GIO
master disable and GIO_MASTER_EN clear, CTRL.RST and its self-clear) and
counts the reset complete only when both waits succeeded.

MSI (AGAST #4895, E1000E.md section 1): the I218-V has no MSI-X, and the
nic-msi boot option puts QEMU's 82574L on its MSI capability too. The
probe then turns MSI-X and INTx off, aims the one message at the BSP
through an IRTE and reads the destination back from config space; the
quiesce writes IMC all ones before MSI enable goes off, and the restart
turns it back on. DriverBoot names the PCI device and the interrupt mode,
so netd picks the part and its causes. The LAPIC mode honours the DMAR's
X2APIC_OPT_OUT (the X99's flags are 0x3), so the IRTEs' destination format
is the mode the kernel runs.

The behaviour is tools/test_msix_boot.sh's e1000e and e1000e-shell boots
(their verdicts are host-tested in projects/ritz/tools/test_ci_msix_boot.py),
and netd's kind check is system/test/test_nicboot.ritz. These checks pin the
order and the guards the boots can't observe.
"""

import re
from pathlib import Path

import pytest

RITZ0_DIR = Path(__file__).resolve().parents[1]
HARLAND = RITZ0_DIR.parent.parent / "harland"
KERNEL_SRC = HARLAND / "kernel" / "src"
E1000E = KERNEL_SRC / "drivers" / "e1000e.ritz"
NIC = KERNEL_SRC / "drivers" / "nic.ritz"
PCI = KERNEL_SRC / "drivers" / "pci.ritz"
IR = KERNEL_SRC / "drivers" / "iommu" / "ir.ritz"
RING1 = KERNEL_SRC / "net" / "ring1.ritz"
DRIVER = KERNEL_SRC / "syscall" / "runtime" / "driver.ritz"
DEVICE_RT = KERNEL_SRC / "syscall" / "runtime" / "device.ritz"
GRANTS = KERNEL_SRC / "syscall" / "runtime" / "device_grants.ritz"
NETD = HARLAND / "system" / "src" / "netd.ritz"
NICBOOT = HARLAND / "system" / "src" / "nicboot.ritz"
BOOT_ABI = HARLAND / "driver_abi" / "src" / "boot.ritz"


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


def _check_one_nic_a_boot_virtio_net_first():
    """The probe order, and the requesters TE holds out of the identity
    domain, are the same NIC's."""
    prepare = _fn_body(_code(RING1), "net_ring1_prepare")
    _in_order(prepare, "match ring_nic_probe(words)", "process_create_init()")
    probe = _fn_body(_code(RING1), "ring_nic_probe")
    _in_order(probe, "let trust_ok: bool = not words.kernel_keeps", "virtio_net_ring1_probe(trust_ok)",
              "e1000e_ring1_probe(words.msi)", "igb_ring1_probe()", "ena_ring1_probe(trust_ok)")
    ring = _fn_body(_code(PCI), "pci_find_ring_nic")
    _in_order(ring, "pci_find_virtio(VIRTIO_DEVICE_NET)", "return Some(vnet)", "pci_find_e1000e()",
              "match pci_find_igb()", "pci_find_ena()")
    e1k = _fn_body(_code(PCI), "pci_find_e1000e")
    assert "E1000E_DEVICE_82574L" in e1k and "E1000E_DEVICE_I218V" in e1k
    assert re.search(r"E1000E_DEVICE_82574L: u16 = 0x10D3\b", PCI.read_text())
    assert re.search(r"E1000E_DEVICE_I218V: u16 = 0x15A1\b", PCI.read_text())
    assert "pci_find_ring_nic()" in _fn_body(_code(IR), "held_requesters")


def _check_the_probe_isolates_before_bus_master_and_routes_msix_at_the_bsp():
    probe = _fn_body(_code(E1000E), "e1000e_ring1_probe")
    assert "not dma_translation_on()" in probe
    _in_order(probe, "pci_disable_bus_master(dev)", "vmm_map_mmio(bar0, E1000E_BAR0_LEN as u64)",
              "wr(regs, E1K_REG_IMC, E1K_IMC_ALL)", "device_private_domain(dev)",
              "e1000e_fault_probe(regs, dom, sid, device_id)", "device_ring1_allowed(dev, dom)",
              "e1000e_irq(dev, prefer_msi)", "vio_window_add(")
    irq = _fn_body(_code(E1000E), "e1000e_irq")
    assert "msi_pick(pci_find_capability(dev, PCI_CAP_MSIX) != 0, pci_find_capability(dev, PCI_CAP_MSI) != 0, prefer_msi)" in irq
    _in_order(irq, "MsiPick.Msix =>", 'nic_msix_bsp(dev, @e1000e_msix_info, "e1000e",',
              "DeviceIrq.Msix(e1000e_msix_info.table_virt, NIC_MSIX_ENTRIES as u32)",
              "MsiPick.Msi =>", 'nic_msi_bsp(dev, "e1000e",', "DeviceIrq.Msi(m)")
    # A NIC whose fault probe failed is handed out only once it resets.
    assert re.search(r"if not e1000e_fault_probe\(regs, dom, sid, device_id\)\n\s+match e1000e_reset\(regs, device_id\)\n\s+E1000eReset\.Done => pass", probe)
    # The kernel never turns bus master on itself: device_private_domain does,
    # after the domain.
    assert "pci_enable_bus_master(" not in _code(E1000E)


def _check_bar0_whole_is_the_one_window_and_never_the_msix_table():
    probe = _fn_body(_code(E1000E), "e1000e_ring1_probe")
    assert "(*dev).bar_is_io[0] != 0 or bar0 == 0 or (*dev).bar_size[0] < E1000E_BAR0_LEN as u64" in probe
    # BAR0's queue-address registers: DrvMmioMap grants the window only to
    # an isolated requester; the MSI-X table and PBA guard it.
    assert ("vio_window_add(bar0, E1000E_BAR0_LEN as u64, 0, guard.table, guard.pba, "
            "phys_range(bar0, E1000E_BAR0_LEN as u64), sid)") in probe
    assert "if vio_window_guarded(w)\n                return nic_ring1_refused(" in probe
    assert "window_count: 1" in probe
    assert "grant.window_ids[0] = window" in probe and "grant.window_types[0] = E1000E_WINDOW_BAR0" in probe
    assert "kind: NIC_KIND_E1000E" in probe and "reset: DeviceReset.E1000e(regs, device_id)" in probe
    assert "pci_device: device_id" in probe and "irq: on.irq" in probe
    # BAR3 is named nowhere: the table is msix.ritz's mapping.
    assert "bar[3]" not in _code(E1000E)


def _check_the_fault_probe_names_an_unmapped_iova_and_resets_after():
    body = _fn_body(_code(E1000E), "e1000e_fault_probe")
    _in_order(body, "dma_domain_hole(dom)", "dma_domain_enter(dom, phys, 1)", "addr: hole",
              "wr(regs, E1K_REG_TCTL, E1K_TCTL_EN | E1K_TCTL_PSP)", "nic_faults_drain()",
              "memory_barrier()", "wr(regs, E1K_REG_TDT, 1)", "nic_fault_seen(sid, hole)",
              "e1000e_reset(regs, device_id)")
    # The ring page is freed only once the NIC reset and the domain let go.
    assert re.search(r"if reset and dma_domain_leave\(dom, ring, 1\)\n\s+dma_free_pages\(phys, 1\)\n\s+else\n\s+dma_quarantine\(phys, 1\)", body)


def _check_the_reset_is_complete_only_when_every_wait_succeeds():
    assert "wr(regs, E1K_REG_IMC, E1K_IMC_ALL)" in _fn_body(_code(E1000E), "e1000e_mask")
    body = _fn_body(_code(E1000E), "e1000e_reset")
    _in_order(body, "e1000e_mask(regs)",
              "E1K_CTRL_GIO_MASTER_DISABLE",
              "wait_clear(regs, E1K_REG_STATUS, E1K_STATUS_GIO_MASTER_EN, E1K_MASTER_US)",
              "return E1000eReset.MasterStuck",
              "if device_id == E1000E_DEVICE_I218V",
              "match pch_reset(@&hw)",
              "else",
              "E1K_CTRL_RST",
              "wait_clear(regs, E1K_REG_CTRL, E1K_CTRL_RST, E1K_RESET_US)",
              "return E1000eReset.ResetStuck",
              "E1000eReset.Done")
    assert body.count("E1000eReset.Done") == 1
    # Each wait guards what follows it: its timeout returns before the next
    # step.
    assert ("if not wait_clear(regs, E1K_REG_STATUS, E1K_STATUS_GIO_MASTER_EN, E1K_MASTER_US)\n"
            "        return E1000eReset.MasterStuck") in body
    assert ("if not wait_clear(regs, E1K_REG_CTRL, E1K_CTRL_RST, E1K_RESET_US)\n"
            "            return E1000eReset.ResetStuck") in body
    wait = _fn_body(_code(E1000E), "wait_clear")
    assert "while (rd(regs, off) & bit) != 0" in wait and "if deadline_passed(deadline)\n            return false" in wait
    src = E1000E.read_text()
    # 80 ms, Linux's MASTER_DISABLE_TIMEOUT; 100 ms for the self-clear.
    assert re.search(r"^const E1K_MASTER_US: u64 = 80000\b", src, re.M)
    assert re.search(r"^const E1K_RESET_US: u64 = 100000\b", src, re.M)
    assert re.search(r"^const E1K_CTRL_GIO_MASTER_DISABLE: u32 = 1 << 2\b", src, re.M)
    assert re.search(r"^const E1K_STATUS_GIO_MASTER_EN: u32 = 1 << 19\b", src, re.M)
    assert re.search(r"^const E1K_CTRL_RST: u32 = 1 << 26\b", src, re.M)
    assert re.search(r"^const E1K_REG_IMC: u64 = 0x00D8\b", src, re.M)


def _check_the_i218_resets_with_the_shared_pch_sequence():
    """#5451: the probe and the quiesce reset the I218-V with the PCH LPT
    sequence netd's bring-up runs, not the 82574L's CTRL.RST alone. The
    sequence is `nic.e1000e pch_reset` over `trait Regs`; the kernel lends
    it BAR0 through `KernelRegs` and reports every PCH wait."""
    src = _code(E1000E)
    assert "import nic.e1000e" in src
    body = _fn_body(src, "e1000e_reset")
    _in_order(body, "if device_id == E1000E_DEVICE_I218V",
              "KernelRegs { base: regs }",
              "match pch_reset(@&hw)",
              "PchReset.Done => pass",
              "PchReset.Phy(e) => return E1000eReset.PhyStuck(e)",
              "PchReset.Reset => return E1000eReset.ResetStuck",
              "PchReset.LanInit => return E1000eReset.LanInitStuck",
              "PchReset.PhyAccess => return E1000eReset.PhyAccessStuck")
    # The window is the kernel's mapping behind the shared register trait,
    # and the quiesce carries the part, so it runs the same branch.
    assert "impl Regs for KernelRegs" in src
    assert "DeviceReset.E1000e(regs, device_id)" in _fn_body(_code(DRIVER), "device_reset")
    names = _fn_body(src, "e1000e_reset_name")
    _in_order(names, "E1000eReset.LanInitStuck =>", "E1000eReset.PhyAccessStuck =>",
              "E1000eReset.PhyStuck(e) => phy_error_name(e)")


def _check_drv_device_records_the_kind_and_quiesce_resets_by_it():
    src = _code(DRIVER)
    assert "pub var devices: DeviceTable<DeviceGrant>" in src
    q = _fn_body(src, "quiesce_device")
    # The e1000e's causes (IMC) before its interrupt, then the reset.
    _in_order(q, "device_quiet(dev.hw.reset)", "irq_quiet(dev.hw.irq)", "device_reset(dev.hw.reset)",
              "run_left_domain(")
    assert "DeviceReset.E1000e(regs, _) => e1000e_mask(regs)" in _fn_body(src, "device_quiet")
    quiet = _fn_body(src, "irq_quiet")
    assert "DeviceIrq.Msix(table_va, entries) => msix_mask_entries(table_va, entries)" in quiet
    assert "DeviceIrq.Msi(m) => msi_off(m)" in quiet
    unmask = _fn_body(src, "drv_device_unmask")
    assert "DeviceIrq.Msix(table_va, entries) => msix_unmask_entries(table_va, entries)" in unmask
    assert "DeviceIrq.Msi(m) => msi_on(m)" in unmask
    # Only Done is a completed reset: a stuck wait is logged by name.
    reset = _fn_body(src, "device_reset")
    assert "E1000eReset.Done => ResetEnd.Done" in reset
    assert "_ => ResetEnd.Stuck(e1000e_reset_name(end))" in reset
    assert 'klog("stuck: ")' in q
    # The next owner's grant asks the row's `fit`: a stuck e1000e reset
    # leaves the device unfit, as a virtio status that never read 0 does.
    assert "devices.quiesced(i, clean)" in _fn_body(src, "driver_quiesce")
    assert "Unfit => Err(AssignError.Unfit)" in _fn_body(_code(DEVICE_RT), "device_assign")


def _check_driver_boot_carries_the_kind():
    abi = BOOT_ABI.read_text()
    assert re.search(r"^\s+kind: u16\s+# NIC_KIND_\*", abi, re.M)
    assert "_pad: u16" not in abi.split("pub struct DriverBoot", 1)[1].split("pub fn", 1)[0]
    grant = _fn_body(_code(GRANTS), "device_boot")
    assert "kind: g.kind" in grant
    # The part and the interrupt mode, for netd's e1000e_part.
    assert "pci_device: g.pci_device" in grant
    _in_order(grant, "let irq_mode: u16 = match g.irq", "DeviceIrq.Msix(_, _) => DRIVER_IRQ_MSIX",
              "DeviceIrq.Msi(_) => DRIVER_IRQ_MSI")
    choice = _fn_body(_code(NICBOOT), "nic_choice")
    assert "match b.kind" in choice and "_ => Err(BootRefused.Kind)" in choice


def _check_netd_matches_the_kind_once_and_runs_one_generic_loop():
    netd = _code(NETD)
    main = _fn_body(netd, "run_netd")
    assert main.count("match choice") == 1
    assert "Ok(_) => run<VirtioNic>(@&g_virtio, control)" in main
    assert "Ok(_) => run<E1000eNic<MmioRegs>>(@&g_e1000e, control)" in main
    assert ("fn run<N: Queue + NicControl + FirstDma + LinkLog + NicGrants + SwapNic + MaybeRadio>(\n"
            "    svc: @&NetSvc<N, NetdClock, ShmWake>, control: Option<u32>\n) -> i32") in netd
    assert "type E1000eSvc = NetSvc<E1000eNic<MmioRegs>, NetdClock, ShmWake>" in netd and "var g_e1000e: E1000eSvc" in netd
    # No kind test past the match: every pass is the instance's own code.
    for fn in ("run", "serve", "seat_loop", "take_over"):
        body = _fn_body(netd, fn)
        assert "NicChoice" not in body and "NIC_KIND" not in body, fn
    up = _fn_body(netd, "e1000e_up")
    _in_order(up, "e1000e_part(g_boot)", "None => return Err(InitError.E1000ePart)",
              "drv_mmio_map(w.handle)", "E1000eDma {",
              "g_e1000e.nic.up(MmioRegs { base: bar0 }, part, runs)",
              "publish_up<E1000eNic<MmioRegs>>(@&g_e1000e)?")


def _check_msi_is_the_only_interrupt_and_reads_back_at_the_bsp():
    """#4895: the one MSI message, with MSI-X and INTx off first, its
    destination read back from config space (through the IRTE when
    remapping is on), and left off when it reaches any CPU but the BSP."""
    body = _fn_body(_code(NIC), "nic_msi_bsp")
    _in_order(body, "msi_probe(dev)", "msix_vector_alloc()", "if vector == 0",
              "msix_disable(dev)", "pci_disable_intx(dev)", "let bsp: u32 = lapic_id()",
              "msi_enable(probed, vector)", "msi_dest(m)", "if m.dest != bsp or dest != bsp",
              "msi_off(m)", "return None", "Some(m)")
    msix = _code(KERNEL_SRC / "drivers" / "msix.ritz")
    dest = _fn_body(msix, "msi_dest")
    _in_order(dest, "MSI_CAP_ADDR_LO", "m.layout.data", "ir_msi_handle(addr, data)",
              "ir_get_dest(handle, pci_dev_sid(m.dev))", "msi_addr_dest(addr)")
    assert "msi_ctrl_off(" in _fn_body(msix, "msi_off") and "msi_ctrl_one(" in _fn_body(msix, "msi_on")
    assert "MSIX_CTRL_ENABLE" in _fn_body(msix, "msix_disable")


def _check_the_irte_format_is_the_lapic_mode_the_dmar_allows():
    """#4895: the LAPIC mode is chosen with the DMAR's flags before
    remapping comes up, so an X2APIC_OPT_OUT DMAR (the X99's) gets xAPIC
    and 8-bit IRTE destinations rather than remapping off."""
    apic = _fn_body(_code(KERNEL_SRC / "arch" / "x86_64" / "apic.ritz"), "apic_select_mode")
    # The flags come through the vendor-neutral layer (apic.ritz calls no
    # vtd_*/amdvi_* function: test_harland_amdvi.py).
    _in_order(apic, "dmar_lapic_mode(cpu_has_x2apic(), firmware_x2apic(), ir_dmar_flags())",
              "if lapic_mode_x2(mode)", "x2apic_mode = 1", "ir_init(x2apic_mode != 0)")
    assert "vtd_dmar_flags()" in _fn_body(_code(IR), "ir_dmar_flags")
    vtd = _code(KERNEL_SRC / "drivers" / "iommu" / "vtd.ritz")
    init = _fn_body(vtd, "vtd_ir_init")
    # The opt-out does not turn remapping off: only firmware's x2APIC
    # reaches vtd_ir_init with it set, and that one keeps EIM.
    assert "firmware opts out of x2APIC" not in init
    _in_order(init, "vtd_ecap_can_remap(ecap, x2apic)", "vtd_unit_enable(u, x2apic)")


# One case, a row per rule: the ritz0 suite's case count is capped
# (docs/TESTING.md, "What a ritz0 pytest case costs").
_RULES = [
    _check_one_nic_a_boot_virtio_net_first,
    _check_the_probe_isolates_before_bus_master_and_routes_msix_at_the_bsp,
    _check_bar0_whole_is_the_one_window_and_never_the_msix_table,
    _check_the_fault_probe_names_an_unmapped_iova_and_resets_after,
    _check_the_reset_is_complete_only_when_every_wait_succeeds,
    _check_the_i218_resets_with_the_shared_pch_sequence,
    _check_drv_device_records_the_kind_and_quiesce_resets_by_it,
    _check_driver_boot_carries_the_kind,
    _check_netd_matches_the_kind_once_and_runs_one_generic_loop,
    _check_msi_is_the_only_interrupt_and_reads_back_at_the_bsp,
    _check_the_irte_format_is_the_lapic_mode_the_dmar_allows,
]


@pytest.mark.unit
def test_e1000e_ring_rules():
    for rule in _RULES:
        rule()
