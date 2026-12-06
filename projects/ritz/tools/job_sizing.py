#!/usr/bin/env python3
"""Size the test job counts from the cgroup memory cap (AGAST #5076).

RATCHETS_J, PYTEST_J and REGRESSION_JOBS used to default from nproc alone.
That overcommits a capped cgroup: on skronk's 48 vCPU each room runs under
MemoryMax=5G, yet `make tools-ratchets` set RATCHETS_J to 24 and runs two
pools at once, roughly 48 pytest workers at 250-450 MB each, and the kernel
OOM-killed a room's CLI.  The defaults are now

    min(cpu rule, memory limit / WORKER_BYTES / pools running at once)

where the memory limit is the tighter of the calling process's cgroup v2
memory.high and memory.max, resolved through /proc/self/cgroup and
/sys/fs/cgroup.  memory.high is the point the kernel starts reclaiming, so a
sizing that fits only memory.max still thrashes: skronk's rooms run at
memory.high=3G under memory.max=5G, and sizing off 5G ran twice the pytest
the 3G throttle holds.  "max", a missing file or an unreadable
value means unbounded, so the CPU rule stands.  An explicit knob (the gate's
RZ_GATE_JOBS mapping, a developer's RATCHETS_J=...) still wins: these are
defaults only, expanded lazily by the Makefile's `?=`.

    python3 tools/job_sizing.py ratchets|pytest|regression

prints the count for the Makefile and scripts/regression.sh.  Tests override
the host with RZ_TEST_JOBS_NPROC (a CPU count), RZ_TEST_JOBS_MEMORY_MAX (a
fake memory.max path) and RZ_TEST_JOBS_MEMORY_HIGH (a fake memory.high path);
the empty string means "no cgroup limit" for either.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# One pytest worker's peak RSS, the unit the host budget is divided in.
# Measured at -n 8: the tools/ ratchets half's workers peak at 266-290 MiB,
# the ritz0 inproc half's at 236-906 MiB (2.7 GiB over 8, ~340 each), and
# tools/ workers reached 455 MB at -n 20.  Both halves run at once, so a pair
# of workers needs ~600 MiB on average and this leaves room for the outliers.
# It is a sizing constant, not a promise: a leap in per-test memory shows up
# as an OOM, not a red.
WORKER_BYTES = 450 * 1024 * 1024

# CPU rules, matching the defaults this replaces.
RATCHETS_POOLS = 2  # `tools-ratchets` runs its two halves concurrently (-j2)
RATCHETS_MIN = 2  # the old RATCHETS_J floor
PYTEST_CPU = 8  # the old `PYTEST_J ?= 8`
REGRESSION_CPU = 8  # the old REGRESSION_JOBS default

_UNSET = object()

CGROUP_ROOT = Path("/sys/fs/cgroup")
PROC_SELF_CGROUP = Path("/proc/self/cgroup")


def nproc() -> int:
    """The CPU count the old rules used (`nproc`, i.e. affinity-aware)."""
    forced = os.environ.get("RZ_TEST_JOBS_NPROC")
    if forced is not None:
        try:
            return max(1, int(forced))
        except ValueError:
            pass
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except AttributeError:  # non-Linux
        return max(1, os.cpu_count() or 1)


def cgroup_dir(
    proc_cgroup: Path = PROC_SELF_CGROUP, root: Path = CGROUP_ROOT
) -> Path | None:
    """This process's cgroup v2 directory, or None if not cgroup v2."""
    try:
        lines = proc_cgroup.read_text().splitlines()
    except OSError:
        return None
    for line in lines:
        # cgroup v2 is the single "0::<path>" line; v1's lines have a controller.
        fields = line.split(":", 2)
        if len(fields) == 3 and fields[0] == "0" and fields[1] == "":
            rel = fields[2].lstrip("/")
            return root / rel if rel else root
    return None


def cgroup_memory_max_path(
    proc_cgroup: Path = PROC_SELF_CGROUP, root: Path = CGROUP_ROOT
) -> Path | None:
    """The v2 memory.max for this process's cgroup, or None if not cgroup v2."""
    base = cgroup_dir(proc_cgroup, root)
    return base / "memory.max" if base is not None else None


def cgroup_memory_high_path(
    proc_cgroup: Path = PROC_SELF_CGROUP, root: Path = CGROUP_ROOT
) -> Path | None:
    """The v2 memory.high for this process's cgroup, or None if not cgroup v2."""
    base = cgroup_dir(proc_cgroup, root)
    return base / "memory.high" if base is not None else None


def _limit_bytes(path: Path | None) -> int | None:
    """The limit in bytes, or None when unbounded/unknown."""
    if path is None:
        return None
    try:
        raw = path.read_text().strip()
    except OSError:
        return None
    if raw == "max" or not raw:
        return None
    try:
        value = int(raw)
    except ValueError:
        return None
    return value if value > 0 else None


def memory_max_bytes(path: Path | None = None) -> int | None:
    """The cgroup memory.max in bytes, or None when unbounded/unknown."""
    if path is None:
        forced = os.environ.get("RZ_TEST_JOBS_MEMORY_MAX")
        if forced is not None:
            path = Path(forced) if forced else None
        else:
            path = cgroup_memory_max_path()
    return _limit_bytes(path)


def memory_high_bytes(path: Path | None = None) -> int | None:
    """The cgroup memory.high in bytes, or None when unbounded/unknown."""
    if path is None:
        forced = os.environ.get("RZ_TEST_JOBS_MEMORY_HIGH")
        if forced is not None:
            path = Path(forced) if forced else None
        else:
            path = cgroup_memory_high_path()
    return _limit_bytes(path)


def memory_limit_bytes() -> int | None:
    """The tightest cgroup limit: memory.high throttles before memory.max."""
    limits = [n for n in (memory_high_bytes(), memory_max_bytes()) if n is not None]
    return min(limits) if limits else None


def sized(cpu_jobs: int, pools: int = 1, floor: int = 1, limit: object = _UNSET) -> int:
    """min(cpu_jobs, memory limit / WORKER_BYTES / pools), floored.

    `limit=None` means unbounded; `limit` left unset reads the real cgroup.
    """
    jobs = max(1, cpu_jobs)
    if limit is _UNSET:
        limit = memory_limit_bytes()
    if limit is not None:
        jobs = min(jobs, int(limit) // WORKER_BYTES // max(1, pools))
    return max(floor, jobs)


def ratchets_jobs(*, cpus: int | None = None, limit: object = _UNSET) -> int:
    """RATCHETS_J: nproc/2 (floor 2), capped by memory across two pools."""
    cpus = nproc() if cpus is None else cpus
    return sized(max(RATCHETS_MIN, cpus // 2), pools=RATCHETS_POOLS, floor=RATCHETS_MIN, limit=limit)


def pytest_jobs(*, limit: object = _UNSET) -> int:
    """PYTEST_J: 8, capped by memory for one pool."""
    return sized(PYTEST_CPU, pools=1, floor=1, limit=limit)


def regression_jobs(*, limit: object = _UNSET) -> int:
    """REGRESSION_JOBS: 8, capped by memory for one pool."""
    return sized(REGRESSION_CPU, pools=1, floor=1, limit=limit)


KNOBS = {
    "ratchets": ratchets_jobs,
    "pytest": pytest_jobs,
    "regression": regression_jobs,
}


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    if len(argv) != 2 or argv[1] not in KNOBS:
        name = Path(argv[0]).name if argv else "job_sizing.py"
        print(f"usage: {name} {{{','.join(KNOBS)}}}", file=sys.stderr)
        return 2
    print(KNOBS[argv[1]]())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
