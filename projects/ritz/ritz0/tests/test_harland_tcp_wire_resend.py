"""The TCP boot fixture's echo and HTTP services resend what the guest lost.

projects/harland/tools/tcp_wire.py is the host peer test_tcp_boot.sh runs
against the guest. A segment the guest never took must go out again, or one
lost frame stops the boot for good, and the resend must be in the fixture's
log, or a guest that loses frames passes unseen.

These feed the fixture guest segments directly, with the wire replaced by
a list, so they need no QEMU, guest or build.
"""

import time

import pytest
from test_harland_tcp_wire_close import GUEST_ISS, Peer, tcp_wire

pytestmark = pytest.mark.unit

ACK_PSH = tcp_wire.TCP_ACK | tcp_wire.TCP_PSH
DATA = b"x" * 1024


def after(seconds: float) -> float:
    return time.monotonic() + seconds


def echo_once(peer: Peer) -> int:
    """Send DATA on a new echo stream; the sequence number of its echo."""
    server_nxt = peer.connect(tcp_wire.ECHO_PORT)
    peer.deliver(tcp_wire.ECHO_PORT, GUEST_ISS + 1, server_nxt, ACK_PSH, DATA)
    [(seq, _, _, payload)] = peer.take()
    assert (seq, payload) == (server_nxt, DATA)
    return seq


def log(peer: Peer) -> str:
    return peer.fixture.log.getvalue()


def test_an_unacknowledged_echo_is_resent_and_logged():
    peer = Peer()
    seq = echo_once(peer)
    # The guest retransmits its own data: it never saw the echo.
    peer.deliver(tcp_wire.ECHO_PORT, GUEST_ISS + 1, seq, ACK_PSH, DATA)
    peer.take()
    peer.fixture.stream_tick(after(tcp_wire.STREAM_RTO_S))
    assert peer.take() == [(seq, GUEST_ISS + 1 + len(DATA), ACK_PSH, DATA)]
    assert f"[tcp-wire] resend port 7000 seq {seq} len 1024\n" in log(peer)


def test_the_resend_repeats_with_backoff_until_it_is_acknowledged():
    peer = Peer()
    seq = echo_once(peer)
    first = after(tcp_wire.STREAM_RTO_S)
    peer.fixture.stream_tick(first)
    assert len(peer.take()) == 1
    peer.fixture.stream_tick(first + 1.5 * tcp_wire.STREAM_RTO_S)
    assert peer.take() == [], "the timer doubled"
    peer.fixture.stream_tick(first + 2 * tcp_wire.STREAM_RTO_S)
    assert len(peer.take()) == 1
    peer.deliver(tcp_wire.ECHO_PORT, GUEST_ISS + 1 + len(DATA), seq + len(DATA), tcp_wire.TCP_ACK)
    peer.fixture.stream_tick(after(60))
    assert peer.take() == [], "acknowledged"


def test_an_acknowledged_echo_is_neither_resent_nor_logged():
    peer = Peer()
    seq = echo_once(peer)
    peer.fixture.stream_tick(time.monotonic())
    assert peer.take() == [], "not overdue yet"
    peer.deliver(tcp_wire.ECHO_PORT, GUEST_ISS + 1 + len(DATA), seq + len(DATA), tcp_wire.TCP_ACK)
    peer.fixture.stream_tick(after(60))
    assert peer.take() == []
    assert "resend" not in log(peer)


def test_a_lost_http_response_is_resent_before_its_fin():
    peer = Peer()
    server_nxt = peer.connect(tcp_wire.HTTP_PORT)
    request = b"GET /fixture HTTP/1.1\r\n\r\n"
    peer.deliver(tcp_wire.HTTP_PORT, GUEST_ISS + 1, server_nxt, ACK_PSH, request)
    response, fin = peer.take()
    peer.fixture.stream_tick(after(tcp_wire.STREAM_RTO_S))
    assert peer.take() == [response]
    # The body arrived, the FIN did not.
    peer.deliver(tcp_wire.HTTP_PORT, GUEST_ISS + 1 + len(request), fin[0], tcp_wire.TCP_ACK)
    peer.fixture.stream_tick(after(tcp_wire.STREAM_RTO_S))
    assert peer.take() == [fin]
