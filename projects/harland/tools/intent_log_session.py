#!/usr/bin/env python3
"""One boot of tools/test_intent_log_boot.sh: /var's intent log under kills.

    intent_log_session.py MODE LOG TIMEOUT RESULT -- QEMU_ARGV...

MODE is one of

  stress:LAST:START:COUNT:KILL_MS
        at the prompt, `zil_stress check LAST` (skipped when LAST is -1) must
        print `zil check ok LAST`; then `zil_stress run START COUNT`, and
        KILL_MS milliseconds after the command is typed QEMU gets SIGKILL:
        no shutdown, no flush, no power-off commit. RESULT gets the highest
        k of the `zil synced k` lines seen before the kill (or LAST when
        none was).
  fault:LAST
        (a boot with the fault-sync option) `check LAST`, then `zil_stress
        fault LAST` must print `zil fault eio LAST`: its fsync failed with
        EIO. Then `exit`, the power-off taking whatever path a failing
        commit gives it; QEMU is killed if it has not stopped by itself.
  final:LAST
        `check LAST`, then `exit`: rzsh, init and the power-off in order,
        and QEMU exits by itself with status 0.

It listens on a unix socket, starts QEMU with COM1 on it, and prints one
`PASS: ...` or `FAIL: ...` line per check. Exit status: 0 = every check
passed, 1 = one failed, 3 = QEMU could not be started.
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from shell_session import EXIT_MARKERS, PROMPT, Console, _in_order  # noqa: E402

ZIL = "/test/zil_stress"
SYNCED = re.compile(rb"zil synced (\d+)")
ZIL_FAIL = re.compile(rb"zil[^\n]*FAIL[^\n]*")


def _fail(what: str, got: bytes = b"") -> int:
    tail = got[-300:].decode(errors="replace")
    print(f"FAIL: {what}" + (f"; got {tail!r}" if got else ""))
    return 1


def _check(con: Console, last: int, timeout: float) -> int:
    """`zil_stress check LAST` at the prompt: its ok line, then the prompt."""
    if last < 0:
        return 0
    cmd = f"{ZIL} check {last}"
    con.type_line(cmd)
    out = con.expect(PROMPT, timeout)
    if out is None:
        return _fail(f"`{cmd}`: no prompt afterwards within {timeout:.0f}s", con.buf)
    m = re.search(rb"zil check ok " + str(last).encode() + rb": [^\r\n]*", out)
    if m is None:
        bad = b"\n".join(ZIL_FAIL.findall(out)[:8])
        return _fail(f"`{cmd}`: every fsynced file intact", bad or out)
    print(f"PASS: `{cmd}`: {m.group(0).decode()}")
    return 0


def _stress(con: Console, proc: subprocess.Popen, start: int, count: int,
            kill_ms: int) -> tuple[int, int | None]:
    """`run START COUNT`, then SIGKILL after kill_ms. (status, highest k)."""
    cmd = f"{ZIL} run {start} {count}"
    con.type_line(cmd)
    deadline = time.monotonic() + kill_ms / 1000.0
    alive = True
    while alive and time.monotonic() < deadline:
        alive = con._recv()
    proc.kill()
    proc.wait()
    # What QEMU wrote before it died is still in the socket.
    while con._recv():
        pass
    seen = con.buf
    ks = [int(k) for k in SYNCED.findall(seen)]
    high = max(ks) if ks else None
    fails = ZIL_FAIL.findall(seen)
    if fails:
        return _fail(f"`{cmd}`: zil_stress reported a failure", b"\n".join(fails[:8])), high
    if not alive:
        return _fail(f"`{cmd}`: the guest hung up before the kill", seen), high
    done = b" (it had finished)" if b"zil done" in seen else b""
    print(f"PASS: `{cmd}`: SIGKILL after {kill_ms} ms, "
          f"{len(ks)} files synced, last {high}{done.decode()}")
    return 0, high


def _exit(con: Console, proc: subprocess.Popen, timeout: float, strict: bool) -> int:
    con.type_line("exit")
    tail = con.drain(timeout)
    try:
        qrc = proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        qrc = None
    if not strict:
        print(f"PASS: `exit` after the fault (QEMU status {qrc})")
        return 0
    if _in_order(tail, EXIT_MARKERS) and qrc == 0:
        print("PASS: `exit`: init exits and the VM powers off")
        return 0
    return _fail(f"`exit`: want the power-off markers and QEMU status 0, got status {qrc}", tail)


def session(mode: list[str], con: Console, proc: subprocess.Popen,
            timeout: float, result: str) -> int:
    kind, last = mode[0], int(mode[1])
    if _check(con, last, timeout):
        return 1
    if kind == "stress":
        start, count, kill_ms = int(mode[2]), int(mode[3]), int(mode[4])
        rc, high = _stress(con, proc, start, count, kill_ms)
        with open(result, "w") as f:
            f.write(f"{last if high is None else max(high, last)}\n")
        return rc
    if kind == "fault":
        cmd = f"{ZIL} fault {last}"
        con.type_line(cmd)
        out = con.expect(PROMPT, timeout)
        want = f"zil fault eio {last}".encode()
        if out is None or want not in out:
            return _fail(f"`{cmd}`: fsync under fault-sync reports EIO", out or con.buf)
        print(f"PASS: `{cmd}`: fsync under fault-sync reported EIO")
        return _exit(con, proc, timeout, strict=False)
    if kind == "final":
        return _exit(con, proc, timeout, strict=True)
    print(f"usage: unknown mode {kind}", file=sys.stderr)
    return 2


def main(argv: list[str]) -> int:
    if len(argv) < 6 or argv[4] != "--":
        print("usage: intent_log_session.py MODE LOG TIMEOUT RESULT -- QEMU_ARGV...", file=sys.stderr)
        return 2
    mode, log_path, timeout, result, qemu = argv[0].split(":"), argv[1], float(argv[2]), argv[3], argv[5:]
    # Under /tmp, not $TMPDIR: sun_path is 107 bytes. SOCK_DIR overrides it.
    sock_dir = tempfile.mkdtemp(prefix="rz_zil_", dir=os.environ.get("SOCK_DIR", "/tmp"))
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
            if con.expect(PROMPT, timeout) is None:
                return _fail(f"no rzsh prompt within {timeout:.0f}s", con.buf)
            return session(mode, con, proc, timeout, result)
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
