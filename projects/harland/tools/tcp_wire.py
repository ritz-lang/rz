#!/usr/bin/env python3
"""The host end of the TCP boot test (docs/TCP.md).

The guest's NIC sits alone on a QEMU `-netdev dgram` port whose other end
is this process: every Ethernet frame the guest sends arrives here as one
UDP datagram, and every datagram sent back goes onto the wire. That makes
this the guest's DHCP server and ARP peer, and its TCP peer:

  7000  echo: every byte is echoed back; EOF after the guest's FIN
  7001  HTTP/1.1: a `GET /fixture` answers 200, the fixture body, then FIN
  7002  reset: the connection is established, one data segment arrives,
              then a RST in the sequence window
  7003  closed: the SYN is answered with a RST (`ECONNREFUSED`)
  other any other destination is ignored, so an off-link peer times out

    tcp_wire.py --listen PORT --qemu PORT --body-out FILE [--log FILE]

The lease is 10.0.2.15/24 with router 10.0.2.2. It runs until killed,
logging each answer as one line.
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

ECHO_PORT = 7000
HTTP_PORT = 7001
RST_PORT = 7002
CLOSED_PORT = 7003

# The fixture body the guest fetches; the boot script sha256s this file and
# compares it with the body the guest prints back in hex.
BODY = b"".join(b"Harland TCP fixture line %03d\n" % i for i in range(12))

TCP_FIN = 0x01
TCP_SYN = 0x02
TCP_RST = 0x04
TCP_PSH = 0x08
TCP_ACK = 0x10

MSS = 1460
WINDOW = 65535
SEQ_MASK = 0xFFFFFFFF


def checksum(data: bytes) -> int:
    """The Internet checksum (RFC 1071) of `data`."""
    if len(data) % 2:
        data += b"\0"
    total = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return ~total & 0xFFFF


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


def tcp_segment(dst_mac: bytes, src_mac: bytes, guest_ip: bytes,
                sport: int, dport: int, seq: int, ack: int, flags: int,
                payload: bytes = b"", options: bytes = b"") -> bytes:
    """One Ethernet frame carrying a TCP segment from SERVER_IP to the guest."""
    if len(options) % 4:
        options += b"\0" * (4 - len(options) % 4)
    data_off = 5 + len(options) // 4
    tcp = bytearray(20 + len(options))
    struct.pack_into("!HHIIBBHHH", tcp, 0, sport, dport, seq & SEQ_MASK,
                     ack & SEQ_MASK, data_off << 4, flags, WINDOW, 0, 0)
    tcp[20:] = options
    tcp += payload
    pseudo = SERVER_IP + guest_ip + struct.pack("!BBH", 0, 6, len(tcp))
    csum = checksum(pseudo + bytes(tcp))
    struct.pack_into("!H", tcp, 16, csum)

    header = bytearray(20)
    header[0] = 0x45
    header[2:4] = struct.pack("!H", 20 + len(tcp))
    header[8] = 64
    header[9] = 6                        # TCP
    header[12:16] = SERVER_IP
    header[16:20] = guest_ip
    header[10:12] = struct.pack("!H", checksum(bytes(header)))
    return dst_mac + src_mac + ETH_IPV4 + bytes(header) + bytes(tcp)


class Conn:
    """One TCP connection the fixture serves."""

    def __init__(self, service: int, client_nxt: int, guest_mac: bytes):
        self.service = service
        self.client_nxt = client_nxt
        self.server_iss = (0x40000000 + service * 7919 + client_nxt * 31) & SEQ_MASK
        self.server_nxt = (self.server_iss + 1) & SEQ_MASK
        self.guest_mac = guest_mac
        self.established = False
        self.http_sent = False
        self.rst_sent = False
        self.fin_sent = False
        self.echoed = 0


class Fixture:
    def __init__(self, listen: int, qemu: int, log):
        self.qemu = ("127.0.0.1", qemu)
        self.log = log
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", listen))
        self.sock.settimeout(1.0)
        self.conns: dict[tuple[int, int], Conn] = {}
        self.guest_mac = BROADCAST_MAC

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

    # ---------------------------------------------------------------- frames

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
        self.guest_mac = frame[6:12]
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
        guest_mac = frame[6:12]
        self.guest_mac = guest_mac
        src_ip = ip[12:16]
        dst_ip = ip[16:20]
        proto = ip[9]
        if proto == 17:
            body = ip[ihl:total]
            if len(body) >= 8:
                sport, dport = struct.unpack("!HH", body[:4])
                if dport == DHCP_SERVER_PORT and sport == DHCP_CLIENT_PORT:
                    self.on_dhcp(body[8:])
            return
        if proto != 6:
            return
        # An off-link destination (the timeout test) is not ours to answer.
        if dst_ip != SERVER_IP:
            return
        self.on_tcp(guest_mac, src_ip, ip[ihl:total])

    # ------------------------------------------------------------------ DHCP

    def on_dhcp(self, payload: bytes):
        if len(payload) < 243 or payload[236:240] != DHCP_MAGIC:
            return
        if payload[240] != 53 or payload[241] != 1:
            return
        msg = payload[242]
        if msg == DHCP_DISCOVER:
            reply = self.dhcp_reply(payload, DHCP_OFFER)
            self.emit(f"[tcp-wire] DHCP OFFER to {payload[4:8].hex()}")
        elif msg == DHCP_REQUEST:
            reply = self.dhcp_reply(payload, DHCP_ACK)
            self.emit(f"[tcp-wire] DHCP ACK to {payload[4:8].hex()}")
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

    # ------------------------------------------------------------------- TCP

    def on_tcp(self, guest_mac: bytes, guest_ip: bytes, body: bytes):
        if len(body) < 20:
            return
        sport, dport, seq, ack = struct.unpack("!HHII", body[:12])
        data_off = (body[12] >> 4) * 4
        if data_off < 20 or data_off > len(body):
            return
        flags = body[13]
        payload = body[data_off:]
        key = (sport, dport)

        if flags & TCP_RST:
            conn = self.conns.pop(key, None)
            if conn is not None and conn.service == ECHO_PORT:
                self.emit(f"[tcp-wire] echo done {conn.echoed} bytes")
            return

        if flags & TCP_SYN:
            if dport == CLOSED_PORT or dport not in (ECHO_PORT, HTTP_PORT, RST_PORT):
                self.emit(f"[tcp-wire] refused port {dport}")
                self.send(tcp_segment(guest_mac, SERVER_MAC, guest_ip,
                                      dport, sport, 0, (seq + 1) & SEQ_MASK,
                                      TCP_RST | TCP_ACK))
                return
            conn = self.conns.get(key)
            if conn is None:
                conn = Conn(dport, (seq + 1) & SEQ_MASK, guest_mac)
                self.conns[key] = conn
                self.emit(f"[tcp-wire] tcp connect port {dport}")
            self.send(tcp_segment(guest_mac, SERVER_MAC, guest_ip,
                                  dport, sport, conn.server_iss, conn.client_nxt,
                                  TCP_SYN | TCP_ACK,
                                  options=struct.pack("!BBH", 2, 4, MSS)))
            return

        conn = self.conns.get(key)
        if conn is None:
            return
        conn.guest_mac = guest_mac

        if flags & TCP_FIN:
            conn.client_nxt = (seq + len(payload) + 1) & SEQ_MASK
            if conn.service == ECHO_PORT:
                self.emit(f"[tcp-wire] echo done {conn.echoed} bytes")
            if not conn.fin_sent:
                conn.fin_sent = True
                self.send(tcp_segment(guest_mac, SERVER_MAC, guest_ip,
                                      dport, sport, conn.server_nxt,
                                      conn.client_nxt, TCP_FIN | TCP_ACK))
            self.conns.pop(key, None)
            return

        if payload:
            if seq == conn.client_nxt:
                conn.client_nxt = (seq + len(payload)) & SEQ_MASK
                if conn.service == ECHO_PORT:
                    conn.echoed += len(payload)
                    self.send(tcp_segment(guest_mac, SERVER_MAC, guest_ip,
                                          dport, sport, conn.server_nxt,
                                          conn.client_nxt, TCP_ACK | TCP_PSH,
                                          payload=payload))
                    conn.server_nxt = (conn.server_nxt + len(payload)) & SEQ_MASK
                elif conn.service == HTTP_PORT and not conn.http_sent:
                    conn.http_sent = True
                    response = (b"HTTP/1.1 200 OK\r\n"
                                b"Content-Type: text/plain\r\n"
                                b"Connection: close\r\n"
                                + b"Content-Length: " + str(len(BODY)).encode()
                                + b"\r\n\r\n" + BODY)
                    self.send(tcp_segment(guest_mac, SERVER_MAC, guest_ip,
                                          dport, sport, conn.server_nxt,
                                          conn.client_nxt, TCP_ACK | TCP_PSH,
                                          payload=response))
                    conn.server_nxt = (conn.server_nxt + len(response)) & SEQ_MASK
                    conn.fin_sent = True
                    self.send(tcp_segment(guest_mac, SERVER_MAC, guest_ip,
                                          dport, sport, conn.server_nxt,
                                          conn.client_nxt, TCP_FIN | TCP_ACK))
                    self.emit(f"[tcp-wire] http served {len(BODY)} bytes")
                    self.conns.pop(key, None)
            else:
                # Old or out-of-order data: acknowledge what we have.
                self.send(tcp_segment(guest_mac, SERVER_MAC, guest_ip,
                                      dport, sport, conn.server_nxt,
                                      conn.client_nxt, TCP_ACK))
            return

        if flags & TCP_ACK and not conn.established:
            conn.established = True
            if conn.service == RST_PORT and not conn.rst_sent:
                conn.rst_sent = True
                # One RST at the guest's next expected sequence drops the
                # established stream, with no data frame to lose or
                # reorder ahead of it.
                self.send(tcp_segment(guest_mac, SERVER_MAC, guest_ip,
                                      dport, sport, conn.server_nxt,
                                      conn.client_nxt, TCP_RST))
                self.emit("[tcp-wire] rst mid-stream")
                self.conns.pop(key, None)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--listen", type=int, required=True)
    parser.add_argument("--qemu", type=int, required=True)
    parser.add_argument("--body-out", type=Path, required=True)
    parser.add_argument("--log", type=Path)
    args = parser.parse_args()
    args.body_out.write_bytes(BODY)
    log = args.log.open("w") if args.log else sys.stdout
    fixture = Fixture(args.listen, args.qemu, log)
    print(f"[tcp-wire] listening on {args.listen}, qemu on {args.qemu}, "
          f"body {len(BODY)} bytes", flush=True)
    try:
        fixture.run()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
