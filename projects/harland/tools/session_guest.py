"""A booted guest whose console a session types at (session_suite.py).

`Guest.boot` starts QEMU with COM1 and the human monitor on unix sockets and
returns once rzsh prompts. A session then types commands with `run` and
reports what the host saw with `verdict`; each prints one PASS or FAIL line,
and `failed` counts the FAILs. A command after which no prompt comes back
raises NoPrompt: nothing typed behind it would be answered. `power_on` starts
a machine that has ended again, on the disks it has.
"""

from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from shell_session import Console, PROMPT, before_prompt, _lines, _listing, _ok

# Seconds QEMU has to connect its serial port and monitor.
CONNECT_WAIT = 30.0
# Seconds a guest that is powering off has to end QEMU.
POWER_OFF_WAIT = 15.0
# Quiet the console needs after boot or another test, so a late service line
# does not land in the next command's output.
SETTLE = 0.5
# More lines than a service logs in a boot.
LOG_LINES = 10000
# A log's line: its time, UTC or seconds since the boot, then what was said.
STAMPED = re.compile(r"(?:\+\d+\.\d+|\S+Z) ")


class NoPrompt(Exception):
    """The guest did not come back to its prompt."""


class BootFailed(Exception):
    """The guest never reached its first prompt."""


class QemuMissing(Exception):
    """QEMU could not be started: a setup error, not a test's."""


class Monitor:
    """QEMU's human monitor on a unix socket: one command, its reply read."""

    def __init__(self, conn: socket.socket):
        self.sock = conn
        self.sock.settimeout(10)
        self._read_until(b"(qemu) ")

    def _read_until(self, marker: bytes) -> bytes:
        got = b""
        while marker not in got:
            chunk = self.sock.recv(4096)
            if not chunk:
                break
            got += chunk
        return got

    def command(self, line: str) -> str:
        self.sock.sendall((line + "\n").encode())
        return self._read_until(b"(qemu) ").decode(errors="replace")

    def close(self) -> None:
        self.sock.close()


def free_port() -> int:
    """A loopback port free over TCP and UDP."""
    for _ in range(100):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp, socket.socket() as tcp:
            udp.bind(("127.0.0.1", 0))
            port = udp.getsockname()[1]
            try:
                tcp.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise OSError("no port is free over both TCP and UDP")


class Guest:
    """The guest, its console and its monitor."""

    def __init__(self, qemu: Sequence[str], proc: subprocess.Popen, con: Console, monitor: Monitor,
                 timeout: float, log_path: Path):
        self.qemu = qemu
        self.proc = proc
        self.con = con
        self.monitor = monitor
        self.timeout = timeout
        self.log_path = log_path
        self.failed = 0
        self.services_on_console = False    # whether they also write there
        self.boot_at = 0            # where in con.seen this boot starts

    @classmethod
    def boot(cls, qemu: Sequence[str], log_path: Path, timeout: float) -> Guest:
        """Start `qemu` and wait for rzsh's first prompt. The serial log goes
        to `log_path` as it arrives. Raises QemuMissing or BootFailed."""
        proc, conn, monitor = _start(qemu)
        guest = cls(qemu, proc, Console(conn, open(log_path, "wb")), monitor, timeout, log_path)
        try:
            guest._first()
        except BootFailed:
            guest.close()
            raise
        return guest

    def power_on(self) -> None:
        """Start the machine again once it has ended, and wait for rzsh's
        first prompt. The console and its log go on."""
        _stop(self.proc)
        self.monitor.close()
        self.con.conn.close()
        self.proc, conn, self.monitor = _start(self.qemu)
        before, self.con = self.con, Console(conn, self.con.log)
        self.con.seen = before.seen
        self.boot_at = len(before.seen)
        self._first()

    def _first(self) -> None:
        if self.con.expect(PROMPT, self.timeout) is None:
            tail = self.con.seen[-2000:].decode(errors="replace").replace("\r", "")
            raise BootFailed(f"no rzsh prompt within {self.timeout:.0f}s (the guest "
                             f"stopped, panicked or hung up)\n{tail}")

    def close(self) -> None:
        """Stop QEMU if it still runs, and drop the sockets and the log."""
        _stop(self.proc)
        self.monitor.close()
        self.con.conn.close()
        self.con.log.close()

    def settle(self) -> None:
        """Read what the console prints on its own, so the next command's
        output is its own."""
        self.con.drain(SETTLE)

    def wait_for(self, line: bytes, what: str) -> None:
        """Wait for `line`, which a service logs once a boot: seen already
        in this one, or to come."""
        if line not in self.con.seen[self.boot_at:] and self.con.expect(line, self.timeout) is None:
            raise NoPrompt(f"{what} within {self.timeout:.0f}s")

    def typed(self, command: str, wait: float | None = None) -> bytes:
        """Type `command`; everything up to the prompt after it."""
        limit = self.timeout if wait is None else wait
        self.con.type_line(command)
        out = self.con.expect(PROMPT, limit)
        if out is None:
            raise NoPrompt(f"`{command}`: no prompt afterwards within {limit:.0f}s; "
                           f"got {self.con.buf[-300:].decode(errors='replace')!r}")
        return out

    def capture(self, command: str, wait: float | None = None) -> list[str]:
        """Type `command`; the lines it printed."""
        return _listing(_lines(before_prompt(self.typed(command, wait))))

    def service_log(self, name: str) -> list[str]:
        """What service `name` has logged, each line after its time; none
        while there is no such log. svclog reads the files itself, so a
        svcd that hangs does not keep its log."""
        lines = self.capture(f"svclog read {name} {LOG_LINES}")
        return [line for line in lines if STAMPED.match(line)]

    def run(self, command: str, what: str, check: Callable[[list[str]], bool],
            wait: float | None = None) -> list[str]:
        """Type `command` and check the lines it printed; returns them."""
        out = self.typed(command, wait)
        lines = _listing(_lines(before_prompt(out)))
        self.failed += _ok(check(lines), what, out)
        return lines

    def verdict(self, cond: bool, what: str, detail: str = "") -> None:
        """Report a check made on the host."""
        self.failed += _ok(cond, what, detail.encode())

    def host(self, argv: Sequence[str], timeout: float,
             stdin: str = "") -> subprocess.CompletedProcess[str]:
        """Run `argv` on the host, reading the console meanwhile: QEMU stalls
        a guest whose serial line nobody reads. Status 124 at `timeout`."""
        with tempfile.TemporaryFile("w+") as given, tempfile.TemporaryFile("w+") as out, \
                tempfile.TemporaryFile("w+") as err:
            given.write(stdin)
            given.seek(0)
            proc = subprocess.Popen(argv, stdin=given, stdout=out, stderr=err)
            deadline = time.monotonic() + timeout
            while proc.poll() is None and time.monotonic() < deadline:
                self.con.drain(0.05)
            status = proc.poll()
            if status is None:
                proc.kill()
                proc.wait()
                status = 124
            out.seek(0)
            err.seek(0)
            return subprocess.CompletedProcess(argv, status, out.read(), err.read())

    def ended(self) -> int | None:
        """QEMU's exit status once a guest that powered itself off is gone;
        None when it is still running."""
        try:
            return self.proc.wait(timeout=POWER_OFF_WAIT)
        except subprocess.TimeoutExpired:
            return None

    def prompt_again(self) -> bool:
        """Bring a console a failed test left mid-command back to a prompt."""
        for _ in range(3):
            self.con.type_bytes(b"\x03")
            if self.con.expect(PROMPT, 10.0) is not None:
                self.settle()
                return True
        return False


def _listener(path: Path) -> socket.socket:
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(str(path))
    srv.listen(1)
    srv.settimeout(CONNECT_WAIT)
    return srv


def _start(qemu: Sequence[str]) -> tuple[subprocess.Popen, socket.socket, Monitor]:
    """Start `qemu`: its process, COM1 and the monitor. Raises QemuMissing or
    BootFailed."""
    # Under /tmp, not TMPDIR: a gate's TMPDIR can overrun sun_path.
    socks = Path(tempfile.mkdtemp(prefix="rz_suite_", dir=os.environ.get("SOCK_DIR", "/tmp")))
    try:
        with _listener(socks / "con") as con_srv, _listener(socks / "mon") as mon_srv:
            argv = [*qemu, "-chardev", f"socket,id=con,path={socks / 'con'}",
                    "-serial", "none",
                    "-device", "isa-serial,chardev=con,iobase=0x3f8,irq=4,baudbase=921600",
                    "-monitor", f"unix:{socks / 'mon'}"]
            try:
                proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            except OSError as e:
                raise QemuMissing(str(e)) from e
            try:
                conn, _ = con_srv.accept()
                mon, _ = mon_srv.accept()
            except TimeoutError as e:
                raise BootFailed(f"QEMU never connected its serial port and monitor"
                                 f"{_stop(proc)}") from e
    finally:
        shutil.rmtree(socks, ignore_errors=True)
    return proc, conn, Monitor(mon)


def _stop(proc: subprocess.Popen) -> str:
    """Kill QEMU if it runs; what it said on stderr, for a message. Nothing
    when it was stopped before."""
    if proc.stderr.closed:
        return ""
    if proc.poll() is None:
        proc.kill()
    _, err = proc.communicate()
    said = (err or b"").decode(errors="replace").strip()
    return f" (exit {proc.returncode}): {said}" if said else ""
