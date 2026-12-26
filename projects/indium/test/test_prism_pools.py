#!/usr/bin/env python3
"""The pools boot's reading of the screen: tools/prism_session.py reads one
`<in use> <cap>` line per /sys/pool file under the `cat` that printed them,
past the command's own wrapped tail, says why when a pool's line is missing,
tells a steven that exited from one still starting, and reads ps's rows."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import prism_session

pytestmark = pytest.mark.unit

COUNTS = ["17 64", "23 256", "9 64", "2 32", "4 128", "31 256"]


def test_the_command_cats_every_pool_in_order():
    assert prism_session.POOLS_COMMAND == (
        "cat /sys/pool/pipes /sys/pool/procs /sys/pool/jobs "
        "/sys/pool/exchanges /sys/pool/shm /sys/pool/channels"
    )


def test_six_lines_under_the_command_are_the_pools():
    lines = ["~> " + prism_session.POOLS_COMMAND, *COUNTS, "~>"]
    assert prism_session.pool_readings(lines) == [
        ("pipes", 17, 64),
        ("procs", 23, 256),
        ("jobs", 9, 64),
        ("exchanges", 2, 32),
        ("shm", 4, 128),
        ("channels", 31, 256),
    ]


def test_a_wrapped_command_tail_is_not_output():
    command = "~> " + prism_session.POOLS_COMMAND
    wrapped = [command[i : i + 40].rstrip() for i in range(0, len(command), 40)]
    lines = ["~> echo hi", "hi", *wrapped, *COUNTS, "~>", ""]
    readings = prism_session.pool_readings(lines)
    assert [used for _name, used, _cap in readings] == [17, 23, 9, 2, 4, 31]


def test_the_last_cat_is_read():
    first = ["~> " + prism_session.POOLS_COMMAND, *["1 2"] * 6, "~>"]
    lines = [*first, "~> " + prism_session.POOLS_COMMAND, *COUNTS, "~>"]
    assert prism_session.pool_readings(lines)[0] == ("pipes", 17, 64)


def test_nothing_is_read_until_the_prompt_is_back():
    assert prism_session.pool_readings(["~>"]) is None
    assert (
        prism_session.pool_readings(["~> " + prism_session.POOLS_COMMAND, *COUNTS[:3]])
        is None
    )


def test_a_missing_pool_file_says_why():
    lines = [
        "~> " + prism_session.POOLS_COMMAND,
        *COUNTS[:5],
        "cat: /sys/pool/channels: not found",
        "~>",
    ]
    why = prism_session.pool_readings(lines)
    assert isinstance(why, str)
    assert "5 `<in use> <cap>` lines for the 6 pools" in why
    assert "cat: /sys/pool/channels: not found" in why


def test_a_steven_still_starting_or_up_is_no_problem():
    typed = "~> " + prism_session.POOLS_STEVEN
    assert prism_session.steven_problem([typed]) is None
    assert prism_session.steven_problem(["", " steven: ready"]) is None


def test_a_steven_that_exited_is_named_with_its_words():
    lines = [
        "~> " + prism_session.POOLS_FIRST_STEVEN,
        "steven: the account file has no CLAUDE_CODE_OAUTH_TOKEN",
        "~>",
    ]
    assert prism_session.steven_problem(lines) == (
        "steven exited: steven: the account file has no CLAUDE_CODE_OAUTH_TOKEN"
    )


def test_ps_rows_are_read_under_the_heading():
    lines = [
        "PID     PPID    STATE   NAME",
        "1       0       RUNNING init",
        "12      5       SLEEPING steven",
        "~>",
    ]
    assert prism_session.ps_rows(lines) == ["1 0 RUNNING init", "12 5 SLEEPING steven"]


def test_ps_rows_wait_for_the_heading_and_the_prompt():
    assert prism_session.ps_rows(["1       0       RUNNING init", "~>"]) is None
    assert (
        prism_session.ps_rows(
            ["PID     PPID    STATE   NAME", "1       0       RUNNING init"]
        )
        is None
    )


@pytest.mark.parametrize(
    "line, ready",
    [
        (" steven: ready", True),
        # The pools boot's frame: index-0 ink on green reads only some letters.
        (" ?te?e?? ?e???", True),
        (" ??????? ?????", False),
        (" steven: working", False),
        (" ?te?e?? ?or????", False),
        ("", False),
    ],
)
def test_stevens_status_line_reads_ready_through_undecoded_letters(line, ready):
    assert prism_session.shows_status(line, prism_session.STEVEN_READY) is ready
