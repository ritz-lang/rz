#!/usr/bin/env python3
"""Say how a boot's guest ended: powered off, or reset.

Under -no-reboot QEMU exits 0 for both, so a triple fault in the middle of a
boot reads as a power-off. Given QEMU_ARGS, QEMU instead stops the guest where
it ended and keeps it in memory; this names the reason from QMP's SHUTDOWN
event and lets QEMU exit, 0 as before. QEMU starts with the guest paused, and
this starts it once it is listening: QMP repeats no event to a late client.
For a reset it first prints each CPU's registers and the kernel's scheduler
state (stall_dump.py): a triple fault leaves a CPU's registers as they were at
the fault, except under KVM on an AMD host, which resets the CPU that faulted
before QEMU hears of it: that CPU shows the reset vector, EIP=0000fff0. QEMU's
own `-d cpu_reset` shows none of this: with -no-reboot it exits before it
resets a CPU.

Usage: reset_watch.py --args SOCKET
           the QEMU arguments this needs, one a line; use them in place of
           -no-reboot
       reset_watch.py KERNEL_ELF SOCKET [--cpus N]
           run beside that QEMU, until it ends
Exit: 0 the guest powered off, 1 it reset (the report is on stdout), 2 QEMU
ended or never answered with no word from the guest (killed, or timed out).
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fbcon_screen import Qmp  # noqa: E402
from stall_dump import QmpHmp, kernel_state  # noqa: E402

POWERED_OFF = 0
RESET = 1
NO_WORD = 2

# How long QEMU has to open its QMP socket.
CONNECT_S = 60.0
# The `info registers` lines that say nothing about a fault: the vectors.
VECTORS = re.compile(r"^(FCW|FPR\d|[XYZ]MM\d|Opmask\d)")


def qemu_args(sock: str) -> list[str]:
    return ["-S", "-action", "reboot=shutdown,shutdown=pause",
            "-qmp", f"unix:{sock},server=on,wait=off"]


def register_lines(registers: str) -> list[str]:
    """HMP `info registers -a` without the vector registers."""
    lines = registers.replace("\r", "").splitlines()
    return [line for line in lines if line and not VECTORS.match(line)]


def shutdown_reason(qmp: Qmp) -> str:
    """The reason in the guest's SHUTDOWN event, waited for with no limit:
    the boot's own timeout ends QEMU, and the connection with it."""
    while True:
        event = qmp.event()
        if event["event"] == "SHUTDOWN":
            return event["data"]["reason"]


def report(qmp: Qmp, elf: str, cpus: int, reason: str) -> list[str]:
    """What a reset guest looked like. The registers come first: the rest is
    read through the guest's own page tables, which may be what broke."""
    lines = [f"the guest reset (QEMU: {reason}): no power-off, and nothing it logged says why",
             "registers at the reset:"]
    lines += register_lines(qmp.hmp("info registers -a"))
    try:
        lines += kernel_state(elf, QmpHmp(qmp), cpus, gap=0)
    except (IndexError, OSError, RuntimeError, subprocess.CalledProcessError) as e:
        lines.append(f"the kernel's state could not be read: {e}")
    return lines


def watch(elf: str, sock: str, cpus: int) -> int:
    try:
        qmp = Qmp(sock, time.monotonic() + CONNECT_S)
        qmp.call("cont")
        reason = shutdown_reason(qmp)
    except OSError:
        return NO_WORD
    verdict = {"guest-shutdown": POWERED_OFF, "guest-reset": RESET}.get(reason, NO_WORD)
    try:
        if verdict == RESET:
            print("\n".join(report(qmp, elf, cpus, reason)), flush=True)
        qmp.call("quit")
    except OSError:
        pass        # QEMU was ended first; the verdict stands
    return verdict


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--args", metavar="SOCKET", help="print the QEMU arguments for SOCKET")
    ap.add_argument("elf", nargs="?")
    ap.add_argument("socket", nargs="?")
    ap.add_argument("--cpus", type=int, default=4)
    args = ap.parse_args(argv)
    if args.args is not None:
        print("\n".join(qemu_args(args.args)))
        return 0
    if args.elf is None or args.socket is None:
        ap.error("want KERNEL_ELF and SOCKET")
    return watch(args.elf, args.socket, args.cpus)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
