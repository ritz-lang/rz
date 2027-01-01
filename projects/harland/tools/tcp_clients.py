#!/usr/bin/env python3
"""The host clients of the TCP passive-open boot test (docs/TCP.md).

The guest runs an echo server on 7004 behind a QEMU user-network hostfwd.
This process holds --clients real TCP connections open at once, then each
sends --bytes of a fixed pattern and reads the echo back, checking every byte.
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

QEMU's hostfwd socket has a listen backlog of 1. Connections that come faster
than QEMU accepts them overrun it, and the host's kernel resets some before
the guest sees a SYN. So each connection is opened only once QEMU has accepted
the one before, and none sends until all are open. A reset is never retried:
it fails the run, because it may be the guest's.

One `[tcp-clients] ... ok` line per milestone; exit 0 only when all the
clients and the sentinel verified.
"""

from __future__ import annotations

import argparse
import socket
import struct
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
    """A connection to the hostfwd, retried while it is refused: QEMU has not
    opened the hostfwd yet. A successful connect says nothing about QEMU or
    the guest (see the module doc). Any other error is the caller's."""
    while True:
        try:
            return socket.create_connection(("127.0.0.1", port), timeout=60)
        except ConnectionRefusedError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.25)


def proc_net_addr(addr: tuple[str, int]) -> str:
    """`addr` as /proc/net/tcp writes it: the address as one native-endian
    word, then the port, in hex."""
    return f"{struct.unpack('=I', socket.inet_aton(addr[0]))[0]:08X}:{addr[1]:04X}"


def is_accepted(s: socket.socket, port: int) -> bool:
    """Whether the process listening on `port` has accepted `s`: only then
    does the far end's line in /proc/net/tcp carry a socket inode."""
    ends = [proc_net_addr(("127.0.0.1", port)), proc_net_addr(s.getsockname())]
    with open("/proc/net/tcp") as table:
        next(table)
        for line in table:
            field = line.split()
            if field[1:3] == ends:
                return field[9] != "0"
    return False


def check_open(s: socket.socket) -> None:
    """Raise the error the non-blocking `s` was closed with, if it was. Nothing
    has been sent, so the far end has nothing to say on an open connection."""
    try:
        early = s.recv(1, socket.MSG_PEEK)
    except BlockingIOError:
        return
    raise ConnectionError("closed before it sent" if early == b"" else "echo before it sent")


def open_client(port: int, deadline: float) -> socket.socket:
    """A non-blocking connection the hostfwd has accepted, so its backlog is
    free again."""
    s = connect_retry(port, deadline)
    s.setblocking(False)
    try:
        while not is_accepted(s, port):
            check_open(s)
            if time.monotonic() >= deadline:
                raise TimeoutError("the hostfwd never accepted it")
            time.sleep(0.001)
    except OSError:
        s.close()
        raise
    return s


def run_client(s: socket.socket, want: bytes, io_timeout: float) -> str | None:
    """One echo client on the open `s`; None on success, otherwise why it failed."""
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
    streams: list[socket.socket] = []
    index = 0
    try:
        for index in range(args.clients):
            streams.append(open_client(args.port, deadline))
        for index, s in enumerate(streams):
            check_open(s)
    except OSError as e:
        print(f"[tcp-clients] client {index} FAIL: open: {e}", flush=True)
        print("[tcp-clients] FAILED", flush=True)
        return 1
    print(f"[tcp-clients] {len(streams)} open at once", flush=True)

    results: list[str | None] = [None] * args.clients

    def run(index: int) -> None:
        results[index] = run_client(streams[index], want, args.io_timeout)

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
