"""projects/harland/tools/reset_watch.py: a guest that reset is told from one
that powered off.

Under -no-reboot QEMU exits 0 for both. The guests here are boot sectors, run
on a real QEMU: one faults with an empty IDT (a triple fault), one writes the
ACPI power-off. A last row holds test_rz_test_boot.sh to the watcher.

Run with:
    python3 -m pytest projects/ritz/tools/test_harland_reset_watch.py -q
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
TOOLS = REPO / "projects" / "harland" / "tools"
WATCH = TOOLS / "reset_watch.py"
BOOT = TOOLS / "test_rz_test_boot.sh"

sys.path[:0] = [str(TOOLS), str(Path(__file__).resolve().parent)]
from case_table import assert_rows  # noqa: E402
from fbcon_screen import Qmp  # noqa: E402
from stall_dump import QmpHmp  # noqa: E402

SECTOR = 512
FLOPPY = 1440 * 1024
LOADED_AT = 0x7C00
# cli; xor ax, ax; mov ds, ax; lidt [7c20] (zeros: no entries); int3
TRIPLE_FAULT = bytes([0xFA, 0x31, 0xC0, 0x8E, 0xD8, 0x0F, 0x01, 0x1E, 0x20, 0x7C, 0xCC])
FAULTS_AT = LOADED_AT + TRIPLE_FAULT.index(0xCC)
# mov dx, 604h (the PM1a control port); mov ax, 2000h (SLP_EN); out dx, ax; hlt
POWER_OFF = bytes([0xBA, 0x04, 0x06, 0xB8, 0x00, 0x20, 0xEF, 0xF4])
# jmp to itself
SPIN = bytes([0xEB, 0xFE])


def accels() -> list[str]:
    return ["tcg", "kvm"] if os.access("/dev/kvm", os.R_OK | os.W_OK) else ["tcg"]


def run_guest(tmp_path: Path, code: bytes, accel: str, seconds: int = 60):
    """Boot `code` with the watcher beside it: QEMU's exit, then the watcher."""
    disk = tmp_path / "floppy.img"
    disk.write_bytes(code.ljust(SECTOR - 2, b"\0") + b"\x55\xaa" + bytes(FLOPPY - SECTOR))
    sock = str(tmp_path / "q")
    extra = subprocess.run([sys.executable, str(WATCH), "--args", sock], check=True,
                           capture_output=True, text=True).stdout.splitlines()
    watcher = subprocess.Popen([sys.executable, str(WATCH), "/nonexistent.elf", sock, "--cpus", "1"],
                               stdout=subprocess.PIPE, text=True)
    qemu = subprocess.run(
        ["timeout", str(seconds), "qemu-system-x86_64", "-accel", accel, "-m", "32M",
         "-display", "none", "-monitor", "none", "-serial", "none", "-audio", "none", *extra,
         "-drive", f"file={disk},format=raw,if=floppy"],
        capture_output=True, text=True)
    out, _ = watcher.communicate(timeout=30)
    return qemu.returncode, watcher.returncode, out


def _a_triple_fault_is_a_reset_with_its_registers(tmp_path, accel):
    qemu, watcher, out = run_guest(tmp_path, TRIPLE_FAULT, accel)
    assert qemu == 0, "QEMU exits 0 for a reset: the watcher is what tells"
    assert watcher == 1, out
    assert "the guest reset (QEMU: guest-reset)" in out
    assert f"EIP={FAULTS_AT:08x}" in out, out
    assert "XMM" not in out and "FPR" not in out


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
    sock = str(tmp_path / "q")
    qemu = subprocess.Popen(
        ["timeout", "60", "qemu-system-x86_64", "-accel", "tcg", "-m", "32M", "-smp", "2",
         "-display", "none", "-monitor", "none", "-serial", "none", "-audio", "none",
         "-qmp", f"unix:{sock},server=on,wait=off", "-drive", f"file={disk},format=raw,if=floppy"])
    try:
        qmp = Qmp(sock, time.monotonic() + 30)
        deadline = time.monotonic() + 30
        while f"EIP={LOADED_AT:08x}" not in qmp.hmp("info registers"):
            assert time.monotonic() < deadline, "the boot sector never ran"
            time.sleep(0.1)
        mon = QmpHmp(qmp)
        mon.run("cpu 1")
        assert f"EIP={LOADED_AT:08x}" not in mon.run("info registers")
        mon.run("cpu 0")
        assert f"EIP={LOADED_AT:08x}" in mon.run("info registers")
        qmp.call("quit")
    finally:
        qemu.terminate()
        qemu.wait()


def _a_power_off_is_no_reset(tmp_path):
    assert run_guest(tmp_path, POWER_OFF, "tcg") == (0, 0, "")


def _a_guest_that_never_ends_says_nothing(tmp_path):
    qemu, watcher, out = run_guest(tmp_path, SPIN, "tcg", seconds=3)
    assert (qemu, watcher, out) == (124, 2, "")


def _the_rz_test_boot_fails_a_reset(_tmp_path):
    text = BOOT.read_text()
    assert "-no-reboot" not in text, "QEMU would exit 0 on a reset before anyone saw it"
    assert '"${watched[@]}"' in text
    assert '[ "$ended" -eq 1 ]' in text


CHECKS = [
    *((f"a triple fault is a reset with its registers, {accel}",
       _a_triple_fault_is_a_reset_with_its_registers, accel) for accel in accels()),
    ("an unreadable kernel still leaves the registers", _an_unreadable_kernel_still_leaves_the_registers),
    ("each CPU is read as itself", _each_cpu_is_read_as_itself),
    ("a power-off is no reset", _a_power_off_is_no_reset),
    ("a guest that never ends says nothing", _a_guest_that_never_ends_says_nothing),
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

    assert_rows(check, [(name, (n, *row)) for n, (name, *row) in enumerate(CHECKS)])
