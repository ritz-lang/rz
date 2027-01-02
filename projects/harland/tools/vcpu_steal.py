"""How much of a QEMU guest's vCPU time the host took, which under TCG the
guest cannot see (it counts only KVM's steal, arch/x86_64/steal.ritz).

QEMU names each vCPU's thread `CPU <n>/TCG` (or `/KVM`) when started with
`-name <guest>,debug-threads=on`, as boot_suite.sh starts it. The kernel's
schedstat for a thread gives the ns it ran and the ns it waited runnable for
a host CPU: the waited share of both is the host's steal from that vCPU.

A steal line, as suite_drivers.py measures it into a test's log and
suite_checks.py reads it back:

    beside <kind> steal <most>% over <secs> s: CPU 0/TCG <n>%, CPU 1/TCG <n>%

<most> is the steal of the busiest-hit vCPU thread: a guest's other threads
can wait on any one of them (lx's one vCPU waits on the BSP for each disk
call).

One gap in a guest thread's run has a line of its own, with the longest wait
of any one vCPU thread in a window about the gap:

    <row> steal <us> us of CPU 3/TCG, in the <ms> ms about its gap

<row> is how l4test names the gap: `ready beside a long call` or `alone after
the sibling left`.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

_VCPU = re.compile(r"CPU \d+/\w+")
# A vCPU thread that ran under this share of a window was halted most of it:
# what it waited for a host CPU is a few wake-ups, not the guest's.
BUSY_SHARE = 0.10
_LINE = re.compile(r"\[host\] beside (\w+) steal (\d+)% over .*")
_GAP = re.compile(r"\[host\] (.+) steal (\d+) us of .*")


@dataclass(frozen=True)
class Times:
    """One thread's schedstat: ns run, and ns waited runnable."""
    ran_ns: int
    waited_ns: int


def vcpu_times(pid: int, proc: Path = Path("/proc")) -> dict[str, Times]:
    """Process `pid`'s vCPU threads' times, by name; {} when it has none
    named, or is gone. A thread that ends while it is read is left out."""
    found = {}
    try:
        tasks = list((proc / str(pid) / "task").iterdir())
    except OSError:
        return {}
    for task in tasks:
        try:
            name = (task / "comm").read_text().strip()
            if _VCPU.fullmatch(name):
                ran, waited, _slices = (task / "schedstat").read_text().split()
                found[name] = Times(int(ran), int(waited))
        except (OSError, ValueError):
            continue
    return found


def steal(before: Mapping[str, Times], after: Mapping[str, Times], secs: float) -> dict[str, int]:
    """Each vCPU thread's steal between two samples `secs` apart, percent of
    its run and wait: only threads in both that ran BUSY_SHARE of it."""
    found = {}
    for name, end in after.items():
        start = before.get(name)
        if start is None:
            continue
        ran, waited = end.ran_ns - start.ran_ns, end.waited_ns - start.waited_ns
        if ran < BUSY_SHARE * secs * 1e9:
            continue
        found[name] = round(100 * waited / (ran + waited))
    return found


def steal_line(kind: str, steals: Mapping[str, int], secs: float) -> str:
    """The steal line of disk call `kind`'s window; `steals` is not empty."""
    each = ", ".join(f"{name} {pct}%" for name, pct in sorted(steals.items()))
    return f"beside {kind} steal {max(steals.values())}% over {secs:.1f} s: {each}"


def read_steal(log: Iterable[str]) -> dict[str, int]:
    """The steal by disk call kind of the host's steal lines in a test's log."""
    return {m[1]: int(m[2]) for m in map(_LINE.fullmatch, log) if m}


def most_waited(samples: Sequence[tuple[float, Mapping[str, Times]]], start: float,
                end: float) -> tuple[str, int] | None:
    """The vCPU thread that waited longest for a host CPU from `start` to
    `end`, and its us: between the first and the last of `samples` (host
    second, vcpu_times) in there. Waits of two threads are not added up: they
    overlap. None without two samples in there, or a thread in both."""
    inside = [times for at, times in samples if start <= at <= end]
    if len(inside) < 2:
        return None
    waited = {name: (last.waited_ns - inside[0][name].waited_ns) // 1000
              for name, last in inside[-1].items() if name in inside[0]}
    return max(waited.items(), key=lambda of: of[1]) if waited else None


def gap_line(row: str, steal_us: int, thread: str, window_ms: int) -> str:
    """The steal line of the gap l4test names `row`."""
    return f"{row} steal {steal_us} us of {thread}, in the {window_ms} ms about its gap"


def read_gaps(log: Iterable[str]) -> dict[str, int]:
    """The us by row of the host's gap lines in a test's log."""
    return {m[1]: int(m[2]) for m in map(_GAP.fullmatch, log) if m}
