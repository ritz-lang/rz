"""CI's long steps have time limits with room for a slow runner.

GitHub's hosted runners are not all one speed: one workflow run's jobs can
land on runners that do the same work 25-50% slower than another run's
(main 843286f4da86 against 2a298e7a54d8; one branch's runs 49142880311 and
49143962603, every phase of the same OS build ~25% slower). A limit set
near a step's usual time cancels it on a slow runner with nothing wrong.

The rule this test pins: each limit is at least 1.5x the slowest *passing*
time measured on GitHub's runners (about twice the median, since the slowest
pass already sits ~1.3x above it), and at most 3x, so a hung step still
stops.  Each row cites the runs it was measured on; when a step grows,
re-measure (`gh api repos/ritz-lang/rz/actions/runs/<id>/jobs`) and update
both the row and the limit.

Run with:
    python3 -m pytest projects/ritz/tools/test_ci_time_limits.py -q
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pytest
import yaml

from case_table import assert_rows

REPO = Path(__file__).resolve().parents[3]
MAIN_YML = REPO / ".github" / "workflows" / "main.yml"
RZ_TEST_SH = REPO / "projects" / "rz" / "test.sh"

MIN_MARGIN = 1.5
MAX_MARGIN = 3.0


def _main_jobs() -> dict:
    return yaml.safe_load(MAIN_YML.read_text())["jobs"]


def _step_minutes(job: str, step: str) -> float:
    steps = [s for s in _main_jobs()[job]["steps"] if s.get("name") == step]
    assert len(steps) == 1, f"main.yml {job}: no single step {step!r}"
    return float(steps[0]["timeout-minutes"])


def _job_minutes(job: str) -> float:
    return float(_main_jobs()[job]["timeout-minutes"])


def _parity_timeout_seconds() -> float:
    """rz's test.sh runs test/parity.py with `--timeout N`: each
    implementation's run of a case, deckard's whole build among them."""
    m = re.search(r"parity\.py.*?--timeout (\d+)", RZ_TEST_SH.read_text(), re.S)
    assert m, "rz test.sh runs parity.py with no --timeout"
    return float(m.group(1))


@dataclass(frozen=True)
class Limit:
    name: str
    read: Callable[[], float]
    unit: str
    # The slowest passing time measured, in `unit`, and the GitHub runs it
    # and the other passing samples came from (main unless noted).
    slowest_pass: float
    runs: tuple[int, ...]


LIMITS = [
    # "Build the OS image (ritz0)": 11 passing runs, 18.5-26.7 min, median
    # ~21; cancelled at 30 on 843286f4da86 (49137371241) and on a branch's
    # run 49143962603.
    Limit(
        "ritz0-os / Build the OS image (ritz0)",
        lambda: _step_minutes("ritz0-os", "Build the OS image (ritz0)"),
        "min",
        26.7,
        (49090051548, 49085751421, 49142880311, 49000536992, 49113781177),
    ),
    # The builder-image job (Docker bootstrap and in-image checks): 21
    # passing runs, 19.8-29.5 min, median 22.6; cancelled at 30 on
    # 843286f4da86, 56a6438614a3 and 3a839789d036.
    Limit(
        "builder-image (job)",
        lambda: _job_minutes("builder-image"),
        "min",
        29.5,
        (49113781177, 48144118320, 48395248496, 49142880311),
    ),
    # parity's build-real-bin: rz0's `build deckard --compiler ritz0
    # --no-cache`, then rz's, each under --timeout.  The case's slowest
    # passing total was 1774.8 s (49113781177); rz0 takes 53% of the pair's
    # CPU time (1743 s against rz's 1542 s, measured on one host), so ~940 s.
    # rz0's run passed 1200 s on 843286f4da86 (49137371241).
    Limit(
        "rz test.sh parity --timeout (deckard build, per implementation)",
        _parity_timeout_seconds,
        "s",
        940.0,
        (49113781177, 49143962603, 49000536992),
    ),
]


def _check_limit(limit: Limit) -> None:
    value = limit.read()
    floor = MIN_MARGIN * limit.slowest_pass
    ceiling = MAX_MARGIN * limit.slowest_pass
    assert value >= floor, (
        f"{value:g} {limit.unit} is under {MIN_MARGIN}x the slowest passing "
        f"run ({limit.slowest_pass:g} {limit.unit}), so a slow runner cancels "
        f"it: at least {floor:.0f} {limit.unit}"
    )
    assert value <= ceiling, (
        f"{value:g} {limit.unit} is over {MAX_MARGIN}x the slowest passing "
        f"run; a hang waits that long: at most {ceiling:.0f} {limit.unit}"
    )
    assert len(set(limit.runs)) >= 3, "measure 3 runs or more"


@pytest.mark.unit
def test_each_limit_leaves_room_for_a_slow_runner_and_stops_a_hang():
    assert_rows(_check_limit, [(lim.name, (lim,)) for lim in LIMITS])
