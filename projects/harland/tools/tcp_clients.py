#!/usr/bin/env python3
"""The host clients of the TCP passive-open boot test (docs/TCP.md).

The guest runs an echo server on 7004 behind a QEMU user-network hostfwd.
This process opens --clients real TCP connections at once, each sends
--bytes of a fixed pattern and reads the echo back, checking every byte.
A final sentinel connection sends `DONE`, the guest's stop signal, so the
guest can then check netd's connection table is empty and report PASS.

    tcp_clients.py --port HOSTPORT [--clients 20] [--bytes 65536]
                   [--ready-log SERIAL --ready-line TEXT]
                   [--connect-timeout 120] [--io-timeout 90]

A hostfwd accepts the host's connect as soon as QEMU starts, long before
the guest listens: the SYN slirp then sends the guest is refused with a
RST, and slirp closes the host socket under the client's unread bytes,
which the client sees as ECONNRESET after connect() succeeded. With
--ready-log the clients start only once the guest's serial log holds
--ready-line, its "listening" report.

One `[tcp-clients] ... ok` line per milestone; exit 0 only when all the
clients and the sentinel verified.
"""

from __future__ import annotations

import argparse
import socket
import sys
import threading
import time

DONE = b"DONE"


def pattern(n: int) -> bytes:
    """The bytes a client sends and expects echoed: not `DONE` first."""
    return bytes(i & 0xFF for i in range(n))


def wait_ready(log: str, line: str, deadline: float) -> bool:
    """True once `line` appears in the file `log`, False at the deadline."""
    want = line.encode()
    while time.monotonic() < deadline:
        try:
            with open(log, "rb") as f:
                if want in f.read():
                    return True
        except FileNotFoundError:
            pass
        time.sleep(0.1)
    return False


def connect_retry(port: int, deadline: float) -> socket.socket:
    """A connection to the hostfwd, retried until QEMU accepts it.

    A connection refused means QEMU has not opened the hostfwd yet. A
    successful connect says nothing about the guest (see the module doc);
    a dropped SYN after that makes connect() block while the kernel
    retransmits, so this loop does not spawn a new four-tuple per retry.
    """
    while True:
        try:
            return socket.create_connection(("127.0.0.1", port), timeout=60)
        except ConnectionRefusedError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.25)
        except OSError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.25)


def run_client(port: int, want: bytes, deadline: float, io_timeout: float) -> str | None:
    """One echo client; None on success, otherwise why it failed."""
    try:
        s = connect_retry(port, deadline)
    except OSError as e:
        return f"connect: {e}"
    sender_error: list[str] = []
    try:
        s.settimeout(io_timeout)

        def send() -> None:
            try:
                s.sendall(want)
                s.shutdown(socket.SHUT_WR)
            except OSError as e:  # noqa: BLE001 - reported to the caller
                sender_error.append(str(e))

        sender = threading.Thread(target=send, daemon=True)
        sender.start()
        got = bytearray()
        while len(got) < len(want):
            chunk = s.recv(min(65536, len(want) - len(got)))
            if not chunk:
                break
            got += chunk
        sender.join(timeout=io_timeout)
        if sender_error:
            return f"send: {sender_error[0]}"
        if len(got) != len(want):
            return f"short echo {len(got)}/{len(want)}"
        if bytes(got) != want:
            return "echo mismatch"
        return None
    except OSError as e:
        return f"io: {e}"
    finally:
        s.close()


def run_sentinel(port: int, deadline: float) -> str | None:
    try:
        s = connect_retry(port, deadline)
    except OSError as e:
        return f"connect: {e}"
    try:
        s.settimeout(30)
        s.sendall(DONE)
        s.shutdown(socket.SHUT_WR)
        got = bytearray()
        while len(got) < len(DONE):
            chunk = s.recv(len(DONE) - len(got))
            if not chunk:
                break
            got += chunk
        if bytes(got) != DONE:
            return "sentinel echo mismatch"
        return None
    except OSError as e:
        return f"io: {e}"
    finally:
        s.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--clients", type=int, default=20)
    parser.add_argument("--bytes", type=int, default=65536)
    parser.add_argument("--ready-log", help="the guest serial log to watch")
    parser.add_argument("--ready-line", default="[tcp_serve_test] listening",
                        help="the --ready-log text that means the guest listens")
    parser.add_argument("--ready-timeout", type=float, default=240.0)
    parser.add_argument("--connect-timeout", type=float, default=120.0)
    parser.add_argument("--io-timeout", type=float, default=90.0)
    args = parser.parse_args()

    want = pattern(args.bytes)
    if args.ready_log is not None:
        ready_by = time.monotonic() + args.ready_timeout
        if not wait_ready(args.ready_log, args.ready_line, ready_by):
            print(f"[tcp-clients] guest never reported {args.ready_line!r}", flush=True)
            print("[tcp-clients] FAILED", flush=True)
            return 1
        print("[tcp-clients] guest listening", flush=True)
    deadline = time.monotonic() + args.connect_timeout
    results: list[str | None] = [None] * args.clients

    def run(index: int) -> None:
        results[index] = run_client(args.port, want, deadline, args.io_timeout)

    threads = [
        threading.Thread(target=run, args=(i,), daemon=True)
        for i in range(args.clients)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    failures = [(i, r) for i, r in enumerate(results) if r is not None]
    for index, reason in failures:
        print(f"[tcp-clients] client {index} FAIL: {reason}", flush=True)
    ok = args.clients - len(failures)
    print(f"[tcp-clients] {ok}/{args.clients} ok", flush=True)
    if failures:
        print("[tcp-clients] FAILED", flush=True)
        return 1

    sentinel_error = run_sentinel(args.port, deadline)
    if sentinel_error is not None:
        print(f"[tcp-clients] sentinel FAIL: {sentinel_error}", flush=True)
        print("[tcp-clients] FAILED", flush=True)
        return 1
    print("[tcp-clients] sentinel ok", flush=True)
    print("[tcp-clients] ALL PASSED", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
