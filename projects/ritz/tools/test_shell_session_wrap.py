"""shell_session.Console: the echo of a typed line comes back as one line,
however the guest's line editor wrapped it.

rzsh wraps a line that reaches the console's last column with `\\r\\n`, as a
terminal of that width needs. The harness reads the serial stream as text, so
it takes the echo of a command as the first line of what came back: a wrap
inside it would read the echo's tail as the command's output. The guest end
here is the other half of a socket pair, so no guest is booted.
"""

from __future__ import annotations

import io
import socket
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "projects/harland/tools"))

import shell_session as ss  # noqa: E402
from case_table import assert_rows  # noqa: E402

RM = "/bin/rm -rf /home-repo /tmp/link-src /tmp/trunc-check"


def _typed(line: str, *answers: bytes) -> bytes:
    """What expect(PROMPT) returns after `line` is typed and the guest sends
    `answers`, one send each."""
    ours, guest = socket.socketpair()
    con = ss.Console(ours, io.BytesIO())
    con.type_line(line)
    for answer in answers:
        guest.sendall(answer)
    out = con.expect(ss.PROMPT, 2)
    assert out is not None, "no prompt"
    return out


def _wrapped(line: str, *cuts: int) -> bytes:
    """`line`'s echo as rzsh writes it with a wrap after each of `cuts` bytes."""
    data, at = b"", 0
    for cut in cuts:
        data += line[at:cut].encode() + b"\r\n"
        at = cut
    return data + line[at:].encode()


def _a_wrapped_echo_leaves_no_output():
    out = _typed(RM, _wrapped(RM, 24) + b"\r\n/> ")
    assert ss._lines(ss.before_prompt(out)) == [""], out


def _a_line_wrapped_twice_is_joined():
    out = _typed(RM, _wrapped(RM, 10, 30) + b"\r\nok\r\n/> ")
    assert ss._lines(ss.before_prompt(out)) == ["ok", ""], out
    assert out.startswith(RM.encode() + b"\r\n"), out


def _an_echo_that_arrives_in_pieces_is_joined():
    echo = _wrapped(RM, 24)
    out = _typed(RM, echo[:25], echo[25:] + b"\r\nok\r\n/> ")
    assert ss._lines(ss.before_prompt(out)) == ["ok", ""], out


def _the_output_keeps_its_own_line_breaks():
    out = _typed("echo ab", b"echo ab\r\na\r\nb\r\n/> ")
    assert ss._lines(ss.before_prompt(out)) == ["a", "b", ""], out


def _output_that_repeats_the_line_wrapped_is_kept():
    out = _typed("echo ab", b"echo ab\r\na\r\nb\r\n/> ".replace(b"a\r\nb\r\n", b"echo a\r\nb\r\n"))
    assert ss._lines(ss.before_prompt(out)) == ["echo a", "b", ""], out


CAT = "cat /sys/storage/state"
# As COM1 carries it: a service ends its line with `\n` alone.
LEASE = b"[resolvd] lease servers: 10.0.2.3:53\n"


def _cat(echo: bytes, answer: bytes = b"mounted\n") -> str | None:
    """wrong_answer for `cat /sys/storage/state` wanting `mounted`, when the
    guest sends `echo`, then `answer` and the prompt."""
    return ss.wrong_answer(_typed(CAT, echo + b"\n" + answer + b"/> "), CAT, ["mounted"])


def _a_service_line_inside_the_echo_is_not_output():
    assert _cat(b"c" + LEASE + CAT[1:].encode()) is None


def _a_service_line_before_and_inside_the_echo():
    assert _cat(b"[resolvd] serving\nc" + LEASE + CAT[1:].encode()) is None


def _a_service_line_that_ends_in_cr_lf_inside_the_echo():
    assert _cat(b"c" + LEASE.replace(b"\n", b"\r\n") + CAT[1:].encode()) is None


def _the_service_line_keeps_a_line_of_its_own():
    out = _typed(CAT, b"c" + LEASE + CAT[1:].encode() + b"\r\nmounted\r\n/> ")
    assert out.startswith(LEASE + CAT.encode() + b"\r\nmounted\r\n"), out


def _two_service_lines_and_a_wrap_inside_the_echo():
    echo = b"cat " + LEASE + b"/sys/st\r\n" + b"[   13.240259] kfs: x\n" + b"orage/state"
    assert _cat(echo) is None


def _a_wrong_answer_beside_a_service_line_fails():
    assert _cat(b"c" + LEASE + CAT[1:].encode(), b"locked\n") is not None


def _a_missing_answer_beside_a_service_line_fails():
    assert _cat(b"c" + LEASE + CAT[1:].encode(), b"") is not None


def _a_line_that_is_not_a_service_line_is_not_echo():
    assert _cat(b"c" + b"lease servers\n" + CAT[1:].encode()) is not None


def _a_long_line_with_brackets_is_joined_quickly():
    line = "echo " + "[a] " * 60
    echo = _wrapped(line, 80, 160, 240)
    out = _typed(line, echo + b"\r\nok\r\n/> ")
    assert ss._lines(ss.before_prompt(out)) == ["ok", ""], out


@pytest.mark.unit
def test_console_sets_a_service_line_inside_an_echo_apart():
    """A service logs on the console beside rzsh, so its line can land
    between two bytes of a typed line's echo (the sealed-write FAIL of #7586
    and #7789). One row per case."""
    assert_rows(lambda case: case(), [
        ("a service line inside the echo is not output",
         (_a_service_line_inside_the_echo_is_not_output,)),
        ("a service line before and inside the echo", (_a_service_line_before_and_inside_the_echo,)),
        ("a service line that ends in CR LF inside the echo",
         (_a_service_line_that_ends_in_cr_lf_inside_the_echo,)),
        ("the service line keeps a line of its own", (_the_service_line_keeps_a_line_of_its_own,)),
        ("two service lines and a wrap inside the echo",
         (_two_service_lines_and_a_wrap_inside_the_echo,)),
        ("a wrong answer beside a service line fails", (_a_wrong_answer_beside_a_service_line_fails,)),
        ("a missing answer beside a service line fails",
         (_a_missing_answer_beside_a_service_line_fails,)),
        ("a line that is not a service line is not echo",
         (_a_line_that_is_not_a_service_line_is_not_echo,)),
        ("a long line with brackets is joined quickly", (_a_long_line_with_brackets_is_joined_quickly,)),
    ])


@pytest.mark.unit
def test_console_joins_the_echo_of_a_typed_line_rzsh_wrapped():
    """One row per case; a failure names each row that failed."""
    assert_rows(lambda case: case(), [
        ("a wrapped echo leaves no output", (_a_wrapped_echo_leaves_no_output,)),
        ("a line wrapped twice is joined", (_a_line_wrapped_twice_is_joined,)),
        ("an echo that arrives in pieces is joined", (_an_echo_that_arrives_in_pieces_is_joined,)),
        ("the output keeps its own line breaks", (_the_output_keeps_its_own_line_breaks,)),
        ("output that repeats the line wrapped is kept",
         (_output_that_repeats_the_line_wrapped_is_kept,)),
    ])
