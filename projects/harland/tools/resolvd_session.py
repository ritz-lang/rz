#!/usr/bin/env python3
"""Resolve through resolvd in a Harland shell over the serial console.

    resolvd_session.py LOG TIMEOUT DNS_PORT -- QEMU_ARGV...

Starts QEMU with COM1 on a unix socket, waits for rzsh's prompt, netd's
DHCP lease and resolvd's `[resolvd] serving`, then asks resolvd through the
/test/resolvd_probe client; /etc/resolve.toml points resolvd at the Ritz
fixture on 10.0.2.2:DNS_PORT:

  resolvd_probe example.test A      answer 93.184.216.34, twice
  resolvd_probe example.test MX     answer MX 10 mail.example.test
  resolvd_probe nxdomain.test A     status: the name does not exist, exit 1
  resolvd_probe truncated.test A    status: the answer was truncated, exit 1
  resolvd_probe example.test A      ten times in one line: resolvd frees each
                                    client's slot and exchange when it exits
  resolvd_probe big.example.test A  40 answers, TC over UDP and retried over TCP

Every check prints one PASS or FAIL line. Exit 0 when every required check
passed, 1 otherwise, 3 when QEMU could not be started.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from shell_session import (  # noqa: E402
    Console, EXIT_MARKERS, NETD_CONFIGURED, PROMPT, _in_order, _lines,
    _listing, _ok,
)


RESOLVD_SERVING = b"[resolvd] serving"
PROBE = "/test/resolvd_probe"
# More clients than resolvd's eight wait slots and the kernel's sixteen
# shared objects: only a freed client makes room for the next.
MANY_CLIENTS = 10


def _has(lines: list[str], needle: str) -> bool:
    return any(needle in line for line in lines)


def _last(lines: list[str], want: str) -> bool:
    return bool(lines) and lines[-1] == want


def main(argv: list[str]) -> int:
    if len(argv) < 5 or argv[3] != "--":
        print("usage: resolvd_session.py LOG TIMEOUT DNS_PORT -- QEMU_ARGV...",
              file=sys.stderr)
        return 2
    log_path, timeout, dns_port = argv[0], float(argv[1]), int(argv[2])
    qemu = argv[4:]

    # Under /tmp, not TMPDIR: a gate's TMPDIR can overrun sun_path.
    sock_dir = tempfile.mkdtemp(prefix="rz_resolvd_", dir=os.environ.get("SOCK_DIR", "/tmp"))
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

    rc = 0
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
                print(f"FAIL: no rzsh prompt within {timeout:.0f}s "
                      f"(guest stopped, panicked or hung up)")
                return 1
            if NETD_CONFIGURED not in con.seen and con.expect(NETD_CONFIGURED, timeout) is None:
                print(f"FAIL: netd logged no DHCP lease within {timeout:.0f}s")
                return 1
            if RESOLVD_SERVING not in con.seen and con.expect(RESOLVD_SERVING, timeout) is None:
                print(f"FAIL: resolvd logged no `[resolvd] serving` within {timeout:.0f}s")
                return 1
            time.sleep(1.0)          # let the service lines and the prompt redraw land

            def run(command: str, what: str, check) -> None:
                nonlocal rc
                con.type_line(command)
                out = con.expect(PROMPT, timeout)
                if out is None:
                    print(f"FAIL: `{command}`: no prompt afterwards within {timeout:.0f}s")
                    rc = 1
                    return
                lines = _listing(_lines(out[: -len(PROMPT)]))
                rc |= _ok(check(lines), what, out)

            run(f"{PROBE} example.test A ; echo $?",
                "probe A: resolvd answers example.test with 93.184.216.34",
                lambda ls: (_has(ls, "answer: example.test")
                            and _has(ls, "93.184.216.34")
                            and _last(ls, "0")))
            run(f"{PROBE} EXAMPLE.test A ; echo $?",
                "probe A again: the same answer (from resolvd's cache)",
                lambda ls: (_has(ls, "93.184.216.34") and _last(ls, "0")))
            run(f"{PROBE} example.test MX ; echo $?",
                "probe MX: resolvd answers 10 mail.example.test",
                lambda ls: (_has(ls, "MX")
                            and _has(ls, "mail.example.test")
                            and _last(ls, "0")))
            run(f"{PROBE} nxdomain.test A ; echo $?",
                "probe NXDOMAIN: status: the name does not exist, exit 1",
                lambda ls: (_has(ls, "status: the name does not exist") and _last(ls, "1")))
            run(f"{PROBE} truncated.test A ; echo $?",
                "probe TC: status: the answer was truncated, exit 1",
                lambda ls: (_has(ls, "status: the answer was truncated") and _last(ls, "1")))
            many = " ; ".join([f"{PROBE} example.test A"] * MANY_CLIENTS)
            run(f"{many} ; echo $?",
                f"{MANY_CLIENTS} clients in a row: each answered (closed clients are freed)",
                lambda ls: (sum(1 for l in ls if "93.184.216.34" in l) == MANY_CLIENTS
                            and not _has(ls, "resolvd:")
                            and _last(ls, "0")))
            run(f"{PROBE} big.example.test A ; echo $?",
                "probe big: 40 answers, the truncated UDP answer retried over TCP",
                lambda ls: (sum(1 for l in ls if l.startswith("answer: big.example.test")) == 40
                            and _has(ls, "10.0.0.40")
                            and _last(ls, "0")))

            con.type_line("exit")
            tail = con.drain(timeout)
            try:
                qrc = proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                qrc = None
            rc |= _ok(_in_order(tail, EXIT_MARKERS) and qrc == 0,
                      "`exit`: rzsh returns to init_interactive and the VM powers off",
                      tail)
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
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
