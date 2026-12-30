"""The swap-live boot's host stream (projects/harland/tools/swap_live_host.py):
it runs until swap_check's swaps are made and a tail more, never past its
cap, and every byte is the pattern, so the boot's length follows the swaps,
not the host's throughput."""

import socket
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "harland" / "tools"))
import swap_live_host as host  # noqa: E402

CHUNK = len(host.CHUNK)


class Guest:
    """The guest's stream role: reads to the end, checking the pattern."""

    def __init__(
        self, conn: socket.socket, after: int | None, swaps_made: threading.Event
    ):
        self.conn, self.after, self.swaps_made = conn, after, swaps_made
        self.count, self.whole = 0, True
        self.thread = threading.Thread(target=self.read)
        self.thread.start()

    def read(self) -> None:
        while True:
            data = self.conn.recv(1 << 20)
            if not data:
                break
            for i, b in enumerate(data):
                if b != (self.count + i) % host.PERIOD:
                    self.whole = False
            self.count += len(data)
            if self.after is not None and self.count >= self.after:
                self.swaps_made.set()
        self.conn.close()


def streamed(tmp_path: Path, total: int, swaps_made_after: int | None, tail: int):
    """The count the host sent and the guest read, and whether every byte
    was the pattern, with the swaps made once the guest has read
    SWAPS_MADE_AFTER bytes (None: never)."""
    ours, theirs = socket.socketpair()
    swaps_made = threading.Event()
    guest = Guest(theirs, swaps_made_after, swaps_made)
    sent = host.send_stream(ours, total, swaps_made, tmp_path, tail)
    ours.close()
    guest.thread.join(10)
    return sent, guest.count, guest.whole, (tmp_path / "stream.log").read_text()


@pytest.mark.unit
def test_the_stream_ends_a_tail_after_the_swaps(tmp_path):
    total = 1000 * CHUNK
    sent, read, whole, said = streamed(tmp_path, total, 4 * CHUNK, tail=3 * CHUNK)
    assert sent == read and whole, said
    # The host sees the swaps late by what is in flight; never more than the cap.
    assert 7 * CHUNK <= sent < total // 2, said
    assert "the swaps are made at" in said and f"sent {sent} bytes" in said, said


@pytest.mark.unit
def test_a_stream_whose_swaps_never_end_stops_at_its_cap(tmp_path):
    total = 20 * CHUNK + 17
    sent, read, whole, said = streamed(tmp_path, total, None, tail=CHUNK)
    assert sent == read == total and whole, said
    assert "the swaps are made" not in said, said


@pytest.mark.unit
def test_the_tail_never_takes_the_stream_past_its_cap(tmp_path):
    total = 40 * CHUNK
    sent, read, whole, said = streamed(tmp_path, total, 4 * CHUNK, tail=1000 * CHUNK)
    assert sent == read == total and whole, said
    assert "the swaps are made at" in said, said


@pytest.mark.unit
def test_the_serial_watch_sees_the_swaps_made(tmp_path):
    serial, stamped = tmp_path / "serial.log", tmp_path / "serial.clock.log"
    serial.write_bytes(
        b"[netd] polling\r\n[svcd] swapped netd pid 4 for pid 9: blackout 3000 us\r\n"
        b"[swap_check] swaps made: the stream may end\r\n"
    )
    swaps_made, until = threading.Event(), threading.Event()
    t = threading.Thread(
        target=host.watch_serial, args=(serial, stamped, swaps_made, until)
    )
    t.start()
    assert swaps_made.wait(5), "the line was seen"
    until.set()
    t.join(5)
    lines = stamped.read_text().splitlines()
    assert [ln.split(" ", 1)[1] for ln in lines] == [
        "[svcd] swapped netd pid 4 for pid 9: blackout 3000 us",
        "[swap_check] swaps made: the stream may end",
    ], lines
