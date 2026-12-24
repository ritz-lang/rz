"""qemu_log.py: a gate's QEMU guests, counted and timed from their log.

test_qemu_epoll.py pins the lines the QEMU shim writes; these pin what
ci_local.py reads out of them.
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import qemu_log  # noqa: E402
from qemu_log import Guest  # noqa: E402


def _log(tmp_path: Path, *lines: str) -> Path:
    log = tmp_path / "qemu.tsv"
    log.write_text("".join(line.replace("|", "\t") + "\n" for line in lines))
    return log


def test_a_guest_with_no_end_ran_until_its_step_ended(tmp_path):
    log = _log(tmp_path, "start|10.0|7|[j] Boot a", "start|11.0|7|[j] Boot b",
               "done|12.0|[j] Boot b", "end|11.0|7|11.5", "done|14.0|[j] Boot a")
    assert qemu_log.read(log) == [Guest("[j] Boot a", 10.0, 14.0),
                                  Guest("[j] Boot b", 11.0, 11.5)]


def test_no_log_is_no_guests(tmp_path):
    assert qemu_log.read(tmp_path / "none") == []


def test_step_done_writes_the_line_read_reads(tmp_path):
    log = _log(tmp_path, "start|0.0|7|[j] Boot a")
    qemu_log.step_done(log, "[j] Boot a")
    (guest,) = qemu_log.read(log)
    assert guest.end is not None and guest.end > 0


def test_the_wall_is_each_jobs_boots_with_overlap_counted_once():
    guests = [
        # job a: 0-30, the gap between its guests included
        Guest("[a] Boot 1", 0.0, 10.0), Guest("[a] Boot 2", 20.0, 30.0),
        # job b overlaps a until 30, then runs alone to 40
        Guest("[b] Boot 3", 25.0, 40.0),
        # job c runs long after both
        Guest("[c] Boot 4", 100.0, 105.0),
    ]
    assert qemu_log.summary(guests) == (
        "boot stage: 4 QEMU starts, 40.0 QEMU-seconds, 45.0 s wall")


def test_a_guest_with_no_end_at_all_is_counted_and_said():
    guests = [Guest("[a] Boot 1", 0.0, 10.0), Guest("[a] Boot 2", 5.0, None)]
    assert qemu_log.summary(guests) == (
        "boot stage: 2 QEMU starts, 10.0 QEMU-seconds, 10.0 s wall "
        "(1 with no end logged, its seconds left out)")


def test_step_note():
    guests = [Guest("[a] Boot 1", 0.0, 10.0), Guest("[a] Boot 1", 5.0, 7.5),
              Guest("[a] Boot 2", 0.0, 1.0)]
    assert qemu_log.step_notes(guests) == {"Boot 1": "qemu: 2 starts, 12.5 s",
                                           "Boot 2": "qemu: 1 start, 1.0 s"}
