#!/usr/bin/env python3
"""Drive /bin/grab in a Harland shell over the serial console.

    grab_session.py LOG TIMEOUT HTTP_PORT TLS_PORT -- QEMU_ARGV...

Starts QEMU with COM1 on a unix socket, waits for rzsh's prompt and netd's
DHCP lease, then fetches from projects/grab's hermetic fixture
(test/tls_fixture_server.py), which listens on the host's 127.0.0.1 and is
the guest's 10.0.2.2 through slirp. Each command runs with -s (the serial
console is a terminal, where the progress meter would draw) and ends
`; echo $?`, so every check reads grab's exit code as well as what it
printed:

  plain 200, a redirect chain, a gzip body          the body, 0
  --fail on a 404                                   22
  a refused port, a slow server past --max-time     7, 28
  --retry over a 500 then a 200                     the body, 0
  -o, then --range 0-9 and -C - resuming it         the files, 0
  /ca.pem fetched with -o, then https --cacert it   the body, 0
  http -> https redirect with --cacert              the body, 0
  https with only the system roots                  60
  http://[fec0::2]:HTTP_PORT/body, when the host     the body, 0
    serves [::1] (slirp maps fec0::2 to it)

The https checks verify the fixture's leaf (issued to 10.0.2.2 by a
throwaway CA) against the guest's wall clock, so they also prove the clock
is set.

Then /test/net_wait_test (harland tier1), which waits on netd's exchange the
way a program with tasks does. It asks for a line twice, and each is typed
a second later:

  a park beside an empty pipe lasts its deadline; one beside a readable
    pipe, or the terminal once a line is typed, ends there
  a task reads the typed line while another waits for the fixture's /slow

Every check prints one PASS or FAIL line. Exit 0 when every check passed, 1
otherwise, 3 when QEMU could not be started.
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

BODY = "hello grab"
RANGE_CONTENT = "0123456789abcdefghijklmnopqrstuvwxyz"
# A host port nothing listens on: slirp's connect is refused.
CLOSED_PORT = 1


def _ends(lines: list[str], want: list[str]) -> bool:
    """True when a command's output ends with exactly `want`. Only the tail
    is the command's own: a service's first log lines (resolvd's, after the
    lease) can land on the console before the first command's output."""
    return lines[-len(want):] == want


def grab_checks(run, http_port: int, tls_port: int) -> None:
    """Every fetch the guest makes, in the order they depend on each other."""
    http = f"http://10.0.2.2:{http_port}"
    https = f"https://10.0.2.2:{tls_port}"

    run(f"grab -s {http}/body ; echo $?",
        "grab http: a 200 body on stdout, exit 0",
        lambda ls: _ends(ls, [BODY, "0"]))
    run(f"grab -s {http}/redirect1 ; echo $?",
        "grab redirects: a 302 -> 301 chain ends at the body, exit 0",
        lambda ls: _ends(ls, [BODY, "0"]))
    run(f"grab -s {http}/gzip ; echo $?",
        "grab Content-Encoding: a gzip body is decoded, exit 0",
        lambda ls: _ends(ls, ["gzipped body", "0"]))
    run(f"grab -s --fail {http}/notfound ; echo $?",
        "grab --fail: a 404 exits 22",
        lambda ls: _ends(ls, ["22"]))
    run(f"grab -s http://10.0.2.2:{CLOSED_PORT}/body ; echo $?",
        "grab connect: a refused port exits 7",
        lambda ls: _ends(ls, ["7"]))
    run(f"grab -s --max-time 1 {http}/slow ; echo $?",
        "grab --max-time: a slow server exits 28",
        lambda ls: _ends(ls, ["28"]))
    run(f"grab -s --retry 2 --retry-delay 1 {http}/flaky500 ; echo $?",
        "grab --retry: a 500 is retried into the 200 body, exit 0",
        lambda ls: _ends(ls, [BODY, "0"]))

    run(f"grab -s -o /tmp/grab-body {http}/body ; echo $?",
        "grab -o: the body is written to a file, exit 0",
        lambda ls: _ends(ls, ["0"]))
    run("cat /tmp/grab-body",
        "grab -o: the file holds the body",
        lambda ls: _ends(ls, [BODY]))
    run(f"grab -s --range 0-9 -o /tmp/grab-part {http}/range ; echo $?",
        "grab --range: the first ten bytes are written, exit 0",
        lambda ls: _ends(ls, ["0"]))
    run(f"grab -s -C - -o /tmp/grab-part {http}/range ; echo $?",
        "grab -C -: the rest of the file is fetched and appended, exit 0",
        lambda ls: _ends(ls, ["0"]))
    run("cat /tmp/grab-part ; echo",
        "grab -C -: the resumed file holds the whole body once",
        lambda ls: _ends(ls, [RANGE_CONTENT]))

    run(f"grab -s -o /tmp/grab-ca.pem {http}/ca.pem ; echo $?",
        "grab: the fixture's CA bundle is fetched over http, exit 0",
        lambda ls: _ends(ls, ["0"]))
    run(f"grab -s --cacert /tmp/grab-ca.pem {https}/body ; echo $?",
        "grab https: the leaf verifies against --cacert, the body, exit 0",
        lambda ls: _ends(ls, [BODY, "0"]))
    run(f"grab -s --cacert /tmp/grab-ca.pem {https}/gzip ; echo $?",
        "grab https: a gzip body over TLS is decoded, exit 0",
        lambda ls: _ends(ls, ["gzipped body", "0"]))
    run(f"grab -s --cacert /tmp/grab-ca.pem {http}/to-tls ; echo $?",
        "grab https: an http -> https redirect is followed and verified, exit 0",
        lambda ls: _ends(ls, [BODY, "0"]))
    run(f"grab -s {https}/body ; echo $?",
        "grab https: a CA outside the trusted roots is refused, exit 60",
        lambda ls: _ends(ls, ["60"]))

    if _serves_v6(http_port):
        run(f"grab -s http://[fec0::2]:{http_port}/body ; echo $?",
            "grab http over IPv6: [fec0::2] (the host's ::1) gives the body, exit 0",
            lambda ls: _ends(ls, [BODY, "0"]))
    else:
        print("INFO: the fixture has no [::1] listener; grab over IPv6 not asked")


# What /test/net_wait_test prints when it wants a line, how many times it
# asks, and how long after each the line is typed: a wait that hears the
# terminal ends then, far from its 20 s deadline and the 5 s reply.
WAIT_ASK = b"[net_wait_test] type a line"
WAIT_ASKS = 2
WAIT_TYPE_AFTER_S = 1.0
WAIT_CHECKS = ("idle pipe", "ready pipe", "typed", "tasks")


def wait_check(con: Console, timeout: float, http_port: int) -> int:
    """Run /test/net_wait_test against the fixture's /slow, typing each line
    it asks for. Returns 0 when each of its checks passed and it exited 0."""
    con.type_line(f"/test/net_wait_test {http_port} ; echo $?")
    out = b""
    ended = False
    for _ in range(WAIT_ASKS + 1):
        got = con.expect_first((WAIT_ASK, PROMPT), timeout)
        if got is None:
            print(f"FAIL: net_wait_test: no prompt afterwards within {timeout:.0f}s")
            return 1
        which, chunk = got
        out += chunk
        if which == 1:
            ended = True
            break
        time.sleep(WAIT_TYPE_AFTER_S)
        con.type_line("typed")
    if not ended:
        return _ok(False, f"net_wait_test asks for {WAIT_ASKS} lines", out)
    lines = _listing(_lines(out[: -len(PROMPT)]))
    rc = 0
    for check in WAIT_CHECKS:
        rc |= _ok(any(line.startswith(f"[net_wait_test] {check} PASS") for line in lines),
                  f"net_wait_test: {check}", out)
    rc |= _ok(_ends(lines, ["[net_wait_test] ALL PASSED", "0"]),
              "net_wait_test: every check passed, exit 0", out)
    return rc


def _serves_v6(port: int) -> bool:
    """Whether the fixture's plain HTTP answers on the host's [::1]."""
    try:
        with socket.create_connection(("::1", port), timeout=2):
            return True
    except OSError:
        return False


def main(argv: list[str]) -> int:
    if len(argv) < 6 or argv[4] != "--":
        print("usage: grab_session.py LOG TIMEOUT HTTP_PORT TLS_PORT -- QEMU_ARGV...",
              file=sys.stderr)
        return 2
    log_path, timeout = argv[0], float(argv[1])
    http_port, tls_port = int(argv[2]), int(argv[3])
    qemu = argv[5:]

    # Under /tmp, not TMPDIR: a gate's TMPDIR can overrun sun_path.
    sock_dir = tempfile.mkdtemp(prefix="rz_grab_", dir=os.environ.get("SOCK_DIR", "/tmp"))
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

            grab_checks(run, http_port, tls_port)
            rc |= wait_check(con, timeout, http_port)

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
