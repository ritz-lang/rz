"""boot_census.py: which attempt starts next, what a failure is called, the ranking."""

from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boot_census as bc


def _row(step, rc, label="beside", secs=10.0, checks=(), load=100.0, guests=1):
    return bc.Row(step=step, label=label, rc=rc, secs=secs, load=load,
                  checks=list(checks), start="t", log="x", guests=guests)


def test_owed_counts_only_attempts_that_were_runs():
    # Of its own label
    rows = [_row("a", 0), _row("a", 1), _row("a", 0, label="less loaded")]
    assert bc.owed(["a", "b"], rows, "beside", 3) == {"a": 1, "b": 3}

    # Not a setup error
    assert bc.owed(["a"], [_row("a", bc.EXIT_SETUP)], "beside", 2) == {"a": 2}

    # Nor one short of memory: the census slowed it
    starved = dataclasses.replace(_row("a", 1, secs=100.0), stalled=5.0)
    assert bc.owed(["a"], [starved], "beside", 2) == {"a": 2}
    assert "1 attempt short of memory left out" in bc.report([starved, _row("a", 0)])
    assert "| a | beside | 1 | 0 | 0% |" in bc.report([starved, _row("a", 0)])
    assert not dataclasses.replace(_row("a", 1, secs=100.0), stalled=0.5).starved

    # A pass that booted nothing is skipped, not passed
    rows = [_row("vmx", 0, guests=0)]
    assert bc.owed(["vmx"], rows, "beside", 20) == {"vmx": 0}
    assert "| vmx | skipped" in bc.report(rows)
    assert "0%" not in bc.report(rows)
    assert not _row("vmx", 1, guests=0).skipped, "a failure before any guest is a failure"


def test_memory_stall_reads_the_groups_full_total(tmp_path, monkeypatch):
    monkeypatch.setattr(bc, "own_group", lambda: tmp_path)
    assert bc.memory_stall() == 0.0, "a group that keeps no count"
    (tmp_path / "memory.pressure").write_text(
        "some avg10=0.00 avg60=0.00 avg300=1.35 total=9000000\n"
        "full avg10=0.00 avg60=0.00 avg300=1.30 total=2500000\n")
    assert bc.memory_stall() == 2.5


def test_next_step():
    # Keeps to the limit beside itself
    owed = {"a": 5, "b": 1}
    limits = {"a": 1, "b": 1}
    assert bc.next_step(owed, ["a"], limits) == "b"
    assert bc.next_step(owed, ["a", "b"], limits) is None

    # The long step that owes many runs must not be left for the end
    assert bc.next_step({"a": 2, "b": 2}, [], {"a": 3, "b": 3}, {"a": 10, "b": 500}) == "b"

    # Ignores what is paid
    assert bc.next_step({"a": 0}, [], {"a": 3}) is None

    # Keeps a lane to its width
    owed, limits = {"p1": 9, "p2": 9, "x": 1}, {"p1": 3, "p2": 3, "x": 3}
    lanes = {"p1": "prism", "p2": "prism", "x": None}
    assert bc.next_step(owed, ["p1", "p2"], limits, None, lanes, 2) == "x"
    assert bc.next_step(owed, ["p1", "x"], limits, None, lanes, 2) == "p1"


def test_report_ranks_by_failure_rate_and_names_the_checks():
    # FAIL lines and bad suite rows
    out = "PASS: x\nFAIL: the check had 59% of it\n  FAIL: indented\nFAILED y\n"
    assert bc.failing_checks(out, ["[build-all] s / lx/faults4 (FAIL)"], 1) == [
        "[build-all] s / lx/faults4 (FAIL)", "FAIL: the check had 59% of it", "FAIL: indented"]

    # A failure that printed none
    assert bc.failing_checks("so far\nlast words\n", [], 124) == [
        "no FAIL line, exit 124: last words"]

    # One check whatever its numbers
    assert bc.check_key("FAIL: the check had 59% of 0x1f") == bc.check_key(
        "FAIL: the check had 61% of 0x2a")

    # The worst first, the labels apart
    rows = ([_row("rare", 0)] * 19 + [_row("rare", 1, checks=["FAIL: r"])]
            + [_row("often", 1, checks=["FAIL: 5 of 9"]), _row("often", 1, checks=["FAIL: 6 of 9"]),
               _row("often", 0, label="less loaded")])
    lines = bc.report(rows).splitlines()
    body = [line for line in lines if line.startswith("| ") and "---" not in line][1:]
    assert body[0].startswith("| often | beside | 2 | 2 | 100% |")
    assert "2x FAIL: 5 of 9" in body[0]
    assert body[1].startswith("| rare | beside | 20 | 1 | 5% |")
    assert body[2].startswith("| often | less loaded | 1 | 0 | 0% |")


def test_the_steps_are_the_train_tiers_boots():
    steps = bc.boot_steps()
    assert "Boot harland with svcd putting memory, CPU and process limits on jobs" in steps
    assert not any("every stage" in name for name in steps), "a release-only boot"

    # One that makes in the tree runs one at a time
    steps = bc.boot_steps()
    laptop = next(n for n in steps if n.startswith("Boot the laptop stick"))
    limits = bc.self_limits(steps, 3)
    assert limits[laptop] == 1
    assert limits["Boot harland with an empty AHCI controller"] == 3
