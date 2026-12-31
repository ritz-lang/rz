"""The sshd test: the host's OpenSSH client logs in to the guest
(session_suite.py).

The boot runs /bin/sshd (init's `sshd=on`); the caller forwards PORT on the
host's loopback to the guest's 22. `good` is the key the account's
authorized_keys lists, `bad` one it does not:

  pwd, and pwd on a pty             the account's home
  uname -a                          runs, exit 0, prints
  a login behind eight silent connections still gets in
  exit 3                            comes back as 3
  resolve NAME                      ANSWER: a login may look names up
  cat /sys/vm/backend               svm, vmx or none
  cat /etc/authd/accounts           fails: the account store is no session's
  a shell on a pty                  runs what is typed
  a wrong key, and root             Permission denied, 255

and the console names each session's start and end and each refusal.
"""

from __future__ import annotations

import contextlib
import socket
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

from session_guest import Guest

LISTENING = b"sshd: listening on port 22"
SSH_WAIT = 120.0
# A login while others hold connections open without a word.
STALLED_WAIT = 20.0
SILENT_CONNECTIONS = 8
REFUSED = 255


@contextlib.contextmanager
def _silent_connections(port: int) -> Iterator[None]:
    held = []
    try:
        for _ in range(SILENT_CONNECTIONS):
            held.append(socket.create_connection(("127.0.0.1", port)))
            time.sleep(0.2)
        yield
    finally:
        for conn in held:
            conn.close()


def sshd_checks(guest: Guest, port: int, account: str, good: Path, bad: Path, name: str,
                answer: str) -> None:
    def ssh(command: list[str], key: Path = good, user: str = account, wait: float = SSH_WAIT,
            options: tuple[str, ...] = (), stdin: str = "") -> subprocess.CompletedProcess[str]:
        return guest.host(
            ["ssh", "-F", "/dev/null", "-o", "StrictHostKeyChecking=no",
             "-o", "UserKnownHostsFile=/dev/null", "-o", "BatchMode=yes",
             "-o", "IdentitiesOnly=yes", "-o", "ConnectTimeout=60", "-o", "LogLevel=ERROR",
             "-p", str(port), *options, "-i", str(key), f"{user}@127.0.0.1", *command],
            wait, stdin)

    def said(r: subprocess.CompletedProcess[str]) -> str:
        return f"exit {r.returncode}, stdout {r.stdout[-300:]!r}, stderr {r.stderr[-300:]!r}"

    guest.wait_for(LISTENING, "sshd did not listen")
    start = len(guest.con.seen)

    r = ssh(["uname", "-a"])
    guest.verdict(r.returncode == 0 and r.stdout.strip() != "", "a key login runs `uname -a`", said(r))
    home = f"/home/{account}"
    r = ssh(["pwd"])
    guest.verdict(r.returncode == 0 and r.stdout.strip() == home,
                  f"a command starts in {home}", said(r))
    with _silent_connections(port):
        r = ssh(["true"], wait=STALLED_WAIT)
    guest.verdict(r.returncode == 0, "a login gets in behind silent connections", said(r))
    r = ssh(["exit", "3"])
    guest.verdict(r.returncode == 3, "`exit 3` comes back as 3", said(r))
    r = ssh(["resolve", name])
    guest.verdict(r.returncode == 0 and answer in r.stdout.split(),
                  "a session looks a host name up", said(r))
    r = ssh(["cat", "/sys/vm/backend"])
    guest.verdict(r.returncode == 0 and r.stdout.strip() in ("svm", "vmx", "none"),
                  "a session reads whether lx can run here", said(r))
    r = ssh(["cat", "/etc/authd/accounts"])
    guest.verdict(r.returncode not in (0, REFUSED) and "argon2" not in r.stdout,
                  "a session cannot read authd's account store", said(r))
    r = ssh([], options=("-tt",), stdin="echo hello-pty\npwd\nexit\n")
    printed = r.stdout.replace("\r", "").split("\n")
    guest.verdict(r.returncode == 0 and "hello-pty" in printed,
                  "a shell on a pty runs what is typed", said(r))
    guest.verdict(home in printed, f"a shell on a pty starts in {home}", said(r))
    for what, key, user in (("a key not in authorized_keys", bad, account), ("root", good, "root")):
        r = ssh(["true"], key=key, user=user)
        guest.verdict(r.returncode == REFUSED and "Permission denied" in r.stderr,
                      f"{what} is refused", said(r))

    guest.settle()
    console = guest.con.seen[start:].decode(errors="replace")
    for line in (f"sshd: session start user={account}", f"sshd: session end user={account}",
                 f"sshd: refused user={account}", "sshd: refused user=root"):
        guest.verdict(line in console, f"the console says `{line}`", console[-1500:])
