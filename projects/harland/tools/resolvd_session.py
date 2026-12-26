#!/usr/bin/env python3
"""Resolve through resolvd in a Harland shell over the serial console.

    resolvd_session.py LOG TIMEOUT DNS_PORT SPLIT_PORT -- QEMU_ARGV...

Starts QEMU with COM1 on a unix socket, waits for rzsh's prompt, netd's
DHCP lease and resolvd's `[resolvd] serving`, then asks resolvd through the
/test/resolvd_probe client; /etc/resolve.toml points resolvd at the Ritz
fixture on 10.0.2.2:DNS_PORT. First the /sys/net/dns phase
(dns_sys_phase.py: the status files, and the counters across a miss, a hit
and an NXDOMAIN), then:

  resolvd_probe example.test A      answer 93.184.216.34, twice
  resolvd_probe example.test MX     answer MX 10 mail.example.test
  resolvd_probe nxdomain.test A     status: the name does not exist, exit 1
  resolvd_probe truncated.test A    status: the answer was truncated, exit 1
  resolvd_probe example.test A      ten times in one line: resolvd frees each
                                    client's slot and exchange when it exits
  resolvd_probe big.example.test A  40 answers, TC over UDP and retried over TCP

then changes resolvd's live state with /bin/resolvctl; a second fixture
listens on 10.0.2.2:SPLIT_PORT:

  resolvctl rule add example.test 10.0.2.2:SPLIT_PORT, then status lists it
  resolvctl flush example.test; resolvd_probe example.test A
                                    answered by the second fixture
  resolvctl rule del example.test; resolvctl flush
  resolvd_probe example.test A      answered by the first fixture again
  resolvctl cache                   lists example.test A
  resolvctl rule del example.test   no rule for 'example.test', exit 1
  resolvctl reload                  exit 0, and status shows no rule
  confine --resolver 0 -- resolvctl status
                                    a READ-only capability: permission
                                    denied, exit 1

Which fixture answered is test_resolvd_boot.sh's check, from their logs.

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
    Console, EXIT_MARKERS, NETD_CONFIGURED, PROMPT, before_prompt, _in_order, _lines,
    _listing, _ok,
)
from dns_sys_phase import dns_sys_phase  # noqa: E402


RESOLVD_SERVING = b"[resolvd] serving"
PROBE = "/test/resolvd_probe"
# More clients than resolvd's eight wait slots and the kernel's sixteen
# shared objects: only a freed client makes room for the next.
MANY_CLIENTS = 10
CLIENTS_PER_LINE = 5
CTL = "/bin/resolvctl"
CONFINE = "/bin/confine"


def _has(lines: list[str], needle: str) -> bool:
    return any(needle in line for line in lines)


def _last(lines: list[str], want: str) -> bool:
    return bool(lines) and lines[-1] == want


def main(argv: list[str]) -> int:
    if len(argv) < 6 or argv[4] != "--":
        print("usage: resolvd_session.py LOG TIMEOUT DNS_PORT SPLIT_PORT -- QEMU_ARGV...",
              file=sys.stderr)
        return 2
    log_path, timeout = argv[0], float(argv[1])
    dns_port = int(argv[2])
    split =f"10.0.2.2:{int(argv[3])}"
    qemu = argv[5:]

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
                if proc.poll() is not None:
                    err = proc.stderr.read().decode(errors="replace").strip()
                    if err:
                        print(f"qemu exited {proc.returncode}: {err}")
                return 1
            if NETD_CONFIGURED not in con.seen and con.expect(NETD_CONFIGURED, timeout) is None:
                print(f"FAIL: netd logged no DHCP lease within {timeout:.0f}s")
                return 1
            if RESOLVD_SERVING not in con.seen and con.expect(RESOLVD_SERVING, timeout) is None:
                print(f"FAIL: resolvd logged no `[resolvd] serving` within {timeout:.0f}s")
                return 1
            time.sleep(1.0)          # let the service lines and the prompt redraw land
            if dns_sys_phase(con, timeout, dns_port) != 0:
                rc = 1

            def run(command: str, what: str, check) -> None:
                nonlocal rc
                con.type_line(command)
                out = con.expect(PROMPT, timeout)
                if out is None:
                    print(f"FAIL: `{command}`: no prompt afterwards within {timeout:.0f}s")
                    rc = 1
                    return
                lines = _listing(_lines(before_prompt(out)))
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
            # Typed in lines of CLIENTS_PER_LINE, each under the console's
            # TYPE_BURST_MAX; the clients still come one after another.
            many = " ; ".join([f"{PROBE} example.test A"] * CLIENTS_PER_LINE)
            for first in range(0, MANY_CLIENTS, CLIENTS_PER_LINE):
                last = first + CLIENTS_PER_LINE
                run(f"{many} ; echo $?",
                    f"clients {first + 1}-{last} of {MANY_CLIENTS} in a row: each answered "
                    "(closed clients are freed)",
                    lambda ls: (sum(1 for line in ls if "93.184.216.34" in line) == CLIENTS_PER_LINE
                                and not _has(ls, "resolvd:")
                                and _last(ls, "0")))
            run(f"{PROBE} big.example.test A ; echo $?",
                "probe big: 40 answers, the truncated UDP answer retried over TCP",
                lambda ls: (sum(1 for l in ls if l.startswith("answer: big.example.test")) == 40
                            and _has(ls, "10.0.0.40")
                            and _last(ls, "0")))

            run(f"{CTL} rule add example.test {split} ; echo $?",
                "resolvctl rule add: a split rule for example.test, exit 0",
                lambda ls: _last(ls, "0"))
            run(f"{CTL} status ; echo $?",
                "resolvctl status: lists the split rule and the cache",
                lambda ls: (_has(ls, f"example.test  {split}")
                            and _has(ls, "cache: ")
                            and _last(ls, "0")))
            run(f"{CTL} flush example.test ; echo $?",
                "resolvctl flush NAME: drops example.test's cached answers",
                lambda ls: (_has(ls, "flushed ") and _last(ls, "0")))
            run(f"{PROBE} example.test A ; echo $?",
                "probe under the split rule: answered (by the second fixture)",
                lambda ls: (_has(ls, "93.184.216.34") and _last(ls, "0")))
            run(f"{CTL} rule del example.test ; echo $?",
                "resolvctl rule del: removes the split rule, exit 0",
                lambda ls: _last(ls, "0"))
            run(f"{CTL} flush ; echo $?",
                "resolvctl flush: drops every cached answer",
                lambda ls: (_has(ls, "flushed ") and _last(ls, "0")))
            run(f"{PROBE} example.test A ; echo $?",
                "probe after the delete: answered (by the default fixture again)",
                lambda ls: (_has(ls, "93.184.216.34") and _last(ls, "0")))
            run(f"{CTL} cache ; echo $?",
                "resolvctl cache: lists example.test A",
                lambda ls: (_has(ls, "example.test A IN answer ") and _last(ls, "0")))
            run(f"{CTL} rule del example.test ; echo $?",
                "resolvctl rule del of no rule: refused, exit 1",
                lambda ls: (_has(ls, "resolvctl: no rule for 'example.test'") and _last(ls, "1")))
            run(f"{CTL} reload ; echo $?",
                "resolvctl reload: re-reads /etc/resolve.toml, exit 0",
                lambda ls: _last(ls, "0"))
            run(f"{CTL} status ; echo $?",
                "resolvctl status after reload: the file's state, no rules",
                lambda ls: (_has(ls, "rules: none") and _last(ls, "0")))
            run(f"{CONFINE} --resolver 0 -- {CTL} status ; echo $?",
                "resolvctl without the admin right: permission denied, exit 1",
                lambda ls: (_has(ls, "resolvctl: permission denied") and _last(ls, "1")))

            con.type_line("exit")
            tail = con.drain(timeout)
            try:
                qrc = proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                qrc = None
            rc |= _ok(_in_order(tail, EXIT_MARKERS) and qrc == 0,
                      "`exit`: rzsh returns to init (mode=shell) and the VM powers off",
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
