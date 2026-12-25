#!/usr/bin/env python3
"""One boot of tools/test_g2_powercut_boot.sh: /var under power cuts.

    powercut_session.py MODE STATE LOG TIMEOUT -- QEMU_ARGV...

STATE is a file holding the number of operations /var must hold at least
(/test/powercut, tier1/src/powercut.ritz); the session rewrites it. MODE is
one of

  cut:MS     at the prompt `powercut check N` must find a state the
             workload passed through; `powercut run` goes on from it, and MS
             milliseconds after it is typed QEMU gets SIGKILL. STATE is then
             the highest number the guest printed as synced.
  mount:MS   QEMU gets SIGKILL MS milliseconds after the kernel starts to open
             the pool: during the mount, its log replay or the commit after
             it. STATE stays as it was.
  idle:K     the files idle boots 1 to K-1 wrote hold their lines; this one
             writes its own with no fsync and leaves the machine idle for
             IDLE_S seconds, the last QUIET_S of which must write nothing to
             the storage disk. Then QEMU gets SIGKILL. STATE stays as it was.
  final:K    `powercut check N`, and the files of idle boots 1 to K hold their
             lines; then `exit` and an orderly power-off.
  scrub      `powercut check N`, then the first scrub pass must repair one
             copy and find nothing damaged or lost; then the check again,
             and `exit`.

Prints one `PASS: ...` or `FAIL: ...` line per check. Exit status: 0 =
every check passed, 1 = one failed, 3 = QEMU could not be started.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from scrub_session import Check, _run, _want, drive, first_pass, power_off  # noqa: E402
from shell_session import Console  # noqa: E402

TOOL = "/test/powercut"
MOUNTING = b"[g2] Opening pool"
REPLAYED = b"kfs: intent log replayed"
STATE_LINE = re.compile(r"powercut state (\d+)$")
SYNCED = re.compile(rb"powercut synced (\d+)\r?\n")
FULL = re.compile(rb"powercut full \d+")
# The pool commits an owed change within 5 s; the rest is for a slow host.
IDLE_S = 15
QUIET_S = 5
STORAGE_DRIVE = re.compile(r"file=([^,]+),.*\bid=storage$")
FAILED = re.compile(rb"powercut FAIL[^\r\n]*")


def check(con: Console, acked: int, timeout: float) -> int:
    """The operations /var holds, `acked` or more."""
    out = _run(con, f"{TOOL} check {acked}", timeout)
    states = [m for ln in out if (m := STATE_LINE.search(ln))]
    if len(states) != 1:
        raise Check(f"/var holds a state from operation {acked} on; got {out!r}")
    at = int(states[0][1])
    print(f"PASS: /var holds the first {at} operations, {acked} of them acknowledged")
    return at


def listen(con: Console, seconds: float) -> bool:
    """Read what the guest sends for `seconds`; False once it has hung up."""
    deadline = time.monotonic() + seconds
    con.conn.settimeout(0.02)
    while time.monotonic() < deadline:
        if not con._recv():
            return False
    return True


def kill_after(con: Console, proc: subprocess.Popen, ms: int) -> None:
    """SIGKILL QEMU in `ms` milliseconds, and read what it had sent."""
    alive = listen(con, ms / 1000)
    proc.kill()
    proc.wait()
    while con._recv():
        pass
    if not alive:
        raise Check(f"the guest runs until the cut; got {con.buf[-300:]!r}")


def cut(con: Console, proc: subprocess.Popen, timeout: float, state: Path, ms: int) -> None:
    at = check(con, int(state.read_text()), timeout)
    con.type_line(f"{TOOL} run {at}")
    kill_after(con, proc, ms)
    failed = FAILED.findall(con.buf)
    if failed:
        raise Check(f"no operation fails; got {failed[:3]!r}")
    synced = max([at, *(int(n) for n in SYNCED.findall(con.buf))])
    state.write_text(f"{synced}\n")
    waits = len(FULL.findall(con.buf))
    waited = f", {waits} writes waited for freed blocks" if waits else ""
    print(f"PASS: cut {ms} ms into operations {at} on, {synced} acknowledged{waited}")


def mount(con: Console, proc: subprocess.Popen, timeout: float, ms: int) -> None:
    if con.expect(MOUNTING, timeout) is None:
        raise Check(f"the kernel opens the pool; got {con.buf[-300:]!r}")
    kill_after(con, proc, ms)
    done = "after" if REPLAYED in con.buf else "before"
    print(f"PASS: cut {ms} ms into the mount, {done} its log replay ended")


def storage_image(qemu: list[str]) -> Path:
    """The host file behind the guest's storage disk."""
    return next(Path(m[1]) for arg in qemu if (m := STORAGE_DRIVE.match(arg)))


def idle_files(con: Console, count: int, timeout: float) -> None:
    for k in range(1, count + 1):
        got = _run(con, f"cat /var/idle-{k}", timeout)
        _want(f"/var/idle-{k}, written before an idle spell and a cut, holds its line",
              got == [f"written by idle boot {k}"], got)


def idle(con: Console, proc: subprocess.Popen, timeout: float, disk: Path, k: int) -> None:
    idle_files(con, k - 1, timeout)
    # The first change after a quiet spell commits at its close, so the second
    # is the one left to the group's interval.
    _run(con, "echo first > /var/idle-first", timeout)
    _run(con, f"echo written by idle boot {k} > /var/idle-{k}", timeout)
    listen(con, IDLE_S - QUIET_S)
    settled = disk.stat().st_mtime_ns
    kill_after(con, proc, QUIET_S * 1000)
    _want(f"an idle machine that owes no commit writes nothing for {QUIET_S} s",
          disk.stat().st_mtime_ns == settled, disk.stat().st_mtime_ns - settled)
    print(f"PASS: cut {IDLE_S} s after the last write, the machine idle since")


def scrub(con: Console, timeout: float) -> None:
    seen = first_pass(con, timeout)
    _want("the first scrub pass repaired the flipped copy and found nothing damaged or lost",
          (seen["repaired"], seen["damaged"], seen["lost"]) == (1, 0, 0), seen)


def main(argv: list[str]) -> int:
    if len(argv) < 6 or argv[4] != "--":
        print("usage: powercut_session.py MODE STATE LOG TIMEOUT -- QEMU_ARGV...", file=sys.stderr)
        return 2
    kind, _, arg = argv[0].partition(":")
    state, log, timeout, qemu = Path(argv[1]), argv[2], float(argv[3]), argv[5:]

    def session(con: Console, proc: subprocess.Popen, limit: float) -> None:
        if kind == "cut":
            cut(con, proc, limit, state, int(arg))
        elif kind == "mount":
            mount(con, proc, limit, int(arg))
        elif kind == "idle":
            idle(con, proc, limit, storage_image(qemu), int(arg))
        else:
            acked = int(state.read_text())
            at = check(con, acked, limit)
            if kind == "scrub":
                scrub(con, limit)
                check(con, at, limit)
            else:
                idle_files(con, int(arg), limit)
            power_off(con, proc, limit)

    if kind not in ("cut", "mount", "idle", "final", "scrub"):
        print(f"powercut_session.py: no mode {kind}", file=sys.stderr)
        return 2
    return drive(log, timeout, qemu, session, at_prompt=kind != "mount")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
