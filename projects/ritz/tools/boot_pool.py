#!/usr/bin/env python3
"""boot_pool.py -- run independent OS boots N-wide (AGAST #5063, #5064).

The harland boots were 57% of a train gate (epic #5056: ~1,900 s), one QEMU
guest at a time.  Most of them are independent: each writes its own serial
logs and boots against G6's read-only `out/<compiler>/<profile>/` image, so
there is nothing for one to wait on but a host resource.  This module runs a
group of them concurrently, at a width the host can actually carry.

`pool_width` sizes N from what a guest costs and what the host has:

  * KVM: without a usable /dev/kvm the boots fall back to TCG, where guests
    compete for the same cores as the compiler and the gate; the width is 1,
    exactly the old serial behaviour.
  * CPUs: each boot uses `-smp 4`, so a host carries nproc // 4 guests.
  * RAM: each guest is `-m 2G`; the cgroup's memory.max minus what is
    already charged (or /proc/meminfo's MemAvailable) is the budget, less a
    reserve for the gate itself.

The width is a ceiling, never a promise: `run_pool` starts as many jobs as it
has.  `RZ_BOOT_POOL` overrides the whole computation, for a host operator who
knows better.

A boot *chain* -- a script that reboots the same disks, as Buddhafinger and
the tier-1 suite do -- is one `BootJob`: its stages are one callable, so the
pool cannot interleave them and the chain's order is kept by construction,
while independent jobs overlap.

The gate runs under `--fail-fast`: `stop_on_failure` stops starting new jobs
after the first failure (jobs already in flight finish), and the unstarted
ones come back marked `skipped` so ci_local can name them rather than drop
them.  A job that raises `subprocess.TimeoutExpired` is a timeout result
(rc 124), not a hang: the caller's command enforces its own timeout (ci_local
passes the workflow's `timeout-minutes`), so a stalled OVMF/QEMU boot ends.

    python3 tools/boot_pool.py            # print the width for this host
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from collections import Counter
from collections.abc import Collection, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

# What one guest costs, measured from the boot scripts: every
# harland boot is `-smp 4 -m 2G` (two 512M/1-CPU boots are smaller, which
# only makes the estimate conservative).
BOOT_VCPUS = 4
BOOT_BYTES = 2 * 1024**3

# Left for the gate process, its build tree and page cache when a cgroup cap
# is the budget.  A boot's guest RAM is resident; 768 MiB is the gate's own
# working set with headroom (pytest workers measure near 200 MB).
GATE_RESERVE_BYTES = 768 * 1024**2

CGROUP_ROOT = Path("/sys/fs/cgroup")
PROC_SELF_CGROUP = Path("/proc/self/cgroup")
PROC_MEMINFO = Path("/proc/meminfo")
KVM = Path("/dev/kvm")


@dataclass(frozen=True)
class BootJob:
    """One boot step the pool may run beside another.

    `run` returns an exit code and owns its own timeout (the gate's
    `subprocess` does).  `log` is where its serial log lands, for a failure
    line; `chain` names the sub-boots a chain runs, in order, for the gate
    log and the tests.  A chain is still one `run`: that is what keeps its
    stages ordered.

    `lane` names jobs whose guests load the host more than most (the Prism
    steps each keep 4 vCPUs busy), so the pool limits how many of them run
    at once: `next_job`'s rule.
    """
    name: str
    run: Callable[[], int]
    log: str | None = None
    chain: tuple[str, ...] = field(default_factory=tuple)
    lane: str | None = None


@dataclass
class BootResult:
    job: BootJob
    rc: int | None
    secs: float
    timed_out: bool = False
    skipped: bool = False  # --fail-fast stopped before this job started


def _cgroup_memory_max(proc_cgroup: Path = PROC_SELF_CGROUP,
                       root: Path = CGROUP_ROOT) -> tuple[Path, Path] | None:
    """(memory.max, memory.current) for this process's cgroup v2, or None."""
    try:
        lines = proc_cgroup.read_text().splitlines()
    except OSError:
        return None
    for line in lines:
        fields = line.split(":", 2)
        if len(fields) == 3 and fields[0] == "0" and fields[1] == "":
            rel = fields[2].lstrip("/")
            d = root / rel if rel else root
            return d / "memory.max", d / "memory.current"
    return None


def _read_int(path: Path) -> int | None:
    try:
        raw = path.read_text().strip()
    except OSError:
        return None
    if raw == "max" or not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def mem_headroom_bytes(*, meminfo: Path = PROC_MEMINFO,
                       proc_cgroup: Path = PROC_SELF_CGROUP,
                       root: Path = CGROUP_ROOT) -> int | None:
    """Bytes a new boot may claim, less the gate's reserve; None if unknown.

    A cgroup cap is the real budget inside a room or a gate slice, so it wins
    over the host's free RAM.  `memory.current` is what is already charged;
    without it the cap alone is used (conservative only if the gate is huge).
    """
    paths = _cgroup_memory_max(proc_cgroup, root)
    if paths is not None:
        limit = _read_int(paths[0])
        if limit is not None:
            used = _read_int(paths[1]) or 0
            return max(0, limit - used - GATE_RESERVE_BYTES)
    try:
        for line in meminfo.read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return max(0, int(line.split()[1]) * 1024 - GATE_RESERVE_BYTES)
    except (OSError, ValueError, IndexError):
        pass
    return None


def kvm_usable(is_kvm: bool | None = None) -> bool:
    """Whether a KVM guest can start here.  `is_kvm` overrides for tests."""
    if is_kvm is not None:
        return is_kvm
    forced = os.environ.get("RZ_BOOT_KVM")
    if forced is not None:
        return forced not in ("", "0", "false", "no")
    try:
        return os.access(KVM, os.R_OK | os.W_OK)
    except OSError:
        return False


def pool_width(*, cpus: int | None = None,
               mem_available: int | None = None,
               is_kvm: bool | None = None,
               override: int | None = None) -> int:
    """How many boots this host can carry at once (>= 1)."""
    if override is None:
        raw = os.environ.get("RZ_BOOT_POOL")
        if raw is not None:
            try:
                override = int(raw)
            except ValueError:
                override = None
    if override is not None:
        return max(1, override)
    if not kvm_usable(is_kvm):
        # TCG guests compete with the gate's own compiles for every core.
        return 1
    if cpus is None:
        try:
            cpus = len(os.sched_getaffinity(0))
        except AttributeError:  # pragma: no cover - non-Linux
            cpus = os.cpu_count() or 1
    width = max(1, cpus // BOOT_VCPUS)
    if mem_available is None:
        mem_available = mem_headroom_bytes()
    if mem_available is not None:
        width = min(width, max(1, mem_available // BOOT_BYTES))
    gate_jobs = os.environ.get("RZ_GATE_JOBS")
    if gate_jobs:
        try:
            width = min(width, max(1, int(gate_jobs)))
        except ValueError:
            pass
    return max(1, width)


def _run_one(job: BootJob) -> tuple[int, float, bool]:
    """Run `job`, turning a timeout into rc 124.  Returns (rc, secs, timed_out)."""
    t0 = time.monotonic()
    try:
        rc = job.run()
    except subprocess.TimeoutExpired:
        return 124, time.monotonic() - t0, True
    except Exception as exc:  # a bug in the runner is a failed boot, not a crash
        print(f"[boot pool] ERROR {job.name}: {exc!r}", file=sys.stderr, flush=True)
        return 1, time.monotonic() - t0, False
    return rc, time.monotonic() - t0, rc == 124


# How much of each serial log a failed or killed boot prints into the gate
# log: its private log directory lives in a gate tree that is deleted after
# the run, so these lines are the only evidence of where it stopped.
SERIAL_TAIL_LINES = 20


def serial_tail(log: str | None, lines: int = SERIAL_TAIL_LINES) -> str:
    """The last `lines` lines of each `*.log` in the directory `log`, each
    under a `----- <name> -----` header; empty when there is none."""
    if not log or not os.path.isdir(log):
        return ""
    parts = []
    for path in sorted(Path(log).glob("*.log")):
        try:
            text = path.read_bytes().decode(errors="replace").replace("\r", "")
        except OSError:
            continue
        tail = text.splitlines()[-lines:]
        parts.append(f"----- {path.name} (last {len(tail)} lines) -----")
        parts.extend(tail)
    return "\n".join(parts)


# What a boot script printed, kept beside its serial logs, its `PASS:`,
# `FAIL:` and `SETUP ERROR:` lines among it (test_fde_boot.sh). A step's
# stdout interleaves with every other boot's in the gate log, so a failure
# prints the lines that failed beside the pool's FAILED line.
VERDICT_GLOB = "*.verdict"
FAILED_VERDICT = ("FAIL:", "SETUP ERROR:")


def failed_verdicts(log: str | None) -> list[str]:
    """Each `FAIL:` or `SETUP ERROR:` line of each `*.verdict` in the
    directory `log`, after its file's name."""
    if not log or not os.path.isdir(log):
        return []
    found = []
    for path in sorted(Path(log).glob(VERDICT_GLOB)):
        try:
            text = path.read_bytes().decode(errors="replace")
        except OSError:
            continue
        found += [f"{path.name}: {line}" for line in text.splitlines()
                  if line.startswith(FAILED_VERDICT)]
    return found


def print_failure_evidence(log: str | None) -> None:
    """A failed or killed boot's failed verdicts, then its serial tails."""
    for line in failed_verdicts(log):
        print(line, flush=True)
    tail = serial_tail(log)
    if tail:
        print(tail, flush=True)


# How many jobs of one lane may run at once when only they are left to start.
DRAINED_LANE_WIDTH = 3


def next_job(pending: Sequence[str | None],
             running: Collection[str | None]) -> int | None:
    """The index in `pending` of the job a free worker starts, or None when
    it must wait for one to finish.  Both arguments hold one lane per job
    (None for a job in no lane), `pending` in start order.

    The first pending job whose lane has room starts.  A lane has room for
    one job while a job outside it is pending, since the pool is then full
    of other guests, and for DRAINED_LANE_WIDTH once only its own are."""
    in_flight = Counter(running)
    for n, lane in enumerate(pending):
        if lane is None:
            return n
        drained = all(other == lane for other in pending)
        if in_flight[lane] < (DRAINED_LANE_WIDTH if drained else 1):
            return n
    return None


def run_pool(jobs: list[BootJob], width: int, *,
             stop_on_failure: bool = False) -> list[BootResult]:
    """Run `jobs` with at most `width` in flight; results in job order.

    A chain is one job (its `run` is atomic), so a chain's stages cannot
    interleave with anything; independent jobs do overlap.  With
    `stop_on_failure`, the first nonzero rc stops *starting* new jobs; ones
    already running finish, and the rest are returned `skipped=True`.
    """
    if not jobs:
        return []
    print(f"[boot pool] {len(jobs)} boot(s), width {max(1, width)}", flush=True)
    results: list[BootResult | None] = [None] * len(jobs)
    pending = list(range(len(jobs)))  # in job order; guarded by `ready`
    running: list[str | None] = []    # the lane of each job in flight
    ready = threading.Condition()
    stop = threading.Event()

    def take() -> int | None:
        """The job to start (`next_job`), waiting while every pending one is
        behind a full lane; None once nothing is pending.  After a stop the
        pending jobs drain in order, for the worker to mark skipped."""
        with ready:
            while pending:
                n = 0 if stop.is_set() else next_job(
                    [jobs[i].lane for i in pending], running)
                if n is not None:
                    i = pending.pop(n)
                    running.append(jobs[i].lane)
                    return i
                ready.wait()
            return None

    def worker() -> None:
        while (i := take()) is not None:
            job = jobs[i]
            try:
                if stop.is_set():
                    results[i] = BootResult(job, None, 0.0, skipped=True)
                    continue
                rc, secs, timed_out = _run_one(job)
                results[i] = BootResult(job, rc, secs, timed_out=timed_out)
                if rc != 0 and stop_on_failure:
                    stop.set()
            finally:
                with ready:
                    running.remove(job.lane)
                    ready.notify_all()

    with ThreadPoolExecutor(max_workers=max(1, width)) as pool:
        for _ in range(max(1, width)):
            pool.submit(worker)

    out: list[BootResult] = []
    for i, job in enumerate(jobs):
        res = results[i]
        if res is None:  # never dequeued (workers all exited before stop)
            res = BootResult(job, None, 0.0, skipped=True)
        if res.skipped:
            print(f"[boot pool] NOT RUN {job.name} (an earlier boot failed)",
                  flush=True)
        elif res.timed_out:
            where = f" -- log: {job.log}" if job.log else ""
            print(f"[boot pool] TIMEOUT {job.name} after {res.secs:.1f}s{where}",
                  flush=True)
            print_failure_evidence(job.log)
        elif res.rc:
            where = f" -- log: {job.log}" if job.log else ""
            print(f"[boot pool] FAILED {job.name} (exit {res.rc}, "
                  f"{res.secs:.1f}s){where}", flush=True)
            print_failure_evidence(job.log)
        out.append(res)
    return out


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    if len(argv) != 1:
        print(f"usage: {argv[0]}", file=sys.stderr)
        return 2
    print(pool_width())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
