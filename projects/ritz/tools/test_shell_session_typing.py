"""shell_session.Console.type_bytes: a burst goes out at once, up to what the
guest's line discipline holds.

QEMU's UART takes bytes from the socket only as its FIFO frees, so there is
no need to pace them; the limit is the guest's 256-byte edit line and echo
queue (projects/harland/kernel/src/tty/ldisc.ritz). The guest end here is the
other half of a socket pair, so no guest is booted.
"""

from __future__ import annotations

import io
import socket
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "projects/harland/tools"))

import shell_session as ss  # noqa: E402

# A line as long as login_session.py's longest, typed at the old 20 ms a byte,
# took 1.2 s.
LINE = "echo '    println(\"{adler32(text.ptr, text.len)}\")' >> checksum/src/main.ritz"


def _pair() -> tuple[ss.Console, socket.socket]:
    ours, guest = socket.socketpair()
    guest.settimeout(2)
    return ss.Console(ours, io.BytesIO()), guest


def _read(guest: socket.socket, n: int) -> bytes:
    got = b""
    while len(got) < n:
        got += guest.recv(n - len(got))
    return got


@pytest.mark.unit
def test_a_line_is_typed_at_once():
    con, guest = _pair()
    start = time.monotonic()
    con.type_line(LINE)
    took = time.monotonic() - start
    assert _read(guest, len(LINE) + 1) == (LINE + "\r").encode()
    assert took < 0.1, f"{len(LINE) + 1} bytes took {took:.2f} s"


@pytest.mark.unit
def test_a_burst_the_size_of_the_guest_line_is_typed():
    con, guest = _pair()
    con.type_bytes(b"x" * ss.TYPE_BURST_MAX)
    assert _read(guest, ss.TYPE_BURST_MAX) == b"x" * ss.TYPE_BURST_MAX


@pytest.mark.unit
def test_a_burst_longer_than_the_guest_line_is_refused_and_nothing_is_sent():
    con, guest = _pair()
    with pytest.raises(ValueError, match="257 bytes typed at once"):
        con.type_bytes(b"x" * (ss.TYPE_BURST_MAX + 1))
    guest.setblocking(False)
    with pytest.raises(BlockingIOError):
        guest.recv(1)


@pytest.mark.unit
def test_a_guest_that_hung_up_takes_nothing():
    con, guest = _pair()
    guest.close()
    con.type_line("exit")
