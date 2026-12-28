"""shell_session.play_steps: a step's own wait and its elapsed time (AGAST #6972).

A step is (command, description, check[, prompt[, wait]]). The fifth field
is the step's own limit for its prompt, in place of the session's TIMEOUT:
the desktop disk's 55 MB /home write takes 2-3 min on goliath's write path
(#6979), longer than the 180 s every other step gets. A step with its own
wait prints its elapsed seconds on PASS, so a gate log shows the margin.

The console here is a fake: expect() answers from a script and records the
timeout it was given, so no guest is booted.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "projects/harland/tools"))

import shell_session as ss  # noqa: E402


class FakeConsole:
    """expect() returns each typed command's scripted answer and the prompt,
    or None (no prompt) for a command scripted as None."""

    def __init__(self, answers: dict[str, bytes | None]):
        self.answers = answers
        self.waits: list[float] = []
        self.typed: list[str] = []

    def type_line(self, line: str) -> None:
        self.typed.append(line)

    def expect(self, marker: bytes, timeout: float) -> bytes | None:
        self.waits.append(timeout)
        cmd = self.typed[-1]
        answer = self.answers[cmd]
        # The guest echoes the typed line first, as rzsh does.
        return None if answer is None else cmd.encode() + b"\r\n" + answer + (marker if isinstance(marker, bytes) else b"/> ")


def _ok(_lines):
    return True


@pytest.mark.unit
def test_a_step_without_its_own_wait_gets_the_session_timeout(capsys):
    con = FakeConsole({"echo hi": b"hi\r\n"})
    assert ss.play_steps(con, [("echo hi", "echo prints", _ok)], 180) == (0, True)
    assert con.waits == [180]
    assert capsys.readouterr().out.splitlines() == ["PASS: `echo hi`: echo prints"]


@pytest.mark.unit
def test_a_step_with_its_own_wait_gets_it_and_prints_its_elapsed_seconds(capsys):
    con = FakeConsole({"cat big > /home/big": b""})
    step = ("cat big > /home/big", "/home takes 55 MB", _ok, None, 420)
    assert ss.play_steps(con, [step], 180) == (0, True)
    assert con.waits == [420]
    out = capsys.readouterr().out.strip()
    assert out.startswith("PASS: `cat big > /home/big`: /home takes 55 MB (")
    assert out.endswith("s of 420s)")


@pytest.mark.unit
def test_a_step_that_overruns_its_own_wait_names_that_wait(capsys):
    con = FakeConsole({"cat big > /home/big": None, "df": b""})
    steps = [
        ("cat big > /home/big", "/home takes 55 MB", _ok, None, 420),
        ("df", "never typed", _ok),
    ]
    assert ss.play_steps(con, steps, 180) == (1, False)
    assert con.typed == ["cat big > /home/big"]
    assert "no rzsh prompt afterwards within 420s" in capsys.readouterr().out


@pytest.mark.unit
def test_a_failed_check_carries_on_to_the_next_step(capsys):
    con = FakeConsole({"a": b"x\r\n", "b": b""})
    steps = [("a", "first", lambda ls: False), ("b", "second", _ok)]
    assert ss.play_steps(con, steps, 180) == (1, True)
    out = capsys.readouterr().out
    assert "FAIL: `a`: first; got ['x', '']" in out and "PASS: `b`: second" in out


@pytest.mark.unit
def test_a_step_with_its_own_prompt_waits_for_that_prompt():
    seen = []

    class Recording(FakeConsole):
        def expect(self, marker, timeout):
            seen.append(marker)
            return super().expect(marker, timeout)

    con = Recording({"linux": b""})
    assert ss.play_steps(con, [("linux", "opens a shell", _ok, b"$ ")], 180) == (
        0,
        True,
    )
    assert seen == [b"$ "]


@pytest.mark.unit
def test_a_daemons_line_before_the_echo_is_not_the_commands_output():
    """A daemon can log between the prompt and the typed line, so the echo is
    then a line of its own. The command's output starts after it, and holds
    every later line, one that repeats the command included."""

    class Chatty(FakeConsole):
        def expect(self, marker, timeout):
            return b"[resolvd] lease servers: 10.0.2.3:53\r\n" + super().expect(marker, timeout)

    seen = []
    con = Chatty({"cat state": b"mounted\r\ncat state\r\n"})
    assert ss.play_steps(con, [("cat state", "reads", lambda ls: seen.append(ls) or True)], 180) == (0, True)
    assert seen == [["mounted", "cat state", ""]]
