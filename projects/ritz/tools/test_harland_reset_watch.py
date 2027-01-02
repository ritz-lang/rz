"""projects/harland/tools/reset_watch.py: a guest that reset is told from one
that powered off.

Under -no-reboot QEMU exits 0 for both. The guests here are boot sectors, run
on a real QEMU: one faults with an empty IDT (a triple fault), one writes the
ACPI power-off. A last row holds test_rz_test_boot.sh to the watcher.

Run with:
    python3 -m pytest projects/ritz/tools/test_harland_reset_watch.py -q
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
TOOLS = REPO / "projects" / "harland" / "tools"
WATCH = TOOLS / "reset_watch.py"
BOOT = TOOLS / "test_rz_test_boot.sh"

sys.path[:0] = [str(TOOLS), str(Path(__file__).resolve().parent)]
from case_table import assert_rows  # noqa: E402
from fbcon_screen import Qmp  # noqa: E402
from smoke_stack.harness import short_sock_dir  # noqa: E402
from stall_dump import QmpHmp  # noqa: E402

SECTOR = 512
FLOPPY = 1440 * 1024
LOADED_AT = 0x7C00
# cli; xor ax, ax; mov ds, ax; lidt [7c20] (zeros: no entries); int3
TRIPLE_FAULT = bytes([0xFA, 0x31, 0xC0, 0x8E, 0xD8, 0x0F, 0x01, 0x1E, 0x20, 0x7C, 0xCC])
FAULTS_AT = LOADED_AT + TRIPLE_FAULT.index(0xCC)
# Where a CPU starts after a reset.
RESET_VECTOR = 0xFFF0
# Loaded on a host whose KVM resets a CPU that triple-faults before QEMU can
# read its registers.
KVM_AMD = Path("/sys/module/kvm_amd")
# mov dx, 604h (the PM1a control port); mov ax, 2000h (SLP_EN); out dx, ax; hlt
POWER_OFF = bytes([0xBA, 0x04, 0x06, 0xB8, 0x00, 0x20, 0xEF, 0xF4])
# cli; jmp to itself. Interrupts are off, or a register read can land in the
# BIOS's timer handler.
SPIN = bytes([0xFA, 0xEB, 0xFE])
SPINS_AT = LOADED_AT + SPIN.index(0xEB)
# timeout(1)'s exit when it ended QEMU
TIMED_OUT = 124


def accels() -> list[str]:
    """TCG, and KVM where accel.sh finds that QEMU starts under it: the
    permissions of /dev/kvm do not say so."""
    found = subprocess.run(["bash", "-c", '. "$1" && detect_accel && echo "$ACCEL"', "accels",
                            str(TOOLS / "accel.sh")],
                           check=True, capture_output=True, text=True).stdout.strip()
    return ["tcg", "kvm"] if found == "kvm" else ["tcg"]


@contextmanager
def qmp_socket() -> Iterator[str]:
    """A path QEMU can bind: under a gate's TMPDIR, tmp_path is too long."""
    where = short_sock_dir("q", prefix="reset_")
    try:
        yield str(where / "q")
    finally:
        shutil.rmtree(where, ignore_errors=True)


def run_guest(tmp_path: Path, code: bytes, accel: str, seconds: int = 60, late: int = 0):
    """Boot `code` with the watcher beside it, `late` seconds behind: QEMU's
    exit, then the watcher."""
    disk = tmp_path / "floppy.img"
    disk.write_bytes(code.ljust(SECTOR - 2, b"\0") + b"\x55\xaa" + bytes(FLOPPY - SECTOR))
    with qmp_socket() as sock:
        extra = subprocess.run([sys.executable, str(WATCH), "--args", sock], check=True,
                               capture_output=True, text=True).stdout.splitlines()
        watcher = subprocess.Popen(
            ["sh", "-c", 'sleep "$0"; exec "$@"', str(late),
             sys.executable, str(WATCH), "/nonexistent.elf", sock, "--cpus", "1"],
            stdout=subprocess.PIPE, text=True)
        try:
            qemu = subprocess.run(
                ["timeout", str(seconds), "qemu-system-x86_64", "-accel", accel, "-m", "32M",
                 "-display", "none", "-monitor", "none", "-serial", "none", "-audio", "none",
                 *extra, "-drive", f"file={disk},format=raw,if=floppy"],
                capture_output=True, text=True)
            # The watcher waits a minute for a QEMU that never started.
            assert qemu.returncode in (0, TIMED_OUT), \
                f"QEMU exited ({qemu.returncode}): {qemu.stderr.strip()}"
            out, _ = watcher.communicate(timeout=30)
        finally:
            watcher.kill()
            watcher.wait()
    return qemu.returncode, watcher.returncode, out


def _a_triple_fault_is_a_reset_with_its_registers(tmp_path, accel):
    qemu, watcher, out = run_guest(tmp_path, TRIPLE_FAULT, accel)
    assert qemu == 0, "QEMU exits 0 for a reset: the watcher is what tells"
    assert watcher == 1, out
    assert "the guest reset (QEMU: guest-reset)" in out
    stopped_at = RESET_VECTOR if accel == "kvm" and KVM_AMD.exists() else FAULTS_AT
    assert f"EIP={stopped_at:08x}" in out, out
    assert "XMM" not in out and "FPR" not in out


def _a_watcher_that_is_late_still_sees_the_reset(tmp_path):
    """QMP repeats no event for a client that connects after it."""
    qemu, watcher, out = run_guest(tmp_path, TRIPLE_FAULT, "tcg", seconds=20, late=3)
    assert (qemu, watcher) == (0, 1), out


def _an_unreadable_kernel_still_leaves_the_registers(tmp_path):
    _, _, out = run_guest(tmp_path, TRIPLE_FAULT, "tcg")
    assert "EIP=" in out
    assert "the kernel's state could not be read" in out


def _each_cpu_is_read_as_itself(tmp_path):
    """A CPU's stack and LAPIC lines are its own. QEMU gives every
    human-monitor-command a monitor of its own, so an HMP `cpu 1` is forgotten
    by the next command. Here CPU 0 spins and CPU 1 still waits to be started."""
    disk = tmp_path / "floppy.img"
    disk.write_bytes(SPIN.ljust(SECTOR - 2, b"\0") + b"\x55\xaa" + bytes(FLOPPY - SECTOR))
    said = tmp_path / "qemu.log"
    with qmp_socket() as sock, said.open("w") as log:
        qemu = subprocess.Popen(
            ["timeout", "60", "qemu-system-x86_64", "-accel", "tcg", "-m", "32M", "-smp", "2",
             "-display", "none", "-monitor", "none", "-serial", "none", "-audio", "none",
             "-qmp", f"unix:{sock},server=on,wait=off", "-drive", f"file={disk},format=raw,if=floppy"],
            stderr=log)
        try:
            qmp = Qmp(sock, time.monotonic() + 30, qemu, said)
            deadline = time.monotonic() + 30
            while f"EIP={SPINS_AT:08x}" not in qmp.hmp("info registers"):
                assert time.monotonic() < deadline, "the boot sector never ran"
                time.sleep(0.1)
            mon = QmpHmp(qmp)
            mon.run("cpu 1")
            assert f"EIP={SPINS_AT:08x}" not in mon.run("info registers")
            mon.run("cpu 0")
            assert f"EIP={SPINS_AT:08x}" in mon.run("info registers")
            qmp.call("quit")
        finally:
            qemu.terminate()
            qemu.wait()


def _a_power_off_is_no_reset(tmp_path):
    assert run_guest(tmp_path, POWER_OFF, "tcg") == (0, 0, "")


def _a_guest_that_never_ends_says_nothing(tmp_path):
    qemu, watcher, out = run_guest(tmp_path, SPIN, "tcg", seconds=3)
    assert (qemu, watcher, out) == (TIMED_OUT, 2, "")


def _a_qemu_that_cannot_start_says_why(tmp_path):
    with pytest.raises(AssertionError, match="QEMU exited .*nosuch"):
        run_guest(tmp_path, SPIN, "nosuch")


def _the_rz_test_boot_fails_a_reset(_tmp_path):
    text = BOOT.read_text()
    assert "-no-reboot" not in text, "QEMU would exit 0 on a reset before anyone saw it"
    assert '"${watched[@]}"' in text
    assert '[ "$ended" -eq 1 ]' in text


CHECKS = [
    ("a watcher that is late still sees the reset", _a_watcher_that_is_late_still_sees_the_reset),
    ("an unreadable kernel still leaves the registers", _an_unreadable_kernel_still_leaves_the_registers),
    ("each CPU is read as itself", _each_cpu_is_read_as_itself),
    ("a power-off is no reset", _a_power_off_is_no_reset),
    ("a guest that never ends says nothing", _a_guest_that_never_ends_says_nothing),
    ("a QEMU that cannot start says why", _a_qemu_that_cannot_start_says_why),
    ("the rz test boot fails a reset", _the_rz_test_boot_fails_a_reset),
]


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("qemu-system-x86_64") is None, reason="no qemu-system-x86_64")
def test_reset_watch(tmp_path):
    """Each way a guest ends, and what is said of it, one row each."""
    def check(number, body, *args):
        own = tmp_path / str(number)
        own.mkdir()
        body(own, *args)

    resets = [(f"a triple fault is a reset with its registers, {accel}",
               _a_triple_fault_is_a_reset_with_its_registers, accel) for accel in accels()]
    assert_rows(check, [(name, (n, *row)) for n, (name, *row) in enumerate(resets + CHECKS)])
