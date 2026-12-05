#!/usr/bin/env python3
"""Two QEMU dgram NICs on one Ethernet segment.

Each guest gets a DHCP lease from its MAC (10.0.2.15 and 10.0.2.16). ARP
for the gateway 10.0.2.2 is answered here. Every other frame is forwarded
to the other guest, so a TCP connection between the two leases is a real
L2 delivery and not a hairpin through one guest.

    l2_bridge.py PORT_A PORT_B

QEMU's dgram remote port is PORT_A or PORT_B. The bridge learns each
guest's UDP source from the first frame.
"""

from __future__ import annotations

import select
import socket
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "harland" / "tools"))
import tcp_wire as wire

MAC_A = bytes.fromhex("525400123456")
MAC_B = bytes.fromhex("525400123457")
IP_A = bytes([10, 0, 2, 15])
IP_B = bytes([10, 0, 2, 16])
LEASE = {MAC_A: IP_A, MAC_B: IP_B}


def dhcp_reply(req: bytes, msg_type: int, yiaddr: bytes) -> bytes:
    bootp = bytearray(240)
    bootp[0] = 2
    bootp[1] = 1
    bootp[2] = 6
    bootp[4:8] = req[4:8]
    bootp[16:20] = yiaddr
    bootp[28:34] = req[28:34]
    bootp[236:240] = wire.DHCP_MAGIC
    options = (
        bytes([53, 1, msg_type])
        + bytes([54, 4]) + wire.SERVER_IP
        + bytes([51, 4]) + struct.pack("!I", wire.LEASE_SECS)
        + bytes([1, 4]) + wire.NETMASK
        + bytes([3, 4]) + wire.SERVER_IP
        + b"\xff"
    )
    return bytes(bootp) + options


def arp_reply(frame: bytes, sender_mac: bytes, sender_ip: bytes) -> bytes:
    arp = frame[14:]
    return (
        frame[6:12]
        + sender_mac
        + wire.ETH_ARP
        + struct.pack("!HHBBH", 1, 0x0800, 6, 4, 2)
        + sender_mac
        + sender_ip
        + arp[8:14]
        + arp[14:18]
    )


class Side:
    def __init__(self, sock: socket.socket, name: str):
        self.sock = sock
        self.name = name
        self.peer = None
        self.mac = None
        self.ip = None


def handle_dhcp(side: Side, payload: bytes):
    if len(payload) < 243 or payload[236:240] != wire.DHCP_MAGIC:
        return None
    if payload[240] != 53 or payload[241] != 1:
        return None
    msg = payload[242]
    chaddr = bytes(payload[28:34])
    yiaddr = LEASE.get(chaddr)
    if yiaddr is None:
        print(f"[{side.name}] dhcp from unknown mac {chaddr.hex()}", flush=True)
        return None
    if msg == wire.DHCP_DISCOVER:
        kind = wire.DHCP_OFFER
        label = "OFFER"
    elif msg == wire.DHCP_REQUEST:
        kind = wire.DHCP_ACK
        label = "ACK"
        side.mac = chaddr
        side.ip = yiaddr
    else:
        return None
    print(f"[{side.name}] DHCP {label} {wire.ip_text(yiaddr)}", flush=True)
    body = dhcp_reply(payload, kind, yiaddr)
    return wire.ipv4_udp(
        wire.BROADCAST_MAC, wire.SERVER_MAC, wire.SERVER_IP, b"\xff\xff\xff\xff",
        wire.DHCP_SERVER_PORT, wire.DHCP_CLIENT_PORT, body,
    )


def on_frame(side: Side, other: Side, frame: bytes):
    if side.peer is None or len(frame) < 14:
        return
    side.mac = frame[6:12]
    ethertype = frame[12:14]
    if ethertype == wire.ETH_ARP and len(frame) >= 42:
        arp = frame[14:]
        if arp[6:8] == b"\x00\x01":
            target = arp[24:28]
            # The gateway is this process. A peer's address is forwarded,
            # and that guest answers from its own MAC.
            if target == wire.SERVER_IP:
                side.sock.sendto(arp_reply(frame, wire.SERVER_MAC, wire.SERVER_IP), side.peer)
                print(f"[{side.name}] arp gateway", flush=True)
                return
            print(f"[{side.name}] arp who {wire.ip_text(target)}", flush=True)
    elif ethertype == wire.ETH_IPV4 and len(frame) >= 34:
        ip = frame[14:]
        ihl = (ip[0] & 0x0F) * 4
        if ip[9] == 17 and len(ip) >= ihl + 8:
            sport, dport = struct.unpack("!HH", ip[ihl:ihl + 4])
            if dport == wire.DHCP_SERVER_PORT and sport == wire.DHCP_CLIENT_PORT:
                reply = handle_dhcp(side, bytes(ip[ihl + 8:]))
                if reply is not None:
                    side.sock.sendto(reply, side.peer)
                return
    if other.peer is None:
        print(f"[{side.name}] drop {len(frame)} bytes, peer unknown", flush=True)
        return
    other.sock.sendto(frame, other.peer)


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: l2_bridge.py PORT_A PORT_B", file=sys.stderr)
        return 2
    port_a = int(sys.argv[1])
    port_b = int(sys.argv[2])
    sock_a = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock_b = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock_a.bind(("127.0.0.1", port_a))
    sock_b.bind(("127.0.0.1", port_b))
    a = Side(sock_a, "a")
    b = Side(sock_b, "b")
    print(f"bridge {port_a} {port_b}", flush=True)
    ticks = 0
    while True:
        ready, _, _ = select.select([sock_a, sock_b], [], [], 1.0)
        ticks += 1
        if ticks % 15 == 0:
            print(f"bridge alive {ticks}s", flush=True)
        for sock in ready:
            frame, peer = sock.recvfrom(65535)
            if sock is sock_a:
                a.peer = peer
                on_frame(a, b, frame)
            else:
                b.peer = peer
                on_frame(b, a, frame)


if __name__ == "__main__":
    raise SystemExit(main())
