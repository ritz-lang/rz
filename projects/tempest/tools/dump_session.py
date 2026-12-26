#!/usr/bin/env python3
"""Drive /bin/tempest-dump in a Harland shell over the serial console.

    dump_session.py LOG TIMEOUT PAGE_PORT -- QEMU_ARGV...

Starts QEMU with COM1 on a unix socket, waits for rzsh's prompt and netd's
DHCP lease, then dumps pages from test/page_server.py, which listens on the
host's 127.0.0.1 and is the guest's 10.0.2.2 through slirp. The URLs name
example.test, which resolvd resolves through the DNS fixture
test_indium_boot.sh points /etc/resolve.toml at. Each command ends
`; echo $?`, so every check reads the exit code as well as the output:

  /moved, a 302 to the gzipped /page      the page's dump, exactly, 0
  /missing, a 404                         the server answered HTTP 404, 1
  the same under confine --no-resolver    no resolver capability, 1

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

HARLAND_TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "..", "..", "harland", "tools")
sys.path.insert(0, os.path.abspath(HARLAND_TOOLS))
from shell_session import (  # noqa: E402
    Console, EXIT_MARKERS, NETD_CONFIGURED, PROMPT, before_prompt, _in_order, _lines,
    _listing, _ok,
)

# tempest-dump's exit status when a page cannot be loaded (DumpExit in lib/dump_cli.ritz).
EXIT_FAILED = "1"

# What tempest-dump prints for page_server.py's /page, fetched from BASE: the
# hosted binary's output for the same page, with the link resolved against
# the address the redirect ended at.
PAGE_DUMP = (
    "Served\n"
    "======\n"
    "\n"
    "Over HTTP[1], café.\n"
    "\n"
    "References\n"
    "\n"
    "   1. {base}/next\n"
)


def _output(out: bytes) -> str:
    """Everything a command printed, the echoed command line and the prompt
    dropped, blank lines and indentation kept."""
    text = before_prompt(out).decode(errors="replace").replace("\r", "")
    return text.split("\n", 1)[1] if "\n" in text else ""


def _has(lines: list[str], needle: str) -> bool:
    return any(needle in line for line in lines)


def main(argv: list[str]) -> int:
    if len(argv) < 5 or argv[3] != "--":
        print("usage: dump_session.py LOG TIMEOUT PAGE_PORT -- QEMU_ARGV...",
              file=sys.stderr)
        return 2
    log_path, timeout = argv[0], float(argv[1])
    base = f"http://example.test:{argv[2]}"
    qemu = argv[4:]

    # Under /tmp, not TMPDIR: a gate's TMPDIR can overrun sun_path.
    sock_dir = tempfile.mkdtemp(prefix="rz_tempest_", dir=os.environ.get("SOCK_DIR", "/tmp"))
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
                con.type_line(f"{command} ; echo $?")
                out = con.expect(PROMPT, timeout)
                if out is None:
                    print(f"FAIL: `{command}`: no prompt afterwards within {timeout:.0f}s")
                    rc = 1
                    return
                rc |= _ok(check(out), what, out)

            # A guest service may log to the console before the first
            # command's output, so the dump is the output's tail.
            want = PAGE_DUMP.format(base=base) + "0\n"
            run(f"tempest-dump {base}/moved",
                "tempest-dump: the redirected, gzipped page's dump, exactly, exit 0",
                lambda out: _output(out).endswith(want))

            def failed(out: bytes, why: str) -> bool:
                lines = _listing(_lines(before_prompt(out)))
                return _has(lines, why) and bool(lines) and lines[-1] == EXIT_FAILED

            run(f"tempest-dump {base}/missing",
                "tempest-dump: a 404 is reported and exits 1",
                lambda out: failed(out, "the server answered HTTP 404"))
            run(f"confine --no-resolver -- tempest-dump {base}/page",
                "tempest-dump without the resolver capability says so and exits 1",
                lambda out: failed(out, "no resolver capability"))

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
