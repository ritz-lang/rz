"""Elevation over ssh: `sudo` in a login over ssh, approved by a signature
from a key in the client's forwarded agent (session_suite.py; the design is
prism's docs/ELEVATION.md, "Over ssh").

The boot runs /bin/sshd (init's `sshd=on`) and SERVICE, a service that only
waits. `key` logs in to the account and is in the host's agent; `other` is a
key nobody allows; `second` is another account and the key it logs in with. What the client forwards is a Relay before that agent,
which records each request and can change what is to be signed.

  no key on the elevate list        refused: key-not-allowed
  `svc stop` without `sudo`         refused: the session has no such right
  the key on the list               `sudo --service S -- svc stop S` stops it
  a second request                  asks the agent again: nothing is kept
  no forwarded agent                refused: no-agent, no fall back
  a signature over something else   refused, and svcd mints nothing
  a grant for one service           says nothing of another
  `svc install` of a signed service is pending with what it asks for;
                                    `sudo --service web -- svc install
                                    --approve web` installs it, for one
                                    signature; then it is enabled and runs
  another account meanwhile         sees nothing of that proposal and can't
                                    approve it, by itself or by its own key
  the session                       is told of no agent, and asking for
                                    nothing sends the agent nothing

and the console names each grant and refusal.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
from collections.abc import Iterator
from pathlib import Path

from session_guest import Guest

SERVICE = "beacon"
MANIFEST = f'''# A service that waits, for the ssh elevation session to stop and start.
name = "{SERVICE}"
exec = "/test/order_probe"
args = ["hold"]
restart = "never"
'''
# The system service a session installs (session_fixtures.installable), and
# where the image has its manifest, binary and signature.
INSTALLED = "web"
SHARED = "/share"
ELEVATE_KEYS = "/var/lib/sshd/elevate_keys"
LISTENING = b"sshd: listening on port 22"
SSH_WAIT = 120.0
REQUEST_IDENTITIES = 11
SIGN_REQUEST = 13


def _read_exactly(conn: socket.socket, n: int) -> bytes:
    got = b""
    while len(got) < n:
        chunk = conn.recv(n - len(got))
        if not chunk:
            raise EOFError
        got += chunk
    return got


def _read_message(conn: socket.socket) -> bytes:
    (length,) = struct.unpack(">I", _read_exactly(conn, 4))
    return _read_exactly(conn, length)


def _signing_something_else(body: bytes) -> bytes:
    """The sign request `body` with the last byte of its data changed: the
    data is followed by four bytes of flags."""
    at = len(body) - 5
    return body[:at] + bytes([body[at] ^ 1]) + body[at + 1:]


class Relay:
    """An agent's socket in front of `agent`: `asked` has each request's
    type, and `lies` has it sign something else than it was asked to."""

    def __init__(self, path: Path, agent: str):
        self.path = path
        self.agent = agent
        self.asked: list[int] = []
        self.lies = False
        self._listener = socket.socket(socket.AF_UNIX)
        self._listener.bind(str(path))
        self._listener.listen()
        threading.Thread(target=self._serve, daemon=True).start()

    def close(self) -> None:
        self._listener.close()

    def _serve(self) -> None:
        with contextlib.suppress(OSError):
            while True:
                conn, _ = self._listener.accept()
                threading.Thread(target=self._relay, args=(conn,), daemon=True).start()

    def _relay(self, conn: socket.socket) -> None:
        with conn, socket.socket(socket.AF_UNIX) as agent, \
                contextlib.suppress(EOFError, OSError):
            agent.connect(self.agent)
            while True:
                body = _read_message(conn)
                self.asked.append(body[0])
                if self.lies and body[0] == SIGN_REQUEST:
                    body = _signing_something_else(body)
                agent.sendall(struct.pack(">I", len(body)) + body)
                reply = _read_message(agent)
                conn.sendall(struct.pack(">I", len(reply)) + reply)


@contextlib.contextmanager
def _agent_with(key: Path) -> Iterator[Relay]:
    """An ssh-agent holding `key`, and the Relay before it. Its sockets are
    in a directory of their own: a socket's path has to be short."""
    where = Path(tempfile.mkdtemp(prefix="rz-agent-"))
    real = str(where / "agent")
    agent = subprocess.Popen(["ssh-agent", "-D", "-a", real],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    relay = None
    try:
        for _ in range(100):
            if os.path.exists(real):
                break
            with contextlib.suppress(subprocess.TimeoutExpired):
                agent.wait(0.1)
        subprocess.run(["ssh-add", "-q", str(key)], check=True, capture_output=True,
                       env={**os.environ, "SSH_AUTH_SOCK": real})
        relay = Relay(where / "relay", real)
        yield relay
    finally:
        if relay is not None:
            relay.close()
        agent.terminate()
        agent.wait()
        shutil.rmtree(where, ignore_errors=True)


def _fingerprint(key: Path) -> str:
    listed = subprocess.run(["ssh-keygen", "-l", "-f", str(key)], check=True, text=True,
                            capture_output=True)
    return listed.stdout.split()[1]


def elevation_checks(guest: Guest, port: int, account: str, key: Path, other: Path,
                     second: tuple[str, Path]) -> None:
    guest.wait_for(LISTENING, "sshd did not listen")
    guest.settle()
    start = len(guest.con.seen)
    with _agent_with(key) as relay, _agent_with(second[1]) as seconds:
        _play(guest, relay, port, account, key, other, (*second, seconds))
    guest.settle()
    console = guest.con.seen[start:].decode(errors="replace")
    for line in (f"elevation granted user={account}", f"service={SERVICE}: {_fingerprint(key)}",
                 f"elevation ended user={account}", f"elevation refused user={account}",
                 "no key allowed to elevate", "no-agent", "the signature does not verify"):
        guest.verdict(line in console, f"the console says `{line}`", console[-3000:])


def _play(guest: Guest, relay: Relay, port: int, account: str, key: Path, other: Path,
          second: tuple[str, Path, Relay]) -> None:
    def ssh(command: str, forward: bool = True) -> subprocess.CompletedProcess[str]:
        return login(command, account, key, relay, forward)

    def login(command: str, user: str, key: Path, relay: Relay,
              forward: bool = True) -> subprocess.CompletedProcess[str]:
        relay.asked.clear()
        return guest.host(
            ["env", f"SSH_AUTH_SOCK={relay.agent}", "ssh", "-F", "/dev/null",
             "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
             "-o", "BatchMode=yes", "-o", "ConnectTimeout=60", "-o", "LogLevel=ERROR",
             # The login has the agent itself, so the relay hears only sshd.
             "-o", "IdentitiesOnly=yes",
             "-o", f"ForwardAgent={relay.path if forward else 'no'}",
             "-p", str(port), "-i", str(key), f"{user}@127.0.0.1", command], SSH_WAIT)

    def said(r: subprocess.CompletedProcess[str]) -> str:
        return (f"exit {r.returncode}, stdout {r.stdout[-400:]!r}, stderr {r.stderr[-400:]!r}, "
                f"the agent was asked {relay.asked}")

    def allow(allowed: Path) -> None:
        guest.typed(f"echo {_fingerprint(allowed)} > {ELEVATE_KEYS}")

    def refused(r: subprocess.CompletedProcess[str], why: str, what: str) -> None:
        guest.verdict(r.returncode == 1 and f"refused: {why}" in r.stdout
                      and f"stopped {SERVICE}" not in r.stdout, what, said(r))

    stop = f"sudo --service {SERVICE} -- svc stop {SERVICE}"

    r = ssh(f"svc stop {SERVICE}")
    guest.verdict(r.returncode == 1 and f"no control right on {SERVICE}" in r.stdout,
                  "a login without `sudo` can't stop a system service", said(r))

    allow(other)
    refused(ssh(stop), "key-not-allowed", "a key that logs in but isn't allowed can't elevate")
    guest.verdict(REQUEST_IDENTITIES in relay.asked and SIGN_REQUEST not in relay.asked,
                  "and is asked for its keys but no signature",
                  str(relay.asked))

    allow(key)
    r = ssh(f"cat {ELEVATE_KEYS}")
    guest.verdict(r.returncode != 0 and _fingerprint(key) not in r.stdout,
                  "a session can't read the elevate list", said(r))
    r = ssh(f"echo {_fingerprint(other)} >> {ELEVATE_KEYS}")
    guest.verdict(r.returncode != 0, "nor add a key to it", said(r))
    refused(ssh(stop, forward=False), "no-agent", "without a forwarded agent it is refused")

    relay.lies = True
    refused(ssh(stop), "not-allowed", "a signature over something else is refused")
    relay.lies = False

    r = ssh("env")
    guest.verdict(r.returncode == 0 and "SSH_AUTH_SOCK" not in r.stdout
                  and "PRISM_ELEVATE_SEED=0" in r.stdout,
                  "a session is told of its elevation endpoint and of no agent", said(r))
    guest.verdict(r.returncode == 0 and not relay.asked,
                  "a session that asks for nothing reaches no agent", said(r))

    r = ssh(stop)
    guest.verdict(r.returncode == 0 and f"stopped {SERVICE}" in r.stdout,
                  "the allowed key's signature stops a system service", said(r))
    guest.verdict(relay.asked.count(SIGN_REQUEST) == 1, "for one signature", said(r))

    r = ssh(f"sudo --service {SERVICE} -- svc start {SERVICE} && "
            f"sudo --service {SERVICE} -- svc status {SERVICE}")
    guest.verdict(r.returncode == 0 and "ready" in r.stdout, "and starts it again", said(r))
    guest.verdict(relay.asked.count(SIGN_REQUEST) == 2, "each command for its own signature",
                  said(r))

    r = ssh(f"sudo --service {SERVICE} -- svc stop netd")
    guest.verdict(r.returncode == 1 and "no control right on netd" in r.stdout,
                  "a grant for one service is none for another", said(r))

    r = ssh(f"cp {SHARED}/{INSTALLED} {SHARED}/{INSTALLED}.toml {SHARED}/{INSTALLED}.sig . && "
            f"svc install {INSTALLED}.toml --binary {INSTALLED}")
    guest.verdict(r.returncode == 0 and "namespace /: read list" in r.stdout
                  and f"passed: {INSTALLED} is pending: sudo --service {INSTALLED}" in r.stdout,
                  "a login proposes a signed system service, and is told what it asks for", said(r))
    guest.verdict(not relay.asked, "a proposal needs no signature", said(r))

    approve = f"svc install --approve {INSTALLED}"
    elevated = f"sudo --service {INSTALLED} -- "
    for asked, what in ((f"svc status {INSTALLED}", "read"), (approve, "approve"),
                        (elevated + approve, "elevate to approve")):
        r = login(asked, *second)
        guest.verdict(r.returncode == 1 and "refused: " in r.stdout
                      and "namespace" not in r.stdout,
                      f"another account can't {what} what is pending", said(r))
    r = login("svc list", *second)
    guest.verdict(INSTALLED not in r.stdout, "nor is it told of it", said(r))

    r = ssh(approve)
    guest.verdict(r.returncode == 1 and "refused: " in r.stdout,
                  "its proposer can't approve it without `sudo`", said(r))
    refused(ssh(elevated + approve, forward=False), "no-agent", "nor without an agent")
    r = ssh(elevated + approve)
    guest.verdict(r.returncode == 0 and f"{INSTALLED} is installed" in r.stdout,
                  "the allowed key's signature approves the install", said(r))
    guest.verdict(relay.asked.count(SIGN_REQUEST) == 1, "for one signature of its own", said(r))
    r = ssh(f"{elevated}svc enable --now {INSTALLED} && {elevated}svc status {INSTALLED}")
    guest.verdict(r.returncode == 0 and 'state = "ready"' in r.stdout,
                  "and the installed service is enabled and runs", said(r))
