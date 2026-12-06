#!/usr/bin/env python3
"""Test job counts follow the cgroup memory cap, not just nproc (AGAST #5076).

A room runs under MemoryMax=5G (or 10G), but `make tools-ratchets` sized
RATCHETS_J from nproc alone and runs two pytest pools at once: 24 workers on
skronk's 48 vCPU, at 250-450 MB a worker, and the kernel OOM-killed a room's
CLI.  tools/job_sizing.py now caps the defaults with the calling cgroup's
memory limit, the tighter of memory.high and memory.max:

    min(cpu rule, memory limit / WORKER_BYTES / pools running at once)

An explicit RATCHETS_J / PYTEST_J / REGRESSION_JOBS still wins.  These tests
drive the pure sizing rule, the cgroup path derivation, and the two callers
(the Makefile's ratchets and regression.sh) with a fake memory.max.

Run with:
    python3 -m pytest projects/ritz/tools/test_job_sizing.py -q
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration  # the wiring tests start a process

HERE = Path(__file__).resolve().parent
RITZ = HERE.parent
SCRIPT = HERE / "job_sizing.py"

sys.path.insert(0, str(HERE))

import job_sizing as js

GIB = 1024**3
KNOBS = (
    "RZ_TEST_JOBS_NPROC",
    "RZ_TEST_JOBS_MEMORY_MAX",
    "RZ_TEST_JOBS_MEMORY_HIGH",
    "RATCHETS_J",
    "PYTEST_J",
    "REGRESSION_JOBS",
)


def _env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in KNOBS}
    # Hermetic: the host's real cgroup must not bound a test that fakes
    # memory.max.  A test that wants memory.high passes it in `extra`.
    env["RZ_TEST_JOBS_MEMORY_HIGH"] = ""
    env.update(extra)
    return env


def _run(*args: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        env=_env(**env),
        capture_output=True,
        text=True,
        timeout=30,
    )


def _count(*args: str, **env: str) -> int:
    r = _run(*args, **env)
    assert r.returncode == 0, r.stderr
    return int(r.stdout.strip())


# --- reading memory.max ------------------------------------------------------


def test_memory_max_reads_the_limit(tmp_path):
    path = tmp_path / "memory.max"
    path.write_text(f"{5 * GIB}\n")
    assert js.memory_max_bytes(path) == 5 * GIB


def test_memory_max_max_is_unbounded(tmp_path):
    path = tmp_path / "memory.max"
    path.write_text("max\n")
    assert js.memory_max_bytes(path) is None


@pytest.mark.parametrize("body", ["", "junk\n", "0\n", "-1\n"])
def test_memory_max_unreadable_or_invalid_is_unbounded(tmp_path, body):
    path = tmp_path / "memory.max"
    path.write_text(body)
    assert js.memory_max_bytes(path) is None


def test_memory_max_missing_file_is_unbounded(tmp_path):
    assert js.memory_max_bytes(tmp_path / "nope") is None


def test_cgroup_path_follows_proc_self_cgroup(tmp_path):
    proc = tmp_path / "cgroup"
    proc.write_text("0::/user.slice/session.scope\n")
    root = tmp_path / "sys"
    assert js.cgroup_memory_max_path(proc, root) == root / "user.slice/session.scope/memory.max"


def test_cgroup_path_at_the_root(tmp_path):
    proc = tmp_path / "cgroup"
    proc.write_text("0::/\n")
    root = tmp_path / "sys"
    assert js.cgroup_memory_max_path(proc, root) == root / "memory.max"


def test_cgroup_path_without_a_v2_line_is_none(tmp_path):
    proc = tmp_path / "cgroup"
    proc.write_text("12:memory:/docker/abc\n1:cpu:/docker/abc\n")
    assert js.cgroup_memory_max_path(proc, tmp_path / "sys") is None


# --- reading memory.high (the throttle) --------------------------------------


def test_memory_high_reads_the_throttle(tmp_path):
    path = tmp_path / "memory.high"
    path.write_text(f"{3500 * 1024 * 1024}\n")
    assert js.memory_high_bytes(path) == 3500 * 1024 * 1024


def test_memory_high_max_is_unbounded(tmp_path):
    path = tmp_path / "memory.high"
    path.write_text("max\n")
    assert js.memory_high_bytes(path) is None


def test_cgroup_high_path_follows_proc_self_cgroup(tmp_path):
    proc = tmp_path / "cgroup"
    proc.write_text("0::/user.slice/session.scope\n")
    root = tmp_path / "sys"
    assert js.cgroup_memory_high_path(proc, root) == root / "user.slice/session.scope/memory.high"


def test_memory_limit_takes_the_tighter_of_high_and_max(tmp_path, monkeypatch):
    high = tmp_path / "memory.high"
    high.write_text(str(3500 * 1024 * 1024))
    maximum = tmp_path / "memory.max"
    maximum.write_text(str(5 * GIB))

    monkeypatch.setenv("RZ_TEST_JOBS_MEMORY_HIGH", str(high))
    monkeypatch.setenv("RZ_TEST_JOBS_MEMORY_MAX", str(maximum))
    assert js.memory_limit_bytes() == 3500 * 1024 * 1024


def test_memory_limit_uses_max_when_it_is_tighter(tmp_path, monkeypatch):
    high = tmp_path / "memory.high"
    high.write_text(str(8 * GIB))
    maximum = tmp_path / "memory.max"
    maximum.write_text(str(3 * GIB))

    monkeypatch.setenv("RZ_TEST_JOBS_MEMORY_HIGH", str(high))
    monkeypatch.setenv("RZ_TEST_JOBS_MEMORY_MAX", str(maximum))
    assert js.memory_limit_bytes() == 3 * GIB


def test_memory_limit_with_only_high_set(tmp_path, monkeypatch):
    high = tmp_path / "memory.high"
    high.write_text(str(2 * GIB))
    maximum = tmp_path / "memory.max"
    maximum.write_text("max\n")

    monkeypatch.setenv("RZ_TEST_JOBS_MEMORY_HIGH", str(high))
    monkeypatch.setenv("RZ_TEST_JOBS_MEMORY_MAX", str(maximum))
    assert js.memory_limit_bytes() == 2 * GIB


def test_high_tightens_the_ratchets_pool_count(tmp_path, monkeypatch):
    # Each row is a skronk room layout on 48 CPUs.  3G high under 5G max:
    # sizing off max ran 4.8 GiB into a 3 GiB throttle (AGAST #5529).  8G high
    # under 10G max: 2 pools x 20 workers at 250-455 MB each reached 10.28G
    # and OOM-killed workers (AGAST #5729).
    high = tmp_path / "memory.high"
    maximum = tmp_path / "memory.max"
    monkeypatch.setenv("RZ_TEST_JOBS_MEMORY_HIGH", str(high))
    monkeypatch.setenv("RZ_TEST_JOBS_MEMORY_MAX", str(maximum))
    for high_gib, max_gib, ratchets, pytest_j in [(3, 5, 3, 6), (8, 10, 9, 8)]:
        high.write_text(str(high_gib * GIB))
        maximum.write_text(str(max_gib * GIB))
        jobs = js.ratchets_jobs(cpus=48)
        assert (jobs, js.pytest_jobs()) == (ratchets, pytest_j), high_gib
        # Both pools at the heaviest per-worker peak measured fit under high.
        assert js.RATCHETS_POOLS * jobs * 455 * 1000 * 1000 < high_gib * GIB


# --- the sizing rule ---------------------------------------------------------

WORKER = js.WORKER_BYTES


def test_memory_caps_the_cpu_rule():
    # 5 GiB / 450 MiB = 11, over 2 pools = 5, under a 24-worker CPU rule.
    assert js.sized(24, pools=2, floor=2, limit=5 * GIB) == 5


def test_cpu_rule_wins_when_memory_is_roomy():
    assert js.sized(4, pools=2, floor=2, limit=64 * GIB) == 4


def test_unbounded_memory_leaves_the_cpu_rule_alone():
    assert js.sized(24, pools=2, floor=2, limit=None) == 24


def test_pools_divide_the_budget():
    assert js.sized(32, pools=1, floor=1, limit=4 * GIB) == 9  # 4096/450
    assert js.sized(32, pools=2, floor=1, limit=4 * GIB) == 4


def test_floor_holds_when_memory_is_tiny():
    assert js.sized(24, pools=2, floor=2, limit=64 * 1024 * 1024) == 2
    assert js.sized(8, pools=1, floor=1, limit=0) == 1


def test_ratchets_jobs_uses_two_pools():
    # nproc 48 -> 24 by CPU; 5 GiB / 450 MiB = 11, over 2 pools -> 5.
    assert js.ratchets_jobs(cpus=48, limit=5 * GIB) == 5


def test_ratchets_jobs_without_a_cap_keeps_nproc_over_two():
    assert js.ratchets_jobs(cpus=48, limit=None) == 24
    assert js.ratchets_jobs(cpus=1, limit=None) == 2


def test_pytest_jobs_is_capped_at_eight_then_by_memory():
    assert js.pytest_jobs(limit=None) == 8
    assert js.pytest_jobs(limit=64 * GIB) == 8
    assert js.pytest_jobs(limit=2 * GIB) == 4  # 2048/450


def test_regression_jobs_is_capped_the_same_way():
    assert js.regression_jobs(limit=None) == 8
    assert js.regression_jobs(limit=900 * 1024 * 1024) == 2


def test_worker_budget_covers_the_measured_peak():
    # Per-worker peak RSS measured at -n 8: tools/ half 266-290 MiB, ritz0
    # inproc half 236-906 MiB (2.7 GiB over 8 workers); 455 MB seen at -n 20.
    assert WORKER == 450 * 1024 * 1024


# --- the CLI ----------------------------------------------------------------


@pytest.mark.parametrize("knob,limit,want", [("ratchets", 5 * GIB, 5), ("pytest", 2 * GIB, 4)])
def test_cli_prints_the_sized_count(tmp_path, knob, limit, want):
    mem = tmp_path / "memory.max"
    mem.write_text(str(limit))
    got = _count(knob, RZ_TEST_JOBS_NPROC="48", RZ_TEST_JOBS_MEMORY_MAX=str(mem))
    assert got == want


def test_cli_without_a_cap_falls_back_to_the_cpu_rule(tmp_path):
    mem = tmp_path / "memory.max"
    mem.write_text("max\n")
    assert _count("ratchets", RZ_TEST_JOBS_NPROC="48", RZ_TEST_JOBS_MEMORY_MAX=str(mem)) == 24


def test_cli_rejects_an_unknown_knob():
    assert _run("nonsense").returncode == 2


# --- the callers -------------------------------------------------------------


def _make_lines(target: str, env: dict[str, str]) -> list[str]:
    r = subprocess.run(
        ["make", "-n", "-C", str(RITZ), target],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert r.returncode == 0, r.stderr
    return r.stdout.splitlines()


def _pytest_line(lines: list[str]) -> str:
    (line,) = [ln for ln in lines if "-m pytest" in ln]
    return line


def test_makefile_ratchets_j_follows_memory(tmp_path):
    mem = tmp_path / "memory.max"
    mem.write_text(str(5 * GIB))
    env = _env(RZ_TEST_JOBS_NPROC="48", RZ_TEST_JOBS_MEMORY_MAX=str(mem))
    line = _pytest_line(_make_lines("tools-ratchets-tools", env))
    assert "-n 5 " in line or line.rstrip().endswith("-n 5"), line


def test_makefile_explicit_ratchets_j_still_wins(tmp_path):
    mem = tmp_path / "memory.max"
    mem.write_text(str(5 * GIB))
    env = _env(RZ_TEST_JOBS_NPROC="48", RZ_TEST_JOBS_MEMORY_MAX=str(mem), RATCHETS_J="3")
    line = _pytest_line(_make_lines("tools-ratchets-tools", env))
    assert "-n 3 " in line or line.rstrip().endswith("-n 3"), line


def test_makefile_pytest_j_follows_memory(tmp_path):
    mem = tmp_path / "memory.max"
    mem.write_text(str(2 * GIB))
    env = _env(RZ_TEST_JOBS_MEMORY_MAX=str(mem))
    line = _pytest_line(_make_lines("unit", env))
    assert "-n 4 " in line or line.rstrip().endswith("-n 4"), line


def test_regression_script_defaults_to_the_sizing_rule():
    text = (RITZ / "scripts" / "regression.sh").read_text()
    (line,) = [ln for ln in text.splitlines() if ln.startswith("REGRESSION_JOBS=")]
    assert "job_sizing.py" in line and "regression" in line, (
        f"regression.sh still defaults REGRESSION_JOBS to a bare number: {line}"
    )
