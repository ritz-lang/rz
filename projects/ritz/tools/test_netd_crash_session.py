"""netd_crash_session.servers_return: a server that never listens again is
reported with its own last console lines, whenever it printed them.

A server that gave up during the crash loop says why there ("[valet] cannot
attach ...", "sshd: no network service"), long before the way back looks
for it, so the tail of the console since the way back never holds it.

The console here is a fake holding the lines of a failed gate run; every
wait on it times out at once, so no guest is booted.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "projects/harland/tools"))

import netd_crash_session as ncs  # noqa: E402

# The crash loop's last two kills in train-8b51ecd09897-1, then the way back.
SEEN = (
    b"[valet] listening on port 80\r\n"
    b"sshd: listening on port 22\r\n"
    b"[netd] configured 10.0.2.15\r\n"
    b"[netd_crasher] killed netd pid 25\r\n"
    b"[valet] cannot attach to the network service: no network service\r\n"
    b"sshd: no network service\r\n"
    b"/> [svcd] netd exited 137\r\n"
    b"[svcd] restarting netd in 4000 ms\r\n"
    + b"[svcd] noise to push the servers' lines out of any tail\r\n" * 20
)


class FakeConsole:
    def __init__(self, seen: bytes):
        self.seen = seen

    def _recv(self) -> bool:
        return False


def test_a_server_that_never_returns_is_reported_with_its_last_lines(capsys):
    guest = ncs.Guest(FakeConsole(SEEN))
    servers = [
        ncs.Server("valet", 80, b"[valet] listening on port 80", b"", b"HTTP/1.1 200", b"[valet] "),
        ncs.Server("sshd", 22, b"sshd: listening on port 22", b"", b"SSH-2.0-", b"sshd: "),
    ]
    rc = ncs.servers_return(guest, servers, len(SEEN), "after the way back")
    out = capsys.readouterr().out
    assert rc == 1
    valet = next(line for line in out.splitlines() if "valet listens again" in line)
    sshd = next(line for line in out.splitlines() if "sshd listens again" in line)
    assert valet.startswith("FAIL") and "cannot attach to the network service" in valet
    assert sshd.startswith("FAIL") and "sshd: no network service" in sshd
    assert "svcd" not in valet and "valet" not in sshd


def test_a_server_that_printed_nothing_says_so(capsys):
    guest = ncs.Guest(FakeConsole(b"[svcd] restarting netd in 4000 ms\r\n"))
    server = ncs.Server("valet", 80, b"[valet] listening on port 80", b"", b"HTTP/1.1 200", b"[valet] ")
    assert server.said(guest.con.seen) == b""


CUT_START = (
    b"[netd_crasher] killed netd pid 4\r\n"
    b"[svcd] started n[    9.595075] [device] nic: owner pid 4 told to exit for pid 7\r\n"
    b"etd pid 7 job 6 from /bin/netd\r\n"
    b"[netd] configured 10.0.2.15\r\n"
)


def test_a_start_line_the_kernel_cut_is_found_and_the_wait_after_it_goes_on():
    guest = ncs.Guest(FakeConsole(CUT_START))
    killed = guest.wait(ncs.KILLED, 0)
    started = guest.wait(ncs.STARTED, killed.end())
    assert started is not None and started.group(1) == b"7"
    assert guest.netd_pid() == 7
    assert guest.wait(ncs.LEASE, started.end()) is not None
