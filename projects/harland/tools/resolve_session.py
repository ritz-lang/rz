#!/usr/bin/env python3
"""Drive /bin/resolve under two resolver profiles, and /bin/grab by name,
over the serial console.

    resolve_session.py LOG TIMEOUT DEFAULT_ANSWER CORP_ANSWER HTTP_PORT -- QEMU_ARGV...

Starts QEMU with COM1 on a unix socket, waits for rzsh's prompt and netd's
DHCP lease, then types:

  resolve example.test                             DEFAULT_ANSWER, exit 0
  confine --resolver corp -- resolve example.test  CORP_ANSWER, exit 0
  confine --no-resolver -- resolve example.test    no resolver capability, exit 2
  confine --no-resolver -- resolve 10.0.2.2        10.0.2.2, exit 0
  grab http://example.test:HTTP_PORT/hello         the host's file, exit 0
  confine --no-resolver -- grab http://example.test:HTTP_PORT/hello
                                                   no resolver capability, exit 6

The two answers come from two host fixtures that test_resolve_boot.sh points
the default and `corp` profiles at, so each answer shows which profile
resolvd applied to the process that asked. The default answer is the host,
where test_resolve_boot.sh serves HELLO_BODY on HTTP_PORT.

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

# resolve's exit status without a resolver capability (dns/harland src/resolve_cli.ritz).
EXIT_NO_RESOLVER = "2"
# grab's exit status for a host that does not resolve (grab lib/exit.ritz).
GRAB_EXIT_RESOLVE = "6"
# The file test_resolve_boot.sh serves for grab.
HELLO_BODY = "hello from the host"


def _has(lines: list[str], needle: str) -> bool:
    return any(needle in line for line in lines)


def main(argv: list[str]) -> int:
    if len(argv) < 7 or argv[5] != "--":
        print("usage: resolve_session.py LOG TIMEOUT DEFAULT_ANSWER CORP_ANSWER "
              "HTTP_PORT -- QEMU_ARGV...", file=sys.stderr)
        return 2
    log_path, timeout = argv[0], float(argv[1])
    default_answer, corp_answer = argv[2], argv[3]
    hello_url = f"http://example.test:{argv[4]}/hello"
    qemu = argv[6:]

    # Under /tmp, not TMPDIR: a gate's TMPDIR can overrun sun_path.
    sock_dir = tempfile.mkdtemp(prefix="rz_resolve_", dir=os.environ.get("SOCK_DIR", "/tmp"))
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

            # A guest service may log to the console while a command runs,
            # so a check looks for its lines rather than the whole listing.
            def run(command: str, what: str, check) -> None:
                nonlocal rc
                con.type_line(f"{command} ; echo $?")
                out = con.expect(PROMPT, timeout)
                if out is None:
                    print(f"FAIL: `{command}`: no prompt afterwards within {timeout:.0f}s")
                    rc = 1
                    return
                lines = _listing(_lines(before_prompt(out)))
                rc |= _ok(check(lines), what, out)

            def answered(lines: list[str], want: str, other: str, status: str) -> bool:
                return want in lines and other not in lines and bool(lines) and lines[-1] == status

            run("resolve example.test",
                "default profile: example.test is the default fixture's answer",
                lambda ls: answered(ls, default_answer, corp_answer, "0"))
            run("confine --resolver corp -- resolve example.test",
                "corp profile: the same name is the corp fixture's answer",
                lambda ls: answered(ls, corp_answer, default_answer, "0"))

            run("confine --no-resolver -- resolve example.test",
                "no capability: resolve reports NoResolver and exits 2",
                lambda ls: (_has(ls, "no resolver capability")
                            and bool(ls) and ls[-1] == EXIT_NO_RESOLVER))
            run("confine --no-resolver -- resolve 10.0.2.2",
                "no capability: a literal address still resolves to itself",
                lambda ls: "10.0.2.2" in ls and bool(ls) and ls[-1] == "0")

            run(f"grab {hello_url}",
                "grab: a name resolvd resolves is fetched",
                lambda ls: HELLO_BODY in ls and bool(ls) and ls[-1] == "0")
            run(f"confine --no-resolver -- grab {hello_url}",
                "grab without the capability says so and exits 6",
                lambda ls: (_has(ls, "no resolver capability")
                            and not _has(ls, "not available yet")
                            and bool(ls) and ls[-1] == GRAB_EXIT_RESOLVE))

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
