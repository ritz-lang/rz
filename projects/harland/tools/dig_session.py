#!/usr/bin/env python3
"""Drive /bin/dig in a Harland shell over the serial console (AGAST #5123).

    dig_session.py LOG TIMEOUT DNS_PORT -- QEMU_ARGV...
    dig_session.py LOG TIMEOUT lease -- QEMU_ARGV...

Starts QEMU with COM1 on a unix socket, waits for rzsh's prompt and netd's
DHCP lease, then types DNS lookups.  Given a DNS_PORT, the guest is on slirp
and names the hermetic fixture as its @server:

  dig @10.0.2.2 -p DNS_PORT example.test A     A 93.184.216.34
  dig @10.0.2.2 -p DNS_PORT example.test MX    MX 10 mail.example.test.
  dig @10.0.2.2 -p DNS_PORT -x 10.0.2.2        PTR host.example.test.
  dig @10.0.2.2 -p DNS_PORT +short example.test A   93.184.216.34 only
  dig @10.0.2.2 -p DNS_PORT nxdomain.test A    status: NXDOMAIN, exit 0
  dig @10.0.2.2 -p DNS_PORT truncated.test A   TC on UDP and TCP: the tc flag, exit 0
  dig @10.0.2.2 -p DNS_PORT big.example.test A          TC on UDP, retried over
                                               TCP: 40 A records, (TCP), exit 0
  dig @10.0.2.2 -p DNS_PORT +ignore big.example.test A  the tc flag, no retry, exit 0
  dig @10.0.2.2 -p DNS_PORT +tcp example.test A         93.184.216.34, (TCP)

With DIG_V6_FIXTURE=1 in the environment (the fixture also answers UDP on
the host's [::1]), the guest asks over IPv6 too; slirp maps its fec0::2 to
the host's loopback, as it maps 10.0.2.2:

  dig @fec0::2 -p DNS_PORT example.test AAAA   AAAA 2001:db8::5eed, exit 0

and slirp's IPv6 forwarder fec0::3 is asked for `localhost` AAAA, logged
but not required.

A truncated answer exits 0 and shows only in its `tc` flag, as with BIND's
dig.  Slirp maps the guest's 10.0.2.2 to the host's loopback, so the Ritz
fixture (projects/dns's `fixture`) can listen on 127.0.0.1:DNS_PORT with no
internet.  The slirp forwarder 10.0.2.3 is also asked for `localhost`; its
answer is logged but not required, because it depends on the host's
resolver.

Given `lease`, the guest is on fakelan (projects/fakelan), whose DHCP lease
names DNS server 10.0.2.3, and dig names no server, so it asks the lease's:

  dig example.test          A 10.0.2.103 from SERVER 10.0.2.3#53, exit 0
  dig +short example.test   10.0.2.103 only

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


def _has(lines: list[str], needle: str) -> bool:
    return any(needle in line for line in lines)


def _last(lines: list[str], want: str) -> bool:
    return bool(lines) and lines[-1] == want


def fixture_checks(run, con: Console, dns_port: int, timeout: float) -> None:
    """The slirp boot's lookups, each naming the fixture as @server."""
    base = f"@10.0.2.2 -p {dns_port}"
    run(f"dig {base} example.test A ; echo $?",
        "dig A: example.test answers 93.184.216.34 through slirp",
        lambda ls: (_has(ls, "status: NOERROR")
                    and _has(ls, "ANSWER SECTION")
                    and _has(ls, "93.184.216.34")
                    and _last(ls, "0")))
    run(f"dig {base} example.test MX ; echo $?",
        "dig MX: example.test answers 10 mail.example.test., NS and A beside it",
        lambda ls: (_has(ls, "status: NOERROR")
                    and _has(ls, "MX") and _has(ls, "10 mail.example.test.")
                    and _has(ls, "AUTHORITY SECTION")
                    and _has(ls, "ADDITIONAL SECTION")
                    and _last(ls, "0")))
    run(f"dig {base} -x 10.0.2.2 ; echo $?",
        "dig -x: 10.0.2.2 reverses to a PTR for host.example.test",
        lambda ls: (_has(ls, "2.2.0.10.in-addr.arpa.")
                    and _has(ls, "PTR")
                    and _has(ls, "PTR") and _has(ls, "host.example.test.")
                    and _last(ls, "0")))
    run(f"dig {base} +short example.test A ; echo $?",
        "dig +short: one rdata line, 93.184.216.34",
        lambda ls: ls == ["93.184.216.34", "0"])
    run(f"dig {base} nxdomain.test A ; echo $?",
        "dig NXDOMAIN: status: NXDOMAIN, exit 0",
        lambda ls: (_has(ls, "status: NXDOMAIN") and _last(ls, "0")))
    run(f"dig {base} truncated.test A ; echo $?",
        "dig TC: still truncated over TCP, the tc flag says so, exit 0",
        lambda ls: (_has(ls, ";; flags: qr tc rd ra;")
                    and _has(ls, "(TCP)")
                    and _last(ls, "0")))
    run(f"dig {base} big.example.test A ; echo $?",
        "dig TC retry: the truncated UDP answer is asked again over TCP",
        lambda ls: (_has(ls, ";; Truncated, retrying in TCP mode.")
                    and _has(ls, "10.0.0.1")
                    and _has(ls, "10.0.0.40")
                    and _has(ls, "(TCP)")
                    and _last(ls, "0")))
    run(f"dig {base} +ignore big.example.test A ; echo $?",
        "dig +ignore: the truncated UDP answer is kept, exit 0",
        lambda ls: (_has(ls, ";; flags: qr tc rd ra;")
                    and not _has(ls, "retrying in TCP mode")
                    and not _has(ls, "10.0.0.40")
                    and _has(ls, "(UDP)")
                    and _last(ls, "0")))
    run(f"dig {base} +tcp example.test A ; echo $?",
        "dig +tcp: example.test answers 93.184.216.34 over TCP",
        lambda ls: (_has(ls, "93.184.216.34")
                    and _has(ls, "(TCP)")
                    and _last(ls, "0")))

    if os.environ.get("DIG_V6_FIXTURE") == "1":
        run(f"dig @fec0::2 -p {dns_port} example.test AAAA ; echo $?",
            "dig AAAA over IPv6: fec0::2 (the host's ::1) answers 2001:db8::5eed",
            lambda ls: (_has(ls, "status: NOERROR")
                        and _has(ls, "ANSWER SECTION")
                        and _has(ls, "AAAA")
                        and _has(ls, "2001:db8::5eed")
                        and _last(ls, "0")))
    else:
        print("INFO: the fixture has no [::1] carrier; dig over IPv6 not asked")

    # Optional: slirp's own forwarders. They need the host's resolver,
    # so their answers are logged, never required.
    _info(con, timeout, "dig @10.0.2.3 +timeout=2 +tries=1 localhost A",
          "slirp 10.0.2.3 localhost A")
    _info(con, timeout, "dig @fec0::3 +timeout=2 +tries=1 localhost AAAA",
          "slirp fec0::3 localhost AAAA")


def _info(con: Console, timeout: float, command: str, what: str) -> None:
    """Run `command` and log its last lines; nothing is required of it."""
    con.type_line(f"{command} ; echo $?")
    out = con.expect(PROMPT, timeout)
    if out is None:
        print(f"INFO: {what} check got no prompt; not required")
    else:
        lines = _listing(_lines(before_prompt(out)))
        print(f"INFO: {what} -> {lines[-6:]!r}")


def lease_checks(run) -> None:
    """The fakelan boot's lookups, naming no server: the lease's answers."""
    run("dig example.test ; echo $?",
        "dig with no @server: the lease's 10.0.2.3 answers 10.0.2.103",
        lambda ls: (_has(ls, "status: NOERROR")
                    and _has(ls, "ANSWER SECTION")
                    and _has(ls, "10.0.2.103")
                    and _has(ls, ";; SERVER: 10.0.2.3#53(10.0.2.3) (UDP)")
                    and _last(ls, "0")))
    run("dig +short example.test ; echo $?",
        "dig +short with no @server: one rdata line, 10.0.2.103",
        lambda ls: ls == ["10.0.2.103", "0"])


def main(argv: list[str]) -> int:
    if len(argv) < 5 or argv[3] != "--":
        print("usage: dig_session.py LOG TIMEOUT DNS_PORT|lease -- QEMU_ARGV...",
              file=sys.stderr)
        return 2
    log_path, timeout = argv[0], float(argv[1])
    dns_port = None if argv[2] == "lease" else int(argv[2])
    qemu = argv[4:]

    # Under /tmp, not TMPDIR: a gate's TMPDIR can overrun sun_path.
    sock_dir = tempfile.mkdtemp(prefix="rz_dig_", dir=os.environ.get("SOCK_DIR", "/tmp"))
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
            time.sleep(1.0)          # let the lease line and its prompt redraw land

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

            if dns_port is None:
                lease_checks(run)
            else:
                fixture_checks(run, con, dns_port, timeout)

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
