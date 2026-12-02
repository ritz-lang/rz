#!/usr/bin/env python3
"""A seeded lossy wire between QEMU and a host fixture (docs/TCP.md section 9).

QEMU's `-netdev dgram` sends each guest Ethernet frame as one UDP datagram.
This proxy sits between QEMU and the fixture (tools/tcp_wire.py): it takes
QEMU's datagrams on --qemu-side and the fixture's on --wire-side, and
passes each on after the link's delay, unless a fault takes it. Faults hit
only IPv4 TCP frames to or from --tcp-port, so DHCP, ARP and the other
checks see a clean wire:

  loss      the frame is dropped
  corrupt   one bit after the Ethernet header is flipped, so the IPv4 or
            TCP checksum must catch it
  dup       the frame is delivered twice
  reorder   the frame is held back --reorder-ms, so later ones overtake it
  jitter    0..=--jitter-ms extra delay, drawn per frame

Every draw comes from one random.Random(--seed), so a run's faults replay
for the same frame sequence. It runs until killed (SIGTERM), then logs one
`[lossy-proxy] ...` line with its counters.

    lossy_proxy.py --qemu-side PORT --qemu PORT --wire-side PORT --wire PORT
                   --tcp-port 7004 --seed N --loss 0.01 [--corrupt P]
                   [--dup P] [--reorder P] [--reorder-ms MS]
                   [--delay-ms MS] [--jitter-ms MS] [--log FILE]
"""

from __future__ import annotations

import argparse
import heapq
import random
import select
import signal
import socket
import sys
import time

ETH_HEADER = 14
ETH_IPV4 = b"\x08\x00"
IPPROTO_TCP = 6


def tcp_ports(frame: bytes) -> tuple[int, int] | None:
    """The (source, destination) ports of an IPv4 TCP frame, else None."""
    if len(frame) < ETH_HEADER + 20 or frame[12:14] != ETH_IPV4:
        return None
    ip = frame[ETH_HEADER:]
    ihl = (ip[0] & 0x0F) * 4
    if ip[9] != IPPROTO_TCP or ihl < 20 or len(ip) < ihl + 4:
        return None
    return (ip[ihl] << 8 | ip[ihl + 1], ip[ihl + 2] << 8 | ip[ihl + 3])


class Faults:
    """The link's fault rates (probabilities per frame) and delays (ms)."""

    def __init__(self, args):
        self.loss = args.loss
        self.corrupt = args.corrupt
        self.dup = args.dup
        self.reorder = args.reorder
        self.reorder_ms = args.reorder_ms
        self.delay_ms = args.delay_ms
        self.jitter_ms = args.jitter_ms


class Proxy:
    def __init__(self, args, log):
        self.faults = Faults(args)
        self.rng = random.Random(args.seed)
        self.tcp_port = args.tcp_port
        self.log = log
        self.qemu_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.qemu_sock.bind(("127.0.0.1", args.qemu_side))
        self.wire_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.wire_sock.bind(("127.0.0.1", args.wire_side))
        self.qemu = ("127.0.0.1", args.qemu)
        self.wire = ("127.0.0.1", args.wire)
        self.queue: list[tuple[float, int, socket.socket, tuple, bytes]] = []
        self.order = 0
        self.counts = {"frames": 0, "faultable": 0, "lost": 0, "corrupted": 0,
                       "duplicated": 0, "reordered": 0}

    def roll(self, p: float) -> bool:
        return p > 0 and self.rng.random() < p

    def schedule(self, out: socket.socket, to: tuple, frame: bytes, extra_ms: float):
        due = time.monotonic() + extra_ms / 1000.0
        heapq.heappush(self.queue, (due, self.order, out, to, frame))
        self.order += 1

    def forward(self, out: socket.socket, to: tuple, frame: bytes):
        self.counts["frames"] += 1
        ports = tcp_ports(frame)
        f = self.faults
        if ports is None or self.tcp_port not in ports:
            self.schedule(out, to, frame, f.delay_ms)
            return
        self.counts["faultable"] += 1
        if self.roll(f.loss):
            self.counts["lost"] += 1
            return
        if len(frame) > ETH_HEADER and self.roll(f.corrupt):
            self.counts["corrupted"] += 1
            bit = self.rng.randrange((len(frame) - ETH_HEADER) * 8)
            flipped = bytearray(frame)
            flipped[ETH_HEADER + bit // 8] ^= 1 << (bit % 8)
            frame = bytes(flipped)
        copies = 2 if self.roll(f.dup) else 1
        if copies == 2:
            self.counts["duplicated"] += 1
        for _ in range(copies):
            extra = f.delay_ms + (self.rng.uniform(0, f.jitter_ms) if f.jitter_ms else 0)
            if self.roll(f.reorder):
                self.counts["reordered"] += 1
                extra += f.reorder_ms
            self.schedule(out, to, frame, extra)

    def flush_due(self):
        now = time.monotonic()
        while self.queue and self.queue[0][0] <= now:
            _due, _order, out, to, frame = heapq.heappop(self.queue)
            out.sendto(frame, to)

    def run(self):
        socks = [self.qemu_sock, self.wire_sock]
        while True:
            timeout = 0.05
            if self.queue:
                timeout = max(0.0, min(timeout, self.queue[0][0] - time.monotonic()))
            ready, _, _ = select.select(socks, [], [], timeout)
            for s in ready:
                frame, _src = s.recvfrom(65535)
                if s is self.qemu_sock:
                    self.forward(self.wire_sock, self.wire, frame)
                else:
                    self.forward(self.qemu_sock, self.qemu, frame)
            self.flush_due()

    def report(self):
        c = self.counts
        line = ("[lossy-proxy] frames {frames} tcp-port {faultable} lost {lost} "
                "corrupted {corrupted} duplicated {duplicated} reordered {reordered}"
                .format(**c))
        self.log.write(line + "\n")
        self.log.flush()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--qemu-side", type=int, required=True,
                        help="the port QEMU sends to")
    parser.add_argument("--qemu", type=int, required=True,
                        help="QEMU's own port")
    parser.add_argument("--wire-side", type=int, required=True,
                        help="the port the fixture sends to")
    parser.add_argument("--wire", type=int, required=True,
                        help="the fixture's own port")
    parser.add_argument("--tcp-port", type=int, required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--loss", type=float, default=0.0)
    parser.add_argument("--corrupt", type=float, default=0.0)
    parser.add_argument("--dup", type=float, default=0.0)
    parser.add_argument("--reorder", type=float, default=0.0)
    parser.add_argument("--reorder-ms", type=float, default=0.0)
    parser.add_argument("--delay-ms", type=float, default=0.0)
    parser.add_argument("--jitter-ms", type=float, default=0.0)
    parser.add_argument("--log", type=str)
    args = parser.parse_args()
    log = open(args.log, "a") if args.log else sys.stdout
    proxy = Proxy(args, log)

    def stop(_signum, _frame):
        proxy.report()
        sys.exit(0)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    proxy.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
