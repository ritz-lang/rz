#!/usr/bin/env python3
"""Hermetic OpenSSH sshd harness and transcript recorder for the ssh client.

Starts a throwaway OpenSSH ``sshd`` on 127.0.0.1, runs a real OpenSSH
``ssh`` client through a loopback relay, and records the raw byte stream of
the session into per-phase packet fixtures.  S6-S9 drive their sans-IO
layers with those fixtures.

Everything is offline and loopback-only.  A developer's ssh config cannot
influence the session: the client always runs with ``-F /dev/null``, and
``HOME``/``SSH_AUTH_SOCK`` are replaced with a scratch value.

Each session forces ``aes128-gcm@openssh.com``.  AES-GCM leaves the 4-byte
packet length clear (it is authenticated as associated data), so every
packet -- including the ones after NEWKEYS -- is still a self-delimiting
``uint32 length`` record on the wire and is split without the session keys.

Usage (the Makefile targets wrap these):

    python3 -I harness.py selftest             # fixtures + a live record
    python3 -I harness.py selftest --offline   # fixtures only
    python3 -I harness.py record --out DIR     # regenerate the checked-in set
    python3 -I harness.py serve --workdir DIR  # a server for a guest boot test

``selftest`` exits 77, printing the reason, when OpenSSH is missing: a skip
is never reported as a pass.
"""

from __future__ import annotations

import argparse
import grp
import hashlib
import json
import os
import pwd
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

# The one cipher the recording depends on: its length field stays clear.
CIPHER = "aes128-gcm@openssh.com"
TAG_LEN = 16
KEX = "curve25519-sha256"
HOST_KEY_ALGORITHM = "ssh-ed25519"

HERE = Path(__file__).resolve().parent
DEFAULT_FIXTURES = HERE.parent / "fixtures" / "transcripts"

# Packet types that close a session.  Channel data (93/94/95) is the only
# traffic OpenSSH does not log a type for; on the wire it is the run of
# packets immediately before the first teardown packet.
TEARDOWN_TYPES = frozenset({1, 2, 96, 97})  # DISCONNECT, IGNORE, EOF, CLOSE

# Every scenario has a session phase, named for what the session runs.
SESSION_PHASE = {
    "exec": "session_exec",
    "pty": "session_pty",
    "forward": "session_forward",
}

# What each scenario must produce for the ticket's phase list.
REQUIRED_PHASES = {
    "exec": ("version", "kexinit", "kex", "auth", "session_exec",
             "channel_data", "exit_status"),
    "pty": ("version", "kexinit", "kex", "auth", "session_pty"),
    "forward": ("version", "kexinit", "kex", "auth", "session_forward",
                "channel_data", "exit_status"),
}

VERSION_LINE = re.compile(rb"^SSH-2\.0-[^\r\n]+\r?\n$")

CLIENT_PACKET = re.compile(r"^debug3: (send|receive) packet: type (\d+)\s*$")
CHANNEL_ADJUST = re.compile(r"^debug2: channel \d+: rcvd adjust\b")


class HarnessError(Exception):
    """A recording or fixture invariant failed."""


# --------------------------------------------------------------------------
# OpenSSH discovery and the sshd lifecycle
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class OpenSSH:
    sshd: Path
    ssh: Path
    ssh_keygen: Path


def _find(env_name: str, name: str, extra: tuple[str, ...]) -> Path | None:
    override = os.environ.get(env_name)
    if override:
        path = Path(override)
        return path if path.is_file() else None
    found = shutil.which(name)
    if found:
        return Path(found)
    # sshd is in sbin, which is not on an unprivileged PATH.
    for candidate in extra:
        path = Path(candidate)
        if path.is_file():
            return path
    return None


def find_openssh() -> tuple[OpenSSH | None, str]:
    sshd = _find("SSH_TEST_SSHD", "sshd",
                 ("/usr/sbin/sshd", "/usr/local/sbin/sshd", "/sbin/sshd"))
    ssh = _find("SSH_TEST_SSH", "ssh", ("/usr/bin/ssh", "/usr/local/bin/ssh"))
    keygen = _find("SSH_TEST_SSH_KEYGEN", "ssh-keygen",
                   ("/usr/bin/ssh-keygen", "/usr/local/bin/ssh-keygen"))
    missing = [name for name, path in
               (("sshd", sshd), ("ssh", ssh), ("ssh-keygen", keygen)) if path is None]
    if missing:
        return None, f"OpenSSH not found: {', '.join(missing)}"
    return OpenSSH(sshd=sshd, ssh=ssh, ssh_keygen=keygen), ""


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _wait_listening(port: int, proc: subprocess.Popen, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise HarnessError(f"sshd exited before listening (rc {proc.returncode})")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                return
        except OSError:
            time.sleep(0.02)
    raise HarnessError(f"sshd did not listen on 127.0.0.1:{port} within {timeout}s")


@dataclass
class Sshd:
    """A foreground sshd in its own process group, always reaped."""

    proc: subprocess.Popen
    port: int
    workdir: Path
    log_path: Path
    log_handle: object = field(repr=False, default=None)

    @classmethod
    def start(cls, openssh: OpenSSH, workdir: Path,
              keyboard_interactive: bool = True,
              permit_tty: bool = True) -> "Sshd":
        host_key = workdir / "host_ed25519"
        user_key = workdir / "user_ed25519"
        for key in (host_key, user_key):
            subprocess.run(
                [str(openssh.ssh_keygen), "-q", "-t", "ed25519", "-N", "",
                 "-f", str(key)],
                check=True, stdin=subprocess.DEVNULL,
            )
        shutil.copyfile(user_key.with_suffix(".pub"), workdir / "authorized_keys")
        workdir.chmod(0o700)

        last_error = ""
        # A port opened to ask the kernel for a number can still be taken
        # before sshd binds it; retry with a fresh one rather than flake.
        for _ in range(5):
            port = _free_port()
            config = workdir / "sshd_config"
            config.write_text(
                "ListenAddress 127.0.0.1\n"
                f"Port {port}\n"
                f"HostKey {host_key}\n"
                f"PidFile {workdir / 'sshd.pid'}\n"
                f"AuthorizedKeysFile {workdir / 'authorized_keys'}\n"
                "PubkeyAuthentication yes\n"
                "PasswordAuthentication yes\n"
                f"KbdInteractiveAuthentication "
                f"{'yes' if keyboard_interactive else 'no'}\n"
                # Password and keyboard-interactive are enabled for a real
                # server, but the harness cannot set the local account's
                # password; the sessions below authenticate with publickey.
                "PermitEmptyPasswords no\n"
                "UsePAM no\n"
                "StrictModes no\n"
                # Key auth as whoever runs the harness, including root: the
                # server is loopback-only and the key is thrown away.
                "PermitRootLogin prohibit-password\n"
                f"PermitTTY {'yes' if permit_tty else 'no'}\n"
                "AllowTcpForwarding yes\n"
                "AllowAgentForwarding no\n"
                "GatewayPorts no\n"
                "X11Forwarding no\n"
                "PrintMotd no\n"
                # A git client's protocol version, as a git server's sshd
                # passes it (ssh.harland.exec's boot test sets it).
                "AcceptEnv GIT_PROTOCOL\n"
                f"Ciphers {CIPHER}\n"
                f"KexAlgorithms {KEX}\n"
                f"HostKeyAlgorithms {HOST_KEY_ALGORITHM}\n"
                f"PubkeyAcceptedAlgorithms {HOST_KEY_ALGORITHM}\n"
                "LogLevel VERBOSE\n",
                encoding="ascii",
            )
            log_path = workdir / "sshd.log"
            log = log_path.open("w", encoding="utf-8")
            proc = subprocess.Popen(
                [str(openssh.sshd), "-D", "-e", "-f", str(config)],
                stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                start_new_session=True,
            )
            try:
                _wait_listening(port, proc)
            except HarnessError as exc:
                last_error = str(exc)
                _kill_group(proc)
                log.close()
                continue
            return cls(proc=proc, port=port, workdir=workdir, log_path=log_path,
                       log_handle=log)
        raise HarnessError(f"could not start sshd: {last_error}")

    def stop(self) -> None:
        if self.proc.poll() is None:
            _kill_group(self.proc)
        self.proc.wait(timeout=10)
        if self.log_handle is not None:
            self.log_handle.close()
            self.log_handle = None
        # The port must be free once the daemon is gone; anything still
        # accepting connections is a leaked child.
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=0.25):
                raise HarnessError(f"sshd on port {self.port} survived stop")
        except OSError:
            pass
        try:
            os.killpg(self.proc.pid, 0)
        except ProcessLookupError:
            return
        raise HarnessError(f"sshd process group {self.proc.pid} survived stop")

    def log_tail(self, lines: int = 20) -> str:
        try:
            text = self.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        return "\n".join(text.splitlines()[-lines:])


def can_give_pty() -> bool:
    """Whether a session pty this process opens is one sshd could hand over.

    OpenSSH's pty_setowner chowns the slave to the user and the ``tty`` group
    when it is not already theirs, and a failed chown is fatal to the session.
    A non-root sshd in a user namespace that does not map the ``tty`` group
    fails exactly there; this is the same check, made before sshd starts.
    """
    try:
        master, slave = os.openpty()
    except OSError:
        return False
    try:
        st = os.fstat(slave)
        try:
            gid = grp.getgrnam("tty").gr_gid
        except KeyError:
            gid = os.getgid()
        if st.st_uid == os.getuid() and st.st_gid == gid:
            return True
        try:
            os.fchown(slave, os.getuid(), gid)
        except OSError:
            return False
        return True
    finally:
        os.close(master)
        os.close(slave)


def serve(workdir: Path) -> int:
    """Run a hermetic sshd until SIGTERM, for a guest boot test.

    The server is the harness's own: loopback only, a generated host key and
    a generated user key, no PAM and no keyboard-interactive, so a client's
    method order is exactly publickey then password. It prints four lines --
    ``PORT``, ``KEY`` (the private key whose public half is authorized),
    ``USER`` (the account it authenticates as), ``PTY yes|no`` (whether a
    session may have a pty: ``no`` where this host cannot give one away, see
    can_give_pty, and the server then refuses every pty request) and
    ``READY`` -- and then
    waits. Everything is in ``workdir``; ``sshd.log`` holds the server's log.
    """
    openssh, reason = find_openssh()
    if openssh is None:
        print(f"SKIP: {reason}")
        return 77
    workdir.mkdir(parents=True, exist_ok=True)
    permit_tty = can_give_pty()
    server = Sshd.start(openssh, workdir, keyboard_interactive=False,
                        permit_tty=permit_tty)
    stop = threading.Event()

    def _stop(_signum, _frame):
        stop.set()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    failed = False
    try:
        print(f"PORT {server.port}", flush=True)
        print(f"KEY {workdir / 'user_ed25519'}", flush=True)
        print(f"USER {_account_name()}", flush=True)
        print(f"PTY {'yes' if permit_tty else 'no'}", flush=True)
        print("READY", flush=True)
        while not stop.wait(1.0):
            if server.proc.poll() is not None:
                print(f"FAIL: sshd exited ({server.proc.returncode})\n"
                      f"{server.log_tail()}", file=sys.stderr)
                failed = True
                break
    finally:
        try:
            server.stop()
        except HarnessError as exc:
            print(f"FAIL: {exc}", file=sys.stderr)
            failed = True
    return 1 if failed else 0



def _kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        return
    try:
        proc.wait(timeout=5)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    proc.wait()


# --------------------------------------------------------------------------
# Loopback relay: capture both directions as length-prefixed packets
# --------------------------------------------------------------------------

class DirectionCapture:
    """Splits one direction of the byte stream into packets.

    The first line is the RFC 4253 §4.2 identification string.  Packets are
    ``uint32 packet_length`` + ``packet_length`` bytes; after this side sends
    NEWKEYS (type 21) each packet also carries the 16-byte GCM tag.
    """

    def __init__(self) -> None:
        self.version = b""
        self.packets: list[bytes] = []
        self._have_version = False
        self._encrypted = False
        self._buf = bytearray()

    def feed(self, data: bytes) -> None:
        self._buf += data
        if not self._have_version:
            end = self._buf.find(b"\n")
            if end < 0:
                return
            self.version = bytes(self._buf[:end + 1])
            del self._buf[:end + 1]
            self._have_version = True
        while len(self._buf) >= 4:
            length = int.from_bytes(self._buf[:4], "big")
            tag = TAG_LEN if self._encrypted else 0
            total = 4 + length + tag
            if length < 1 or total > 1 << 20:
                raise HarnessError(f"implausible SSH packet length {length}")
            if len(self._buf) < total:
                return
            packet = bytes(self._buf[:total])
            del self._buf[:total]
            self.packets.append(packet)
            if not self._encrypted and packet[5] == 21:  # NEWKEYS
                self._encrypted = True

    def finish(self) -> None:
        if not self._have_version:
            raise HarnessError("stream ended before the identification line")
        if self._buf:
            raise HarnessError(f"{len(self._buf)} trailing bytes after the last packet")


class Relay:
    """Forwards one client connection to sshd, capturing both directions."""

    def __init__(self, target_port: int) -> None:
        self._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._listener.bind(("127.0.0.1", 0))
        self._listener.listen(1)
        self.port = self._listener.getsockname()[1]
        self._target_port = target_port
        self.c2s = DirectionCapture()
        self.s2c = DirectionCapture()
        self._threads: list[threading.Thread] = []
        self._sockets: list[socket.socket] = []
        self._errors: list[HarnessError] = []

    def serve(self, timeout: float = 15.0) -> None:
        self._listener.settimeout(timeout)
        client, _ = self._listener.accept()
        upstream = socket.create_connection(("127.0.0.1", self._target_port), timeout=5)
        self._sockets += [client, upstream]
        for src, dst, capture, name in (
            (client, upstream, self.c2s, "c2s"),
            (upstream, client, self.s2c, "s2c"),
        ):
            thread = threading.Thread(
                target=self._pump, args=(src, dst, capture, name), daemon=True)
            thread.start()
            self._threads.append(thread)

    def _pump(self, src: socket.socket, dst: socket.socket,
              capture: DirectionCapture, name: str) -> None:
        try:
            while True:
                chunk = src.recv(65536)
                if not chunk:
                    break
                capture.feed(chunk)
                dst.sendall(chunk)
        except HarnessError as exc:
            self._errors.append(exc)
        except OSError:
            # The client may reset a session that failed after NEWKEYS (the
            # pty case as non-root); the bytes already captured still count.
            pass
        finally:
            try:
                dst.shutdown(socket.SHUT_WR)
            except OSError:
                pass

    def join(self, timeout: float = 10.0) -> None:
        for thread in self._threads:
            thread.join(timeout)
        for capture in (self.c2s, self.s2c):
            try:
                capture.finish()
            except HarnessError:
                # A half-captured direction is a harness bug, not a session
                # result: re-raise unless the stream never got a version line
                # (a connection that failed before the exchange).
                if capture.version:
                    raise
        if self._errors:
            raise self._errors[0]

    def close(self) -> None:
        self._listener.close()
        for sock in self._sockets:
            try:
                sock.close()
            except OSError:
                pass


# --------------------------------------------------------------------------
# Phase splitting
# --------------------------------------------------------------------------

def parse_client_log(path: Path) -> tuple[list[int], list[int]]:
    """Return the client's (sent, received) packet-type sequences.

    Channel data (types 93/94/95) is not logged as a packet.  A received
    window adjust is announced as an ordinary channel message, so it is
    re-inserted where it happened; the rest of the data run is placed by
    count.
    """
    sent: list[int] = []
    received: list[int] = []
    with path.open(encoding="utf-8", errors="replace") as log:
        for line in log:
            line = line.rstrip("\n")
            match = CLIENT_PACKET.match(line)
            if match:
                (sent if match.group(1) == "send" else received).append(
                    int(match.group(2)))
            elif CHANNEL_ADJUST.match(line):
                received.append(93)
    return sent, received


def _phase_of(packet_type: int, direction: str, scenario: str) -> str:
    if packet_type == 20:
        return "kexinit"
    if packet_type in (21, 30, 31):
        return "kex"
    if packet_type in (5, 6, 7, 50, 51, 52, 53, 60):
        return "auth"
    if packet_type == 98:  # CHANNEL_REQUEST: client=session, server=exit-status
        return "exit_status" if direction == "s2c" else SESSION_PHASE[scenario]
    if packet_type in TEARDOWN_TYPES:
        return "exit_status"
    if packet_type in (93, 94, 95):  # WINDOW_ADJUST, DATA, EXTENDED_DATA
        return "channel_data"
    return SESSION_PHASE[scenario]


def split_phases(capture: DirectionCapture, event_types: list[int],
                 direction: str, scenario: str) -> dict[str, list[bytes]]:
    """Assign each captured packet to its phase.

    ``event_types`` is the client's packet log for this direction.  It has
    one entry per logged packet; any extra captured packets are the
    channel-data run that OpenSSH does not log.  That run sits immediately
    before the first teardown packet, and the teardown packets themselves
    are logged, so aligning the log from both ends places it exactly.
    """
    packets = capture.packets
    events = list(event_types)
    if len(packets) < len(events):
        dropped = events[len(packets):]
        if any(t not in (1, 2) for t in dropped):
            raise HarnessError(
                f"{scenario}/{direction}: {len(events)} logged packets but "
                f"{len(packets)} captured; missing types {dropped}")
        events = events[:len(packets)]

    phases: dict[str, list[bytes]] = {"version": [capture.version]}
    extra = len(packets) - len(events)
    if extra == 0:
        for packet, packet_type in zip(packets, events):
            phases.setdefault(_phase_of(packet_type, direction, scenario),
                              []).append(packet)
        return phases

    first_teardown = next(
        (i for i, t in enumerate(events) if t in TEARDOWN_TYPES), len(events))
    before = first_teardown
    data = packets[before:before + extra]
    if len(data) != extra or before + extra > len(packets):
        raise HarnessError(f"{scenario}/{direction}: channel-data run misplaced")

    for packet, packet_type in zip(packets[:before], events[:before]):
        phases.setdefault(_phase_of(packet_type, direction, scenario),
                          []).append(packet)
    phases.setdefault("channel_data", []).extend(data)
    rest = packets[before + extra:]
    rest_types = events[before:]
    if len(rest) != len(rest_types):
        raise HarnessError(f"{scenario}/{direction}: teardown alignment drifted")
    for packet, packet_type in zip(rest, rest_types):
        phases.setdefault(_phase_of(packet_type, direction, scenario),
                          []).append(packet)
    return phases


# --------------------------------------------------------------------------
# Recording scenarios
# --------------------------------------------------------------------------

@dataclass
class EchoServer:
    """The port-forward target: echoes every byte back on loopback."""

    _listener: socket.socket = field(init=False)
    port: int = field(init=False)
    _thread: threading.Thread = field(init=False)

    def __post_init__(self) -> None:
        self._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._listener.bind(("127.0.0.1", 0))
        self._listener.listen(1)
        self.port = self._listener.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def _serve(self) -> None:
        try:
            conn, _ = self._listener.accept()
        except OSError:
            return
        with conn:
            while True:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                conn.sendall(chunk)

    def close(self) -> None:
        self._listener.close()
        self._thread.join(5)


@dataclass
class Scenario:
    name: str
    options: list[str]           # client options inserted before user@host
    remote: str | None = None    # remote command run after user@host
    stdin: bytes | None = None
    expect_exit: bool = True     # whether a non-zero client exit is a failure
    expect_stdout: bytes | None = None


def _client_env(workdir: Path) -> dict[str, str]:
    home = workdir / "home"
    home.mkdir(exist_ok=True)
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(home),
        "LANG": "C",
        "LC_ALL": "C",
        "TERM": "xterm",
    }


def _client_argv(openssh: OpenSSH, scenario: Scenario, relay_port: int,
                 user_key: Path, debug_path: Path) -> list[str]:
    return [
        str(openssh.ssh), "-F", "/dev/null",
        "-p", str(relay_port),
        "-i", str(user_key),
        "-o", "IdentitiesOnly=yes",
        "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=no",
        "-o", "UserKnownHostsFile=/dev/null",
        "-o", "GlobalKnownHostsFile=/dev/null",
        "-o", "ConnectTimeout=10",
        "-o", "NumberOfPasswordPrompts=0",
        "-o", "PreferredAuthentications=publickey",
        "-o", "LogLevel=DEBUG3",
        "-E", str(debug_path),
        "-c", CIPHER,
        *scenario.options,
        f"{_account_name()}@127.0.0.1",
        *([scenario.remote] if scenario.remote is not None else []),
    ]


def _account_name() -> str:
    """The account sshd will authenticate us as (not $USER, which can lie)."""
    return pwd.getpwuid(os.getuid()).pw_name


def record_scenario(openssh: OpenSSH, sshd: Sshd, scenario: Scenario,
                    workdir: Path) -> tuple[dict[str, dict[str, list[bytes]]],
                                            int, bytes, str]:
    relay = Relay(sshd.port)
    debug_path = workdir / f"{scenario.name}.debug"
    stderr_path = workdir / f"{scenario.name}.stderr"
    try:
        with stderr_path.open("wb") as stderr:
            proc = subprocess.Popen(
                _client_argv(openssh, scenario, relay.port,
                             workdir / "user_ed25519", debug_path),
                stdin=subprocess.PIPE if scenario.stdin is not None
                else subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=stderr,
                env=_client_env(workdir), cwd=str(workdir),
            )
            try:
                relay.serve()
            except socket.timeout as exc:
                proc.kill()
                proc.wait()
                raise HarnessError(
                    f"{scenario.name}: client never connected to the relay: "
                    f"{stderr_path.read_text(errors='replace')[-500:]}")
            stdout, _ = proc.communicate(scenario.stdin, timeout=60)
        relay.join()
    finally:
        relay.close()

    stderr_text = stderr_path.read_text(encoding="utf-8", errors="replace")
    if proc.returncode != 0 and scenario.expect_exit:
        raise HarnessError(
            f"{scenario.name}: client exited {proc.returncode}: "
            f"{stderr_text[-500:]}\nsshd: {sshd.log_tail(10)}")
    if scenario.expect_stdout is not None and stdout != scenario.expect_stdout:
        raise HarnessError(
            f"{scenario.name}: stdout {stdout!r} != {scenario.expect_stdout!r}")

    sent, received = parse_client_log(debug_path)
    phases = {
        "c2s": split_phases(relay.c2s, sent, "c2s", scenario.name),
        "s2c": split_phases(relay.s2c, received, "s2c", scenario.name),
    }
    return phases, proc.returncode, stdout, stderr_text


def scenarios() -> dict[str, Scenario]:
    return {
        # A command session: channel open, exec request, channel data,
        # exit-status.  stdin is /dev/null so the client sends EOF at once.
        "exec": Scenario(
            name="exec",
            options=[],
            remote="echo ritz-exec",
            expect_stdout=b"ritz-exec\n",
        ),
        # A pty session.  Without root sshd cannot write the login records
        # after allocating the pty, so only the request is served; with root
        # the shell runs and the phase carries data too.  The request bytes
        # are what the session_pty fixture is for.
        "pty": Scenario(
            name="pty",
            options=["-tt"],
            remote="echo ritz-pty",
            expect_exit=os.geteuid() == 0,
        ),
        # A forwarding session: -W opens a direct-tcpip channel to the echo
        # target, so channel data flows on both directions.
        "forward": Scenario(
            name="forward",
            options=[],  # filled in by record_all once the echo port is known
        ),
    }


def record_all(openssh: OpenSSH, out_dir: Path) -> dict:
    """Record every scenario into ``out_dir`` and return the manifest."""
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest: dict = {
        "format": 1,
        "cipher": CIPHER,
        "tag_len": TAG_LEN,
        "kex": KEX,
        "host_key": HOST_KEY_ALGORITHM,
        "encoding": "one packet per line, lowercase hex; version is the "
                    "identification line",
        "scenarios": {},
    }
    workdir = Path(tempfile.mkdtemp(prefix="ssh-harness-"))
    try:
        sshd = Sshd.start(openssh, workdir)
        try:
            all_scenarios = scenarios()
            forward = all_scenarios["forward"]
            echo = EchoServer()
            echo.start()
            try:
                forward.options = ["-W", f"127.0.0.1:{echo.port}"]
                forward.stdin = b"ritz-forward\n"
                forward.expect_stdout = b"ritz-forward\n"
                for name, scenario in all_scenarios.items():
                    phases, rc, stdout, stderr_text = record_scenario(
                        openssh, sshd, scenario, workdir)
                    manifest["scenarios"][name] = _write_scenario(
                        out_dir, name, phases, rc, stderr_text)
            finally:
                echo.close()
        finally:
            sshd.stop()
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    write_manifest(out_dir, manifest)
    return manifest


def _write_scenario(out_dir: Path, name: str,
                    phases: dict[str, dict[str, list[bytes]]],
                    rc: int, stderr_text: str) -> dict:
    scenario_dir = out_dir / name
    scenario_dir.mkdir(parents=True, exist_ok=True)
    entry: dict = {"client_exit": rc, "phases": {}}
    if name == "pty" and os.geteuid() != 0:
        entry["note"] = ("non-root sshd cannot write login records after a "
                         "pty allocation: the pty request is recorded, the "
                         "shell is not served")
    for direction, phase_map in phases.items():
        for phase, packets in phase_map.items():
            if not packets:
                continue
            file_name = f"{phase}.{direction}.hex"
            lines = []
            for packet in packets:
                lines.append(packet.hex())
            text = "\n".join(lines) + "\n"
            (scenario_dir / file_name).write_text(text, encoding="ascii")
            decoded = b"".join(bytes.fromhex(line) for line in lines)
            entry.setdefault("phases", {}).setdefault(phase, {})[direction] = {
                "file": file_name,
                "packets": len(packets),
                "bytes": len(decoded),
                "sha256": hashlib.sha256(text.encode("ascii")).hexdigest(),
            }
    if stderr_text.strip():
        entry["client_stderr"] = stderr_text.strip().splitlines()[-3:]
    return entry


def write_manifest(out_dir: Path, manifest: dict) -> None:
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="ascii")


# --------------------------------------------------------------------------
# Fixture validation (no OpenSSH needed)
# --------------------------------------------------------------------------

def split_packets(data: bytes, tag_len: int) -> list[tuple[int, bytes]]:
    """The trivial packet splitter the fixtures are replayed through."""
    packets = []
    offset = 0
    while offset < len(data):
        if len(data) - offset < 4 + tag_len:
            raise HarnessError(f"truncated length field at byte {offset}")
        length = int.from_bytes(data[offset:offset + 4], "big")
        total = 4 + length + tag_len
        if length < 1 or offset + total > len(data):
            raise HarnessError(f"packet at byte {offset} overruns the stream")
        packets.append((offset, data[offset:offset + total]))
        offset += total
    if offset != len(data):
        raise HarnessError(f"{len(data) - offset} trailing bytes")
    return packets


def _packet_type(packet: bytes) -> int:
    return packet[5]  # uint32 length, uint8 padding_length, then payload


def validate_fixtures(root: Path) -> tuple[int, int, dict]:
    """Validate the checked-in transcript set; return (files, packets, manifest)."""
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        raise HarnessError(f"missing {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="ascii"))
    if manifest.get("cipher") != CIPHER or manifest.get("tag_len") != TAG_LEN:
        raise HarnessError("manifest does not describe the GCM recording")
    file_count = 0
    packet_count = 0
    seen_phases: set[str] = set()

    for scenario, required in REQUIRED_PHASES.items():
        entry = manifest["scenarios"].get(scenario)
        if entry is None:
            raise HarnessError(f"manifest has no scenario {scenario}")
        recorded = entry.get("phases", {})
        for phase in required:
            if phase not in recorded:
                raise HarnessError(f"{scenario}: required phase {phase} missing")
            seen_phases.add(phase)
        for phase, directions in recorded.items():
            for direction, meta in directions.items():
                path = root / scenario / meta["file"]
                if not path.is_file():
                    raise HarnessError(f"missing fixture {path}")
                text = path.read_text(encoding="ascii")
                if hashlib.sha256(text.encode("ascii")).hexdigest() != meta["sha256"]:
                    raise HarnessError(f"{path}: checksum mismatch")
                lines = [line for line in text.splitlines() if line]
                data = b"".join(bytes.fromhex(line) for line in lines)
                if len(data) != meta["bytes"]:
                    raise HarnessError(f"{path}: byte count mismatch")

                if phase == "version":
                    if len(lines) != 1 or not VERSION_LINE.match(bytes.fromhex(lines[0])):
                        raise HarnessError(f"{path}: not an SSH-2.0 identification line")
                else:
                    # KEXINIT and the KEX messages precede this side's
                    # NEWKEYS, so they have no AEAD tag.
                    tag_len = 0 if phase in ("kexinit", "kex") else TAG_LEN
                    packets = split_packets(data, tag_len)
                    if len(packets) != meta["packets"]:
                        raise HarnessError(f"{path}: packet count mismatch")
                    for offset, packet in packets:
                        expected = _expected_types(phase)
                        if expected is not None and _packet_type(packet) not in expected:
                            raise HarnessError(
                                f"{path}: packet at {offset} has type "
                                f"{_packet_type(packet)}, expected one of {expected}")
                    packet_count += len(packets)
                file_count += 1

    missing = {"version", "kexinit", "kex", "auth", "session_exec",
               "session_pty", "channel_data", "exit_status"} - seen_phases
    if missing:
        raise HarnessError(f"fixtures do not cover phases: {sorted(missing)}")
    return file_count, packet_count, manifest


def _expected_types(phase: str) -> set[int] | None:
    if phase == "kexinit":
        return {20}
    if phase == "kex":
        return {21, 30, 31}
    return None  # everything after NEWKEYS is encrypted


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    selftest = sub.add_parser("selftest", help="validate fixtures and record live")
    selftest.add_argument("--offline", action="store_true",
                          help="validate the checked-in fixtures only")
    selftest.add_argument("--fixtures", type=Path, default=DEFAULT_FIXTURES)

    record = sub.add_parser("record", help="regenerate the checked-in fixtures")
    record.add_argument("--out", type=Path, default=DEFAULT_FIXTURES)

    serve_parser = sub.add_parser(
        "serve", help="run a hermetic sshd for a guest boot test")
    serve_parser.add_argument("--workdir", type=Path, required=True)

    args = parser.parse_args(argv)

    if args.command == "serve":
        return serve(args.workdir)

    if args.command == "record":
        openssh, reason = find_openssh()
        if openssh is None:
            print(f"SKIP: {reason}")
            return 77
        # Record beside the destination and swap it in only once it
        # validates, so a failed run never leaves a half-written set.
        with tempfile.TemporaryDirectory(prefix="ssh-harness-rec-") as scratch:
            fresh_dir = Path(scratch) / "transcripts"
            record_all(openssh, fresh_dir)
            validate_fixtures(fresh_dir)
            if args.out.exists():
                shutil.rmtree(args.out)
            shutil.copytree(fresh_dir, args.out)
        print(f"recorded {args.out}")
        return 0

    # selftest: the committed fixtures always validate, even without sshd.
    try:
        files, packets, _ = validate_fixtures(args.fixtures)
    except (HarnessError, OSError, KeyError, ValueError) as exc:
        print(f"FAIL: checked-in fixtures: {exc}", file=sys.stderr)
        return 1
    print(f"checked-in fixtures OK: {files} files, {packets} packets")

    if args.offline:
        return 0

    openssh, reason = find_openssh()
    if openssh is None:
        print(f"SKIP: live recording: {reason} "
              f"(set SSH_TEST_SSHD/SSH_TEST_SSH/SSH_TEST_SSH_KEYGEN)")
        return 77

    with tempfile.TemporaryDirectory(prefix="ssh-harness-ok-") as scratch:
        out = Path(scratch) / "transcripts"
        try:
            fresh = record_all(openssh, out)
            files, packets, _ = validate_fixtures(out)
        except (HarnessError, OSError, subprocess.SubprocessError,
                ValueError, KeyError) as exc:
            print(f"FAIL: live recording: {exc}", file=sys.stderr)
            return 1
    print(f"live recording OK: {files} files, {packets} packets "
          f"({', '.join(sorted(fresh['scenarios']))})")
    if os.geteuid() != 0:
        print("note: non-root sshd cannot write login records after a pty "
              "allocation; session_pty records the request, not a shell")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
