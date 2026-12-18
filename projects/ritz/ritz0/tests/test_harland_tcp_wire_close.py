"""The TCP boot fixture's close: every guest FIN is acknowledged.

projects/harland/tools/tcp_wire.py is the host peer test_tcp_boot.sh runs
against the guest. After each stream closes, tcp_test checks netd's table
holds nothing but TIME_WAIT. A guest FIN the fixture never acknowledges
leaves that stream in LAST_ACK, retransmitting its FIN until it gives up
about a minute later, so the next table check passes or fails on how fast
the host is. The HTTP service is the case that matters: the fixture closes
first, so the guest's FIN is the last segment and must still be ACKed at
the sequence just past the fixture's own FIN.

These feed the fixture guest segments directly, with the wire replaced by
a list, so they need no QEMU, guest or build.
"""

import importlib.util
import io
import struct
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

GUEST_MAC = b"\x52\x54\x00\x12\x34\x56"
GUEST_PORT = 49152
GUEST_ISS = 5000
ETH_IP_HEADERS = 14 + 20


def guest_segment(dport: int, seq: int, ack: int, flags: int, payload: bytes = b"") -> bytes:
    """A guest-to-fixture TCP header and payload, as on_tcp takes it."""
    header = struct.pack("!HHIIBBHHH", GUEST_PORT, dport, seq, ack, 5 << 4, flags, 65535, 0, 0)
    return header + payload


def sent_segment(frame: bytes):
    """(seq, ack, flags, payload) of a frame the fixture sent."""
    tcp = frame[ETH_IP_HEADERS:]
    seq, ack = struct.unpack("!II", tcp[4:12])
    data_off = (tcp[12] >> 4) * 4
    return seq, ack, tcp[13], tcp[data_off:]


class Peer:
    """A fixture with no socket, and the frames it sent since the last take."""

    def __init__(self):
        fixture = tcp_wire.Fixture.__new__(tcp_wire.Fixture)
        fixture.log = io.StringIO()
        fixture.mode = "wire"
        fixture.guest_ip = tcp_wire.GUEST_IP
        fixture.conns = {}
        fixture.sent = []
        fixture.send = fixture.sent.append
        self.fixture = fixture

    def deliver(self, dport: int, seq: int, ack: int, flags: int, payload: bytes = b""):
        self.fixture.on_tcp(GUEST_MAC, tcp_wire.GUEST_IP, guest_segment(dport, seq, ack, flags, payload))

    def take(self):
        frames = [sent_segment(f) for f in self.fixture.sent]
        self.fixture.sent.clear()
        return frames

    def connect(self, dport: int) -> int:
        """Complete the handshake; the fixture's next sequence number."""
        self.deliver(dport, GUEST_ISS, 0, tcp_wire.TCP_SYN)
        [(server_iss, _, _, _)] = self.take()
        self.deliver(dport, GUEST_ISS + 1, server_iss + 1, tcp_wire.TCP_ACK)
        self.take()
        return server_iss + 1


def test_the_guest_fin_after_the_http_response_is_acknowledged():
    peer = Peer()
    server_nxt = peer.connect(tcp_wire.HTTP_PORT)
    request = b"GET /fixture HTTP/1.1\r\n\r\n"
    peer.deliver(tcp_wire.HTTP_PORT, GUEST_ISS + 1, server_nxt, tcp_wire.TCP_ACK | tcp_wire.TCP_PSH, request)
    response, fin = peer.take()
    fin_seq = fin[0]
    assert fin[2] & tcp_wire.TCP_FIN, "the fixture closes after the body"
    assert fin_seq == server_nxt + len(response[3]), "its FIN follows the body"

    guest_nxt = GUEST_ISS + 1 + len(request)
    peer.deliver(tcp_wire.HTTP_PORT, guest_nxt, fin_seq + 1, tcp_wire.TCP_ACK)
    assert peer.take() == [], "the guest's ACK of the FIN needs no answer"
    peer.deliver(tcp_wire.HTTP_PORT, guest_nxt, fin_seq + 1, tcp_wire.TCP_FIN | tcp_wire.TCP_ACK)
    replies = peer.take()
    assert len(replies) == 1, "the guest's FIN is answered, or it waits in LAST_ACK"
    seq, ack, flags, payload = replies[0]
    assert flags == tcp_wire.TCP_ACK, "a pure ACK: the fixture's FIN is already out"
    assert ack == guest_nxt + 1, "the ACK covers the guest's FIN"
    assert seq == fin_seq + 1, "sent past the fixture's FIN, inside the guest's window"
    assert payload == b""


def test_the_guest_fin_closing_an_echo_stream_is_answered_with_fin_ack():
    peer = Peer()
    server_nxt = peer.connect(tcp_wire.ECHO_PORT)
    peer.deliver(tcp_wire.ECHO_PORT, GUEST_ISS + 1, server_nxt, tcp_wire.TCP_FIN | tcp_wire.TCP_ACK)
    [(seq, ack, flags, _)] = peer.take()
    assert flags == tcp_wire.TCP_FIN | tcp_wire.TCP_ACK
    assert ack == GUEST_ISS + 2, "the ACK covers the guest's FIN"
    assert seq == server_nxt
    peer.deliver(tcp_wire.ECHO_PORT, GUEST_ISS + 2, server_nxt + 1, tcp_wire.TCP_ACK)
    assert peer.take() == [], "the guest's last ACK ends the stream"
