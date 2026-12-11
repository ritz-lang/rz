#!/usr/bin/env python3
"""The host end of the lx0 bridge boot test (tools/test_bridge_boot.sh).

Two jobs, until killed:

  echo     a TCP echo server on an ephemeral 127.0.0.1 port, which the
           guest reaches as 10.0.2.2:<port> through QEMU's user network:
           tier1's bridge_test port A connects to it through netd's NAT.
  publish  connects to --forward (QEMU's hostfwd to the guest's published
           port) until a connection is answered, sends the echo port as one
           line and expects `A:<line>` back from port A.

    bridge_host.py --forward PORT --log FILE

Each event is one log line; `publish answered` means the -p rule delivered
a host connection to port A.
"""

from __future__ import annotations

import argparse
import socket
import sys
import threading
import time

RETRY_S = 0.5
IO_TIMEOUT_S = 10.0


def log_line(log, line: str) -> None:
    log.write(line + "\n")
    log.flush()


def echo_one(conn: socket.socket, peer, log) -> None:
    with conn:
        conn.settimeout(IO_TIMEOUT_S)
        total = 0
        try:
            while True:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                conn.sendall(chunk)
                total += len(chunk)
        except OSError as e:
            log_line(log, f"echo error {e}")
        log_line(log, f"echo connection from {peer[0]} echoed {total}")


def serve_echo(server: socket.socket, log) -> None:
    while True:
        conn, peer = server.accept()
        threading.Thread(target=echo_one, args=(conn, peer, log), daemon=True).start()


def read_line(sock: socket.socket) -> bytes:
    data = b""
    while not data.endswith(b"\n"):
        chunk = sock.recv(256)
        if not chunk:
            break
        data += chunk
    return data


def publish(forward: int, echo_port: int, log) -> None:
    line = f"{echo_port}\n".encode()
    while True:
        try:
            with socket.create_connection(("127.0.0.1", forward), timeout=IO_TIMEOUT_S) as s:
                s.sendall(line)
                reply = read_line(s)
            if reply == b"A:" + line:
                log_line(log, "publish answered")
                return
            if reply:
                log_line(log, f"publish wrong reply {reply!r}")
                return
        except OSError:
            pass
        time.sleep(RETRY_S)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--forward", type=int, required=True)
    parser.add_argument("--log", required=True)
    args = parser.parse_args()
    with open(args.log, "a", encoding="utf-8") as log:
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", 0))
        server.listen(8)
        echo_port = server.getsockname()[1]
        log_line(log, f"echo listening {echo_port}")
        threading.Thread(target=serve_echo, args=(server, log), daemon=True).start()
        publish(args.forward, echo_port, log)
        while True:
            time.sleep(3600)


if __name__ == "__main__":
    sys.exit(main())
