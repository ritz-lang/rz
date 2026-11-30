#!/usr/bin/env python3
"""CI must give indium's hand-run QEMU targets the translating machine (AGAST #5086).

Ring-3 networking (netd, and so `ping`) only starts when the NIC sits behind a
translating IOMMU (harland docs/RING2_NET.md; docs/RING1_DRIVER.md "DMA
domain"). projects/indium/Makefile's hand-run targets booted QEMU's default
machine with a plain virtio-net, so a guest Aaron booted himself kept the
in-kernel stack and `ping 10.0.2.2` answered "NetAttach: Errno.NoDev (no
network service) (-19)". test_msix_boot.sh's vtd-shell machine is the one that
works: q35, intel-iommu,intremap=on,eim=on, and the NIC behind it
(iommu_platform=on,disable-legacy=on).

These tests pin the Makefile's expanded QEMU command lines:

  * run, run-uefi, shell and debug-uefi boot that machine: q35 with the split
    irqchip, intel-iommu before the PCI devices it translates, and NET_DEV,
    the same modern-only virtio-net with iommu_platform=on;
  * `run` delegates to run-uefi and never boots the BIOS image (which has no
    IOMMU);
  * the legacy-BIOS run-iso and debug say out loud that ring-3 networking
    needs run-uefi rather than silently booting a guest that answers
    Errno.NoDev;
  * the Makefile's NET_DEV and test_msix_boot.sh's NIC line are one device:
    the pin fails if either drifts;
  * README and `make help` say `make -C projects/indium shell`, then
    `ping 10.0.2.2`.

The targets are expanded with `make -n` (a dry run): the printed recipes are
exactly what make would run, with no QEMU, OVMF, kernel or userspace build
needed.

Run with:
    python3 -m pytest projects/ritz/tools/test_ci_indium_run.py -q
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import ci_local  # noqa: E402

REPO = ci_local.REPO_ROOT
INDIUM = REPO / "projects" / "indium"
MAKEFILE = INDIUM / "Makefile"
MSIX_SCRIPT = REPO / "projects" / "harland" / "tools" / "test_msix_boot.sh"
README = INDIUM / "README.md"

# The device line, in one place: the Makefile's NET_DEV. test_msix_boot.sh's
# virtio NIC is pinned to it below, so the vtd-shell gate boot and a hand-run
# guest cannot drift onto different NICs.
NET_DEV = ("virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,"
           "rx_queue_size=1024,iommu_platform=on")
IOMMU = "-device intel-iommu,intremap=on,eim=on"
MACHINE = "-machine q35,kernel-irqchip=split"

UEFI_TARGETS = ("run", "run-uefi", "shell", "debug-uefi")
BIOS_TARGETS = ("run-iso", "debug")


def _make(target: str, *, dry_run: bool = True) -> subprocess.CompletedProcess:
    """Expand (or run) one indium target. OVMF_CODE is pinned so the
    Makefile's firmware search never runs; QEMU_DISPLAY is empty so the
    shell target needs no display."""
    cmd = ["make", "--no-print-directory", "-C", str(INDIUM)]
    if dry_run:
        cmd.append("-n")
    cmd += [target, "OVMF_CODE=/x/OVMF_CODE.fd", "QEMU_DISPLAY="]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=120)


def _qemu_line(recipe: str) -> str:
    """The QEMU command in a `make -n` recipe, joined across its `\\`-continued
    lines. One target, one qemu-system-x86_64."""
    lines = [ln for ln in recipe.splitlines()]
    starts = [i for i, ln in enumerate(lines) if ln.startswith("qemu-system-x86_64")
              or ln.lstrip().startswith("qemu-system-x86_64")]
    assert len(starts) == 1, f"expected one QEMU command, found {len(starts)}:\n{recipe}"
    i = starts[0]
    parts = [lines[i]]
    while parts[-1].rstrip().endswith("\\"):
        i += 1
        parts.append(lines[i])
    return " ".join(p.strip().rstrip("\\").strip() for p in parts)


@pytest.mark.integration
@pytest.mark.parametrize("target", UEFI_TARGETS)
def test_hand_run_targets_boot_the_translating_machine(target):
    """AGAST #5086: q35, an IOMMU with interrupt remapping, and the NIC behind
    it, the vtd-shell machine test_msix_boot.sh proves `ping` needs."""
    r = _make(target)
    assert r.returncode == 0, r.stderr
    qemu = _qemu_line(r.stdout)
    assert MACHINE in qemu, qemu
    assert IOMMU in qemu, qemu
    # The IOMMU comes before the PCI devices it translates.
    assert qemu.index("intel-iommu") < qemu.index("virtio-blk-pci"), qemu
    # The NIC is the one device line, with its DMA behind the IOMMU.
    assert f"-device {NET_DEV}" in qemu, qemu
    assert "iommu_platform=on" in qemu and "disable-legacy=on" in qemu


@pytest.mark.integration
def test_run_boots_the_uefi_image_not_the_bios_one():
    """AGAST #5086: `run` must never silently fall back to the BIOS image,
    which cannot put the NIC behind an IOMMU."""
    r = _make("run")
    assert r.returncode == 0, r.stderr
    qemu = _qemu_line(r.stdout)
    assert "-drive format=raw,file=" in qemu or "-drive file=" in qemu
    assert "uefi-boot.img" in qemu, qemu
    assert "indium.iso" not in qemu and "-cdrom" not in qemu, qemu


@pytest.mark.integration
@pytest.mark.parametrize("target", BIOS_TARGETS)
def test_legacy_bios_targets_say_networking_needs_uefi(target):
    """AGAST #5086: the BIOS machine has no IOMMU, so netd never starts and
    `ping` answers Errno.NoDev. The target says so instead of running
    silently."""
    r = _make(target)
    assert r.returncode == 0, r.stderr
    assert "ring-3 networking" in r.stdout, r.stdout
    assert "run-uefi" in r.stdout or "shell" in r.stdout, r.stdout


@pytest.mark.integration
def test_net_dev_is_the_boot_scripts_nic():
    """AGAST #5086: one device line. test_msix_boot.sh builds its virtio NIC
    from a base plus `$platform`; the Makefile's NET_DEV must be exactly
    base + ",iommu_platform=on", so the gate's vtd-shell boot and a hand-run
    guest can't drift."""
    r = _make("print-net-dev", dry_run=False)
    assert r.returncode == 0, r.stderr
    net_dev = r.stdout.strip()
    assert net_dev == NET_DEV, net_dev
    script = MSIX_SCRIPT.read_text()
    m = re.search(r'nic_dev="(virtio-net-pci,netdev=net0[^"$]*)\$platform"', script)
    assert m, "test_msix_boot.sh's virtio NIC line moved; update this pin"
    assert m.group(1) + ",iommu_platform=on" == net_dev, m.group(1)
    assert 'platform=",iommu_platform=on"' in script


@pytest.mark.unit
def test_readme_says_how_to_ping():
    readme = README.read_text()
    assert "make -C projects/indium shell" in readme
    assert "ping 10.0.2.2" in readme
    assert "reply from 10.0.2.2: 9 bytes: ritz ping" in readme


@pytest.mark.integration
def test_help_says_how_to_ping():
    help_out = _make("help", dry_run=False)
    assert help_out.returncode == 0, help_out.stderr
    assert "shell" in help_out.stdout and "10.0.2.2" in help_out.stdout
