"""The /bin/rperf test, typed at rzsh (harland/tools/session_suite.py):

  rperf --help ; echo $?             the usage, exit 0
  rperf --help | wc                  the usage is on stdout: wc counts 3 lines
  rperf -c 10.0.2.2 -p P -n 1048576  to HOST_RPERF -s on the host's loopback
                                     (slirp's 10.0.2.2); both ends report
                                     1048576 bytes and the guest exits 0
  rperf -s -p 0                      the guest reports the port netd picked;
                                     the monitor's hostfwd_add forwards a host
                                     port to it and HOST_RPERF -c sends
                                     1048576 bytes; both ends report them
"""

from __future__ import annotations

import os
import re
import subprocess
import sys

HARLAND_TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "..", "..", "harland", "tools")
sys.path.insert(0, os.path.abspath(HARLAND_TOOLS))
from shell_session import (  # noqa: E402,F401  matrix.py takes NETD_CONFIGURED from here
    Console, NETD_CONFIGURED, PROMPT, before_prompt, _lines, _listing, _ok,
)
from session_guest import Monitor, free_port  # noqa: E402

N_BYTES = 1048576
SUMMARY = re.compile(r"rperf: (\d+) bytes \d+\.\d{3} s \d+ bits/sec")
HOST_WAIT = 60.0


def bytes_reported(text: str) -> int | None:
    """The byte count of the summary line in `text`, or None without one."""
    found = SUMMARY.findall(text)
    return int(found[-1]) if found else None


def host_server(rperf: str) -> tuple[subprocess.Popen, int] | None:
    """HOST_RPERF -s on a port the kernel picks, and that port."""
    proc = subprocess.Popen([rperf, "-s", "-p", "0"], stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)
    line = proc.stdout.readline()
    m = re.match(r"rperf: listening (\d+)", line)
    if m is None:
        proc.kill()
        proc.wait()
        return None
    return proc, int(m.group(1))


def session(con: Console, mon: Monitor, rperf: str, timeout: float) -> int:
    rc = 0

    def run(command: str) -> list[str] | None:
        con.type_line(command)
        out = con.expect(PROMPT, timeout)
        if out is None:
            return None
        return _listing(_lines(before_prompt(out)))

    ls = run("rperf --help ; echo $?")
    rc |= _ok(ls is not None and any("rperf -s [-p PORT]" in x for x in ls)
              and ls[-1] == "0",
              "`rperf --help` prints the usage and exits 0", "\n".join(ls or []).encode())
    # The usage is every line before the exit status; wc must count the same
    # lines through a pipe, which only holds if the usage goes to stdout.
    usage_lines = len(ls) - 1 if ls else 0
    ls = run("rperf --help | wc")
    rc |= _ok(usage_lines > 0 and ls is not None and len(ls) > 0
              and ls[-1].split()[:1] == [str(usage_lines)],
              "`rperf --help` writes its usage to stdout", "\n".join(ls or []).encode())

    # The guest connects out to a host server.
    started = host_server(rperf)
    if started is None:
        return rc | _ok(False, "the host rperf listens")
    server, port = started
    ls = run(f"rperf -c 10.0.2.2 -p {port} -n {N_BYTES} ; echo $?")
    try:
        out, _ = server.communicate(timeout=HOST_WAIT)
    except subprocess.TimeoutExpired:
        server.kill()
        out, _ = server.communicate()
    text = "\n".join(ls or [])
    rc |= _ok(ls is not None and bytes_reported(text) == N_BYTES and ls[-1] == "0",
              f"`rperf -c 10.0.2.2 -n {N_BYTES}`: the guest client reports the bytes and exits 0",
              text.encode())
    rc |= _ok(bytes_reported(out) == N_BYTES and server.returncode == 0,
              "the host server received every byte the guest sent", out.encode())

    # The guest listens on a port netd picks; the host connects in through
    # a slirp forward added once that port is known.
    con.type_line("rperf -s -p 0")
    head = con.expect(b"rperf: listening ", timeout)
    tail = con.expect(b"\n", timeout) if head is not None else None
    m = re.match(rb"(\d+)", tail or b"")
    guest_port = int(m.group(1)) if m else 0
    rc |= _ok(guest_port != 0, "`rperf -s -p 0` reports the port netd bound", tail)
    if guest_port == 0:
        return rc
    fwd = free_port()
    reply = mon.command(f"hostfwd_add tcp:127.0.0.1:{fwd}-:{guest_port}")
    if "rror" in reply:
        return rc | _ok(False, "the monitor forwards a host port to the guest's", reply.encode())
    client = subprocess.run([rperf, "-c", "127.0.0.1", "-p", str(fwd), "-n", str(N_BYTES)],
                            capture_output=True, text=True, timeout=HOST_WAIT)
    # The command's echo went with the listening line, so all of this is output.
    out = con.expect(PROMPT, timeout)
    text = out.decode(errors="replace") if out else ""
    rc |= _ok(bytes_reported(client.stdout) == N_BYTES and client.returncode == 0,
              "the host client sent every byte to the guest server",
              (client.stdout + client.stderr).encode())
    rc |= _ok(bytes_reported(text) == N_BYTES,
              f"`rperf -s -p 0`: the guest server reports {N_BYTES} bytes", text.encode())
    return rc
