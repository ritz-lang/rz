#!/usr/bin/env python3
"""Hold the kernel's non-preemptible stretches to their limit (SMP_SCALE.md 4.7).

A stretch is the time a CPU stays in the kernel without a switch point. Each
one over 100 us is counted per CPU and per site, and the self-build boot
prints what its build added:

    [selfbuild] counters calls 2223383 forwarded 78199 ...
    [selfbuild] counters CPUS
    [selfbuild] counters 0 busy 67.2% ... over_budget 2712 ...
    [selfbuild] counters OVER_BUDGET
    [selfbuild] counters 0 forward:258 1147 longest_ns 3596905

This check holds two rates, each per 1,000 of the build's system calls, to the
target's limits in stretch_budget.toml:

    calls   stretches held by a system call's own path or by kernel work: what
            a missing switch point shows as
    all     those and the ones an interrupt or a page fault held

They are apart because under a hypervisor an interrupt's stretch is mostly VM
exits (re-arming the timer), which follow the host's load. The limits are not
zero for the same reason: no switch point cuts an exit.

A busy host only adds stretches, so a boot within the limits passes on any
host. One over a limit fails if the host left it alone: it lost at most
scaling_ratchet.py's STEAL_MAX_PERCENT of its CPU time to other work.
Otherwise it is not judged, and one `stretch INCONCLUSIVE:` line gives the
numbers, which the gate's summary lists. Where no steal is counted it reads 0,
so the boot is judged.

A log without the counters fails: an unmeasured build is not under budget.

    stretch_budget.py SERIAL_LOG TARGET [--limits FILE]

Exit 0 at or under the limit, 1 over it or unmeasured, 2 for a target with no
limits, EXIT_INCONCLUSIVE over it on a busy host.
"""

from __future__ import annotations

import argparse
import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

import scaling_ratchet
from scaling_ratchet import EXIT_INCONCLUSIVE, STEAL_MAX_PERCENT

LIMITS = Path(__file__).with_name("stretch_budget.toml")
PREFIX = "[selfbuild] counters "
CALLS_RE = re.compile(r"calls (\d+) forwarded \d+ ")
CPU_RE = re.compile(r"(\d+) busy .*\bover_budget (\d+)\b")
SITE_RE = re.compile(r"(\d+) (\S+) (\d+) longest_ns (\d+)$")
WORST_SITES = 8


class Unmeasured(Exception):
    """The log does not hold the counters."""


@dataclass(frozen=True)
class Site:
    cpu: int
    name: str
    count: int
    longest_ns: int


@dataclass(frozen=True)
class Reading:
    calls: int
    over_budget: int
    sites: tuple[Site, ...]
    steal_percent: float    # of the build's time on every CPU
    quiet: bool             # the host left the boot alone

    def rates(self) -> dict[str, float]:
        """Stretches over budget per 1,000 system calls, by limit name."""
        held = sum(s.count for s in self.sites if not s.name.startswith("vector:"))
        return {"calls": held * 1000 / self.calls, "all": self.over_budget * 1000 / self.calls}


def read_log(text: str) -> Reading:
    """The counters a self-build boot printed on its serial console."""
    calls = None
    cpus: dict[int, int] = {}
    sites = []
    for line in text.replace("\r", "").split("\n"):
        _, found, row = line.partition(PREFIX)
        if not found:
            continue
        if m := CALLS_RE.match(row):
            calls = int(m[1])
        elif m := CPU_RE.match(row):
            cpus[int(m[1])] = int(m[2])
        elif m := SITE_RE.match(row):
            sites.append(Site(int(m[1]), m[2], int(m[3]), int(m[4])))
    if not calls:
        raise Unmeasured("no system calls counted")
    if not cpus:
        raise Unmeasured("no CPU printed its over_budget count")
    if sum(cpus.values()) != sum(s.count for s in sites):
        raise Unmeasured("the OVER_BUDGET rows do not add up to the CPUs' counts")
    boot = scaling_ratchet.parse(text)
    if boot is None:
        raise Unmeasured("no build time to take the steal from")
    sites.sort(key=lambda s: -s.count)
    return Reading(calls, sum(cpus.values()), tuple(sites), boot.steal_percent, boot.quiet)


def limits_of(limits: Path, target: str) -> dict[str, float] | None:
    """TARGET's most stretches over budget per 1,000 system calls, by limit name."""
    return tomllib.loads(limits.read_text()).get(target)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("log", type=Path)
    ap.add_argument("target")
    ap.add_argument("--limits", type=Path, default=LIMITS)
    args = ap.parse_args(argv)
    limits = limits_of(args.limits, args.target)
    if limits is None:
        print(f"FAIL: {args.limits.name} has no limits for {args.target}")
        return 2
    try:
        got = read_log(args.log.read_text(errors="replace"))
    except Unmeasured as why:
        print(f"FAIL: the stretch counters are missing: {why}")
        return 1
    print(f"stretches over 100 us: {got.over_budget} in {got.calls} calls, steal {got.steal_percent:.2f}%")
    past = []
    for name, rate in got.rates().items():
        line = f"{name}: {rate:.2f} per 1,000 (limit {limits[name]})"
        over = rate > limits[name]
        if over:
            past.append(line)
        if over and got.quiet:
            print(f"FAIL: {line}, steal {got.steal_percent:.2f}%")
        else:
            print(f"  {line}")
    if past:
        print("  the sites with the most (SMP_SCALE.md 4.7: give the longest path a switch point):")
        for s in got.sites[:WORST_SITES]:
            print(f"    cpu {s.cpu} {s.name}: {s.count}, longest {s.longest_ns // 1000} us")
    if past and not got.quiet:
        print(f"stretch INCONCLUSIVE: the boot lost {got.steal_percent:.2f}% of its CPU time to the host, "
              f"over {STEAL_MAX_PERCENT:g}%: " + "; ".join(past))
        return EXIT_INCONCLUSIVE
    return 1 if past else 0


if __name__ == "__main__":
    sys.exit(main())
