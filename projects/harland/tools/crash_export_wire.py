#!/usr/bin/env python3
"""The host end of the crash-export boot test (docs/CRASH_EXPORT.md).

The guest's NIC sits alone on a QEMU `-netdev dgram` port whose other end
is this process: every Ethernet frame the guest sends arrives here as one
UDP datagram, and every datagram sent back goes onto the wire. This is the
guest's DHCP server and ARP peer, and the receiver for the crash ring the
kernel broadcasts when a panic exports it.

The export datagrams are broadcast UDP to CRASH_PORT; each begins with the
8-byte header net/crash_export_frame.ritz defines (magic "HCE1", chunk
index, chunk count, both big-endian). Chunks may arrive newest-first and
out of order, so they are stored by index and concatenated 0..count-1.

    crash_export_wire.py --listen PORT --qemu PORT --out FILE [--log FILE]

The lease is 10.0.2.15/24 with router 10.0.2.2. It runs until killed.
"""

from __future__ import annotations

import argparse
import socket
import struct
import sys
from pathlib import Path

ETH_IPV4 = b"\x08\x00"
ETH_ARP = b"\x08\x06"
BROADCAST_MAC = b"\xff" * 6

SERVER_MAC = bytes.fromhex("525400aa0001")
SERVER_IP = bytes([10, 0, 2, 2])
GUEST_IP = bytes([10, 0, 2, 15])
NETMASK = bytes([255, 255, 255, 0])

DHCP_SERVER_PORT = 67
DHCP_CLIENT_PORT = 68
DHCP_MAGIC = b"\x63\x82\x53\x63"
DHCP_DISCOVER = 1
DHCP_OFFER = 2
DHCP_REQUEST = 3
DHCP_ACK = 5
LEASE_SECS = 3600

CRASH_PORT = 7004
CRASH_MAGIC = b"HCE1"
CRASH_HEADER = 8


def checksum(data: bytes) -> int:
    """The Internet checksum (RFC 1071) of `data`."""
    if len(data) % 2:
        data += b"\0"
    total = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return ~total & 0xFFFF


def ipv4_udp(dst_mac: bytes, src_mac: bytes, src_ip: bytes, dst_ip: bytes,
             sport: int, dport: int, payload: bytes) -> bytes:
    udp = struct.pack("!HHHH", sport, dport, 8 + len(payload), 0) + payload
    header = bytearray(20)
    header[0] = 0x45
    header[2:4] = struct.pack("!H", 20 + len(udp))
    header[8] = 64
    header[9] = 17                       # UDP
    header[12:16] = src_ip
    header[16:20] = dst_ip
    header[10:12] = struct.pack("!H", checksum(bytes(header)))
    return dst_mac + src_mac + ETH_IPV4 + bytes(header) + udp


class Fixture:
    def __init__(self, listen: int, qemu: int, out: Path, log):
        self.qemu = ("127.0.0.1", qemu)
        self.out = out
        self.log = log
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", listen))
        self.sock.settimeout(1.0)
        self.chunks: dict[int, bytes] = {}
        self.count = 0
        self.assembled = False

    def emit(self, line: str):
        print(line, flush=True)
        self.log.write(line + "\n")
        self.log.flush()

    def send(self, frame: bytes):
        self.sock.sendto(frame, self.qemu)

    def run(self):
        while True:
            try:
                frame, _src = self.sock.recvfrom(65535)
            except socket.timeout:
                continue
            self.handle(frame)

    def handle(self, frame: bytes):
        if len(frame) < 14:
            return
        ethertype = frame[12:14]
        if ethertype == ETH_ARP:
            self.on_arp(frame)
        elif ethertype == ETH_IPV4:
            self.on_ipv4(frame)

    def on_arp(self, frame: bytes):
        arp = frame[14:]
        if len(arp) < 28 or arp[6:8] != b"\x00\x01":
            return
        if arp[24:28] != SERVER_IP:
            return
        reply = (
            frame[6:12]                      # the requester
            + SERVER_MAC
            + ETH_ARP
            + struct.pack("!HHBBH", 1, 0x0800, 6, 4, 2)
            + SERVER_MAC
            + SERVER_IP
            + arp[8:14]
            + arp[14:18]
        )
        self.send(reply)

    def on_ipv4(self, frame: bytes):
        ip = frame[14:]
        if len(ip) < 20 or ip[0] >> 4 != 4:
            return
        ihl = (ip[0] & 0x0F) * 4
        if ihl < 20 or len(ip) < ihl:
            return
        total = struct.unpack("!H", ip[2:4])[0]
        if total < ihl or total > len(ip):
            return
        proto = ip[9]
        if proto != 17:
            return
        body = ip[ihl:total]
        if len(body) < 8:
            return
        sport, dport = struct.unpack("!HH", body[:4])
        if dport == DHCP_SERVER_PORT and sport == DHCP_CLIENT_PORT:
            self.on_dhcp(body[8:])
        elif dport == CRASH_PORT:
            self.on_crash(body[8:])

    # ------------------------------------------------------------------ DHCP

    def on_dhcp(self, payload: bytes):
        if len(payload) < 243 or payload[236:240] != DHCP_MAGIC:
            return
        if payload[240] != 53 or payload[241] != 1:
            return
        msg = payload[242]
        if msg == DHCP_DISCOVER:
            reply = self.dhcp_reply(payload, DHCP_OFFER)
            self.emit(f"[crash-wire] DHCP OFFER to {payload[4:8].hex()}")
        elif msg == DHCP_REQUEST:
            reply = self.dhcp_reply(payload, DHCP_ACK)
            self.emit(f"[crash-wire] DHCP ACK to {payload[4:8].hex()}")
        else:
            return
        self.send(
            ipv4_udp(BROADCAST_MAC, SERVER_MAC, SERVER_IP, b"\xff\xff\xff\xff",
                     DHCP_SERVER_PORT, DHCP_CLIENT_PORT, reply)
        )

    def dhcp_reply(self, req: bytes, msg_type: int) -> bytes:
        bootp = bytearray(240)
        bootp[0] = 2                     # BOOTREPLY
        bootp[1] = 1
        bootp[2] = 6
        bootp[4:8] = req[4:8]            # xid
        bootp[16:20] = GUEST_IP          # yiaddr
        bootp[28:34] = req[28:34]        # chaddr
        bootp[236:240] = DHCP_MAGIC
        options = (
            bytes([53, 1, msg_type])
            + bytes([54, 4]) + SERVER_IP
            + bytes([51, 4]) + struct.pack("!I", LEASE_SECS)
            + bytes([1, 4]) + NETMASK
            + bytes([3, 4]) + SERVER_IP
            + b"\xff"
        )
        return bytes(bootp) + options

    # ---------------------------------------------------------------- crash

    def on_crash(self, payload: bytes):
        if len(payload) < CRASH_HEADER or payload[:4] != CRASH_MAGIC:
            return
        seq, count = struct.unpack("!HH", payload[4:8])
        data = payload[CRASH_HEADER:]
        if count == 0 or seq >= count:
            return
        self.count = count
        if seq in self.chunks:
            return
        self.chunks[seq] = data
        self.emit(f"[crash-wire] chunk {seq}/{count - 1} {len(data)} bytes")
        if len(self.chunks) == count and not self.assembled:
            self.assembled = True
            joined = b"".join(self.chunks[i] for i in range(count))
            self.out.write_bytes(joined)
            self.emit(f"[crash-wire] assembled {len(joined)} bytes in {count} chunks")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--listen", type=int, required=True)
    parser.add_argument("--qemu", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--log", type=Path)
    args = parser.parse_args()
    log = args.log.open("w") if args.log else sys.stdout
    fixture = Fixture(args.listen, args.qemu, args.out, log)
    print(f"[crash-wire] listening on {args.listen}, qemu on {args.qemu}, "
          f"export port {CRASH_PORT}", flush=True)
    try:
        fixture.run()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
