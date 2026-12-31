#!/usr/bin/env python3
"""Kill netd under traffic in an Indium shell, then kill it until svcd gives up.

    netd_crash_session.py LOG TIMEOUT SSH_PORT SSH_USER TICKER -- QEMU_ARGV...

Waits for rzsh's prompt and the lease of svcd's netd, then:

  one crash    `ssh ... 10.0.2.2 TICKER &` prints a line every 200 ms and
               `rperf -c 10.0.2.2 -n BYTES &` streams to a sink here. The sink
               stops reading its first connection after HELD_AT bytes, so
               the stream is certainly open when netd is killed: the shell
               makes TRIGGER, and /test/netd_crasher, which may kill what
               svcd started, does the rest. svcd must start another netd after
               250 ms; rperf must reconnect and complete a whole new stream;
               ssh must report the lost connection; a slow ping, idle between
               two probes, must report it too; a new ssh must work. valet
               and sshd, running throughout with a connection open, must
               listen again and answer the host.
  a loop       netd is killed each time svcd starts it. The waits must
               double (500 ms to 4 s), and the sixth crash must be the last:
               svcd logs that it gave up and starts nothing. The tools then
               see no service, and /sys/net answers an error, not a hang.
  the way back `svc restart netd` starts it again, ping is answered and
               valet and sshd, which outlived every crash, serve once more.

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
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from shell_session import FATAL, NETD_CONFIGURED, PROMPT, Console, _ok, kernel_lines_apart  # noqa: E402

TRIGGER = "/tmp/crash-netd"
BYTES = 64 * 1024 * 1024
HELD_AT = 4 * 1024 * 1024
STARTED = re.compile(rb"\[svcd\] started netd pid (\d+) ")
RESTARTING = re.compile(rb"\[svcd\] restarting netd in (\d+) ms")
KILLED = re.compile(rb"\[netd_crasher\] killed netd pid (\d+)\r?\n")
GAVE_UP = re.compile(rb"\[svcd\] netd failed: too many crashes in ten minutes")
LEASE = re.compile(re.escape(NETD_CONFIGURED))
# The waits after the first crash's 250 ms, until the budget is spent.
LOOP_WAITS_MS = (500, 1000, 2000, 4000)
# How long after giving up svcd must have started nothing: past its longest
# backoff.
QUIET_S = 9.0
STEP_S = 60.0
# Longer than the second the kernel leaves a dead netd's rings mapped, so a
# ping that slept through its interval would then read unmapped memory.
PING_INTERVAL_S = 8


class Server:
    """A server in the guest, reached through QEMU's hostfwd."""

    def __init__(self, name: str, guest_port: int, listening: bytes, request: bytes, answer: bytes,
                 says: bytes):
        self.name = name
        self.says = says
        self.guest_port = guest_port
        self.listening = re.compile(re.escape(listening))
        self.request = request
        self.answer = answer
        with socket.create_server(("127.0.0.1", 0)) as free:
            self.port = free.getsockname()[1]

    def said(self, seen: bytes, last: int = 4) -> bytes:
        """Its last `last` console lines (those holding `says`), whenever it
        printed them: why a server that gave up in the crash loop did."""
        lines = [line.strip() for line in seen.splitlines() if self.says in line]
        return b"\n".join(lines[-last:])

    def hostfwd(self) -> str:
        return f"hostfwd=tcp:127.0.0.1:{self.port}-:{self.guest_port}"

    def connect(self) -> socket.socket:
        return socket.create_connection(("127.0.0.1", self.port), timeout=15)

    def reply(self) -> bytes:
        """The first bytes it answers a new connection with."""
        try:
            with self.connect() as conn:
                conn.sendall(self.request)
                return conn.recv(256)
        except OSError as e:
            return repr(e).encode()

    def answers(self, when: str) -> int:
        got = self.reply()
        return _ok(got.startswith(self.answer), f"{self.name} answers the host {when}", got)


class Sink:
    """The host's end of rperf's streams: reads each connection to its end
    and closes it, but leaves the first one unread past HELD_AT bytes."""

    def __init__(self) -> None:
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.held = threading.Event()
        self.counts: list[int] = []
        self.whole = threading.Event()
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            conn, _ = self.listener.accept()
            self.counts.append(0)
            threading.Thread(target=self._read, args=(conn, len(self.counts) - 1),
                             daemon=True).start()

    def _read(self, conn: socket.socket, i: int) -> None:
        while data := conn.recv(65536):
            self.counts[i] += len(data)
            if i == 0 and self.counts[i] >= HELD_AT:
                self.held.set()
                threading.Event().wait()
        if self.counts[i] == BYTES:
            self.whole.set()
        conn.close()


class Guest:
    """The console, matched by regex over all it printed: the services'
    lines and background commands' output interleave with the prompt."""

    def __init__(self, con: Console):
        self.con = con
        self.unkilled = 0

    def mark(self) -> int:
        return len(self.con.seen)

    def wait(self, what: re.Pattern[bytes], since: int, timeout: float = STEP_S):
        """The first match after `since`, or None on a timeout or a panic. A
        line a kernel line cut counts whole; its place is good to a line."""
        deadline = time.monotonic() + timeout
        while True:
            seen = self.con.seen
            found = what.search(seen, since) or what.search(kernel_lines_apart(seen), since)
            if found:
                return found
            if FATAL.search(self.con.seen) or time.monotonic() > deadline:
                return None
            if not self.con._recv():
                return None

    def run(self, command: str, tag: str, timeout: float = STEP_S) -> tuple[bytes, int | None]:
        """Run `command`; what the console showed up to its status, and that."""
        since = self.mark()
        self.con.type_line(f"{command} ; echo {tag}=$?")
        done = self.wait(re.compile(rf"\n{tag}=(\d+)".encode()), since, timeout)
        return self.con.seen[since:], int(done.group(1)) if done else None

    def netd_pid(self) -> int:
        return int(STARTED.findall(kernel_lines_apart(self.con.seen))[-1])

    def crash_netd(self) -> int:
        """Have netd killed; where the console stood before."""
        since, running = self.mark(), self.netd_pid()
        self.con.type_line(f"echo now > {TRIGGER}")
        killed = self.wait(KILLED, since)
        self.unkilled |= _ok(killed is not None and int(killed.group(1)) == running,
                             f"netd pid {running} is killed", self.con.seen[since:])
        return since


def servers_return(guest: Guest, servers: list[Server], since: int, when: str) -> int:
    rc = 0
    for server in servers:
        rc |= _ok(guest.wait(server.listening, since) is not None,
                  f"{server.name} listens again {when}", server.said(guest.con.seen))
        rc |= server.answers(when)
    return rc


def one_crash(guest: Guest, servers: list[Server], ssh: str, ticker: str) -> int:
    rc = 0
    sink = Sink()
    for server in servers:
        since = guest.mark()
        guest.con.type_line(f"{server.name} &")
        if guest.wait(server.listening, since) is None:
            return _ok(False, f"{server.name} starts", guest.con.seen)
        rc |= server.answers("before the crash")
    # Left open and idle, so each server has a stream to lose.
    held = [server.connect() for server in servers]
    since = guest.mark()
    guest.con.type_line(f"{ssh} {ticker} &")
    if guest.wait(re.compile(rb"ssh-tick 3\b"), since) is None:
        return _ok(False, "ssh runs the host's ticker", guest.con.seen)
    guest.con.type_line(f"ping -i {PING_INTERVAL_S} 10.0.2.2 &")
    if guest.wait(re.compile(rb"icmp_seq=1 time="), since) is None:
        return _ok(False, "ping is answered", guest.con.seen)
    guest.con.type_line(f"rperf -c 10.0.2.2 -p {sink.port} -n {BYTES} &")
    deadline = time.monotonic() + STEP_S
    while not sink.held.is_set() and time.monotonic() < deadline:
        guest.con._recv()
    if not sink.held.is_set():
        return _ok(False, "rperf streams to the host", guest.con.seen)

    first = guest.netd_pid()
    since = guest.crash_netd()
    waited = guest.wait(RESTARTING, since)
    rc |= _ok(waited is not None and int(waited.group(1)) == 250,
              "svcd restarts the killed netd after 250 ms", guest.con.seen[since:])
    started = guest.wait(STARTED, since)
    rc |= _ok(started is not None and int(started.group(1)) != first,
              "svcd started another netd", guest.con.seen[since:])
    rc |= _ok(guest.wait(re.compile(rb"ssh: the connection was lost"), since) is not None,
              "the open ssh reports the drop", guest.con.seen[since:])
    rc |= _ok(guest.wait(re.compile(rb"rperf: network service gone; starting a new stream"),
                         since) is not None,
              "rperf reports the drop", guest.con.seen[since:])
    sent = guest.wait(re.compile(rf"rperf: {BYTES} bytes [\d.]+ s \d+ bits/sec sent".encode()), since)
    rc |= _ok(sent is not None and sink.whole.wait(5) and len(sink.counts) == 2,
              f"rperf reconnected and completed a new stream (the host read {sink.counts})",
              guest.con.seen[since:])
    rc |= _ok(guest.wait(re.compile(rb"ping: network service gone"), since) is not None,
              "a ping between two probes reports it too", guest.con.seen[since:])
    out, status = guest.run(f"{ssh} id", "NEWSSH")
    rc |= _ok(status == 0 and b"uid=" in out, "a new ssh works", out)
    rc |= servers_return(guest, servers, since, "after the crash")
    for conn in held:
        conn.close()
    return rc


def crash_loop(guest: Guest) -> int:
    rc = 0
    for want in LOOP_WAITS_MS:
        since = guest.crash_netd()
        waited = guest.wait(RESTARTING, since)
        started = guest.wait(STARTED, since) if waited else None
        rc |= _ok(started is not None and int(waited.group(1)) == want,
                  f"after the next crash svcd waits {want} ms", guest.con.seen[since:])
        # The next crash is of a netd that had come all the way up. Its lease
        # line may come before svcd's `started` line, so it counts from where
        # the killed netd ended.
        killed = guest.wait(KILLED, since)
        if started is None or killed is None or guest.wait(LEASE, killed.end()) is None:
            return _ok(False, "the restarted netd configures its lease", guest.con.seen[since:])
    since = guest.crash_netd()
    rc |= _ok(guest.wait(GAVE_UP, since) is not None,
              "the sixth crash in ten minutes: svcd gives up and says why", guest.con.seen[since:])
    rc |= _ok(guest.wait(STARTED, since, QUIET_S) is None,
              f"svcd starts no netd in the {QUIET_S:.0f} s after", guest.con.seen[since:])
    out, status = guest.run("ping -c 1 10.0.2.2", "NOPING")
    rc |= _ok(status not in (None, 0), "ping fails with no netd", out)
    out, status = guest.run("cat /sys/net/eth0/rx_packets", "NOSYS")
    rc |= _ok(status not in (None, 0), "/sys/net answers an error with no netd", out)
    return rc


def way_back(guest: Guest, servers: list[Server]) -> int:
    since = guest.mark()
    _, status = guest.run("svc restart netd", "SVC")
    rc = _ok(status == 0 and guest.wait(LEASE, since) is not None,
             "`svc restart netd` starts a netd svcd gave up on", guest.con.seen[since:])
    out, status = guest.run("ping -c 1 10.0.2.2", "PING")
    rc |= _ok(status == 0, "ping is answered through it", out)
    return rc | servers_return(guest, servers, since, "after the way back")


def main(argv: list[str]) -> int:
    if len(argv) < 7 or argv[5] != "--":
        print("usage: netd_crash_session.py LOG TIMEOUT SSH_PORT SSH_USER TICKER -- QEMU_ARGV...",
              file=sys.stderr)
        return 2
    log_path, timeout, ssh_port, ssh_user, ticker = argv[0], float(argv[1]), *argv[2:5]
    ssh = ("ssh -n -o StrictHostKeyChecking=accept-new -i /keys/id_ed25519 "
           f"-p {ssh_port} -l {ssh_user} 10.0.2.2")

    servers = [
        Server("valet", 80, b"[valet] listening on port 80", b"GET / HTTP/1.1\r\nHost: g\r\n\r\n",
               b"HTTP/1.1 200", b"[valet] "),
        Server("sshd", 22, b"sshd: listening on port 22", b"", b"SSH-2.0-", b"sshd: "),
    ]

    # Under /tmp, not TMPDIR: a gate's TMPDIR can overrun sun_path.
    with tempfile.TemporaryDirectory(prefix="rz_crash_", dir=os.environ.get("SOCK_DIR", "/tmp")) as d:
        con_path = os.path.join(d, "con.sock")
        srv = socket.socket(socket.AF_UNIX)
        srv.bind(con_path)
        srv.listen(1)
        srv.settimeout(30)
        qemu = argv[6:] + [
            "-netdev", ",".join(["user,id=net0", *(server.hostfwd() for server in servers)]),
            "-chardev", f"socket,id=con,path={con_path}", "-serial", "none",
            "-device", "isa-serial,chardev=con,iobase=0x3f8,irq=4,baudbase=921600",
            "-monitor", "none"]
        try:
            proc = subprocess.Popen(qemu, stdout=subprocess.DEVNULL)
        except OSError as e:
            print(f"SETUP ERROR: could not start QEMU: {e}", file=sys.stderr)
            return 3
        try:
            try:
                conn, _ = srv.accept()
            except TimeoutError:
                print("FAIL: QEMU never connected its serial port")
                return 1
            with open(log_path, "wb") as log:
                guest = Guest(Console(conn, log))
                up = guest.wait(PROMPT, 0, timeout)
                svcds = guest.wait(STARTED, 0, timeout) if up else None
                if svcds is None or guest.wait(LEASE, svcds.end(), timeout) is None:
                    print(f"FAIL: no prompt and lease from svcd's netd within {timeout:.0f}s")
                    return 1
                rc = one_crash(guest, servers, ssh, ticker)
                # The loop's waits only mean something after exactly one crash.
                return rc or crash_loop(guest) | way_back(guest, servers) | guest.unkilled
        finally:
            proc.kill()
            proc.wait()
            srv.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
