"""Logins over ssh as svcd knows them: each in a job of its own, whose
session it is said by sshd alone (session_suite.py; docs/SUPERVISOR.md 22.2).

`key` logs in to the account. Each LONER is a service that holds what a login
asks svcd for its own services with, and is in no login's job.

  a service asks as a session would  refused: in no account's session
  two logins of one account          each has a job; one's end takes its job
                                     and what it left running, and svcd still
                                     knows the other, whose own job runs on
  `svc --user` in a key's login      refused: the home is locked
  a client that is killed            leaves no job, and svcd hears the end
  sshd stopped under a login         the next one ends that login
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from session_guest import Guest

LISTENING = b"sshd: listening on port 22"
WAIT = 30.0
LONERS = {
    "loner_list": '["--user", "list"]',
    "loner_install": '["install", "/share/web.toml", "--binary", "/share/web"]',
}
NO_SESSION = "refused: the caller is in no account's session"
LOCKED = "refused: the home is locked"
OVER = "passed: session over"        # svcd's answer to sshd as a login ends


def loner_manifest(name: str) -> str:
    return f'''# Asks svcd what a login may, from no login (ssh_logins_session.py).
name = "{name}"
exec = "/bin/svc"
args = {LONERS[name]}
kind = "oneshot"
enabled = false

[[cap]]
kind = "connect"
service = "svcd.admin"
rights = ["user"]
'''


def ssh_argv(port: int, account: str, key: Path, *command: str) -> list[str]:
    """ssh to the guest as `account`: its shell, or `command`."""
    return ["ssh", "-F", "/dev/null", "-o", "StrictHostKeyChecking=no",
            "-o", "UserKnownHostsFile=/dev/null", "-o", "BatchMode=yes",
            "-o", "IdentitiesOnly=yes", "-o", "ConnectTimeout=60", "-o", "LogLevel=ERROR",
            "-p", str(port), "-i", str(key), f"{account}@127.0.0.1", *command]


class Login:
    """A shell over ssh that stays, told what to run a line at a time."""

    def __init__(self, guest: Guest, port: int, account: str, key: Path):
        self.guest = guest
        self.out = b""
        self.proc = subprocess.Popen(
            ssh_argv(port, account, key),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        os.set_blocking(self.proc.stdout.fileno(), False)

    def run(self, line: str) -> str:
        """What the shell prints for `line`; what came, if it never ends."""
        start = len(self.out)
        self.proc.stdin.write(f"{line}\necho over-$?\n".encode())
        self.proc.stdin.flush()
        return self.said(rb"over-\d", start)

    def said(self, pattern: bytes, start: int) -> str:
        """What came since `start`, once `pattern` is in it; what came, if it
        never is."""
        deadline = time.monotonic() + WAIT
        while not re.search(pattern, self.out[start:]) and time.monotonic() < deadline:
            self.guest.con.drain(0.05)
            self.out += self.proc.stdout.read() or b""
        return self.out[start:].decode(errors="replace")

    def leave(self) -> None:
        self.proc.stdin.close()
        self._gone()

    def kill(self) -> None:
        self.proc.kill()
        self._gone()

    def _gone(self) -> None:
        deadline = time.monotonic() + WAIT
        while self.proc.poll() is None and time.monotonic() < deadline:
            self.guest.con.drain(0.05)
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()


def logins_checks(guest: Guest, port: int, account: str, key: Path) -> None:
    guest.wait_for(LISTENING, "sshd did not listen")
    guest.settle()

    for name in LONERS:
        guest.typed(f"svc start {name}")
        guest.verdict(_waits(guest, lambda: NO_SESSION in "\n".join(guest.service_log(name))),
                      f"{name}, in no login, is refused", "\n".join(guest.service_log(name)))

    before = _jobs(guest)
    one, started = _login(guest, port, account, key)
    first = _announced(started, account)
    guest.verdict(len(first) == 1, "a login is announced as a session in a job of its own", started)
    two, started = _login(guest, port, account, key)
    second = _announced(started, account)
    guest.verdict(len(second) == 1 and second != first, "a second has another", started)
    guest.verdict(_jobs(guest) - before == first | second, "and there are those two jobs",
                  f"{before} then {_jobs(guest)}")
    for login in (one, two):
        login.run("sleep 600 &")
    asked = one.run("svc --user list")
    guest.verdict(LOCKED in asked, "a key's login finds its home locked to `svc --user`", asked)

    start = _mark(guest)
    two.leave()
    guest.verdict(_waits(guest, lambda: _jobs(guest) - before == first),
                  "a login's end takes its job, and what it left running", str(_jobs(guest)))
    guest.verdict(_waits(guest, lambda: OVER in _since(guest, start)),
                  "and svcd hears of it", _since(guest, start))
    asked = one.run("svc --user list")
    guest.verdict(LOCKED in asked, "svcd still knows the other login", asked)
    asleep = _pids(guest, "sleep")
    guest.verdict(len(asleep) == 1, "whose own program runs on", str(asleep))

    start = _mark(guest)
    one.kill()
    guest.verdict(_waits(guest, lambda: _jobs(guest) == before),
                  "a client that is killed leaves no job", f"{before} then {_jobs(guest)}")
    guest.verdict(_waits(guest, lambda: OVER in _since(guest, start)),
                  "and svcd hears of it", _since(guest, start))

    left, started = _login(guest, port, account, key)
    lost = _announced(started, account)
    start = _mark(guest)
    for verb in ("stop", "start"):
        guest.typed(f"svc {verb} sshd")
    guest.verdict(_waits(guest, lambda: LISTENING.decode() in _since(guest, start)),
                  "sshd is started again", _since(guest, start))
    left.kill()
    ended = [f"ending a login left running in job {job}" for job in lost] + [OVER]
    guest.verdict(_waits(guest, lambda: all(line in _since(guest, start) for line in ended)),
                  "and ends the login it left", _since(guest, start))
    guest.verdict(not lost & _jobs(guest), "whose job is gone", str(_jobs(guest)))


def _login(guest: Guest, port: int, account: str, key: Path) -> tuple[Login, str]:
    """A login whose shell answers, and what svcd and sshd said of it."""
    start = _mark(guest)
    login = Login(guest, port, account, key)
    login.run("true")
    guest.settle()
    return login, _since(guest, start)


def _announced(said: str, account: str) -> set[str]:
    """The jobs svcd was told are sessions of `account` over ssh."""
    return set(re.findall(rf"job (\d+) is a session of {account}, over ssh", said))


def _jobs(guest: Guest) -> set[str]:
    return set(re.findall(r"\d+", " ".join(guest.capture("ls /sys/job"))))


def _pids(guest: Guest, program: str) -> list[str]:
    """The processes `ps` lists (pid, parent, state, name) of `program`."""
    rows = [line.split() for line in guest.capture("ps")]
    return [row[0] for row in rows if row and row[-1] == program]


def _mark(guest: Guest) -> dict[str, int]:
    """How much svcd and sshd have logged."""
    return {name: len(guest.service_log(name)) for name in ("svcd", "sshd")}


def _since(guest: Guest, start: dict[str, int]) -> str:
    """What svcd, then sshd, has logged since `start`."""
    return "\n".join(line for name, n in start.items() for line in guest.service_log(name)[n:])


def _waits(guest: Guest, what: Callable[[], bool]) -> bool:
    deadline = time.monotonic() + WAIT
    while time.monotonic() < deadline:
        if what():
            guest.settle()
            return True
        guest.con.drain(0.1)
    return False
