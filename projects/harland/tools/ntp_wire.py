#!/usr/bin/env python3
"""The host end of the wall-clock boot test (AGAST #5288).

The guest's virtio-net sits alone on a QEMU `-netdev dgram` port whose
other end is this process: every Ethernet frame the guest sends arrives
here as one UDP datagram, and every datagram sent back goes onto the wire.
That makes this the guest's DHCP server (with option 42 naming itself as
the NTP server), its ARP peer, and its SNTP server, with no slirp (which
has no NTP) in the path.

    ntp_wire.py --listen PORT --qemu PORT [--time UNIX_SECS] [--log FILE]

The DHCP lease is 10.0.2.15/24 with a router and NTP server of 10.0.2.2.
The SNTP reply carries --time (default 2030-01-01T00:00:00Z) in receive
and transmit, echoing the client's transmit timestamp as originate. It
runs until killed, logging each answer as one line.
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
SNTP_PORT = 123
SNTP_CLIENT_PORT = 49151

DHCP_MAGIC = b"\x63\x82\x53\x63"
DHCP_DISCOVER = 1
DHCP_OFFER = 2
DHCP_REQUEST = 3
DHCP_ACK = 5
LEASE_SECS = 3600
NTP_EPOCH_OFFSET = 2208988800
DEFAULT_TIME = 1893456000          # 2030-01-01T00:00:00Z


def checksum(data: bytes) -> int:
    """The Internet checksum (RFC 1071) of `data`."""
    if len(data) % 2:
        data += b"\0"
    total = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return ~total & 0xFFFF


class Fixture:
    def __init__(self, listen: int, qemu: int, time_secs: int, log):
        self.qemu = ("127.0.0.1", qemu)
        self.time_secs = time_secs
        self.log = log
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", listen))
        self.sock.settimeout(1.0)
        self.offers = 0
        self.acks = 0
        self.sntp = 0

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
        if ihl < 20 or len(ip) < ihl + 8 or ip[9] != 17:
            return
        total = struct.unpack("!H", ip[2:4])[0]
        if total < ihl + 8 or total > len(ip):
            return
        udp = ip[ihl:total]
        sport, dport, ulen = struct.unpack("!HHH", udp[:6])
        if ulen < 8 or ulen > len(udp):
            return
        payload = udp[8:ulen]
        src_ip = ip[12:16]
        if dport == DHCP_SERVER_PORT and sport == DHCP_CLIENT_PORT:
            self.on_dhcp(payload)
        elif dport == SNTP_PORT:
            self.on_sntp(payload, frame[6:12], src_ip, sport)

    def on_dhcp(self, payload: bytes):
        if len(payload) < 243 or payload[236:240] != DHCP_MAGIC:
            return
        kind = payload[240:243]
        if kind[0] != 53 or kind[1] != 1:
            return
        msg = kind[2]
        if msg == DHCP_DISCOVER:
            reply = self.dhcp_reply(payload, DHCP_OFFER)
            self.offers += 1
            self.emit(f"[ntp-wire] DHCP OFFER to {payload[4:8].hex()}")
        elif msg == DHCP_REQUEST:
            reply = self.dhcp_reply(payload, DHCP_ACK)
            self.acks += 1
            self.emit(f"[ntp-wire] DHCP ACK to {payload[4:8].hex()} ntp={ip_text(SERVER_IP)}")
        else:
            return
        self.send(
            ipv4_udp(
                BROADCAST_MAC,
                SERVER_MAC,
                SERVER_IP,
                b"\xff\xff\xff\xff",
                DHCP_SERVER_PORT,
                DHCP_CLIENT_PORT,
                reply,
            )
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
            + bytes([42, 4]) + SERVER_IP
            + b"\xff"
        )
        return bytes(bootp) + options

    def on_sntp(self, payload: bytes, guest_mac: bytes, guest_ip: bytes, guest_port: int):
        if len(payload) < 48:
            return
        ntp_secs = (self.time_secs + NTP_EPOCH_OFFSET) & 0xFFFFFFFF
        stamp = struct.pack("!II", ntp_secs, 0)
        reply = bytearray(48)
        reply[0] = 0x24                  # LI 0, VN 4, mode 4
        reply[1] = 2                     # stratum
        reply[24:32] = payload[40:48]    # originate: the client's transmit
        reply[32:40] = stamp             # receive
        reply[40:48] = stamp             # transmit
        self.sntp += 1
        self.emit(f"[ntp-wire] SNTP reply {self.time_secs} to {ip_text(guest_ip)}")
        self.send(
            ipv4_udp(
                guest_mac,
                SERVER_MAC,
                SERVER_IP,
                guest_ip,
                SNTP_PORT,
                guest_port if guest_port != 0 else SNTP_CLIENT_PORT,
                bytes(reply),
            )
        )


def ip_text(ip: bytes) -> str:
    return ".".join(str(b) for b in ip)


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


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--listen", type=int, required=True)
    parser.add_argument("--qemu", type=int, required=True)
    parser.add_argument("--time", type=int, default=DEFAULT_TIME)
    parser.add_argument("--log", type=Path)
    args = parser.parse_args()
    log = args.log.open("w") if args.log else sys.stdout
    fixture = Fixture(args.listen, args.qemu, args.time, log)
    print(f"[ntp-wire] listening on {args.listen}, qemu on {args.qemu}, "
          f"time {args.time}", flush=True)
    try:
        fixture.run()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
