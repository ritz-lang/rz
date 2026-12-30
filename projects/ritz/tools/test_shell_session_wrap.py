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
