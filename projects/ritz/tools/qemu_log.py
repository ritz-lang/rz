"""qemu_log.py -- the QEMU guests a gate ran, counted and timed.

A boot step is not a boot: a script starts one guest or several, and
ci_local.py sees only the step's wall.  Every launcher goes through the shim
in projects/harland/tools/qemu_epoll/, which, when $RZ_QEMU_LOG names a
file, appends two tab-separated lines for each guest:

    start <t0> <pid> <step>     before it execs QEMU ($RZ_QEMU_STEP)
    end   <t0> <pid> <t1>       once QEMU is gone, however it went

ci_local.py appends the third kind when a step returns:

    done  <t> <step>

Times are CLOCK_MONOTONIC seconds, one clock for the whole host.  The `end`
line is written by a process beside QEMU; a boot whose QEMU runs in a
container of its own can take that process down with it, and such a guest is
taken to have run until its step was done.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

LOG_ENV = "RZ_QEMU_LOG"
STEP_ENV = "RZ_QEMU_STEP"


@dataclass(frozen=True)
class Guest:
    step: str  # `[<job>] <step name>`
    start: float
    end: float | None  # None: neither the guest nor its step logged an end


def step_done(log: Path, step: str) -> None:
    """Log that `step` returned."""
    with open(log, "a") as f:
        f.write(f"done\t{time.monotonic()}\t{step}\n")


def read(log: Path) -> list[Guest]:
    """The guests in `log`, in the order they started."""
    try:
        rows = [line.split("\t") for line in log.read_text().splitlines()]
    except FileNotFoundError:
        return []
    ends = {(t0, pid): float(t1) for kind, t0, pid, t1 in
            (r for r in rows if r[0] == "end")}
    done = [(step, float(t)) for _, t, step in (r for r in rows if r[0] == "done")]
    guests = []
    for _, t0, pid, step in (r for r in rows if r[0] == "start"):
        start = float(t0)
        end = ends.get((t0, pid))
        if end is None:
            end = min((t for s, t in done if s == step and t >= start), default=None)
        guests.append(Guest(step, start, end))
    return sorted(guests, key=lambda g: g.start)


def _seconds(guests: list[Guest]) -> float:
    return sum(g.end - g.start for g in guests if g.end is not None)


def _starts(n: int) -> str:
    return f"{n} start" if n == 1 else f"{n} starts"


def step_notes(guests: list[Guest]) -> dict[str, str]:
    """{step name: `qemu: N starts, S s`} for each step that started one."""
    by_step: dict[str, list[Guest]] = {}
    for g in guests:
        by_step.setdefault(g.step.split("] ", 1)[-1], []).append(g)
    return {step: f"qemu: {_starts(len(gs))}, {_seconds(gs):.1f} s"
            for step, gs in by_step.items()}


def boot_wall(guests: list[Guest]) -> float:
    """The seconds some job was in its boot stage: each job's stage runs from
    its first guest's start to its last one's end, and where two jobs' stages
    overlap the time counts once."""
    spans: dict[str, tuple[float, float]] = {}
    for g in guests:
        job = g.step.split("] ", 1)[0]
        end = g.start if g.end is None else g.end
        lo, hi = spans.get(job, (g.start, end))
        spans[job] = (min(lo, g.start), max(hi, end))
    wall, covered = 0.0, float("-inf")
    for lo, hi in sorted(spans.values()):
        wall += max(0.0, hi - max(lo, covered))
        covered = max(covered, hi)
    return wall


def summary(guests: list[Guest]) -> str:
    """The gate's one `boot stage:` line."""
    line = (f"boot stage: {len(guests)} QEMU start{'' if len(guests) == 1 else 's'}, "
            f"{_seconds(guests):.1f} QEMU-seconds, {boot_wall(guests):.1f} s wall")
    lost = sum(g.end is None for g in guests)
    if lost:
        line += f" ({lost} with no end logged, its seconds left out)"
    return line
