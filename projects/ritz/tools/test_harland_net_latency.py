"""The network latency gate's host side (AGAST #4768).

projects/harland/tools/net_latency.sh boots Harland twice (the in-kernel
stack, then the CPL-3 driver and netd) and runs net_latency_wire.py, which
speaks raw Ethernet to the guest over QEMU's dgram netdev: it answers the
guest's ARP for the host's address, sends ICMP echo requests and times the
matching replies. The script is local-only (not CI); these tests pin the
pieces a wrong number would come from, without QEMU:

  * the frames: a valid IPv4 + ICMP checksum on every echo request, an ARP
    reply only for the host's own address, and only a reply with the sent
    identifier and sequence counts as one;
  * the UDP round trip: a valid IPv4 + UDP checksum (pseudo-header) on
    every datagram, and only the guest echo's datagram, between the right
    ports and carrying the sent payload, counts as its reply;
  * the statistics: min / median / p99 by nearest rank, warm-up excluded;
  * the serial log: the kernel's [net-latency] ready / done / echoes lines;
  * the tail: how many timed echoes took longer than a threshold.
  * the backlog: the frames the hub queued since boot are read before the
    first echo, so the guest's ARP request for the host is not dropped.

Runs in `make tools-unit`.
"""

import importlib.util
import json
import select
import socket
import struct
import sys
import threading
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

WIRE = Path(__file__).resolve().parents[2] / "harland" / "tools" / "net_latency_wire.py"


@pytest.fixture(scope="module")
def wire():
    spec = importlib.util.spec_from_file_location("harland_net_latency_wire", WIRE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


HOST_MAC = bytes.fromhex("525400aa0001")
GUEST_MAC = bytes.fromhex("525400123456")
HOST_IP = bytes([10, 0, 2, 200])
GUEST_IP = bytes([10, 0, 2, 15])


def _sum16(data: bytes) -> int:
    if len(data) % 2:
        data += b"\0"
    total = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return total


def _reply(id_, seq, src=GUEST_IP, dst=HOST_IP, kind=0):
    icmp = struct.pack("!BBHHH", kind, 0, 0, id_, seq) + b"x" * 8
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(icmp), 0, 0, 64, 1, 0, src, dst)
    return HOST_MAC + GUEST_MAC + b"\x08\x00" + ip + icmp


def _arp_request(target):
    arp = struct.pack(
        "!HHBBH6s4s6s4s", 1, 0x0800, 6, 4, 1, GUEST_MAC, GUEST_IP, b"\0" * 6, target
    )
    return b"\xff" * 6 + GUEST_MAC + b"\x08\x06" + arp


def test_arp_reply_only_for_the_hosts_address(wire):
    reply = wire.arp_reply_to(_arp_request(HOST_IP), HOST_MAC, HOST_IP)
    assert reply is not None
    assert reply[0:6] == GUEST_MAC and reply[12:14] == b"\x08\x06"
    op, sha, spa, tha, tpa = struct.unpack("!6xH6s4s6s4s", reply[14:42])
    assert (op, sha, spa, tha, tpa) == (2, HOST_MAC, HOST_IP, GUEST_MAC, GUEST_IP)
    # slirp's gateway answers for itself; the wire must not.
    assert (
        wire.arp_reply_to(_arp_request(bytes([10, 0, 2, 2])), HOST_MAC, HOST_IP) is None
    )


def test_summary_ranks_counts_loss_and_the_slow_tail(wire):
    rtts = [float(v) for v in range(1, 201)]  # 1..200 us
    s = wire.summarize(rtts, sent=200)
    assert (s["min_us"], s["median_us"], s["p99_us"]) == (1.0, 100.5, 198.0)
    assert s["received"] == 200 and s["lost"] == 0
    lossy = wire.summarize([5.0, 1.0, 3.0], sent=4)
    assert (lossy["min_us"], lossy["median_us"], lossy["p99_us"], lossy["lost"]) == (
        1.0,
        3.0,
        5.0,
        1,
    )
    assert wire.summarize([], sent=3)["received"] == 0
    # Only samples strictly over 10 ms count: 10000.0 itself does not.
    tail = wire.summarize(
        [100.0] * 195 + [12000.0, 25000.0, 9999.0, 10000.0, 30000.0], sent=200
    )
    assert tail["over_10ms"] == 3


SERIAL = b"""\
[net-latency] ready owner=kernel-ring ip=10.0.2.15 window_ms=10000
[net-latency] done owner=kernel-ring switches=12 cr3=6 syscalls=40
[net-latency] echoes owner=kernel-ring requests=220 replies=220
[net] seat -> netd pid 3
[net-latency] ready owner=netd ip=10.0.2.16 window_ms=10000
[net-latency] done owner=netd switches=900 cr3=880 syscalls=2000
"""


def test_serial_lines_parse(wire):
    assert wire.ready_lines(SERIAL) == [
        ("kernel-ring", "10.0.2.15", 10000),
        ("netd", "10.0.2.16", 10000),
    ]
    assert wire.done_counts(SERIAL) == {
        "kernel-ring": {
            "switches": 12,
            "cr3": 6,
            "syscalls": 40,
            "requests": 220,
            "replies": 220,
        },
        "netd": {"switches": 900, "cr3": 880, "syscalls": 2000},
    }


# The UDP round trip (#4768 part 2): the host sends a datagram to the guest's
# /bin/udp-echo through netd, and times the datagram it sends back.


def _udp_sum(src, dst, udp):
    pseudo = src + dst + struct.pack("!BBH", 0, 17, len(udp))
    return _sum16(pseudo + udp)


def test_echo_and_udp_requests_have_valid_checksums(wire):
    frame = wire.echo_request(
        HOST_MAC, GUEST_MAC, HOST_IP, GUEST_IP, 0x4C54, 7, b"x" * 56
    )
    assert frame[0:6] == GUEST_MAC and frame[6:12] == HOST_MAC
    assert frame[12:14] == b"\x08\x00"
    ip = frame[14:34]
    assert ip[9] == 1 and ip[12:16] == HOST_IP and ip[16:20] == GUEST_IP
    assert struct.unpack("!H", ip[2:4])[0] == 20 + 8 + 56
    assert _sum16(ip) == 0xFFFF
    icmp = frame[34:]
    assert icmp[0] == 8 and struct.unpack("!HH", icmp[4:8]) == (0x4C54, 7)
    assert _sum16(icmp) == 0xFFFF
    payload = wire.udp_payload(7, 56)
    assert len(payload) == 56
    frame = wire.udp_request(HOST_MAC, GUEST_MAC, HOST_IP, GUEST_IP, 40000, 7, payload)
    assert frame[0:6] == GUEST_MAC and frame[6:12] == HOST_MAC
    assert frame[12:14] == b"\x08\x00"
    ip = frame[14:34]
    assert ip[9] == 17 and ip[12:16] == HOST_IP and ip[16:20] == GUEST_IP
    assert struct.unpack("!H", ip[2:4])[0] == 20 + 8 + 56
    assert _sum16(ip) == 0xFFFF
    udp = frame[34:]
    sport, dport, length, csum = struct.unpack("!HHHH", udp[0:8])
    assert (sport, dport, length) == (40000, 7, 8 + 56)
    # A zero checksum means "none" to netd; ours is real and verifies.
    assert csum != 0 and _udp_sum(HOST_IP, GUEST_IP, udp) == 0xFFFF
    assert udp[8:] == payload


def _udp_reply(payload, sport=7, dport=40000, src=GUEST_IP, dst=HOST_IP):
    udp = struct.pack("!HHHH", sport, dport, 8 + len(payload), 0) + payload
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), 0, 0, 64, 17, 0, src, dst)
    return HOST_MAC + GUEST_MAC + b"\x08\x00" + ip + udp


def test_echo_and_udp_replies_match_only_their_own(wire):
    assert wire.echo_reply_of(_reply(0x4C54, 7), HOST_IP) == (0x4C54, 7)
    # An echo request (type 8), or a reply to someone else, is not ours.
    assert wire.echo_reply_of(_reply(0x4C54, 7, kind=8), HOST_IP) is None
    assert (
        wire.echo_reply_of(_reply(0x4C54, 7, dst=bytes([10, 0, 2, 2])), HOST_IP) is None
    )
    assert wire.echo_reply_of(b"\0" * 20, HOST_IP) is None
    p = wire.udp_payload(7, 56)
    assert wire.udp_reply_of(_udp_reply(p), HOST_IP, 7, 40000) == p
    # The wrong ports, or a datagram to another address, are not ours.
    assert wire.udp_reply_of(_udp_reply(p, sport=9), HOST_IP, 7, 40000) is None
    assert wire.udp_reply_of(_udp_reply(p, dport=40001), HOST_IP, 7, 40000) is None
    assert (
        wire.udp_reply_of(_udp_reply(p, dst=bytes([10, 0, 2, 2])), HOST_IP, 7, 40000)
        is None
    )
    # An ICMP echo reply to the host is not a UDP reply.
    assert wire.udp_reply_of(_reply(0x4C54, 7), HOST_IP, 7, 40000) is None
    # Each round trip's payload names its sequence.
    assert wire.udp_payload(7, 56) != wire.udp_payload(8, 56)


# The burst mode (#4876): BURST echoes back-to-back, then the next group,
# so netd's drain loop sees many frames per wake-up. The rate is the echoes
# that came back over the time the groups took, warm-up groups excluded.


def test_done_line_carries_the_windows_parks(wire):
    serial = (
        SERIAL
        + b"[net-latency] done owner=netd-udp switches=4 cr3=4 syscalls=9 parks=7\n"
    )
    counts = wire.done_counts(serial)
    assert counts["netd-udp"] == {"switches": 4, "cr3": 4, "syscalls": 9, "parks": 7}
    # A kernel before #4876 logs no parks: none is recorded, not a zero.
    assert "parks" not in counts["netd"]


def test_burst_groups_split_the_count(wire):
    assert wire.burst_groups(128, 64) == [64, 64]
    assert wire.burst_groups(100, 64) == [64, 36]
    assert wire.burst_groups(0, 64) == []


def test_burst_summary_rate_and_group_times(wire):
    # Two groups of 64, 2 ms and 4 ms; one echo lost.
    s = wire.burst_summary([2_000_000, 4_000_000], received=127, sent=128, burst=64)
    assert s["burst"] == 64 and s["groups"] == 2
    assert (s["sent"], s["received"], s["lost"]) == (128, 127, 1)
    assert s["echoes_per_s"] == pytest.approx(127 / 0.006)
    assert (s["group_min_us"], s["group_median_us"]) == (2000.0, 3000.0)
    assert wire.burst_summary([], received=0, sent=0, burst=64)["echoes_per_s"] == 0.0


# The wire's socket is on the QEMU hub from boot, so it receives every frame
# the guest sends long before the ready line: DHCP, the TX burst. Unread,
# the socket's buffer fills, and under host load the host drops what comes
# next before the wire has read the backlog: netd's ARP request for the
# wire's address among it. netd retries ARP a second later and the echoes
# in between go unanswered (lost 3 of 10, the warm-ups with them). The wire
# reads the backlog before its first echo, so that echo goes out on an
# empty socket.

FLOOD_FRAMES = 4000


def _echo_guest(sock, wire_port, stop):
    """Answer each echo request the wire sends."""
    while not stop.is_set():
        ready, _, _ = select.select([sock], [], [], 0.05)
        if not ready:
            continue
        frame = sock.recv(2048)
        if len(frame) >= 42 and frame[12:14] == b"\x08\x00" and frame[34] == 8:
            sock.sendto(
                _reply(*struct.unpack("!HH", frame[38:42])), ("127.0.0.1", wire_port)
            )


def test_first_echo_goes_out_on_a_drained_socket(wire, tmp_path, monkeypatch, capsys):
    guest = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    guest.bind(("127.0.0.1", 0))
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.bind(("127.0.0.1", 0))
    wire_port = probe.getsockname()[1]
    probe.close()
    serial = tmp_path / "serial.log"
    serial.write_bytes(b"")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "net_latency_wire.py",
            "--serial",
            str(serial),
            "--owner",
            "netd-busy",
            "--listen",
            str(wire_port),
            "--qemu",
            str(guest.getsockname()[1]),
            "--count",
            "3",
            "--warmup",
            "1",
            "--interval-ms",
            "20",
            "--reply-timeout-ms",
            "200",
            "--ready-timeout",
            "10",
        ],
    )
    # Whether anything was queued on the wire's socket at its first send.
    backlog_at_first_send = []
    real_send = wire.Wire.send

    def send(self, frame):
        if not backlog_at_first_send:
            try:
                self.sock.recv(2048, socket.MSG_DONTWAIT | socket.MSG_PEEK)
                backlog_at_first_send.append(True)
            except BlockingIOError:
                backlog_at_first_send.append(False)
        real_send(self, frame)

    monkeypatch.setattr(wire.Wire, "send", send)

    # The boot: the wire is bound and waiting; the guest floods it, then
    # logs the ready line and answers.
    def boot():
        time.sleep(0.2)
        stale = b"\xff" * 6 + GUEST_MAC + b"\x08\x00" + b"\0" * 1386
        for _ in range(FLOOD_FRAMES):
            guest.sendto(stale, ("127.0.0.1", wire_port))
        serial.write_bytes(
            b"[net-latency] ready owner=netd-busy ip=10.0.2.15 window_ms=3000\n"
        )
        _echo_guest(guest, wire_port, stop)

    stop = threading.Event()
    t = threading.Thread(target=boot)
    t.start()
    try:
        assert wire.main() == 0
    finally:
        stop.set()
        t.join()
        guest.close()
    out = capsys.readouterr().out
    result = json.loads([line for line in out.splitlines() if line.startswith("{")][-1])
    assert backlog_at_first_send == [False], (
        "the first echo went out with the boot's frames still queued"
    )
    assert result["stale_frames"] > 0, result
    assert (result["sent"], result["received"]) == (3, 3), result
