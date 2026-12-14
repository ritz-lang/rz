"""The builder's summary.json reads every Σ line `rz test` prints.

projects/builder/summary.py parses the last Σ line of a package's test log
into summary.json's `test` counts; a log it cannot parse is `unparsed`, which
the entrypoint and the builder matrix fail. The line has a skipped note when
any test skipped (build_testrun.format_test_summary, rz's test_report), so a
green suite with a skip must parse as green, with its counts.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SUMMARY = ROOT / "projects" / "builder" / "summary.py"

sys.path.insert(0, str(HERE.parent))
from build_testrun import format_test_summary  # noqa: E402


def _summary_module():
    spec = importlib.util.spec_from_file_location("builder_summary", SUMMARY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def summary():
    return _summary_module()


@pytest.mark.unit
@pytest.mark.parametrize("skipped", [0, 5])
def test_a_green_suite_parses_with_or_without_skips(summary, skipped):
    line = format_test_summary(66, 778, 0, 0, 0, 0, 0, 35263, tests_skipped=skipped)
    got = summary.parse_test(f"...\n{line}\n✓ All tests passed!\n", 0)
    assert got == {"exit": 0, "files": 66, "files_passed": 66, "passed": 778, "failed": 0}


@pytest.mark.unit
@pytest.mark.parametrize("skipped", [0, 5])
def test_a_red_suite_parses_with_or_without_skips(summary, skipped):
    line = format_test_summary(66, 490, 293, 33, 0, 0, 0, 75013, tests_skipped=skipped)
    got = summary.parse_test(f"{line}\n✗ Some tests failed\n", 1)
    assert got == {"exit": 1, "files": 66, "files_passed": 33, "passed": 490, "failed": 293}
