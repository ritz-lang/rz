"""The syscall stack budget a boot is held to.

init's exit prints how deep any kernel stack went over the boot
(`[exit] syscall stack peak N of M bytes`, syscall/runtime/process.ritz).
projects/harland/tools/stack_budget.sh fails a boot whose peak is over a
share of the stack, or whose log has no peak line, so a deeper syscall path
is caught while it still fits instead of when it overflows into kernel
memory.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from case_table import assert_rows

REPO = Path(__file__).resolve().parents[3]
BUDGET = REPO / "projects/harland/tools/stack_budget.sh"
DEVBOX = REPO / "projects/indium/tools/devbox_smoke.sh"

PEAK = "[  115.831266] [exit] syscall stack peak {used} of 65536 bytes\r\n"

# (row, log text or None for no log, percent, exit status, a line the
# scanner must print). A log holding two boots is judged by the one that
# ran last.
SCANS = (
    ("just under", PEAK.format(used=32767), "50", 0, "syscall stack peak 32767 of 65536 bytes (49%, budget 50%)"),
    ("at the budget", PEAK.format(used=32768), "50", 0, "syscall stack peak 32768 of 65536 bytes (50%, budget 50%)"),
    ("just over", PEAK.format(used=32769), "50", 1, "FAIL: syscall stack peak 32769 of 65536 bytes is over 50%"),
    ("the dev-box's old peak", PEAK.format(used=57864), "50", 1, "FAIL: syscall stack peak 57864 of 65536 bytes"),
    ("a looser budget", PEAK.format(used=57864), "90", 0, "(88%, budget 90%)"),
    ("two boots", PEAK.format(used=60000) + PEAK.format(used=20000), "50", 0, "peak 20000 of 65536"),
    ("no peak line", "[init] exited before the report\r\n", "50", 1, "FAIL: no syscall stack peak on the serial log"),
    ("no log", None, "50", 1, "FAIL: no syscall stack peak on the serial log"),
    ("a zero percent", PEAK.format(used=100), "0", 2, "usage: stack_budget.sh LOG PERCENT"),
    ("past 100", PEAK.format(used=100), "101", 2, "usage: stack_budget.sh LOG PERCENT"),
    ("not a number", PEAK.format(used=100), "half", 2, "usage: stack_budget.sh LOG PERCENT"),
)


@pytest.mark.integration
def test_stack_budget_fails_a_peak_over_its_share_or_missing(tmp_path):
    def check(log, text, percent, status, want):
        if text is not None:
            log.write_text(text)
        r = subprocess.run(["bash", str(BUDGET), str(log), percent],
                           capture_output=True, text=True, timeout=30)
        assert r.returncode == status, r.stdout + r.stderr
        assert want in r.stdout + r.stderr, r.stdout + r.stderr

    assert_rows(check, [(name, (tmp_path / f"serial{i}.log", text, percent, status, want))
                        for i, (name, text, percent, status, want) in enumerate(SCANS)])


@pytest.mark.unit
def test_devbox_boot_holds_the_session_to_half_the_syscall_stack():
    """The dev-box session is the deepest the gate boots: half the stack."""
    assert '/stack_budget.sh" "$LOG" 50 || rc=1' in DEVBOX.read_text()
