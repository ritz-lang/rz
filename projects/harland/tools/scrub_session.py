#!/usr/bin/env python3
"""One boot of tools/test_scrub_boot.sh: /var's scrub, and damage by path.

    scrub_session.py PHASE LOG TIMEOUT [DISK BYTE...] -- QEMU_ARGV...

DISK is the storage disk's raw file, and each BYTE an offset in it that
`memory` and `unloaded` invert while the guest runs.

PHASE is one of

  write      fill /var: SMALL_FILES small files, then the FILES copied from
             /bin, so their inodes are in a tree node of their own.
  repair     every file reads as it was written; the first scrub pass that
             ends reports two repaired copies and no damage in
             /sys/storage; /sys/storage/damage is empty.
  memory     KEPT is read, then both copies of its inode's node are flipped:
             the scrub mends both, so one from memory, and loses nothing.
  damage     reading LOST fails with an I/O error and prints none of it;
             /sys/storage/damage names it; the other files still read and
             a new one can be written.
  readonly   /sys/storage/state is `read-only`; files read; a write is
             refused and the shell carries on.
  fill       `write` with MANY_FILES small files: more tree nodes than the
             kernel keeps loaded in a small guest.
  unloaded   both copies of the node of UNREAD's inode, which nothing read
             since the mount, are flipped: the scrub counts both lost,
             /sys/storage/damage names UNREAD, reading it fails, and a file
             of another node still reads.

Each ends with `exit`: rzsh, init and the power-off in order, and QEMU exits
by itself with status 0. It listens on a unix socket, starts QEMU with COM1
on it, and prints one `PASS: ...` or `FAIL: ...` line per check. Exit
status: 0 = every check passed, 1 = one failed, 3 = QEMU could not be
started.
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from shell_session import EXIT_MARKERS, PROMPT, Console, _in_order, _listing, _lines, is_prompt_line  # noqa: E402

SMALL_FILES = 200
MANY_FILES = 2000
# Each file and the program it is a copy of.
FILES = {"/var/kept": "/bin/cat", "/var/lost": "/bin/ls"}
LOST = "/var/lost"
KEPT = "/var/kept"
# One of the small files, early in the tree: the kernel sheds from its start.
UNREAD = "/var/zil/f20"
# How often /sys/storage is read while a scrub pass runs.
POLL_S = 0.5


# A line the kernel logged: it shares the console with the programs.
KERNEL_LINE = re.compile(r"^\[\s*\d+\.\d+\] ")


Phase = Callable[[Console, float], None]
Flip = Callable[[], None]
Session = Callable[[Console, subprocess.Popen, float], None]


class Check(Exception):
    """A check that failed: what was wanted, and what came."""


def _run(con: Console, cmd: str, timeout: float) -> list[str]:
    """The lines `cmd` printed at the prompt, without the kernel's own."""
    con.type_line(cmd)
    out = con.expect(PROMPT, timeout)
    if out is None:
        raise Check(f"`{cmd}`: no prompt afterwards within {timeout:.0f}s; got {con.buf[-300:]!r}")
    lines = _listing(_lines(out))
    return [ln for ln in lines if not is_prompt_line(ln) and not KERNEL_LINE.match(ln)]


def _want(what: str, ok: bool, got: object) -> None:
    if not ok:
        raise Check(f"{what}; got {got!r}")
    print(f"PASS: {what}")


def _storage(con: Console, name: str, timeout: float) -> int:
    got = _run(con, f"cat /sys/storage/{name}", timeout)
    numbers = [ln for ln in got if ln.isdigit()]
    if len(numbers) != 1:
        raise Check(f"/sys/storage/{name} is one number; got {got!r}")
    return int(numbers[0])


def _digest(con: Console, path: str, timeout: float) -> str:
    got = _run(con, f"sha256sum {path}", timeout)
    for ln in got:
        m = re.fullmatch(r"([0-9a-f]{64})\s+\S+", ln)
        if m:
            return m[1]
    raise Check(f"sha256sum {path} prints a digest; got {got!r}")


def _reads_as_written(con: Console, path: str, timeout: float) -> None:
    want, got = _digest(con, FILES[path], timeout), _digest(con, path, timeout)
    _want(f"{path} reads as it was written", want == got, got)


def _damage_line(path: str) -> str:
    """`path`'s line of /sys/storage/damage, damaged from its first byte."""
    return f"0 {path}"


def _read_fails(con: Console, path: str, timeout: float) -> None:
    got = _run(con, f"cat {path}", timeout)
    _want(f"reading {path} is an I/O error and prints none of it",
          got == [f"cat: {path}: Input/output error"], got[:5])


def _write_files(con: Console, timeout: float, small_files: int) -> None:
    out = _run(con, f"/test/zil_stress run 0 {small_files}", timeout)
    _want(f"{small_files} small files are written", any("zil done" in ln for ln in out), out[-3:])
    for path, source in FILES.items():
        _run(con, f"cp {source} {path}", timeout)
        _reads_as_written(con, path, timeout)


def write(con: Console, timeout: float) -> None:
    _write_files(con, timeout, SMALL_FILES)


def fill(con: Console, timeout: float) -> None:
    _write_files(con, timeout, MANY_FILES)


def _next_pass(con: Console, ended: int, timeout: float) -> dict[str, int]:
    """What /sys/storage counts once more than `ended` scrub passes have ended."""
    deadline = time.monotonic() + timeout
    while _storage(con, "scrub_passes", timeout) <= ended:
        if time.monotonic() > deadline:
            raise Check(f"a scrub pass ends within {timeout:.0f}s")
        time.sleep(POLL_S)
    return {n: _storage(con, f"scrub_{n}", timeout)
            for n in ("passes", "txg", "blocks", "repaired", "damaged", "lost")}


def first_pass(con: Console, timeout: float) -> dict[str, int]:
    """What /sys/storage counts once the first scrub pass has ended."""
    return _next_pass(con, 0, timeout)


def _passes_over(con: Console, flip: Flip, enough: Callable[[list[dict[str, int]]], bool],
                 timeout: float) -> list[dict[str, int]]:
    """`flip`, then the scrub passes that end after it until they are `enough`:
    two at most, as the first may be past a flipped byte already: a pass goes
    on where the boot before left it."""
    ended = _storage(con, "scrub_passes", timeout)
    flip()
    seen = [_next_pass(con, ended, timeout)]
    if not enough(seen):
        seen.append(_next_pass(con, seen[0]["passes"], timeout))
    return seen


def repair(con: Console, timeout: float) -> None:
    for path in FILES:
        _reads_as_written(con, path, timeout)
    seen = first_pass(con, timeout)
    _want("the first scrub pass repaired both flipped copies",
          seen["passes"] == 1 and seen["repaired"] == 2, seen)
    _want("it found nothing damaged or lost", seen["damaged"] == 0 and seen["lost"] == 0, seen)
    _want("it says which group it ended at and what it read",
          seen["txg"] > 0 and seen["blocks"] > 0, seen)
    got = _run(con, "cat /sys/storage/damage", timeout)
    _want("/sys/storage/damage is empty", got == [], got)
    for path in FILES:
        _reads_as_written(con, path, timeout)


def memory(con: Console, flip: Flip, timeout: float) -> None:
    _reads_as_written(con, KEPT, timeout)

    def repaired(seen: list[dict[str, int]]) -> int:
        return sum(p["repaired"] for p in seen)

    # Two repairs also show that the guest reads what the host wrote.
    seen = _passes_over(con, flip, lambda s: repaired(s) == 2, timeout)
    _want("the scrub mended both copies of a node neither of which was good",
          repaired(seen) == 2, seen)
    _want("it found nothing damaged or lost",
          all(p["damaged"] == 0 and p["lost"] == 0 for p in seen), seen)
    got = _run(con, "cat /sys/storage/damage", timeout)
    _want("/sys/storage/damage is empty", got == [], got)
    _reads_as_written(con, KEPT, timeout)


def unloaded(con: Console, flip: Flip, timeout: float) -> None:
    seen = _passes_over(con, flip, lambda s: s[-1]["lost"] == 2, timeout)
    _want("the scrub counts both copies of a node not in memory lost",
          seen[-1]["lost"] == 2 and all(p["repaired"] == 0 for p in seen), seen)
    got = _run(con, "cat /sys/storage/damage", timeout)
    _want(f"/sys/storage/damage names {UNREAD}", _damage_line(UNREAD) in got, got)
    _read_fails(con, UNREAD, timeout)
    _reads_as_written(con, KEPT, timeout)


def damage(con: Console, timeout: float) -> None:
    _read_fails(con, LOST, timeout)
    got = _run(con, "cat /sys/storage/damage", timeout)
    _want("/sys/storage/damage names the damaged file", got == [_damage_line(LOST)], got)
    _reads_as_written(con, KEPT, timeout)
    _run(con, "echo still here > /var/after", timeout)
    got = _run(con, "cat /var/after", timeout)
    _want("the system keeps running, and /var takes writes", got == ["still here"], got)


def readonly(con: Console, timeout: float) -> None:
    got = _run(con, "cat /sys/storage/state", timeout)
    _want("/sys/storage/state is read-only", got == ["read-only"], got)
    _reads_as_written(con, KEPT, timeout)
    got = _run(con, "echo refused > /var/refused", timeout)
    _want("a write is refused", got != [], got)
    got = " ".join(_run(con, "ls /var", timeout)).split()
    _want("and changes nothing", "kept" in got and "refused" not in got, got)


PHASES = {"write": write, "repair": repair, "damage": damage, "readonly": readonly, "fill": fill}
# The phases that damage the disk while the guest runs.
LIVE_PHASES = {"memory": memory, "unloaded": unloaded}


def flip_bytes(disk: str, places: list[int]) -> None:
    """Invert the byte at each of `places` of the raw file `disk`."""
    with open(disk, "r+b") as f:
        for at in places:
            f.seek(at)
            byte = f.read(1)[0]
            f.seek(at)
            f.write(bytes([byte ^ 0xFF]))


def power_off(con: Console, proc: subprocess.Popen, timeout: float) -> None:
    con.type_line("exit")
    tail = con.drain(timeout)
    try:
        qrc = proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        qrc = None
    _want("`exit`: init exits and the VM powers off",
          _in_order(tail, EXIT_MARKERS) and qrc == 0, (qrc, tail[-300:]))


def main(argv: list[str]) -> int:
    split = argv.index("--") if "--" in argv else 0
    name, live = argv[0] if argv else "", argv[3:split]
    if name in PHASES and split == 3:
        phase = PHASES[name]
    elif name in LIVE_PHASES and len(live) >= 2:
        disk, places = live[0], [int(at) for at in live[1:]]

        def phase(con: Console, timeout: float) -> None:
            LIVE_PHASES[name](con, lambda: flip_bytes(disk, places), timeout)
    else:
        print(f"usage: scrub_session.py {'|'.join(PHASES)} LOG TIMEOUT -- QEMU_ARGV...\n"
              f"       scrub_session.py {'|'.join(LIVE_PHASES)} LOG TIMEOUT DISK BYTE... -- QEMU_ARGV...",
              file=sys.stderr)
        return 2
    return drive(argv[1], float(argv[2]), argv[split + 1:], orderly(phase))


def orderly(phase: Phase) -> Session:
    """`phase`, then `exit` and the power-off in order."""
    def then_off(con: Console, proc: subprocess.Popen, timeout: float) -> None:
        phase(con, timeout)
        power_off(con, proc, timeout)
    return then_off


def drive(log_path: str, timeout: float, qemu: list[str], session: Session,
          at_prompt: bool = True) -> int:
    """Start `qemu` with COM1 on a socket and play `session` on it, from the
    first rzsh prompt unless `at_prompt` is false; the script's exit status."""
    # Under /tmp, not $TMPDIR: sun_path is 107 bytes. SOCK_DIR overrides it.
    sock_dir = tempfile.mkdtemp(prefix="rz_scrub_", dir=os.environ.get("SOCK_DIR", "/tmp"))
    sock_path = os.path.join(sock_dir, "con.sock")
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(sock_path)
    srv.listen(1)
    srv.settimeout(30)
    qemu += ["-chardev", f"socket,id=con,path={sock_path}",
             "-serial", "none",
             "-device", "isa-serial,chardev=con,iobase=0x3f8,irq=4,baudbase=921600"]
    try:
        proc = subprocess.Popen(qemu, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except OSError as e:
        print(f"SETUP ERROR: could not start QEMU: {e}", file=sys.stderr)
        return 3
    try:
        try:
            conn, _ = srv.accept()
        except TimeoutError:
            err = proc.stderr.read().decode(errors="replace") if proc.poll() is not None else ""
            print(f"FAIL: QEMU never connected its serial port {err.strip()}")
            return 1
        with open(log_path, "wb") as log:
            con = Console(conn, log)
            if at_prompt and con.expect(PROMPT, timeout) is None:
                raise Check(f"no rzsh prompt within {timeout:.0f}s; got {con.buf[-300:]!r}")
            session(con, proc, timeout)
            return 0
    except Check as why:
        print(f"FAIL: {why}")
        return 1
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        srv.close()
        try:
            os.unlink(sock_path)
            os.rmdir(sock_dir)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
