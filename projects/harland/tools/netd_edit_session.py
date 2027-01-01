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
Every tick must be answered, in order, on that one connection. Around each
swap whose CPUs ran at speed, by blackout_judge.py's rule against the host's
floor (HOST_TICKS), no gap between two answers may exceed the tick, the
swap's blackout and SLACK_MS. The gap around a slow swap is not judged, as
its blackout is not: with no swap at speed the gap is neither met nor
missed, where the judge prints `blackout INCONCLUSIVE`. A swap at speed
whose gap is over is rehearsed and swapped once more (GAP_REPEATS): over
again at speed fails; within passes, with an `ssh gap REPEATED:` line; a
repeat that ran slow prints `ssh gap INCONCLUSIVE:`. The gate's summary
lists both lines (ci_local.py), so an intermittent gap stays in sight. A
new login afterwards shows that sshd's listener came across too.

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
from dataclasses import dataclass
from enum import Enum

TOOLS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS)
sys.path.insert(0, os.path.join(TOOLS, "..", "..", "buddhafinger", "tools"))
from blackout_judge import Swap, fastest_of, swaps_in  # noqa: E402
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
# What `echo status=$?` leaves for a command that succeeded. rzsh writes the
# newline apart, so a line logged on the console can land right after the 0.
SUCCEEDED = re.compile(r"status=0(\[[^\]]+\] .*)?")
# svcd's verdict on a swap whose blackout is held to the budget (svcd_blackout Budget).
JUDGED = b"budget judged"
REPEATS_MAX = 2
# Swaps once more when the ssh output's gap around a swap at speed is over.
GAP_REPEATS = 1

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

    def times(self) -> list[float]:
        return [at for _, at in self.answers]


def longest_gap_ms(times: list[float], since: float, until: float) -> float:
    """The longest time between two answers that overlaps the window."""
    gaps = [b - a for a, b in zip(times, times[1:]) if b >= since and a <= until]
    return max(gaps, default=float("inf")) * 1000


@dataclass
class SwapWindow:
    """One `svc swap`: from typing it until its prompt (and SETTLE_S more
    when the session waited after it), and svcd's line for it, None when it
    logged none."""
    began: float
    ended: float
    swap: Swap | None


@dataclass
class GapVerdict:
    judged: bool                   # some swap ran at speed
    gap_ms: float                  # around the swaps at speed, else around every swap
    limit_ms: float | None         # None when not judged

    @property
    def passed(self) -> bool:
        return self.judged and self.gap_ms <= self.limit_ms

    def over(self) -> str:
        return f"{self.gap_ms:.0f} ms against its {self.limit_ms:.1f} ms"


def judge_gap(windows: list[SwapWindow], times: list[float], fastest: int | None) -> GapVerdict:
    """The ssh output's longest gap, held to the tick, the blackout and
    SLACK_MS around each swap whose CPUs ran at speed by blackout_judge.py's
    rule: both readings within SLOW_FACTOR of `fastest`, the fastest of the
    boot's and the host's (blackout_judge.fastest_of). A slow swap's gap is
    the host's as much as netd's, so it is left out, as its blackout is."""
    fast = [w for w in windows if w.swap and w.swap.at_speed(fastest)]
    if not fast:
        gap = max((longest_gap_ms(times, w.began, w.ended) for w in windows), default=float("inf"))
        return GapVerdict(False, gap, None)
    blackout_ms = max(w.swap.blackout_us for w in fast) / 1000
    gap = max(longest_gap_ms(times, w.began, w.ended) for w in fast)
    return GapVerdict(True, gap, TICK_S * 1000 + blackout_ms + SLACK_MS)


def fastest(windows: list[SwapWindow], host: int | None) -> int | None:
    return fastest_of([w.swap for w in windows if w.swap], host)


class GapOutcome(Enum):
    PASSED = "passed"
    FAILED = "failed"
    # No swap ran at speed: blackout_judge.py prints `blackout INCONCLUSIVE`
    # for the same swaps, and the gate's summary lists that line.
    INCONCLUSIVE = "inconclusive"
    # A swap at speed was over, and the swap once more was within: passed,
    # with the first gap on a REPEATED line the gate's summary lists.
    PASSED_ON_REPEAT = "passed on a repeat"
    # A swap at speed was over, and the swap once more ran slow: listed.
    INCONCLUSIVE_ON_REPEAT = "inconclusive on a repeat"


def needs_repeat(first: GapVerdict) -> bool:
    """A swap at speed whose gap is over is swapped once more before it fails."""
    return first.judged and not first.passed


def gap_outcome(first: GapVerdict, repeat: GapVerdict | None) -> GapOutcome:
    if not first.judged:
        return GapOutcome.INCONCLUSIVE
    if first.passed:
        return GapOutcome.PASSED
    if repeat is None:
        return GapOutcome.FAILED
    if not repeat.judged:
        return GapOutcome.INCONCLUSIVE_ON_REPEAT
    return GapOutcome.PASSED_ON_REPEAT if repeat.passed else GapOutcome.FAILED


def host_ticks() -> int | None:
    """The host's speed floor test_netd_edit_swap_boot.sh read (host_speed.sh),
    None under TCG or when it read none."""
    said = os.environ.get("HOST_TICKS", "")
    return int(said) if said.isdigit() else None


def swap_windows(seen: bytes, marks: list[tuple[int, float, float]]) -> list[SwapWindow]:
    """Each swap's window, with the first svcd line after where it was typed."""
    windows = []
    for mark, began, ended in marks:
        found = swaps_in(seen[mark:].decode(errors="replace"))
        windows.append(SwapWindow(began, ended, found[0] if found else None))
    return windows


def report_gap(verdict, windows: list[SwapWindow], times: list[float],
               first: GapVerdict, repeat: GapVerdict | None) -> None:
    """Each swap's own longest gap, then the verdict gap_outcome gives."""
    for n, w in enumerate(windows, 1):
        what = w.swap.numbers() if w.swap else "no swap line"
        print(f"swap {n}: longest gap {longest_gap_ms(times, w.began, w.ended):.0f} ms; {what}")
    held = (f"is within the {TICK_S * 1000:.0f} ms tick, the swap's blackout and {SLACK_MS} ms")
    outcome = gap_outcome(first, repeat)
    if outcome is GapOutcome.PASSED:
        verdict(True, f"the ssh output's longest gap around the swaps at speed, "
                      f"{first.gap_ms:.0f} ms, {held} ({first.limit_ms:.1f} ms)")
    elif outcome is GapOutcome.FAILED:
        again = f", and again on a repeat at speed: {repeat.over()}" if repeat else ""
        verdict(False, f"the ssh output's longest gap around the swaps at speed {held}",
                f"{first.over()}{again}")
    elif outcome is GapOutcome.INCONCLUSIVE:
        print(f"the ssh output's longest gap around the swaps, {first.gap_ms:.0f} ms, "
              f"is not judged: no swap ran at speed")
    elif outcome is GapOutcome.PASSED_ON_REPEAT:
        verdict(True, f"the ssh output's longest gap around the repeat swap, "
                      f"{repeat.gap_ms:.0f} ms, {held} ({repeat.limit_ms:.1f} ms)")
        print(f"ssh gap REPEATED: the gap around a swap at speed was {first.over()}; "
              f"the repeat's was {repeat.gap_ms:.0f} ms")
    else:
        print(f"ssh gap INCONCLUSIVE: the gap around a swap at speed was {first.over()}; "
              f"the repeat ran slow, its gap {repeat.gap_ms:.0f} ms")
    began = windows[0].began
    print(f"longest gap in the {SETTLE_S:.0f} s before the swap: "
          f"{longest_gap_ms(times, began - SETTLE_S, began):.0f} ms")


def succeeded(lines: list[str]) -> bool:
    return any(SUCCEEDED.fullmatch(line) for line in lines)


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
        run(f"{command}; echo status=$?", what, succeeded)

    # Each swap: where the console stood, when it was typed, when its
    # prompt came back (SETTLE_S later when the session waited after it).
    marks: list[tuple[int, float, float]] = []
    host = host_ticks()

    def swap(command: str, what: str) -> None:
        mark, began = len(con.seen), time.monotonic()
        ok(command, what)
        marks.append((mark, began, time.monotonic()))

    def settle() -> None:
        """Wait SETTLE_S, the last swap's window taking in the successor's
        first seconds."""
        mark, began, ended = marks[-1]
        marks[-1] = (mark, began, ended + SETTLE_S)
        time.sleep(SETTLE_S)

    first: GapVerdict | None = None
    repeat: GapVerdict | None = None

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
        swap(f"svc swap netd --binary {BUILT}", "svc swaps netd live to the build")
        for _ in range(REPEATS_MAX):
            if JUDGED in con.seen:
                break
            print("svcd left the swap's blackout unjudged: swapping the build again")
            ok(f"svc rehearse netd --binary {BUILT} --state",
               "the build passes a rehearsal on the live state again")
            swap(f"svc swap netd --binary {BUILT}", "svc swaps netd live to the build again")
        settle()
        windows = swap_windows(con.seen, marks)
        first = judge_gap(windows, ticks.times(), fastest(windows, host))
        if needs_repeat(first):
            # One over may be an intermittent stall; a second at speed is not.
            print(f"the ssh output's gap around a swap at speed was {first.over()}: "
                  f"swapping the build once more")
            ok(f"svc rehearse netd --binary {BUILT} --state",
               "the build passes a rehearsal on the live state once more")
            swap(f"svc swap netd --binary {BUILT}", "svc swaps netd live to the build once more")
            settle()
            windows = swap_windows(con.seen, marks)
            repeat = judge_gap(windows[-1:], ticks.times(), fastest(windows, host))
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
    verdict(1 <= len(blackouts) <= 1 + REPEATS_MAX + GAP_REPEATS,
            "svcd logged each swap of netd and its blackout", f"{len(blackouts)} logged")
    if blackouts and first is not None:
        report_gap(verdict, swap_windows(con.seen, marks), ticks.times(), first, repeat)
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
