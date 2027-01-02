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
sys.path.insert(0, str(Path(__file__).resolve().parent))

import shell_session as ss  # noqa: E402
from case_table import assert_rows  # noqa: E402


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


# What a typed command printed (command_lines) and whether it is exactly an
# answer (wrong_answer), for the drivers that want one: a service's console
# line can land after rzsh's prompt, before the echo or inside the answer.

LEASE = b"[resolvd] lease servers: 10.0.2.3:53\r\n"


@pytest.mark.unit
def test_command_lines_are_what_follows_the_echo():
    def check(out, want):
        assert ss.command_lines(out, "cat s") == want

    assert_rows(check, [
        ("echo", (b"cat s\r\nmounted\r\n/> ", ["mounted"])),
        ("line-before-echo", (LEASE + b"cat s\r\nmounted\r\n/> ", ["mounted"])),
        ("line-after-echo", (b"cat s\r\n" + LEASE + b"mounted\r\n/> ",
                             ["[resolvd] lease servers: 10.0.2.3:53", "mounted"])),
        ("colours-and-blanks", (b"cat s\r\n\x1b[1mmounted\x1b[0m\r\n\r\n/> ", ["mounted"])),
        ("repeats-the-command", (b"cat s\r\nmounted\r\ncat s\r\n/> ", ["mounted", "cat s"])),
    ])


@pytest.mark.unit
def test_only_a_service_line_is_set_aside_from_an_answer():
    def check(lines, want, ok):
        out = b"cmd\r\n" + b"".join(ln.encode() + b"\r\n" for ln in lines) + b"/> "
        problem = ss.wrong_answer(out, "cmd", want)
        assert (problem is None) is ok, problem
        if not ok:
            assert problem == f"`cmd` printed {lines!r}, not {want!r}"

    assert_rows(check, [
        ("exact", (["mounted"], ["mounted"], True)),
        ("service-first", (["[resolvd] lease", "mounted"], ["mounted"], True)),
        ("kernel-after", (["mounted", "[   13.24] kfs: attached"], ["mounted"], True)),
        ("wanted-bracket-line", (["[1] 42"], ["[1] 42"], True)),
        ("only-a-service-line", (["[resolvd] lease"], ["mounted"], False)),
        ("wrong-with-service-line", (["locked", "[resolvd] lease"], ["mounted"], False)),
        ("an-error", (["mounted", "rzsh: oops"], ["mounted"], False)),
        ("twice", (["mounted", "mounted"], ["mounted"], False)),
        ("wanted-nothing", (["mounted"], [], False)),
    ])


@pytest.mark.unit
def test_a_service_line_is_no_part_of_what_a_command_printed():
    """resolvd logged its lease inside `ls -1 /sys/net` and failed it. A
    service's line goes, before the echo or inside the answer; a kernel line
    and a shell job's stay, for the check to judge."""
    def check(out, want):
        assert ss.command_output(out) == want

    assert_rows(check, [
        ("inside", (b"ls\r\n\x1b[00marp\x1b[0m\r\n" + LEASE + b"\x1b[01;34mdns/\x1b[0m\r\n/> ", ["arp", "dns/"])),
        ("before-the-echo", (LEASE + b"ls\r\narp\r\n/> ", ["arp"])),
        ("counted", (b"[svcd] update-check finished in 11 ms\r\nhelp\r\nusage\r\n0\r\n/> ", ["usage", "0"])),
        ("kernel-line", (b"ls\r\n[   13.240259] kfs: attached\r\n/> ", ["[   13.240259] kfs: attached"])),
        ("job-line", (b"ls &\r\n[1] 42\r\n/> ", ["[1] 42"])),
        ("nothing-came", (None, [])),
    ])


INDIUM_TOOLS = REPO / "projects/indium/tools"
RPERF_TOOLS = REPO / "projects/rperf/tools"


class Scripted:
    """A console that answers every typed line with `answer`."""

    def __init__(self, answer: bytes):
        self.answer = answer

    def type_line(self, line: str) -> None:
        pass

    def expect(self, marker, timeout: float) -> bytes:
        return self.answer


def _drivers():
    sys.path[:0] = [str(INDIUM_TOOLS), str(RPERF_TOOLS)]
    import disk_session
    import fde_session
    import indium_run_session
    import setup_session

    def setup(con):
        setup_session.prints(fde_session.Boot(con, None, None, None, 1.0), "cat s", ["mounted"])

    def indium_run(con):
        indium_run_session.Run(con, 1.0, Path("/nonexistent")).prints("cat s", ["mounted"])

    def disk(con):
        disk_session.succeeded(con, "cat s", 1.0)

    return {"setup": (setup, "cat s", b"mounted", fde_session.Failure),
            "indium_run": (indium_run, "cat s", b"mounted", indium_run_session.Failure),
            "disk": (disk, "echo $?", b"0", fde_session.Failure)}


@pytest.mark.unit
def test_every_answer_checking_driver_reads_past_a_service_line(capsys):
    """setup_session, indium_run_session and rperf's disk_session check a
    command's answer as fde_session does: a service's line before the echo
    and inside the answer is passed over, and a wrong answer still fails."""
    def reads(name, check, cmd, right, failure):
        echo = cmd.encode() + b"\r\n"
        check(Scripted(LEASE + echo + LEASE + right + b"\r\n/> "))
        if name != "disk":
            assert "PASS: `cat s` prints ['mounted']" in capsys.readouterr().out
        with pytest.raises(failure):
            check(Scripted(LEASE + echo + LEASE + b"locked\r\n/> "))

    assert_rows(reads, [(name, (name, *row)) for name, row in _drivers().items()])
