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
    `ping 10.0.2.2`;
  * inbound reachability (AGAST #5447): the shell's documented forward is
    `hostfwd=udp`, and a real QEMU accepts the TCP and UDP rules but refuses
    an ICMP one. Slirp cannot carry inbound ICMP, so the host pings nothing
    in by design; `RING2_NET.md` and the README say so.

The targets are expanded with `make -n` (a dry run): the printed recipes are
exactly what make would run, with no QEMU, OVMF, kernel or userspace build
needed. The inbound-hostfwd measurement is the exception: it starts the real
QEMU with `-machine none` and no guest to show which `hostfwd` protocols
slirp accepts, and skips when `qemu-system-x86_64` is not installed.

Run with:
    python3 -m pytest projects/ritz/tools/test_ci_indium_run.py -q
"""

from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import ci_local  # noqa: E402
from case_table import assert_rows  # noqa: E402

REPO = ci_local.REPO_ROOT
INDIUM = REPO / "projects" / "indium"
MAKEFILE = INDIUM / "Makefile"
MSIX_SCRIPT = REPO / "projects" / "harland" / "tools" / "test_msix_boot.sh"
RING2_NET = REPO / "projects" / "harland" / "docs" / "RING2_NET.md"
README = INDIUM / "README.md"

# The shell machine's documented inbound forward (RING2_NET.md "Reaching the
# guest from the host"): slirp's hostfwd carries TCP, UDP and unix sockets,
# not ICMP, so the reachability check is UDP. shell_session.py --net fills
# @PORT@ in and holds the port.
SHELL_NETDEV = "user,id=net0,hostfwd=udp:127.0.0.1:@PORT@-:@PORT@"
QEMU = shutil.which("qemu-system-x86_64")

# The device line, in one place: the Makefile's NET_DEV. test_msix_boot.sh's
# virtio NIC is pinned to it below, so the vtd-shell gate boot and a hand-run
# guest cannot drift onto different NICs.
NET_DEV = ("virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,"
           "rx_queue_size=1024,iommu_platform=on")
IOMMU = "-device intel-iommu,intremap=on,eim=on"
MACHINE = "-machine q35,kernel-irqchip=split"

UEFI_TARGETS = ("run", "run-uefi", "shell", "debug-uefi")
BIOS_TARGETS = ("run-iso", "debug")


def _make(target: str, *, dry_run: bool = True,
          variables: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """Expand (or run) one indium target. OVMF_CODE is pinned so the
    Makefile's firmware search never runs; QEMU_DISPLAY is empty so the
    shell target needs no display. `variables` are make command-line
    overrides, one `NAME=value` each."""
    cmd = ["make", "--no-print-directory", "-C", str(INDIUM)]
    if dry_run:
        cmd.append("-n")
    cmd += [target, "OVMF_CODE=/x/OVMF_CODE.fd", "QEMU_DISPLAY="]
    cmd += [f"{name}={value}" for name, value in (variables or {}).items()]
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


# The CPU a hand-run machine gets: lx runs its guests on the CPU's VMX or
# SVM, so under KVM the host's, and under TCG harland's SVM CPU (accel.sh
# HARLAND_SVM_CPU) with the BMI1 the image's code uses.
KVM_WORDS = "-accel kvm -cpu host"
TCG_SVM_CPU = "-cpu qemu64,+svm,+npt,"
USER_TARGETS = ("run-uefi", "run-iso", "shell")
DEBUG_TARGETS = ("debug", "debug-uefi")


def _make_under(accel: str, target: str, *, dry_run: bool = True) -> subprocess.CompletedProcess:
    """_make with ACCEL=accel in the environment, which wins over
    accel.sh's KVM probe."""
    cmd = ["make", "--no-print-directory", "-C", str(INDIUM)]
    if dry_run:
        cmd.append("-n")
    cmd += [target, "OVMF_CODE=/x/OVMF_CODE.fd", "QEMU_DISPLAY="]
    env = {**os.environ, "ACCEL": accel}
    return subprocess.run(cmd, capture_output=True, text=True, timeout=120, env=env)


@pytest.mark.integration
def test_hand_run_machines_give_the_guest_vmx_or_svm():
    """`lx` and `linux` in `make shell` said `vcpu create failed: Cannot
    allocate memory` on Haswell-v1, which has neither VMX nor SVM."""
    for target in USER_TARGETS:
        kvm = _qemu_line(_make_under("kvm", target).stdout)
        assert KVM_WORDS in kvm, (target, kvm)
        tcg = _qemu_line(_make_under("tcg", target).stdout)
        assert f"-accel tcg {TCG_SVM_CPU}" in tcg, (target, tcg)
        cpu = tcg.split(" -cpu ")[1].split()[0]
        assert "+bmi1" in cpu.split(","), (target, cpu)
        assert "Haswell" not in tcg and "Haswell" not in kvm, target


@pytest.mark.integration
def test_print_shell_qemu_is_the_shell_machines_cpu():
    """The scripted boots (devbox_smoke.sh, rdb_smoke.sh) read the
    accelerator from print-shell-qemu, the words `make shell` boots."""
    for accel, words in (("kvm", KVM_WORDS), ("tcg", f"-accel tcg {TCG_SVM_CPU}")):
        r = _make_under(accel, "print-shell-qemu", dry_run=False)
        assert r.returncode == 0, r.stderr
        assert words in " ".join(r.stdout.split()), r.stdout


@pytest.mark.integration
def test_debug_machines_stay_on_tcg_with_svm():
    """`-d int` logs only under TCG; the guest still gets SVM for lx."""
    for target in DEBUG_TARGETS:
        qemu = _qemu_line(_make_under("kvm", target).stdout)
        assert f"-accel tcg {TCG_SVM_CPU}" in qemu, (target, qemu)


@pytest.mark.unit
def test_smoke_scripts_take_the_accelerator_from_the_machine():
    """No script rewrites the shell machine's CPU: the Makefile chose it."""
    for script in ("devbox_smoke.sh", "rdb_smoke.sh"):
        text = (INDIUM / "tools" / script).read_text()
        assert "Haswell" not in text, script
        assert "print-shell-qemu" in text, script


@pytest.mark.integration
def test_hand_run_targets_boot_the_translating_machine():
    """AGAST #5086: q35, an IOMMU with interrupt remapping, and the NIC behind
    it, the vtd-shell machine test_msix_boot.sh proves `ping` needs."""
    assert_rows(_check_translating_machine, [(t, (t,)) for t in UEFI_TARGETS])


def _check_translating_machine(target):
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
def test_legacy_bios_targets_say_networking_needs_uefi():
    """AGAST #5086: the BIOS machine has no IOMMU, so netd never starts and
    `ping` answers Errno.NoDev. The target says so instead of running
    silently."""
    assert_rows(_check_networking_needs_uefi, [(t, (t,)) for t in BIOS_TARGETS])


def _check_networking_needs_uefi(target):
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


# --------------------------------------------------------------------------
# Inbound reachability. Outbound ping works because slirp
# proxies a guest-initiated echo; inbound needs a forward, and slirp's is
# hostfwd, TCP/UDP/unix only. The supported path is that forward, and these
# pin it: the shell machine's argv carries the UDP rule, and the real QEMU
# refuses an ICMP one. The guest-delivery half runs as shell_session.py
# --net in the vtd-shell boot (RING2_NET.md "Reaching the guest from the
# host").
# --------------------------------------------------------------------------


@pytest.mark.unit
def test_readme_says_inbound_is_hostfwd_not_icmp():
    """A host ping to the guest is not a bug to chase: slirp has no ICMP
    forward, so the README names the supported path instead."""
    readme = README.read_text()
    assert "hostfwd" in readme
    assert "ICMP" in readme


@pytest.mark.integration
def test_shell_hostfwd_is_the_udp_reachability_check():
    """The shell machine's documented forward is UDP, on the translating
    machine the guest's netd needs, and no ICMP rule sneaks in."""
    r = _make("print-shell-qemu", dry_run=False, variables={"NETDEV": SHELL_NETDEV})
    assert r.returncode == 0, r.stderr
    argv = r.stdout.split()
    qemu = " ".join(argv)
    assert f"-device {NET_DEV}" in qemu, qemu
    assert MACHINE in qemu and IOMMU in qemu, qemu
    assert argv.count("-netdev") == 1, argv
    assert SHELL_NETDEV in argv, argv
    assert not any("hostfwd=icmp" in arg for arg in argv), argv


def _free_port(kind: int) -> int:
    """A host port free for `kind` right now. The probe is released before
    QEMU binds it, the same small race shell_session.claim_fwd_port avoids
    with a lock; here the rule only has to parse, not hold the port long."""
    with socket.socket(socket.AF_INET, kind) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _qemu_hostfwd(rule: str, timeout: float) -> tuple[int | None, str]:
    """Start QEMU with one user-net hostfwd and nothing to boot. Returns
    (exit status, stderr); status None means QEMU accepted the rule and
    kept running until it was killed."""
    p = subprocess.Popen(
        [QEMU, "-machine", "none", "-display", "none",
         "-netdev", f"user,id=n0,hostfwd={rule}"],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
    )
    try:
        _, err = p.communicate(timeout=timeout)
        return p.returncode, err
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate()
        return None, ""


@pytest.mark.integration
@pytest.mark.skipif(QEMU is None, reason="qemu-system-x86_64 is not installed")
def test_slirp_hostfwd_accepts_tcp_and_udp_but_not_icmp():
    """AGAST #5447, measured on QEMU 10.2.1 / libslirp 4.9.1: slirp's
    hostfwd grammar is tcp, udp and unix. An ICMP forward is a startup
    error, which is why the host cannot ping the guest on a user network;
    fixing it is not a netd change."""
    rc, err = _qemu_hostfwd(f"icmp:127.0.0.1:{_free_port(socket.SOCK_DGRAM)}-:9", 15)
    assert rc not in (None, 0), "QEMU accepted an ICMP hostfwd"
    assert "host forwarding rule" in err.lower(), err
    for proto, kind in (("udp", socket.SOCK_DGRAM), ("tcp", socket.SOCK_STREAM)):
        port = _free_port(kind)
        rc, err = _qemu_hostfwd(f"{proto}:127.0.0.1:{port}-:{port}", 1.5)
        assert rc is None, f"QEMU refused a {proto} hostfwd: {err}"


@pytest.mark.unit
def test_ring2_net_documents_the_inbound_path():
    doc = RING2_NET.read_text()
    assert "Reaching the guest from the host" in doc
    assert "Bad protocol name" in doc
    assert "hostfwd" in doc and "ICMP" in doc
