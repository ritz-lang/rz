#!/usr/bin/env python3
"""The host end of Harland's network latency gate (AGAST #4768).

tools/net_latency.sh puts the guest's virtio-net on a QEMU hub with slirp
(the guest's DHCP server) and a `-netdev dgram` port whose other end is this
process: every Ethernet frame on the hub arrives here as one UDP datagram,
and every datagram sent to QEMU's end goes onto the hub. That needs no root
and no tap, and slirp, which never forwards ICMP from the host, stays out of
the measured path.

    net_latency_wire.py --serial LOG --owner O --listen PORT --qemu PORT

waits for the kernel's "[net-latency] ready owner=O ip=A ..." line in LOG,
reads the frames the hub queued on its socket since boot (a full socket
buffer would drop the guest's ARP request for the host), then sends
WARMUP + COUNT ICMP echo requests to A, one at a time, each after
the previous one's reply (or its timeout) and INTERVAL later. It answers the
guest's ARP requests for the host's address while it waits. The RTT is
host-measured (time.perf_counter_ns from send to reply), so it includes
QEMU's hub and dgram hops: the same on every owner, so the gap between
owners is the guest's. With --udp PORT it sends UDP datagrams to PORT
instead (the guest's /bin/udp-echo through netd) and times each one until
the same payload comes back. It prints one JSON object: the owner, the counts and
min / median / p99 in microseconds over the COUNT timed echoes,
which timed echoes went unanswered, the warm-ups' RTTs and how many queued
frames it read at the ready line.

With --burst B (AGAST #4876) it sends the echoes in groups of B, each
group back-to-back without waiting for a reply, then waits for the group's
replies (or the timeout) before the next group, INTERVAL after the
group's first send. The JSON then carries the rate: the timed groups'
replies over the time those groups took, from first send to last reply
(a group that lost an echo ends at its last reply, not at the timeout, so
a loss is counted as a loss and not as idle time), and each group's min /
median time.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import select
import socket
import struct
import sys
import time
from collections.abc import Callable

ETH_IPV4 = 0x0800
ETH_ARP = 0x0806
ICMP_ECHO_REPLY = 0
ICMP_ECHO_REQUEST = 8
IP_UDP = 17
BROADCAST = b"\xff" * 6

# The host's identity on the guest's link: a locally administered MAC and an
# address in slirp's 10.0.2.0/24 that slirp hands to nobody.
HOST_MAC = bytes.fromhex("525400aa0001")
HOST_IP = bytes([10, 0, 2, 200])
ECHO_ID = 0x4C54
# The host's source port for --udp: the guest's echo answers to it.
UDP_HOST_PORT = 40000

READY_RE = re.compile(
    rb"\[net-latency\] ready owner=(\S+) ip=(\d+\.\d+\.\d+\.\d+) window_ms=(\d+)"
)
DONE_RE = re.compile(
    rb"\[net-latency\] done owner=(\S+) switches=(\d+) cr3=(\d+) syscalls=(\d+)"
    rb"(?: parks=(\d+))?"
)
ECHOES_RE = re.compile(
    rb"\[net-latency\] echoes owner=(\S+) requests=(\d+) replies=(\d+)"
)


def checksum(data: bytes) -> int:
    """The Internet checksum (RFC 1071) of `data`."""
    if len(data) % 2:
        data += b"\0"
    total = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return ~total & 0xFFFF


def echo_request(
    src_mac: bytes,
    dst_mac: bytes,
    src_ip: bytes,
    dst_ip: bytes,
    id_: int,
    seq: int,
    body: bytes,
) -> bytes:
    """An Ethernet frame holding one ICMP echo request."""
    icmp = struct.pack("!BBHHH", ICMP_ECHO_REQUEST, 0, 0, id_, seq) + body
    icmp = icmp[:2] + struct.pack("!H", checksum(icmp)) + icmp[4:]
    ip = struct.pack(
        "!BBHHHBBH4s4s", 0x45, 0, 20 + len(icmp), seq, 0, 64, 1, 0, src_ip, dst_ip
    )
    ip = ip[:10] + struct.pack("!H", checksum(ip)) + ip[12:]
    return dst_mac + src_mac + struct.pack("!H", ETH_IPV4) + ip + icmp


def echo_reply_of(frame: bytes, our_ip: bytes) -> tuple[int, int] | None:
    """(identifier, sequence) if `frame` is an ICMP echo reply to `our_ip`."""
    if len(frame) < 14 + 20 + 8 or struct.unpack("!H", frame[12:14])[0] != ETH_IPV4:
        return None
    ip = frame[14:]
    ihl = (ip[0] & 0x0F) * 4
    if ip[0] >> 4 != 4 or ip[9] != 1 or ip[16:20] != our_ip or len(ip) < ihl + 8:
        return None
    icmp = ip[ihl:]
    if icmp[0] != ICMP_ECHO_REPLY:
        return None
    return struct.unpack("!HH", icmp[4:8])


def udp_payload(seq: int, size: int) -> bytes:
    """A round trip's datagram body: its sequence, then filler to `size`."""
    head = struct.pack("!4sI", b"RZLT", seq)
    return head + bytes(i & 0xFF for i in range(size - len(head)))


def udp_request(
    src_mac: bytes,
    dst_mac: bytes,
    src_ip: bytes,
    dst_ip: bytes,
    sport: int,
    dport: int,
    payload: bytes,
) -> bytes:
    """An Ethernet frame holding one UDP datagram, with a real checksum (a
    zero one means none, and netd checks a non-zero one)."""
    udp = struct.pack("!HHHH", sport, dport, 8 + len(payload), 0) + payload
    pseudo = src_ip + dst_ip + struct.pack("!BBH", 0, IP_UDP, len(udp))
    csum = checksum(pseudo + udp) or 0xFFFF
    udp = udp[:6] + struct.pack("!H", csum) + udp[8:]
    ip = struct.pack(
        "!BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), 0, 0, 64, IP_UDP, 0, src_ip, dst_ip
    )
    ip = ip[:10] + struct.pack("!H", checksum(ip)) + ip[12:]
    return dst_mac + src_mac + struct.pack("!H", ETH_IPV4) + ip + udp


def udp_reply_of(frame: bytes, our_ip: bytes, sport: int, dport: int) -> bytes | None:
    """The payload if `frame` is a UDP datagram to `our_ip` from port
    `sport` to port `dport`, else None."""
    if len(frame) < 14 + 20 + 8 or struct.unpack("!H", frame[12:14])[0] != ETH_IPV4:
        return None
    ip = frame[14:]
    ihl = (ip[0] & 0x0F) * 4
    if ip[0] >> 4 != 4 or ip[9] != IP_UDP or ip[16:20] != our_ip or len(ip) < ihl + 8:
        return None
    total = struct.unpack("!H", ip[2:4])[0]
    udp = ip[ihl:total]
    s, d, length = struct.unpack("!HHH", udp[0:6])
    if (s, d) != (sport, dport) or length < 8:
        return None
    return udp[8:length]


def arp_reply_to(frame: bytes, our_mac: bytes, our_ip: bytes) -> bytes | None:
    """The ARP reply for `frame` if it asks who has `our_ip`, else None."""
    if len(frame) < 42 or struct.unpack("!H", frame[12:14])[0] != ETH_ARP:
        return None
    htype, ptype, hlen, plen, op, sha, spa, _tha, tpa = struct.unpack(
        "!HHBBH6s4s6s4s", frame[14:42]
    )
    if (htype, ptype, hlen, plen, op) != (1, ETH_IPV4, 6, 4, 1) or tpa != our_ip:
        return None
    arp = struct.pack("!HHBBH6s4s6s4s", 1, ETH_IPV4, 6, 4, 2, our_mac, our_ip, sha, spa)
    return sha + our_mac + struct.pack("!H", ETH_ARP) + arp


# An echo slower than this is in the tail a missed wakeup leaves (a timer
# tick, 10 ms at SCHED_HZ = 100, recovers it), not in the stack's cost.
SLOW_US = 10000.0


def summarize(rtts_us: list[float], sent: int) -> dict:
    """Counts, min / median / p99 (nearest rank) of `rtts_us`, and how many
    took longer than SLOW_US."""
    out = {"sent": sent, "received": len(rtts_us), "lost": sent - len(rtts_us)}
    if not rtts_us:
        return out
    s = sorted(rtts_us)
    n = len(s)
    median = s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2
    out.update(
        min_us=s[0],
        median_us=median,
        p99_us=s[math.ceil(0.99 * n) - 1],
        over_10ms=sum(1 for v in s if v > SLOW_US),
    )
    return out


def burst_groups(count: int, burst: int) -> list[int]:
    """`count` echoes as groups of `burst`, the last one shorter."""
    return [min(burst, count - i) for i in range(0, count, burst)]


def burst_summary(
    durations_ns: list[int], received: int, sent: int, burst: int
) -> dict:
    """The burst mode's result: the replies over the time the timed groups
    took (`durations_ns`, first send to last reply or timeout), and the
    groups' min / median time in microseconds."""
    total_s = sum(durations_ns) / 1e9
    out = {
        "burst": burst,
        "groups": len(durations_ns),
        "sent": sent,
        "received": received,
        "lost": sent - received,
        "echoes_per_s": received / total_s if total_s > 0 else 0.0,
    }
    if durations_ns:
        s = sorted(d / 1000.0 for d in durations_ns)
        n = len(s)
        out["group_min_us"] = s[0]
        out["group_median_us"] = s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2
    return out


def run_burst(wire: Wire, args, guest_mac: bytes, guest_ip: bytes, body: bytes) -> dict:
    """WARMUP then COUNT echoes in groups of args.burst (module docstring)."""
    seq = 0
    durations: list[int] = []
    received = 0
    sent = 0
    for timed, group in [(False, g) for g in burst_groups(args.warmup, args.burst)] + [
        (True, g) for g in burst_groups(args.count, args.burst)
    ]:
        want = set()
        frames = []
        for _ in range(group):
            s16 = seq & 0xFFFF
            frames.append(
                echo_request(HOST_MAC, guest_mac, HOST_IP, guest_ip, ECHO_ID, s16, body)
            )
            want.add((ECHO_ID, s16))
            seq += 1
        started = time.perf_counter_ns()
        for f in frames:
            wire.send(f)

        last = [started]

        def is_reply(f: bytes, want: set = want, last: list = last) -> bool:
            r = echo_reply_of(f, HOST_IP)
            if r in want:
                want.discard(r)
                last[0] = time.perf_counter_ns()
            return not want

        wire.recv_until(started + int(args.reply_timeout_ms * 1e6), is_reply)
        if timed:
            durations.append(last[0] - started)
            received += group - len(want)
            sent += group
        wire.recv_until(started + int(args.interval_ms * 1e6), None)
    return burst_summary(durations, received, sent, args.burst)


def ready_lines(serial: bytes) -> list[tuple[str, str, int]]:
    """Every "[net-latency] ready" line in `serial`: (owner, ip, window_ms)."""
    return [(o.decode(), ip.decode(), int(w)) for o, ip, w in READY_RE.findall(serial)]


def done_counts(serial: bytes) -> dict[str, dict[str, int]]:
    """Each owner's window counters from the done and echoes lines."""
    out: dict[str, dict[str, int]] = {}
    for owner, sw, cr3, sc, parks in DONE_RE.findall(serial):
        row = out.setdefault(owner.decode(), {})
        row.update(switches=int(sw), cr3=int(cr3), syscalls=int(sc))
        # A kernel before #4876 logs no parks: leave it out, not 0.
        if parks:
            row["parks"] = int(parks)
    for owner, req, rep in ECHOES_RE.findall(serial):
        out.setdefault(owner.decode(), {}).update(requests=int(req), replies=int(rep))
    return out


class Wire:
    """One end of QEMU's dgram netdev: a UDP socket, a datagram a frame."""

    def __init__(self, listen_port: int, qemu_port: int):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", listen_port))
        self.peer = ("127.0.0.1", qemu_port)
        self.guest_mac: bytes | None = None

    def send(self, frame: bytes) -> None:
        self.sock.sendto(frame, self.peer)

    def recv_until(
        self, deadline_ns: int, want: Callable[[bytes], bool] | None
    ) -> int | None:
        """Read frames until one `want` accepts (its arrival time) or the
        deadline (None), answering ARP for the host on the way."""
        while True:
            left = (deadline_ns - time.perf_counter_ns()) / 1e9
            if left <= 0:
                return None
            ready, _, _ = select.select([self.sock], [], [], left)
            if not ready:
                return None
            frame = self.sock.recv(2048)
            at = time.perf_counter_ns()
            arp = arp_reply_to(frame, HOST_MAC, HOST_IP)
            if arp is not None:
                self.send(arp)
                continue
            if want is not None and want(frame):
                return at

    def drain(self) -> int:
        """Read every frame already queued, answering ARP for the host, and
        return how many. The socket is on the hub from boot and fills with
        the guest's traffic before the ready line; a full buffer makes the
        host drop the guest's next frame, its ARP request for us."""
        n = 0
        while True:
            try:
                frame = self.sock.recv(2048, socket.MSG_DONTWAIT)
            except BlockingIOError:
                return n
            n += 1
            arp = arp_reply_to(frame, HOST_MAC, HOST_IP)
            if arp is not None:
                self.send(arp)


def wait_ready(serial_path: str, owner: str, timeout_s: float) -> str | None:
    """The guest address on `owner`'s ready line, once it is in the log."""
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        with open(serial_path, "rb") as f:
            for o, ip, _w in ready_lines(f.read()):
                if o == owner:
                    return ip
        time.sleep(0.05)
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--serial", required=True)
    ap.add_argument("--owner", required=True)
    ap.add_argument("--listen", type=int, required=True)
    ap.add_argument("--qemu", type=int, required=True)
    ap.add_argument("--guest-mac", default="52:54:00:12:34:56")
    ap.add_argument("--count", type=int, default=200)
    ap.add_argument("--warmup", type=int, default=20)
    ap.add_argument("--interval-ms", type=float, default=10.0)
    ap.add_argument("--reply-timeout-ms", type=float, default=200.0)
    ap.add_argument("--ready-timeout", type=float, default=300.0)
    # The wire floor: ping this address (slirp's gateway) at once, with no
    # ready line, so the same hub and dgram hops are measured without the
    # guest in them.
    ap.add_argument(
        "--target",
        help="ping this IPv4 address now, not the owner's ready-line address",
    )
    # The UDP round trip: a datagram to this port on the guest (its
    # /bin/udp-echo), timed until the same bytes come back from it.
    ap.add_argument(
        "--udp",
        type=int,
        metavar="PORT",
        help="send UDP datagrams to PORT and time the echo, not ICMP",
    )
    ap.add_argument(
        "--burst",
        type=int,
        metavar="B",
        help="send ICMP echoes B at a time, back-to-back, and report the rate",
    )
    ap.add_argument(
        "--dump", help="write each timed echo's RTT (us, send order) here, one per line"
    )
    args = ap.parse_args()

    wire = Wire(args.listen, args.qemu)
    ip = args.target or wait_ready(args.serial, args.owner, args.ready_timeout)
    if ip is None:
        print(json.dumps({"owner": args.owner, "error": "no ready line"}))
        return 1
    stale = wire.drain()
    guest_ip = socket.inet_aton(ip)
    guest_mac = bytes.fromhex(args.guest_mac.replace(":", ""))
    body = bytes(range(56))
    if args.burst:
        out = {"owner": args.owner, "ip": ip, "warmup": args.warmup, "stale_frames": stale}
        out.update(run_burst(wire, args, guest_mac, guest_ip, body))
        print(json.dumps(out))
        return 0
    rtts: list[float] = []
    lost: list[int] = []
    warmup_us: list[float | None] = []
    for seq in range(args.warmup + args.count):
        if args.udp is None:
            frame = echo_request(
                HOST_MAC, guest_mac, HOST_IP, guest_ip, ECHO_ID, seq, body
            )
            want = (ECHO_ID, seq)
            is_reply = lambda f, w=want: echo_reply_of(f, HOST_IP) == w
        else:
            payload = udp_payload(seq, len(body))
            frame = udp_request(
                HOST_MAC, guest_mac, HOST_IP, guest_ip, UDP_HOST_PORT, args.udp, payload
            )
            is_reply = lambda f, p=payload: (
                udp_reply_of(f, HOST_IP, args.udp, UDP_HOST_PORT) == p
            )
        sent_at = time.perf_counter_ns()
        wire.send(frame)
        got = wire.recv_until(sent_at + int(args.reply_timeout_ms * 1e6), is_reply)
        if seq < args.warmup:
            warmup_us.append(None if got is None else (got - sent_at) / 1000.0)
        elif got is None:
            lost.append(seq - args.warmup)
        else:
            rtts.append((got - sent_at) / 1000.0)
        # Pace from the send, and keep answering ARP while idle.
        wire.recv_until(sent_at + int(args.interval_ms * 1e6), None)
    if args.dump:
        with open(args.dump, "w") as f:
            f.writelines(f"{v:.1f}\n" for v in rtts)
    out = {"owner": args.owner, "ip": ip, "warmup": args.warmup, "stale_frames": stale}
    out.update(summarize(rtts, args.count))
    out["lost_seqs"] = lost
    out["warmup_us"] = warmup_us
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
