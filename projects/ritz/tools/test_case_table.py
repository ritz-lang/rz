"""tools/case_table.py: a matrix's rows inside one test (AGAST #5629)."""

from __future__ import annotations

from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from case_table import assert_rows  # noqa: E402

pytestmark = pytest.mark.unit


def test_every_row_runs_and_a_failure_names_its_own_row():
    seen = []

    def check(n):
        seen.append(n)
        assert n != 2, f"got {n}"

    with pytest.raises(AssertionError) as exc:
        assert_rows(check, [("row-a", (1,)), ("row-b", (2,)), ("row-c", (3,))])

    assert seen == [1, 2, 3], "a failing row must not end the table"
    message = str(exc.value)
    assert "row-b: got 2" in message, message
    assert "row-a" not in message and "row-c" not in message, message


def test_passing_rows_raise_nothing():
    assert_rows(lambda n: None, [("row", (1,))])
