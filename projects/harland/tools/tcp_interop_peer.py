#!/usr/bin/env python3
"""The Linux end of the TCP interop test (docs/TCP.md section 9).

A plain Linux TCP socket: it accepts one connection on --listen:--port,
streams --bytes of the bulk pattern (HOST_TAG) to it while checking the
--bytes it receives (GUEST_TAG), then closes its half and waits for EOF.
netstack's tools/tcp_interop.ritz is the other end, through a tun device.
The pattern is tools/tcp_wire.py's; it is repeated here because `python3
-I` puts neither script's directory on sys.path.

    tcp_interop_peer.py --listen IP --port N --bytes N [--timeout S]

Prints one `[interop-peer] ...` line; exits 0 when every byte arrived
intact and all of ours were sent, else 1.
"""

from __future__ import annotations

import argparse
import socket
import sys
import threading

PERIOD = 65521
MUL = 0x9E3779B97F4A7C15
GUEST_TAG = 0x5A                         # what tcp_interop sends
HOST_TAG = 0xA5                          # what this end sends
BLOCK = bytes(((j * MUL) & 0xFFFFFFFFFFFFFFFF) >> 56 for j in range(PERIOD))
CHUNK = 65536


def pattern(tag: int, total: int) -> bytes:
    return (bytes(b ^ tag for b in BLOCK) * (total // PERIOD + 1))[:total]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--listen", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--bytes", type=int, required=True)
    parser.add_argument("--timeout", type=float, default=600.0)
    args = parser.parse_args()

    want = pattern(GUEST_TAG, args.bytes)
    ours = pattern(HOST_TAG, args.bytes)
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((args.listen, args.port))
    server.listen(1)
    server.settimeout(args.timeout)
    conn, peer = server.accept()
    conn.settimeout(args.timeout)

    sent = {"ok": False}

    def send_all():
        try:
            conn.sendall(ours)
            conn.shutdown(socket.SHUT_WR)
            sent["ok"] = True
        except OSError:
            pass

    writer = threading.Thread(target=send_all)
    writer.start()
    got = bytearray()
    try:
        while True:
            data = conn.recv(CHUNK)
            if not data:
                break
            got += data
    except OSError as e:
        print(f"[interop-peer] receive failed after {len(got)} bytes: {e}", flush=True)
        return 1
    writer.join()
    conn.close()
    mismatch = None
    if bytes(got[:len(want)]) != want[:len(got)]:
        mismatch = next(i for i in range(min(len(got), len(want))) if got[i] != want[i])
    intact = len(got) == args.bytes and mismatch is None
    print(f"[interop-peer] from {peer[0]}:{peer[1]} received {len(got)} bytes "
          f"{'intact' if intact else 'BAD (first wrong at %s)' % mismatch}, "
          f"sent {args.bytes if sent['ok'] else 'NOT all'}", flush=True)
    return 0 if intact and sent["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
