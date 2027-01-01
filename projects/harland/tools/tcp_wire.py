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
  7004  bulk: the guest streams --bulk-bytes of the bulk pattern and closes
              its half; the fixture checks every byte, then streams the
              same count back and closes. Every segment's checksums are
              verified, so tools/lossy_proxy.py can corrupt this port's
              frames, and the fixture retransmits what the proxy loses.
              Each direction's time and rate are logged.
  other any other destination is ignored, so an off-link peer times out

An echo or HTTP segment the guest does not acknowledge is sent again, and
each resend is logged as `[tcp-wire] resend port P seq S len N`: those ports
meet no fault from the proxy, so a resend says the guest lost a frame or was
slow to answer one.

    tcp_wire.py --listen PORT --qemu PORT --body-out FILE [--log FILE]
                [--bulk-bytes N]

The lease is 10.0.2.15/24 with router 10.0.2.2. It runs until killed,
logging each answer as one line.
"""

from __future__ import annotations

import argparse
import socket
import struct
import sys
import time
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
BULK_PORT = 7004

# The bulk pattern: byte i of a stream is BULK_BLOCK[i % BULK_PERIOD] ^ tag,
# where block byte j is the top byte of j * BULK_MUL modulo 2^64. The period
# is prime, so a segment delivered at the wrong offset by any whole number
# of MSS-sized segments reads wrong. tier1's tcp_test computes the same.
BULK_PERIOD = 65521
BULK_MUL = 0x9E3779B97F4A7C15
BULK_GUEST_TAG = 0x5A                   # guest to host
BULK_HOST_TAG = 0xA5                    # host to guest
BULK_BLOCK = bytes(((j * BULK_MUL) & 0xFFFFFFFFFFFFFFFF) >> 56 for j in range(BULK_PERIOD))
BULK_DEFAULT_BYTES = 16 * 1024 * 1024
BULK_WINDOW_CAP = 65535
BULK_RTO_S = 0.2
BULK_RTO_MAX_S = 2.0
BULK_DUP_ACKS = 3

# The echo and HTTP services' retransmission timer, doubled on each resend of
# one segment. Well past the guest's delayed ACK, so a slow host does not
# look like a lost frame.
STREAM_RTO_S = 1.0
STREAM_RTO_MAX_S = 8.0

# The passive-open boot test: the guest listens on SERVE_PORT and this
# fixture is the client. `--mode flood` probes for the listener, sends
# --flood raw SYNs from distinct ports, abandons the half-opens they leave
# with RSTs (what a client that gives up sends), then makes one normal
# connect and the `DONE` sentinel that stops the guest.
SERVER_SERVE_PORT = 7004
PROBE_SPORT = 30000
NORMAL_SPORT = 30001
SENTINEL_SPORT = 30002
FLOOD_BASE = 20000
FLOOD_ISS_BASE = 0x40000000
PROBE_ISS = 0x30000000
NORMAL_ISS = 0x31000000
SENTINEL_ISS = 0x32000000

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


def bulk_pattern(tag: int, total: int) -> bytes:
    """The first `total` bytes of the bulk stream sent with `tag`."""
    reps = total // BULK_PERIOD + 1
    return bytes(b ^ tag for b in BULK_BLOCK) * reps


def seq_diff(a: int, b: int) -> int:
    """a - b in the 32-bit sequence space, as a signed distance."""
    d = (a - b) & SEQ_MASK
    return d - (1 << 32) if d >= 1 << 31 else d


class Bulk:
    """The bulk service's state: the guest's stream in, then ours out."""

    def __init__(self, total: int, up: bytes, down: bytes):
        self.total = total
        self.up_pattern = up
        self.down_pattern = down
        self.received = 0
        self.mismatch: int | None = None
        self.started = time.monotonic()
        self.up_done_at = 0.0
        self.sending = False
        self.snd_una = 0                 # stream offsets, FIN at `total`
        self.snd_nxt = 0
        self.peer_wnd = 0
        self.dup_acks = 0
        self.rto = BULK_RTO_S
        self.retx_at = 0.0
        self.fin_sent = False
        self.done = False
        self.retransmits = 0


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
        self.bulk: Bulk | None = None
        # Echo and HTTP segments the guest has not acknowledged, oldest
        # first: (seq, flags, payload).
        self.unacked: list[tuple[int, int, bytes]] = []
        self.rto = STREAM_RTO_S
        self.retx_at = 0.0


class FloodClient:
    """A raw TCP client for the flood test: SYN, one payload segment, FIN."""

    def __init__(self, sport: int, iss: int, payload: bytes):
        self.sport = sport
        self.iss = iss
        self.payload = payload
        self.server_iss = 0
        self.snd_nxt = (iss + 1) & SEQ_MASK
        self.rcv_nxt = 0
        self.established = False
        self.fin_sent = False
        self.fin_seq = 0
        self.received = bytearray()
        self.done = False
        self.last_tx = 0.0


class Fixture:
    def __init__(self, listen: int, qemu: int, log, bulk_bytes: int,
                 mode: str = "serve", serve_port: int = SERVER_SERVE_PORT,
                 flood: int = 1000):
        self.qemu = ("127.0.0.1", qemu)
        self.log = log
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", listen))
        self.sock.settimeout(0.02)
        self.conns: dict[tuple[int, int], Conn] = {}
        self.guest_mac = BROADCAST_MAC
        self.guest_ip = GUEST_IP
        self.bulk_bytes = bulk_bytes
        self.bulk_up = bulk_pattern(BULK_GUEST_TAG, bulk_bytes)
        self.bulk_down = bulk_pattern(BULK_HOST_TAG, bulk_bytes)
        self.checksum_drops = 0
        self.mode = mode
        self.serve_port = serve_port
        self.flood_count = flood
        # The flood driver's state: wait for DHCP, probe for the listener,
        # flood, reclaim the half-opens, then one normal client and the
        # DONE sentinel.
        self.lease = False
        self.phase = "idle"
        self.phase_at = 0.0
        self.probe_at = 0.0
        self.flood_ports: list[int] = []
        self.normal: FloodClient | None = None
        self.sentinel_c: FloodClient | None = None

    def emit(self, line: str):
        print(line, flush=True)
        self.log.write(line + "\n")
        self.log.flush()

    def send(self, frame: bytes):
        self.sock.sendto(frame, self.qemu)

    def run(self):
        while True:
            self.tick(time.monotonic())
            try:
                frame, _src = self.sock.recvfrom(65535)
            except socket.timeout:
                pass
            else:
                self.handle(frame)
            self.bulk_tick()
            self.stream_tick(time.monotonic())

    # ------------------------------------------------------- flood driver

    def tick(self, now: float):
        if self.mode != "flood" or not self.lease or now < self.phase_at:
            return
        if self.phase == "probe":
            self.send(self.client_seg(PROBE_SPORT, PROBE_ISS, 0, TCP_SYN))
            self.phase_at = now + 0.3
        elif self.phase == "flood_wait":
            self.send_flood_resets()
            self.phase = "cleanup"
            self.phase_at = now + 0.5
        elif self.phase == "cleanup":
            self.send_flood_resets()
            self.normal = FloodClient(NORMAL_SPORT, NORMAL_ISS, b"PING")
            self.phase = "normal"
            self.phase_at = now
        elif self.phase == "normal":
            self.drive_client(self.normal, now)
        elif self.phase == "sentinel":
            self.drive_client(self.sentinel_c, now)

    # One segment from the fixture (a client) to the guest's `serve_port`.
    def client_seg(self, sport: int, seq: int, ack: int, flags: int,
                   payload: bytes = b"") -> bytes:
        return tcp_segment(self.guest_mac, SERVER_MAC, GUEST_IP,
                           sport, self.serve_port, seq, ack, flags,
                           payload=payload)

    def send_flood(self):
        self.flood_ports = [FLOOD_BASE + i for i in range(self.flood_count)]
        for i, sport in enumerate(self.flood_ports):
            iss = (FLOOD_ISS_BASE + i * 7919) & SEQ_MASK
            self.send(self.client_seg(sport, iss, 0, TCP_SYN))
        self.emit(f"[tcp-wire] syn flood sent {self.flood_count}")

    def send_flood_resets(self):
        for i, sport in enumerate(self.flood_ports):
            iss = (FLOOD_ISS_BASE + i * 7919) & SEQ_MASK
            self.send(self.client_seg(sport, (iss + 1) & SEQ_MASK, 0, TCP_RST))

    # ACK the current receive point with our next send sequence.
    def send_ack(self, c: FloodClient):
        self.send(self.client_seg(c.sport, c.snd_nxt, c.rcv_nxt, TCP_ACK))

    # Retransmit an unfinished client's SYN (and the flood's RST reclaim)
    # every second; once established, resend the payload and FIN.
    def drive_client(self, c: FloodClient | None, now: float):
        if c is None or c.done or now - c.last_tx < 1.0:
            return
        c.last_tx = now
        if not c.established:
            self.send(self.client_seg(c.sport, c.iss, 0, TCP_SYN))
            if c.sport == NORMAL_SPORT:
                # A flood SYN may still be reaching the guest: keep the
                # half-open cap reclaiming those ports.
                self.send_flood_resets()
            return
        if len(c.received) < len(c.payload):
            # The guest's window was closed when the payload first went out
            # (it opens on accept), so the payload may have been dropped:
            # retransmit it, and the FIN after it once it is echoed.
            self.send(self.client_seg(c.sport, (c.iss + 1) & SEQ_MASK,
                                      c.rcv_nxt, TCP_ACK | TCP_PSH,
                                      payload=c.payload))
            return
        # The payload was echoed; send our FIN again.
        self.send(self.client_seg(c.sport, c.fin_seq, c.rcv_nxt,
                                  TCP_FIN | TCP_ACK))

    def on_flood_tcp(self, our_port: int, guest_port: int, seq: int, ack: int,
                     flags: int, payload: bytes):
        if self.serve_port != guest_port:
            return
        if flags & TCP_RST:
            if our_port == PROBE_SPORT and self.phase == "probe":
                self.phase_at = time.monotonic() + 0.2
            return
        if our_port == PROBE_SPORT:
            if (flags & TCP_SYN) and (flags & TCP_ACK):
                # The guest is listening. Abandon the probe and flood.
                self.send(self.client_seg(PROBE_SPORT, (PROBE_ISS + 1) & SEQ_MASK,
                                          (seq + 1) & SEQ_MASK, TCP_RST))
                self.send_flood()
                self.phase = "flood_wait"
                self.phase_at = time.monotonic() + 0.8
            return
        if our_port == NORMAL_SPORT:
            self.on_client_segment(self.normal, seq, ack, flags, payload, "normal")
        elif our_port == SENTINEL_SPORT:
            self.on_client_segment(self.sentinel_c, seq, ack, flags, payload, "sentinel")

    def on_client_segment(self, c: FloodClient | None, seq: int, ack: int,
                          flags: int, payload: bytes, which: str):
        if c is None or c.done:
            return
        if flags & TCP_SYN:
            if not c.established and ack == ((c.iss + 1) & SEQ_MASK):
                c.server_iss = seq
                c.rcv_nxt = (seq + 1) & SEQ_MASK
                c.snd_nxt = (c.iss + 1) & SEQ_MASK
                c.established = True
                self.send_ack(c)                     # ACK the SYN-ACK
                if c.payload:
                    self.send(self.client_seg(c.sport, c.snd_nxt, c.rcv_nxt,
                                              TCP_ACK | TCP_PSH, payload=c.payload))
                    c.snd_nxt = (c.snd_nxt + len(c.payload)) & SEQ_MASK
                c.fin_seq = c.snd_nxt
                self.send(self.client_seg(c.sport, c.fin_seq, c.rcv_nxt,
                                          TCP_FIN | TCP_ACK))
                c.snd_nxt = (c.snd_nxt + 1) & SEQ_MASK
                c.fin_sent = True
                c.last_tx = time.monotonic()
            return
        if payload:
            if seq == c.rcv_nxt:
                c.received += payload
                c.rcv_nxt = (c.rcv_nxt + len(payload)) & SEQ_MASK
            self.send_ack(c)
        if flags & TCP_FIN:
            c.rcv_nxt = (c.rcv_nxt + 1) & SEQ_MASK
            self.send_ack(c)
            if bytes(c.received) == c.payload:
                c.done = True
                self.client_done(which)

    def client_done(self, which: str):
        if which == "normal":
            self.emit("[tcp-wire] flood normal connect ok")
            self.sentinel_c = FloodClient(SENTINEL_SPORT, SENTINEL_ISS, b"DONE")
            self.phase = "sentinel"
            self.phase_at = time.monotonic()
        else:
            self.emit("[tcp-wire] flood sentinel ok")
            self.phase = "done"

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
        # A flipped bit (tools/lossy_proxy.py) fails one of the checksums.
        body = ip[ihl:total]
        pseudo = src_ip + dst_ip + struct.pack("!BBH", 0, 6, len(body))
        if checksum(bytes(ip[:ihl])) != 0 or checksum(pseudo + bytes(body)) != 0:
            self.checksum_drops += 1
            return
        self.on_tcp(guest_mac, src_ip, body)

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
            self.lease = True
            if self.mode == "flood" and self.phase == "idle":
                self.phase = "probe"
                self.phase_at = time.monotonic()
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

        if self.mode == "flood":
            # sport is the guest's source (its serve port); dport is ours.
            self.on_flood_tcp(dport, sport, seq, ack, flags, payload)
            return

        if flags & TCP_RST:
            conn = self.conns.pop(key, None)
            if conn is not None and conn.service == ECHO_PORT:
                self.emit(f"[tcp-wire] echo done {conn.echoed} bytes")
            return

        if flags & TCP_SYN:
            if dport == CLOSED_PORT or dport not in (ECHO_PORT, HTTP_PORT, RST_PORT, BULK_PORT):
                self.emit(f"[tcp-wire] refused port {dport}")
                self.send(tcp_segment(guest_mac, SERVER_MAC, guest_ip,
                                      dport, sport, 0, (seq + 1) & SEQ_MASK,
                                      TCP_RST | TCP_ACK))
                return
            conn = self.conns.get(key)
            if conn is None:
                conn = Conn(dport, (seq + 1) & SEQ_MASK, guest_mac)
                if dport == BULK_PORT:
                    conn.bulk = Bulk(self.bulk_bytes, self.bulk_up, self.bulk_down)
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
        self.guest_ip = guest_ip
        if conn.bulk is not None:
            self.on_bulk(key, conn, seq, ack, flags, struct.unpack("!H", body[14:16])[0], payload)
            return
        if flags & TCP_ACK:
            self.stream_acked(conn, ack)

        if flags & TCP_FIN:
            conn.client_nxt = (seq + len(payload) + 1) & SEQ_MASK
            if conn.service == ECHO_PORT:
                self.emit(f"[tcp-wire] echo done {conn.echoed} bytes")
            # Every guest FIN is acknowledged, ours sent or not: one left
            # unanswered holds the guest's stream in LAST_ACK, in use,
            # until its retransmissions give up.
            reply = TCP_ACK
            if not conn.fin_sent:
                conn.fin_sent = True
                reply = TCP_FIN | TCP_ACK
            self.send(tcp_segment(guest_mac, SERVER_MAC, guest_ip,
                                  dport, sport, conn.server_nxt,
                                  conn.client_nxt, reply))
            self.conns.pop(key, None)
            return

        if payload:
            if seq == conn.client_nxt:
                conn.client_nxt = (seq + len(payload)) & SEQ_MASK
                if conn.service == ECHO_PORT:
                    conn.echoed += len(payload)
                    self.stream_send(key, conn, TCP_ACK | TCP_PSH, payload)
                elif conn.service == HTTP_PORT and not conn.http_sent:
                    conn.http_sent = True
                    response = (b"HTTP/1.1 200 OK\r\n"
                                b"Content-Type: text/plain\r\n"
                                b"Connection: close\r\n"
                                + b"Content-Length: " + str(len(BODY)).encode()
                                + b"\r\n\r\n" + BODY)
                    self.stream_send(key, conn, TCP_ACK | TCP_PSH, response)
                    # The connection stays until the guest's own FIN is
                    # acknowledged.
                    conn.fin_sent = True
                    self.stream_send(key, conn, TCP_FIN | TCP_ACK)
                    self.emit(f"[tcp-wire] http served {len(BODY)} bytes")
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


    # ---------------------------------------------------------- echo and HTTP

    def stream_segment(self, key, conn: Conn, seq: int, flags: int, payload: bytes):
        sport, dport = key
        self.send(tcp_segment(conn.guest_mac, SERVER_MAC, self.guest_ip,
                              dport, sport, seq, conn.client_nxt, flags,
                              payload=payload))

    def stream_send(self, key, conn: Conn, flags: int, payload: bytes = b""):
        """Send the stream's next segment and keep it until it is acknowledged."""
        if not conn.unacked:
            conn.rto = STREAM_RTO_S
            conn.retx_at = time.monotonic() + conn.rto
        conn.unacked.append((conn.server_nxt, flags, payload))
        self.stream_segment(key, conn, conn.server_nxt, flags, payload)
        taken = len(payload) + (1 if flags & TCP_FIN else 0)
        conn.server_nxt = (conn.server_nxt + taken) & SEQ_MASK

    def stream_acked(self, conn: Conn, ack: int):
        """Forget the segments `ack` covers; the timer starts over on progress."""
        held = len(conn.unacked)
        while conn.unacked:
            seq, flags, payload = conn.unacked[0]
            end = seq + len(payload) + (1 if flags & TCP_FIN else 0)
            if seq_diff(ack, end) < 0:
                break
            conn.unacked.pop(0)
        if len(conn.unacked) < held:
            conn.rto = STREAM_RTO_S
            conn.retx_at = time.monotonic() + conn.rto

    def stream_tick(self, now: float):
        """Resend each stream's oldest segment whose acknowledgement is overdue."""
        for key, conn in self.conns.items():
            if not conn.unacked or now < conn.retx_at:
                continue
            seq, flags, payload = conn.unacked[0]
            conn.rto = min(conn.rto * 2, STREAM_RTO_MAX_S)
            conn.retx_at = now + conn.rto
            self.emit(f"[tcp-wire] resend port {conn.service} seq {seq} len {len(payload)}")
            self.stream_segment(key, conn, seq, flags, payload)

    # ------------------------------------------------------------------ bulk

    def bulk_segment(self, key, conn: Conn, flags: int, seq: int, payload: bytes = b""):
        sport, dport = key
        self.send(tcp_segment(conn.guest_mac, SERVER_MAC, self.guest_ip,
                              dport, sport, seq, conn.client_nxt, flags,
                              payload=payload))

    def on_bulk(self, key, conn: Conn, seq: int, ack: int, flags: int,
                window: int, payload: bytes):
        b = conn.bulk
        if flags & TCP_ACK and b.sending:
            self.bulk_acked(key, conn, seq_diff(ack, conn.server_iss + 1), window)
        if payload:
            if seq == conn.client_nxt and b.received + len(payload) <= b.total:
                want = b.up_pattern[b.received:b.received + len(payload)]
                if b.mismatch is None and payload != want:
                    at = next(i for i in range(len(payload)) if payload[i] != want[i])
                    b.mismatch = b.received + at
                    self.emit(f"[tcp-wire] bulk up MISMATCH at {b.mismatch}")
                b.received += len(payload)
                conn.client_nxt = (conn.client_nxt + len(payload)) & SEQ_MASK
            # In order or not, the cumulative ACK says what we hold.
            self.bulk_segment(key, conn, TCP_ACK, conn.server_iss + 1 + b.snd_nxt)
        if flags & TCP_FIN:
            fin_at = (seq + len(payload)) & SEQ_MASK
            if fin_at == conn.client_nxt and not b.sending:
                conn.client_nxt = (conn.client_nxt + 1) & SEQ_MASK
                b.up_done_at = time.monotonic()
                ms = (b.up_done_at - b.started) * 1000
                verdict = "ok" if b.received == b.total and b.mismatch is None else "BAD"
                self.emit(f"[tcp-wire] bulk up {b.received} bytes in {ms:.0f} ms "
                          f"({b.received / max(ms, 1) / 1048.576:.2f} MiB/s) {verdict}")
                b.sending = True
                b.peer_wnd = window
                self.bulk_send(key, conn)
            else:
                # A retransmitted FIN: the ACK went missing.
                self.bulk_segment(key, conn, TCP_ACK, conn.server_iss + 1 + b.snd_nxt)

    def bulk_acked(self, key, conn: Conn, acked: int, window: int):
        b = conn.bulk
        window_changed = window != b.peer_wnd
        b.peer_wnd = window
        limit = b.total + (1 if b.fin_sent else 0)
        if acked > b.snd_una and acked <= limit:
            b.snd_una = acked
            b.dup_acks = 0
            b.rto = BULK_RTO_S
            b.retx_at = time.monotonic() + b.rto
            if b.snd_nxt < b.snd_una:
                b.snd_nxt = b.snd_una
        elif acked == b.snd_una and b.snd_nxt > b.snd_una and not window_changed:
            # RFC 5681 section 2: a duplicate acknowledges nothing new while
            # data is outstanding and repeats the window. A window update
            # is not one, so the guest reopening its window resends nothing.
            b.dup_acks += 1
            if b.dup_acks == BULK_DUP_ACKS:
                self.bulk_resend_una(key, conn)
        if b.fin_sent and b.snd_una == b.total + 1 and not b.done:
            b.done = True
            ms = (time.monotonic() - b.up_done_at) * 1000
            self.emit(f"[tcp-wire] bulk down {b.total} bytes in {ms:.0f} ms "
                      f"({b.total / max(ms, 1) / 1048.576:.2f} MiB/s) "
                      f"retransmits {b.retransmits} checksum-drops {self.checksum_drops}")
            self.conns.pop(key, None)
            return
        self.bulk_send(key, conn)

    def bulk_resend_una(self, key, conn: Conn):
        b = conn.bulk
        b.retransmits += 1
        if b.snd_una >= b.total:
            self.bulk_segment(key, conn, TCP_FIN | TCP_ACK, conn.server_iss + 1 + b.total)
            return
        n = min(MSS, b.total - b.snd_una)
        self.bulk_segment(key, conn, TCP_ACK | TCP_PSH, conn.server_iss + 1 + b.snd_una,
                          b.down_pattern[b.snd_una:b.snd_una + n])

    def bulk_send(self, key, conn: Conn):
        """Send what the guest's window allows, then the FIN."""
        b = conn.bulk
        window = min(b.peer_wnd, BULK_WINDOW_CAP)
        while b.snd_nxt < b.total and b.snd_nxt - b.snd_una < window:
            n = min(MSS, b.total - b.snd_nxt, window - (b.snd_nxt - b.snd_una))
            self.bulk_segment(key, conn, TCP_ACK | TCP_PSH, conn.server_iss + 1 + b.snd_nxt,
                              b.down_pattern[b.snd_nxt:b.snd_nxt + n])
            b.snd_nxt += n
            if b.retx_at == 0.0:
                b.retx_at = time.monotonic() + b.rto
        if b.snd_nxt == b.total and b.snd_una == b.total and not b.fin_sent:
            b.fin_sent = True
            b.snd_nxt = b.total + 1
            self.bulk_segment(key, conn, TCP_FIN | TCP_ACK, conn.server_iss + 1 + b.total)
            b.retx_at = time.monotonic() + b.rto

    def bulk_tick(self):
        """The bulk sender's RTO: go back to the oldest unacknowledged byte."""
        now = time.monotonic()
        for key, conn in list(self.conns.items()):
            b = conn.bulk
            if b is None or not b.sending or b.done or b.retx_at == 0.0 or now < b.retx_at:
                continue
            b.rto = min(b.rto * 2, BULK_RTO_MAX_S)
            b.retx_at = now + b.rto
            b.dup_acks = 0
            if b.snd_una >= b.total:
                b.retransmits += 1
                self.bulk_segment(key, conn, TCP_FIN | TCP_ACK, conn.server_iss + 1 + b.total)
                continue
            b.snd_nxt = b.snd_una
            # A closed window still gets one segment: the probe that reopens it.
            if b.peer_wnd == 0:
                self.bulk_resend_una(key, conn)
                b.snd_nxt = b.snd_una + min(MSS, b.total - b.snd_una)
                continue
            b.retransmits += 1
            self.bulk_send(key, conn)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--listen", type=int, required=True)
    parser.add_argument("--qemu", type=int, required=True)
    parser.add_argument("--body-out", type=Path, required=True)
    parser.add_argument("--log", type=Path)
    parser.add_argument("--bulk-bytes", type=int, default=BULK_DEFAULT_BYTES)
    parser.add_argument("--mode", choices=("serve", "flood"), default="serve")
    parser.add_argument("--serve-port", type=int, default=SERVER_SERVE_PORT)
    parser.add_argument("--flood", type=int, default=1000)
    args = parser.parse_args()
    args.body_out.write_bytes(BODY)
    log = args.log.open("w") if args.log else sys.stdout
    fixture = Fixture(args.listen, args.qemu, log, args.bulk_bytes, args.mode,
                      args.serve_port, args.flood)
    print(f"[tcp-wire] listening on {args.listen}, qemu on {args.qemu}, "
          f"body {len(BODY)} bytes, mode {args.mode}", flush=True)
    try:
        fixture.run()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
