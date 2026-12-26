#!/usr/bin/env python3
"""Drive the DNS acceptance session over the serial console, on fakelan.

    dns_acceptance_session.py LOG TIMEOUT -- QEMU_ARGV...

Starts QEMU with COM1 on a unix socket, waits for rzsh's prompt and netd's
DHCP lease from fakelan, then types the lookups test_dns_acceptance_boot.sh
lists. fakelan's DNS server 10.0.2.N answers every A query with 10.0.2.(N+100),
so each answer names the server resolvd chose for it.

Every check prints one PASS or FAIL line. Exit 0 when every check passed, 1
otherwise, 3 when QEMU could not be started.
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
from shell_session import (  # noqa: E402
    Console, EXIT_MARKERS, NETD_CONFIGURED, PROMPT, before_prompt, _in_order, _lines,
    _listing, _ok,
)

# fakelan's addresses (projects/fakelan/lib/lan.ritz).
LEASE_DNS = "10.0.2.3"          # the first lease's DNS server
RENEWED_DNS = "10.0.2.4"        # the lease's after RENEW_TRIGGER
PROFILE_DNS = "10.0.2.5"        # corp's server in the staged resolve.toml
SPLIT_DNS = "10.0.2.6"          # split.test's server in the staged resolve.toml
RENEW_TRIGGER = "renew.lease.test"


def answer_of(server: str) -> str:
    """The A answer fakelan's DNS server `server` gives: its last octet + 100."""
    head, last = server.rsplit(".", 1)
    return f"{head}.{int(last) + 100}"


# The lease lasts 20 s and the guest renews at half of it, so the renewed
# lease lands within one lease of the trigger.
RENEWAL_WAIT = 40.0
RENEWAL_POLL = 3.0

PING_REPLY_RE = re.compile(r"^\d+ bytes from (\S+): icmp_seq=1 time=\d+\.\d{3} ms$")
GENERATION_RE = re.compile(r"^lease generation: (\d+)$")

# Exit statuses (harland nettools' ping_cli.ritz, dns/harland's src/resolve_cli.ritz).
EXIT_OK = "0"
EXIT_PING_NO_HOST = "2"


def _has(lines: list[str], needle: str) -> bool:
    return any(needle in line for line in lines)


def _status(lines: list[str]) -> str | None:
    return lines[-1] if lines else None


def _default_servers(lines: list[str]) -> str | None:
    for line in lines:
        if line.startswith("default servers: "):
            return line[len("default servers: "):]
    return None


def _generation(lines: list[str]) -> int | None:
    for line in lines:
        m = GENERATION_RE.match(line)
        if m:
            return int(m.group(1))
    return None


def main(argv: list[str]) -> int:
    if len(argv) < 4 or argv[2] != "--":
        print("usage: dns_acceptance_session.py LOG TIMEOUT -- QEMU_ARGV...", file=sys.stderr)
        return 2
    log_path, timeout = argv[0], float(argv[1])
    qemu = argv[3:]

    # Under /tmp, not TMPDIR: a gate's TMPDIR can overrun sun_path.
    sock_dir = tempfile.mkdtemp(prefix="rz_dnsacc_", dir=os.environ.get("SOCK_DIR", "/tmp"))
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
                print(f"FAIL: netd logged no DHCP lease from fakelan within {timeout:.0f}s")
                return 1
            time.sleep(1.0)          # let the lease line and its prompt redraw land

            def capture(command: str) -> list[str] | None:
                """`command`'s output lines, its exit status last; None on no prompt."""
                con.type_line(f"{command} ; echo $?")
                out = con.expect(PROMPT, timeout)
                if out is None:
                    return None
                return _listing(_lines(before_prompt(out)))

            # A guest service may log to the console while a command runs,
            # so a check looks for its lines rather than the whole listing.
            def run(command: str, what: str, check) -> list[str]:
                nonlocal rc
                lines = capture(command)
                if lines is None:
                    print(f"FAIL: `{command}`: no prompt afterwards within {timeout:.0f}s")
                    rc = 1
                    return []
                rc |= _ok(check(lines), what, "\n".join(lines).encode())
                return lines

            def answered(lines: list[str], want: str) -> bool:
                return want in lines and _status(lines) == EXIT_OK

            status = run("resolvctl status",
                         "status: the default servers are the DHCP lease's, profile corp is id 1",
                         lambda ls: ((_default_servers(ls) or "").startswith(LEASE_DNS)
                                     and _has(ls, "corp (id 1)")
                                     and _has(ls, "split.test")
                                     and _status(ls) == EXIT_OK))
            first_generation = _generation(status)

            run("resolve host.test",
                "DHCP default: host.test is the lease server's answer",
                lambda ls: answered(ls, answer_of(LEASE_DNS)))
            run("resolve www.split.test",
                "split rule: www.split.test is the rule's server's answer",
                lambda ls: answered(ls, answer_of(SPLIT_DNS)))
            run("confine --resolver corp -- resolve www.corp.test",
                "profile: corp's name is corp's own server's answer",
                lambda ls: answered(ls, answer_of(PROFILE_DNS)))
            run("confine --resolver corp -- resolve host.test",
                "profile: a name outside corp's suffixes is refused",
                lambda ls: (_has(ls, "refused") and not _has(ls, answer_of(LEASE_DNS))
                            and _status(ls) not in (None, EXIT_OK)))

            def pinged(lines: list[str], want: str) -> bool:
                replies = [m.group(1) for m in map(PING_REPLY_RE.match, lines) if m]
                return replies == [want] and _status(lines) == EXIT_OK

            run("ping -c 1 host.test",
                "ping by name: the reply comes from the address DNS gave",
                lambda ls: pinged(ls, answer_of(LEASE_DNS)))
            run("ping -c 1 nxdomain.test",
                "ping by name: a name that does not exist is Linux ping's message, exit 2",
                lambda ls: (_has(ls, "ping: nxdomain.test: Name or service not known")
                            and _status(ls) == EXIT_PING_NO_HOST))
            run("confine --resolver corp -- ping -c 1 host.test",
                "ping by name: a confined ping is refused names outside its profile",
                lambda ls: (_has(ls, "ping: host.test: Non-recoverable failure in name resolution")
                            and _status(ls) == EXIT_PING_NO_HOST))

            # The trigger's own answer still comes from the first lease's server.
            run(f"resolve {RENEW_TRIGGER}",
                "lease change: the trigger is asked of the first lease's server",
                lambda ls: answered(ls, answer_of(LEASE_DNS)))
            deadline = time.monotonic() + RENEWAL_WAIT
            renewed: list[str] = []
            while time.monotonic() < deadline:
                renewed = capture("resolvctl status") or []
                if (_default_servers(renewed) or "").startswith(RENEWED_DNS):
                    break
                time.sleep(RENEWAL_POLL)
            new_generation = _generation(renewed)
            rc |= _ok((_default_servers(renewed) or "").startswith(RENEWED_DNS)
                      and first_generation is not None and new_generation is not None
                      and new_generation > first_generation,
                      "lease change: status shows the renewed lease's server and a new generation",
                      "\n".join(renewed).encode())
            run("resolve after.test",
                "lease change: the default follows the lease to its new server",
                lambda ls: answered(ls, answer_of(RENEWED_DNS)))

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
