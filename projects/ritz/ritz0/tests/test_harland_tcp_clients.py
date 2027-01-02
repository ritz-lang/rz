"""The 20-client TCP boot's host clients, against a forwarder like QEMU's.

projects/harland/tools/tcp_clients.py reaches the guest through QEMU's
hostfwd, whose listening socket has a backlog of 1. Clients that connect
faster than QEMU accepts are reset by the host's kernel, and the boot then
fails for a connection the guest never saw.

`Forwarder` stands in for QEMU and the guest: backlog 1, a pause before each
accept, and the guest's echo server, which serves one stream to its end
before the next. It needs no QEMU, guest or build.
"""

import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

SCRIPT = Path(__file__).resolve().parents[3] / "harland" / "tools" / "tcp_clients.py"
CLIENTS = 20
ROUNDS = 10
ACCEPT_PAUSE_S = 0.005


class Forwarder:
    """Accepts CLIENTS streams, checks that none has sent yet, then echoes
    them in turn and the DONE sentinel last.

    With `reset_at`, it resets that stream once it has accepted stream
    `reset_after`, and echoes nothing. The others stay open until `close`, so
    the reset is the only error the script can meet."""

    def __init__(self, reset_at: int | None = None, reset_after: int | None = None):
        self.reset_at = reset_at
        self.reset_after = reset_after
        self.open_together = 0
        self.sent_early = 0
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.sock.settimeout(10)
        self.port = self.sock.getsockname()[1]
        self.streams: list[socket.socket] = []
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def accept(self) -> socket.socket:
        time.sleep(ACCEPT_PAUSE_S)
        stream, _ = self.sock.accept()
        stream.settimeout(10)
        return stream

    def serve(self):
        streams = self.streams
        try:
            for i in range(CLIENTS):
                streams.append(self.accept())
                if i == self.reset_after:
                    reset = streams[self.reset_at]
                    reset.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                    reset.close()
            if self.reset_at is not None:
                return
            for stream in streams:
                stream.setblocking(False)
                try:
                    early = stream.recv(1, socket.MSG_PEEK)
                    self.open_together += early != b""
                    self.sent_early += early != b""
                except BlockingIOError:
                    self.open_together += 1
                stream.settimeout(10)
            for stream in streams:
                self.echo(stream)
            self.echo(self.accept())
        except OSError:
            pass  # the script's verdict and the counts say what happened

    def close(self):
        """Ends the forwarder. Call it once the script has exited."""
        self.sock.shutdown(socket.SHUT_RDWR)  # wakes a pending accept
        self.thread.join(timeout=15)
        self.sock.close()
        for stream in self.streams:
            stream.close()

    @staticmethod
    def echo(stream: socket.socket):
        while data := stream.recv(65536):
            stream.sendall(data)
        stream.close()


def run_clients(forwarder: Forwarder) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            [sys.executable, "-I", SCRIPT, "--port", str(forwarder.port), "--clients", str(CLIENTS),
             "--connect-timeout", "10", "--io-timeout", "10"],
            capture_output=True, text=True, timeout=60)
    finally:
        forwarder.close()


def test_no_client_overruns_the_forwarders_backlog():
    for n in range(ROUNDS):
        forwarder = Forwarder()
        done = run_clients(forwarder)
        assert done.returncode == 0, f"round {n}: {done.stdout}{done.stderr}"
        assert f"[tcp-clients] {CLIENTS}/{CLIENTS} ok" in done.stdout
        assert "[tcp-clients] sentinel ok" in done.stdout
        assert forwarder.open_together == CLIENTS, f"round {n}"


def test_no_client_sends_before_all_are_open():
    forwarder = Forwarder()
    done = run_clients(forwarder)
    assert done.returncode == 0, done.stdout
    assert forwarder.sent_early == 0


@pytest.mark.parametrize("reset_after", [
    pytest.param(3, id="as-it-is-accepted"),
    pytest.param(4, id="after-the-next-has-opened"),
])
def test_a_reset_client_fails_the_run_at_once_and_is_not_retried(reset_after):
    forwarder = Forwarder(reset_at=3, reset_after=reset_after)
    start = time.monotonic()
    done = run_clients(forwarder)
    took = time.monotonic() - start
    assert done.returncode == 1, done.stdout
    assert "[tcp-clients] client 3 FAIL: open: " in done.stdout
    assert "Connection reset by peer" in done.stdout
    assert "[tcp-clients] FAILED" in done.stdout
    assert took < 5, f"the others waited out a timeout: {took:.1f} s"
