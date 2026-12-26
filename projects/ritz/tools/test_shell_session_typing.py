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
from case_table import assert_rows  # noqa: E402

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


def _a_line_is_typed_at_once():
    con, guest = _pair()
    start = time.monotonic()
    con.type_line(LINE)
    took = time.monotonic() - start
    assert _read(guest, len(LINE) + 1) == (LINE + "\r").encode()
    assert took < 0.1, f"{len(LINE) + 1} bytes took {took:.2f} s"


def _a_burst_the_size_of_the_guest_line_is_typed():
    con, guest = _pair()
    con.type_bytes(b"x" * ss.TYPE_BURST_MAX)
    assert _read(guest, ss.TYPE_BURST_MAX) == b"x" * ss.TYPE_BURST_MAX


def _a_burst_longer_than_the_guest_line_is_refused_and_nothing_is_sent():
    con, guest = _pair()
    try:
        con.type_bytes(b"x" * (ss.TYPE_BURST_MAX + 1))
    except ValueError as exc:
        assert "257 bytes typed at once" in str(exc), exc
    else:
        raise AssertionError("a 257-byte burst was not refused")
    guest.setblocking(False)
    try:
        sent = guest.recv(1)
    except BlockingIOError:
        return
    raise AssertionError(f"the refused burst still sent {sent!r}")


def _a_guest_that_hung_up_takes_nothing():
    con, guest = _pair()
    guest.close()
    con.type_line("exit")


def _deckards_checkout_check_types_long_paths_in_lines_that_fit():
    """deckard_session.checkout_matches batches paths by bytes: four long
    names would not fit one line, and every file is still checked once."""
    import deckard_session
    want = {f"projects/deckard/lib/object/{'n' * 50}_{i}.ritz": "0" * 64 for i in range(9)}
    typed: list[str] = []
    deckard_session.checkout_matches(lambda line, what, check: typed.append(line),
                                     want, "/tmp/scplike", "clone")
    assert all(len(line) + 1 <= ss.TYPE_BURST_MAX for line in typed), typed
    named = [w for line in typed for w in line.split()[1:]]
    assert sorted(named) == sorted(f"/tmp/scplike/{p}" for p in want)


@pytest.mark.unit
def test_type_bytes_sends_a_burst_at_once_up_to_the_guest_line():
    """One row per case; a failure names each row that failed."""
    assert_rows(lambda case: case(), [
        ("a line is typed at once", (_a_line_is_typed_at_once,)),
        ("a burst the size of the guest line is typed", (_a_burst_the_size_of_the_guest_line_is_typed,)),
        ("a burst longer than the guest line is refused and nothing is sent",
         (_a_burst_longer_than_the_guest_line_is_refused_and_nothing_is_sent,)),
        ("a guest that hung up takes nothing", (_a_guest_that_hung_up_takes_nothing,)),
        ("deckard's checkout check types long paths in lines that fit",
         (_deckards_checkout_check_types_long_paths_in_lines_that_fit,)),
    ])
