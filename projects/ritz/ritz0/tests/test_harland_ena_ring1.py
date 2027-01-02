"""The ENA goes to /bin/netd (harland docs/ENA.md, docs/RING1_DRIVER.md
sections 8-9 and "Trusted DMA").

netd picks EnaNic by DriverBoot.kind (system/test/test_nicboot.ritz holds
the record's check), and the kernel's own ENA driver never claims a function
the ring-1 probe found: one owner a boot. QEMU has no ENA, so no boot test
reaches this path; these source checks pin what only an EC2 boot can show.
"""

import re
from pathlib import Path

import pytest

RITZ0_DIR = Path(__file__).resolve().parents[1]
HARLAND = RITZ0_DIR.parent.parent / "harland"
KERNEL_SRC = HARLAND / "kernel" / "src"
ENA_RING1 = KERNEL_SRC / "drivers" / "ena" / "ring1.ritz"
NETDEV = KERNEL_SRC / "drivers" / "netdev.ritz"
RING1 = KERNEL_SRC / "net" / "ring1.ritz"
DRIVER = KERNEL_SRC / "syscall" / "runtime" / "driver.ritz"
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
def test_the_kernel_driver_never_claims_an_ena_the_ring1_probe_found():
    """ena_ring1 is set before anything can refuse the NIC, and netdev_init
    asks it before ena_init: a refused ENA has no owner, not two."""
    probe = _fn_body(_code(ENA_RING1), "ena_ring1_probe")
    _in_order(probe, "if mode == DmaMode.Trusted and not trust_ok", "ena_ring1 = true",
              "pci_disable_bus_master(dev)", "nic_ring1_refused(")
    init = _fn_body(_code(NETDEV), "netdev_init")
    assert "if not ena_ring1_boot() and ena_init() == 0" in init


@pytest.mark.unit
def test_the_ena_is_trusted_only_without_translation_and_never_on_crash_export():
    """Translation picks isolated, its absence trusted; a crash-export boot
    keeps the ENA with the kernel, whose panic path sends the crash ring."""
    probe = _fn_body(_code(ENA_RING1), "ena_ring1_probe")
    assert "if dma_translation_on() then DmaMode.Isolated else DmaMode.Trusted" in probe
    probe = _fn_body(_code(RING1), "ring_nic_probe")
    _in_order(probe, "let trust_ok: bool = not words.kernel_keeps", "ena_ring1_probe(trust_ok)")


@pytest.mark.unit
def test_a_trusted_ena_is_reset_with_bus_master_off_before_netd_aims_it():
    """Bus master goes off first; a trusted ENA gets it back only after its
    reset reads back, an isolated one only once its domain is live."""
    probe = _fn_body(_code(ENA_RING1), "ena_ring1_probe")
    _in_order(probe, "pci_disable_bus_master(dev)", "ena_prepare(dev, regs, mode)", "nic_msix_bsp(")
    prepare = _fn_body(_code(ENA_RING1), "ena_prepare")
    _in_order(prepare, "device_private_domain(dev)", "ena_reset(regs)", "device_ring1_allowed(dev, dom)")
    _in_order(prepare, "ena_reset(regs)", "Trusted => pci_enable_bus_master(dev)")


@pytest.mark.unit
def test_netds_windows_keep_the_msix_table_and_quiesce_resets_the_ena():
    """The register window stops below the MSI-X table, and a function without
    BAR2 is granted that window alone; the grant records how to reset the ENA
    and stop its bus mastering when netd dies."""
    probe = _fn_body(_code(ENA_RING1), "ena_ring1_probe")
    _in_order(probe, "window_below_msix(", "if regs_len < ENA_REGS_LEN as u64", "ena_window(bar0, regs_len")
    _in_order(probe, "LlqBar.Absent => None", "window_count: 1", "grant.window_count = 2", "Some(grant)")
    assert "bus: DeviceBus.Pci(dev)" in probe and "reset: DeviceReset.Ena(regs)" in probe
    reset = _fn_body(_code(DRIVER), "device_reset")
    assert re.search(r"DeviceReset\.Ena\(regs\) =>\n\s+let ena_ended: EnaReset = ena_reset\(regs\)\n"
                     r"\s+match ena_ended\n\s+EnaReset\.Done => ResetEnd\.Done", reset), reset


@pytest.mark.unit
def test_netd_runs_ena_nic_on_an_ena_record():
    main = _fn_body(_code(NETD), "run_netd")
    assert re.search(r"NicChoice\.Ena\(w\) =>\n\s+match ena_up\(w\)\n\s+Ok\(_\) => "
                     r"run<EnaNic<MmioRegs, MmioRegs>>\(@&g_ena, control\)", main), main
