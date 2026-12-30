#!/usr/bin/env python3
"""swap_live_host.py WORK STREAM_BYTES: the host's ends of test_netd_swap_live_boot.sh.

Through QEMU's user network (the guest's 10.0.2.2 is the host's loopback):

- the stream on 8091: the pattern (byte i is i mod PERIOD), until swap_check
  says its swaps are made (SWAPS_MADE on the serial) and TAIL_BYTES more
  have gone, so the swaps run under traffic and the stream ends with them
  however fast the host moves it; STREAM_BYTES at most. A fixed length would
  have a loaded host still draining it long after the swaps, and the boot
  judged on the host's throughput. The count sent goes to stream.log, and
  the guest must name the same count, every byte as sent;
- the ticker on 8092: a line every TICK_S until WORK/stop exists, each
  line's echo timed; then echo.log and the longest wait in ticker.log;
- serial.clock.log: the serial's svcd and swap_check lines stamped with the
  host's time they arrived, on the ticker's clock.

Every time in the logs is seconds since the fixture started, so a wait and
a swap read on one clock.
"""

import socket
import sys
import threading
import time
from pathlib import Path

PERIOD = 251
CHUNK = bytes(i % PERIOD for i in range(PERIOD * 4096))
# The stream past the swaps: the successor carries it to the end.
TAIL_BYTES = 64 << 20
LOG_EVERY = 64 << 20
SWAPS_MADE = b"[swap_check] swaps made"
TICK_S = 0.1
SERIAL_POLL_S = 0.01
STREAM_PORT = 8091
TICKER_PORT = 8092

T0 = time.monotonic()


def clock() -> float:
    return time.monotonic() - T0


def log(work: Path, name: str, line: str) -> None:
    with open(work / name, "a") as f:
        f.write(line + "\n")


def listener(port: int) -> socket.socket:
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", port))
    s.listen(2)
    return s


def send_stream(
    conn: socket.socket,
    total: int,
    swaps_made: threading.Event,
    work: Path,
    tail: int = TAIL_BYTES,
) -> int:
    """Send the pattern on `conn` until TAIL bytes past `swaps_made`, TOTAL
    at most; then close the write side and wait for the guest's close.
    Returns the count sent; logs it, or the error that stopped it."""
    sent = 0
    end = total
    began = time.monotonic()
    try:
        while sent < end:
            if end == total and swaps_made.is_set():
                end = min(total, sent + tail)
                log(work, "stream.log", "the swaps are made at %d bytes" % sent)
            # Every chunk starts at a multiple of PERIOD, so it starts the
            # pattern again.
            n = min(len(CHUNK), end - sent)
            conn.sendall(CHUNK[:n])
            sent += n
            if sent % LOG_EVERY < n:
                log(
                    work,
                    "stream.log",
                    "%.3f s: %d bytes" % (time.monotonic() - began, sent),
                )
        conn.shutdown(socket.SHUT_WR)
        conn.recv(1)
        log(work, "stream.log", "sent %d bytes" % sent)
    except OSError as e:
        log(work, "stream.log", "error after %d bytes: %s" % (sent, e))
    return sent


def stream(
    s: socket.socket, total: int, swaps_made: threading.Event, work: Path
) -> None:
    conn, _ = s.accept()
    log(work, "stream.log", "accepted")
    send_stream(conn, total, swaps_made, work)
    conn.close()


def ticker(s: socket.socket, work: Path) -> None:
    conn, _ = s.accept()
    log(work, "ticker.log", "accepted")
    sent_at = {}
    waits = []

    def reader() -> None:
        buf = b""
        while True:
            try:
                data = conn.recv(4096)
            except OSError as e:
                log(work, "ticker.log", "read error: %s" % e)
                return
            if not data:
                return
            now = clock()
            buf += data
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                n = int(line.split()[1])
                waits.append((n, sent_at[n], now - sent_at[n]))

    t = threading.Thread(target=reader, daemon=True)
    t.start()
    n = 0
    try:
        while not (work / "stop").exists():
            sent_at[n] = clock()
            conn.sendall(b"tick %06d\n" % n)
            n += 1
            time.sleep(TICK_S)
    except OSError as e:
        log(work, "ticker.log", "send error after %d ticks: %s" % (n, e))
    time.sleep(1)
    conn.shutdown(socket.SHUT_WR)
    t.join(5)
    conn.close()
    # Every wait, from when its tick was sent, for blackout_judge.py --echo.
    with open(work / "echo.log", "w") as f:
        for tick, began, w in waits:
            f.write(
                "tick %d sent at %.3f s waited %d ms\n" % (tick, began, int(w * 1000))
            )
    worst = max(waits, key=lambda x: x[2], default=(0, 0.0, 0.0))
    log(
        work,
        "ticker.log",
        "ticks %d echoed %d longest %d ms from %.3f s"
        % (n, len(waits), int(worst[2] * 1000), worst[1]),
    )


def watch_serial(
    path: Path, out: Path, swaps_made: threading.Event, until: threading.Event
) -> None:
    """Stamp each svcd and swap_check line of `path` with the host's time it
    arrived, into `out`, and set `swaps_made` at SWAPS_MADE. QEMU writes the
    serial file as the guest writes the UART, and a read every SERIAL_POLL_S
    places a line within that."""
    seen = b""
    pos = 0
    with open(out, "a") as stamped:
        while not until.is_set():
            try:
                with open(path, "rb") as f:
                    f.seek(pos)
                    data = f.read()
            except FileNotFoundError:
                data = b""
            now = clock()
            pos += len(data)
            seen += data
            while b"\n" in seen:
                line, seen = seen.split(b"\n", 1)
                line = line.rstrip(b"\r")
                if line.startswith(SWAPS_MADE):
                    swaps_made.set()
                if line.startswith((b"[svcd]", b"[swap_check]")):
                    stamped.write("%.3f %s\n" % (now, line.decode("utf-8", "replace")))
                    stamped.flush()
            time.sleep(SERIAL_POLL_S)


def main(work: Path, total: int) -> int:
    try:
        st, tk = listener(STREAM_PORT), listener(TICKER_PORT)
    except OSError as e:
        log(work, "stream.log", "bind failed: %s" % e)
        return 1
    log(work, "stream.log", "listening")
    swaps_made = threading.Event()
    done = threading.Event()
    a = threading.Thread(target=stream, args=(st, total, swaps_made, work))
    b = threading.Thread(target=ticker, args=(tk, work))
    c = threading.Thread(
        target=watch_serial,
        args=(work / "serial.log", work / "serial.clock.log", swaps_made, done),
        daemon=True,
    )
    a.start()
    b.start()
    c.start()
    a.join()
    b.join()
    done.set()
    c.join(1)
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sys.exit(main(Path(sys.argv[1]), int(sys.argv[2])))
