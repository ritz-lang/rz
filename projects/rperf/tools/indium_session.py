#!/usr/bin/env python3
"""Drive /bin/rperf in an Indium shell over the serial console.

    indium_session.py LOG TIMEOUT HOST_RPERF -- QEMU_ARGV...

Starts QEMU with COM1 and the HMP monitor on unix sockets, waits for rzsh's
prompt, netd's DHCP lease and resolvd's lease servers, then types:

  rperf --help ; echo $?             the usage, exit 0
  rperf --help | wc                  the usage is on stdout: wc counts 3 lines
  rperf -c 10.0.2.2 -p P -n 1048576  to HOST_RPERF -s on the host's loopback
                                     (slirp's 10.0.2.2); both ends report
                                     1048576 bytes and the guest exits 0
  rperf -s -p 0                      the guest reports the port netd picked;
                                     the monitor's hostfwd_add forwards a host
                                     port to it and HOST_RPERF -c sends
                                     1048576 bytes; both ends report them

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

HARLAND_TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "..", "..", "harland", "tools")
sys.path.insert(0, os.path.abspath(HARLAND_TOOLS))
from shell_session import (  # noqa: E402
    Console, EXIT_MARKERS, NETD_CONFIGURED, PROMPT, before_prompt, _in_order, _lines,
    _listing, _ok,
)

N_BYTES = 1048576
# resolvd's line once it follows the lease (dns/harland/src/resolvd.ritz).
RESOLVD_LEASE = b"[resolvd] lease servers:"
SUMMARY = re.compile(r"rperf: (\d+) bytes \d+\.\d{3} s \d+ bits/sec")
HOST_WAIT = 60.0


def bytes_reported(text: str) -> int | None:
    """The byte count of the summary line in `text`, or None without one."""
    found = SUMMARY.findall(text)
    return int(found[-1]) if found else None


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Monitor:
    """QEMU's human monitor on a unix socket: one command, its echo read."""

    def __init__(self, conn: socket.socket):
        self.sock = conn
        self.sock.settimeout(10)
        self._read_until(b"(qemu) ")

    def _read_until(self, marker: bytes) -> bytes:
        got = b""
        while marker not in got:
            chunk = self.sock.recv(4096)
            if not chunk:
                break
            got += chunk
        return got

    def command(self, line: str) -> str:
        self.sock.sendall((line + "\n").encode())
        return self._read_until(b"(qemu) ").decode(errors="replace")

    def close(self) -> None:
        self.sock.close()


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


def main(argv: list[str]) -> int:
    if len(argv) < 5 or argv[3] != "--":
        print("usage: indium_session.py LOG TIMEOUT HOST_RPERF -- QEMU_ARGV...",
              file=sys.stderr)
        return 2
    log_path, timeout, rperf = argv[0], float(argv[1]), argv[2]
    qemu = argv[4:]

    # Under /tmp, not TMPDIR: a gate's TMPDIR can overrun sun_path.
    sock_dir = tempfile.mkdtemp(prefix="rz_rperf_", dir=os.environ.get("SOCK_DIR", "/tmp"))
    con_path = os.path.join(sock_dir, "con.sock")
    mon_path = os.path.join(sock_dir, "mon.sock")
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(con_path)
    srv.listen(1)
    srv.settimeout(30)
    mon_srv = socket.socket(socket.AF_UNIX)
    mon_srv.bind(mon_path)
    mon_srv.listen(1)
    mon_srv.settimeout(30)
    qemu += ["-chardev", f"socket,id=con,path={con_path}",
             "-serial", "none",
             "-device", "isa-serial,chardev=con,iobase=0x3f8,irq=4,baudbase=921600",
             "-monitor", f"unix:{mon_path}"]
    try:
        proc = subprocess.Popen(qemu, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except OSError as e:
        print(f"SETUP ERROR: could not start QEMU: {e}", file=sys.stderr)
        return 3

    mon = None
    try:
        try:
            conn, _ = srv.accept()
            mon_conn, _ = mon_srv.accept()
        except TimeoutError:
            err = proc.stderr.read().decode(errors="replace") if proc.poll() is not None else ""
            print(f"FAIL: QEMU never connected its serial port and monitor {err.strip()}")
            return 1
        mon = Monitor(mon_conn)
        with open(log_path, "wb") as log:
            con = Console(conn, log)
            if con.expect(PROMPT, timeout) is None:
                print(f"FAIL: no rzsh prompt within {timeout:.0f}s")
                return 1
            if NETD_CONFIGURED not in con.seen and con.expect(NETD_CONFIGURED, timeout) is None:
                print(f"FAIL: netd logged no DHCP lease within {timeout:.0f}s")
                return 1
            # resolvd logs the lease's servers once it sees them, after netd;
            # a line of it after the prompt would read as the first
            # command's output.
            if RESOLVD_LEASE not in con.seen and con.expect(RESOLVD_LEASE, timeout) is None:
                print(f"FAIL: resolvd logged no lease servers within {timeout:.0f}s")
                return 1
            if not con.fresh_prompt(timeout):
                print(f"FAIL: no rzsh prompt after the lease within {timeout:.0f}s")
                return 1
            rc = session(con, mon, rperf, timeout)
            con.type_line("exit")
            tail = con.drain(timeout)
            try:
                qrc = proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                qrc = None
            rc |= _ok(_in_order(tail, EXIT_MARKERS) and qrc == 0,
                      "`exit`: rzsh returns to init (mode=shell) and the VM powers off",
                      tail)
            return rc
    finally:
        if mon is not None:
            mon.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        srv.close()
        mon_srv.close()
        for p in (con_path, mon_path):
            try:
                os.unlink(p)
            except OSError:
                pass
        try:
            os.rmdir(sock_dir)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
