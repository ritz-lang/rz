#!/usr/bin/env python3
"""Edit netd on a booted Indium guest and swap it in under an ssh session.

    netd_edit_session.py LOG TIMEOUT SSH_PORT ACCOUNT KEY -- QEMU_ARGV...

test_netd_edit_swap_boot.sh boots the developer image in mode=shell with
sshd on and the monorepo on its storage disk; the host reaches the guest's sshd at
127.0.0.1:SSH_PORT. The serial console is the Indium terminal. On it the
session:

  - reads /sys/net/version: the image's netd;
  - changes NETD_VERSION in the monorepo with Buddhafinger, on its screen;
  - builds netd with `rz build --release`, signs it with the image's
    development key, and rehearses it on a copy of the live state;
  - swaps it in with `svc swap netd --binary`; when svcd says the swap's
    CPUs ran too slow for its budget to be judged (`budget inconclusive`,
    tools/blackout_judge.py), rehearses and swaps the build again, at most
    REPEATS_MAX times, until one is judged;
  - reads /sys/net/version again: the edited string.

From before the edit until after the swap one ssh session is logged in to
the guest from the host's OpenSSH client: a shell on a pty, where
a numbered `date` is typed every TICK_S and each answer timed as it arrives.
Every tick must be answered, in order, on that one connection, and around
the swaps no gap between two answers may exceed the tick, the longest
blackout svcd logged and SLACK_MS. A new login afterwards shows that sshd's listener came
across too.

Exit 0 when every check passed, 1 otherwise, 3 when QEMU could not be
started.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time

TOOLS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS)
sys.path.insert(0, os.path.join(TOOLS, "..", "..", "buddhafinger", "tools"))
from deckard_session import boot_and_check  # noqa: E402
from harland_console import Editor, Phases, TimedConsole  # noqa: E402

# tools/work_tree.sh puts the monorepo here: /src/rz is read-only.
PACKAGE = "/home/harland/rz/projects/harland/system"
SOURCE = f"{PACKAGE}/src/version.ritz"
BUILT = f"{PACKAGE}/build/release/netd"
SIGNER = "/etc/keys/dev-signer"
EDITED = "edited-in-indium"
SSHD_LISTENS = b"sshd: listening on port 22"
VERSION_LINE = re.compile(r'pub const NETD_VERSION: StrView = "([^"]+)"')
BLACKOUT = re.compile(rb"\[svcd\] swapped netd pid \d+ for pid \d+: blackout (\d+) us")
# svcd's verdict on a swap whose blackout is held to the budget (svcd_blackout Budget).
JUDGED = b"budget judged"
REPEATS_MAX = 2

TICK_S = 0.1
# What a tick's answer may wait on besides netd: the guest starts a `date`
# for each one, on CPUs the swap's own processes share.
SLACK_MS = 100
# Ticks before the swap and after it, so the window has both edges.
SETTLE_S = 3.0
LOGIN_S = 60.0


class SshTicks:
    """One ssh session on a pty, a numbered `date` typed every TICK_S."""

    # The typed line holds `%s`, so its echo never matches an answer.
    ANSWER = re.compile(rb"tick-(\d+)-\d{9,}")

    def __init__(self, ssh: list[str]):
        self.proc = subprocess.Popen(ssh, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT)
        self.output = b""
        self.typed = 0
        self.answers: list[tuple[int, float]] = []
        self.stopping = threading.Event()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.writer = threading.Thread(target=self._type, daemon=True)
        self.reader.start()
        self.writer.start()

    def _read(self) -> None:
        tail = b""
        while data := os.read(self.proc.stdout.fileno(), 65536):
            now = time.monotonic()
            self.output += data
            *whole, tail = (tail + data).split(b"\n")
            for line in whole:
                if found := self.ANSWER.search(line):
                    self.answers.append((int(found.group(1)), now))

    def _type(self) -> None:
        due = time.monotonic()
        try:
            while not self.stopping.is_set():
                self.proc.stdin.write(b"date +tick-%d-%%s\n" % self.typed)
                self.proc.stdin.flush()
                self.typed += 1
                due += TICK_S
                time.sleep(max(due - time.monotonic(), 0.0))
            self.proc.stdin.write(b"exit\n")
            self.proc.stdin.close()
        except OSError:
            pass                        # the session ended: finish() reports it

    def answering(self, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while not self.answers and self.proc.poll() is None and time.monotonic() < deadline:
            time.sleep(0.1)
        return bool(self.answers)

    def finish(self, timeout: float) -> int | None:
        """Type `exit`; ssh's status, or None when it had to be killed."""
        self.stopping.set()
        self.writer.join(timeout)
        try:
            status = self.proc.wait(timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            status = None
        self.reader.join(timeout)
        return status

    def longest_gap_ms(self, since: float, until: float) -> float:
        """The longest time between two answers that overlaps the window."""
        times = [at for _, at in self.answers]
        gaps = [b - a for a, b in zip(times, times[1:]) if b >= since and a <= until]
        return max(gaps, default=float("inf")) * 1000


def edit_version(con: TimedConsole, timeout: float, old: str, new: str) -> bool:
    """Replace `old` with `new` in SOURCE on Buddhafinger's screen, save and
    quit. False when the screen does not show `new` or the save is refused."""
    editor = Editor(con, timeout)
    if not editor.start(SOURCE):
        return False
    editor.keys(f":%s/{re.escape(old)}/{new}/\r".encode())
    shown = any(new in row for row in editor.scr.text())
    message = editor.save()
    saved = "written" in message and "not written" not in message
    if not saved:
        print(f"the editor says: {message}")
    return editor.quit(b":q!\r") is not None and shown and saved


def session(con: TimedConsole, run, verdict, timeout: float, ssh: list[str]) -> None:
    def ok(command: str, what: str) -> None:
        # svcd logs to this console too, so the status may not be last.
        run(f"{command}; echo status=$?", what, lambda ls: "status=0" in ls)

    if SSHD_LISTENS not in con.seen and con.expect(SSHD_LISTENS, timeout) is None:
        verdict(False, "sshd listens on port 22")
        return
    source = run(f"cat {SOURCE}", "the guest has netd's version source",
                 lambda ls: any(VERSION_LINE.search(line) for line in ls))
    shipped = next((m.group(1) for m in map(VERSION_LINE.search, source) if m), None)
    if shipped is None:
        return
    run("cat /sys/net/version", f"/sys/net/version is the image's netd, {shipped}",
        lambda ls: shipped in ls)

    ticks = SshTicks([*ssh[:-1], "-tt", ssh[-1]])
    try:
        if not ticks.answering(LOGIN_S):
            verdict(False, "the ssh session answers", ticks.output.decode(errors="replace"))
            return
        edited = edit_version(con, timeout, shipped, EDITED)
        verdict(edited, f"Buddhafinger changes the version to {EDITED} and saves it")
        if not edited:
            return
        run(f"cat {SOURCE}", "the source on the guest holds the edited version",
            lambda ls: f'pub const NETD_VERSION: StrView = "{EDITED}"' in ls)
        began = time.monotonic()
        ok(f"rz build {PACKAGE} --bin netd --release", "rz builds the edited netd")
        print(f"the guest's build took {time.monotonic() - began:.0f} s")
        ok(f"pkgsign --cert {SIGNER}/release.cert --key {SIGNER}/release.key --service netd {BUILT}",
           "pkgsign signs the build with the development key")
        ok(f"svc rehearse netd --binary {BUILT} --state",
           "the build passes a rehearsal on the live state")
        time.sleep(SETTLE_S)
        since = time.monotonic()
        ok(f"svc swap netd --binary {BUILT}", "svc swaps netd live to the build")
        for _ in range(REPEATS_MAX):
            if JUDGED in con.seen:
                break
            print("svcd left the swap's blackout unjudged: swapping the build again")
            ok(f"svc rehearse netd --binary {BUILT} --state",
               "the build passes a rehearsal on the live state again")
            ok(f"svc swap netd --binary {BUILT}", "svc swaps netd live to the build again")
        until = time.monotonic()
        time.sleep(SETTLE_S)
        run("cat /sys/net/version", f"/sys/net/version is the edited netd, {EDITED}",
            lambda ls: EDITED in ls)
    finally:
        status = ticks.finish(LOGIN_S)

    verdict(status == 0, "the ssh session stayed up until its shell's `exit`",
            f"status {status}: {ticks.output[-150:].decode(errors='replace')}")
    numbers = [n for n, _ in ticks.answers]
    verdict(numbers == list(range(ticks.typed)),
            f"all {ticks.typed} ticks typed into the ssh session were answered, in order",
            f"{len(numbers)} answers")
    blackouts = BLACKOUT.findall(con.seen)
    verdict(1 <= len(blackouts) <= 1 + REPEATS_MAX,
            "svcd logged each swap of netd and its blackout", f"{len(blackouts)} logged")
    if blackouts:
        blackout_ms = max(int(b) for b in blackouts) / 1000
        limit = TICK_S * 1000 + blackout_ms + SLACK_MS
        gap = ticks.longest_gap_ms(since, until + SETTLE_S)
        verdict(gap <= limit,
                f"the ssh output's longest gap around the swap, {gap:.0f} ms, is within the "
                f"{TICK_S * 1000:.0f} ms tick, the {blackout_ms:.1f} ms blackout and {SLACK_MS} ms",
                f"{gap:.0f} ms")
        print(f"longest gap in the {SETTLE_S:.0f} s before the swap: "
              f"{ticks.longest_gap_ms(since - SETTLE_S, since):.0f} ms")
    login = subprocess.run([*ssh, "true"], stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=2 * LOGIN_S)
    verdict(login.returncode == 0, "a new ssh login completes through the edited netd",
            login.stderr.decode(errors="replace"))


def main(argv: list[str]) -> int:
    if len(argv) < 7 or argv[5] != "--":
        print("usage: netd_edit_session.py LOG TIMEOUT SSH_PORT ACCOUNT KEY -- QEMU_ARGV...",
              file=sys.stderr)
        return 2
    log_path, timeout = argv[0], float(argv[1])
    port, account, key = argv[2:5]
    ssh = ["ssh", "-F", "/dev/null", "-o", "StrictHostKeyChecking=no",
           "-o", "UserKnownHostsFile=/dev/null", "-o", "BatchMode=yes",
           "-o", "IdentitiesOnly=yes", "-o", f"ConnectTimeout={LOGIN_S:.0f}",
           "-o", "LogLevel=ERROR", "-p", port, "-i", key, f"{account}@127.0.0.1"]
    opened: list[TimedConsole] = []

    def console(conn, log) -> TimedConsole:
        opened.append(TimedConsole(conn, log, Phases()))
        return opened[0]

    def checks(run, verdict, work: str) -> None:
        session(opened[0], run, verdict, timeout, ssh)

    return boot_and_check(log_path, timeout, argv[6:], checks, console)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
