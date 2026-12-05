"""The TCP boot fixture's bulk sender: which ACKs count as duplicates.

projects/harland/tools/tcp_wire.py is the host peer test_tcp_boot.sh runs
against the guest. Its bulk service sends 16 MiB down with fast
retransmit on the third duplicate ACK. RFC 5681 section 2 defines a
duplicate ACK as one that acknowledges nothing new while data is
outstanding, carries no data, SYN or FIN, and advertises the same window
as the last. A pure window update is not one: counting it resends a
segment the guest already holds.

These drive the sender's ACK handling directly, with the wire replaced
by a list, so they need no QEMU, guest or build.
"""

import importlib.util
import io
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

TOOLS = Path(__file__).resolve().parents[3] / "harland" / "tools"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


tcp_wire = _load("tcp_wire")

SEGMENTS = 20
TOTAL = SEGMENTS * tcp_wire.MSS
KEY = (49152, tcp_wire.BULK_PORT)


class Sender:
    """A fixture whose bulk connection is sending, and the frames it sent."""

    def __init__(self, window: int):
        fixture = tcp_wire.Fixture.__new__(tcp_wire.Fixture)
        fixture.log = io.StringIO()
        fixture.guest_ip = tcp_wire.GUEST_IP
        fixture.checksum_drops = 0
        fixture.sent = []
        fixture.send = fixture.sent.append
        conn = tcp_wire.Conn(tcp_wire.BULK_PORT, 1000, b"\x52\x54\x00\x12\x34\x56")
        down = tcp_wire.bulk_pattern(tcp_wire.BULK_HOST_TAG, TOTAL)
        conn.bulk = tcp_wire.Bulk(TOTAL, b"", down)
        conn.bulk.sending = True
        conn.bulk.peer_wnd = window
        fixture.conns = {KEY: conn}
        self.fixture = fixture
        self.conn = conn
        self.bulk = conn.bulk

    def flush(self):
        self.fixture.bulk_send(KEY, self.conn)
        self.fixture.sent.clear()

    def ack(self, acked: int, window: int):
        self.fixture.bulk_acked(KEY, self.conn, acked, window)

    def resent(self) -> int:
        return self.bulk.retransmits


def test_three_window_updates_at_snd_una_are_not_a_fast_retransmit():
    s = Sender(window=4 * tcp_wire.MSS)
    s.flush()
    una = s.bulk.snd_una
    assert s.bulk.snd_nxt > una, "data is in flight"
    # The guest's app reads and its window opens in steps, with nothing new
    # acknowledged: each ACK is a window update.
    for window in (1 * tcp_wire.MSS, 2 * tcp_wire.MSS, 3 * tcp_wire.MSS):
        s.ack(una, window)
    assert s.resent() == 0


def test_three_identical_acks_with_data_in_flight_are_a_fast_retransmit():
    window = 4 * tcp_wire.MSS
    s = Sender(window=window)
    s.flush()
    una = s.bulk.snd_una
    for _ in range(tcp_wire.BULK_DUP_ACKS):
        s.ack(una, window)
    assert s.resent() == 1


def test_identical_acks_with_nothing_in_flight_are_not_duplicates():
    window = 4 * tcp_wire.MSS
    s = Sender(window=0)
    s.flush()
    una = s.bulk.snd_una
    assert s.bulk.snd_nxt == una, "a shut window sends nothing"
    s.bulk.peer_wnd = window
    for _ in range(tcp_wire.BULK_DUP_ACKS):
        s.bulk.snd_nxt = s.bulk.snd_una   # nothing goes out between the ACKs
        s.ack(una, window)
    assert s.resent() == 0
