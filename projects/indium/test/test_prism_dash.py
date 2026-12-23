"""prism_session.py's reading of dash's process table (test_prism_boot.sh's
dash stage): every measured column's cells are checked by form and place, and
a table with fewer columns is still a table."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import prism_session  # noqa: E402

HEADING = "PID USER   STATE    CPU MEM GB  I/O GB/s  NET GB/s  CALLS/s COMMAND"
INIT = "  1 system BLOCKED    -   0.00         -         -        - init"
SPIN = " 42 2      RUNNING  50%   0.12 1.50/0.00 0.02/0.01   1K/12% spin --hard"
IDLE = "  7 2      BLOCKED   0%   0.01 0.00/0.00 0.00/0.00      0/- rzsh -i"


@pytest.mark.unit
def test_calls_cells_are_read_with_the_other_columns():
    cells, why = prism_session.dash_cells(HEADING, SPIN)
    assert why == ""
    assert cells["CALLS/s"] == "1K/12%"
    assert cells["COMMAND"] == "spin --hard"
    ok, said = prism_session.dash_table_verdict([HEADING, INIT, SPIN, IDLE])
    assert ok, said
    assert "CALLS/s" in said


@pytest.mark.unit
@pytest.mark.parametrize("cell", ["     17", "1234/0%", " 38/101%", "  /12%"])
def test_a_cell_that_is_no_rate_and_share_is_refused(cell):
    row = SPIN.replace("  1K/12%", cell.rjust(8))
    cells, why = prism_session.dash_cells(HEADING, row)
    assert cells is None
    assert "CALLS/s" in why


@pytest.mark.unit
def test_a_table_without_the_column_is_still_read():
    heading = HEADING.replace("  CALLS/s", "")
    row = SPIN.replace("   1K/12%", "")
    cells, why = prism_session.dash_cells(heading, row)
    assert why == ""
    assert "CALLS/s" not in cells


@pytest.mark.unit
def test_use_shown_reads_the_rate_not_the_share():
    assert prism_session.dash_use_shown("CALLS/s", "1K/0%")
    assert prism_session.dash_use_shown("CALLS/s", ".1M/0%")
    assert not prism_session.dash_use_shown("CALLS/s", "0/-")
    assert not prism_session.dash_use_shown("CALLS/s", "-")
