#!/usr/bin/env python3
"""Judge the scaling boots (tools/test_scaling_boot.sh) against the limits
stored in tools/scaling_ratchet.toml (docs/SMP_SCALE.md section 4.9).

    scaling_ratchet.py [--limits TOML] --host LSCPU LOG...

Each LOG is what tools/test_selfbuild_boot.sh printed for one boot of the
same `-j 16` build; the boot's CPU count is the number of its CPU rows. Four
figures are held, the first three of the 16-CPU boot:

- forwards per 1,000 system calls (selfbuild_check's polling is among them,
  so a slow build has more);
- CPU 0's share of all CPUs' busy time;
- the longest non-preemptible stretch on any CPU, as the lower edge of its
  duration bucket (it is at least that and under twice it);
- the speedup at each CPU count: the 1-CPU build's wall time, less what the
  host stole from it, over that boot's.

Of several boots at one CPU count the best is judged. A busy host only makes
a figure worse, so one within its limit passes on any boot, and one past it
fails only if a boot at that CPU count was quiet: it lost at most
STEAL_MAX_PERCENT of its CPU time to the host. Otherwise it is INCONCLUSIVE.
CPU 0's share is taken from quiet boots alone: a host that slows the other
CPUs lowers it.

Each boot has held its own stretches over 100 us to their budget
(stretch_budget.py). One whose output says `stretch INCONCLUSIVE:` was over it
on a busy host: unless another boot at that CPU count was within it, that is
INCONCLUSIVE here too.

LSCPU is the host's `lscpu -e=CPU,CORE,MAXMHZ`. The speedups are judged only
on a host with an equal full core for each CPU of the largest boot. Elsewhere
the larger boots run on slower cores or on threads that share one, which no
steal shows, so the speedups are printed and INCONCLUSIVE, met or missed.

Exit: 0 within every limit; 1 a figure past its limit, or a boot that did
not report; EXIT_INCONCLUSIVE when nothing failed and a figure could not be
judged, named after the reason on a `scaling INCONCLUSIVE:` line, which the
gate's summary lists. A last line `boots to repeat: <CPU counts>` names the boots that
could change a verdict.
"""

import argparse
import re
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

HEAD = r"^\[selfbuild\] counters "
WINDOW = re.compile(HEAD + r"FWDRATE (\d+) ms$", re.M)
TOTALS = re.compile(HEAD + r"calls (\d+) forwarded (\d+) per_mille \d+ cpu0_share ([\d.]+)%$", re.M)
CPU = re.compile(HEAD + r"(\d+) busy [\d.]+% forwards \d+ steal_ns (\d+) stretches \d+ over_budget \d+"
                 r"(?: top from_ns=(\d+) site=(\S+))?", re.M)
STRETCHES = re.compile(r"^stretch INCONCLUSIVE: .*? over [\d.]+%: (.+)$", re.M)
STEAL_MAX_PERCENT = 3.0
FULL_CORE_MIN = 0.9         # of the fastest core's top speed: a part's favoured cores differ by less
EXIT_INCONCLUSIVE = 4
LIMITS = Path(__file__).resolve().with_name("scaling_ratchet.toml")


@dataclass(frozen=True)
class Limits:
    cpus: int
    cpu0_share_percent: float
    forwards_per_1000_calls: float
    longest_stretch_ns: int
    speedup: dict[int, float]


def load_limits(path: Path) -> Limits:
    """The table at `path`; ValueError unless it has exactly Limits' keys."""
    table = tomllib.loads(path.read_text())
    want = set(Limits.__dataclass_fields__)
    if set(table) != want:
        raise ValueError(f"{path}: keys {sorted(table)}, not {sorted(want)}")
    table["speedup"] = {int(n): float(floor) for n, floor in table["speedup"].items()}
    return Limits(**table)


@dataclass(frozen=True)
class Boot:
    cpus: int
    ms: int
    cpu0_share: float
    forwards: float         # per 1,000 system calls
    longest_ns: int
    longest_at: str
    steal_percent: float    # of the window on every CPU
    stretches: str          # the stretch rates past their budget that went unjudged

    @property
    def quiet(self) -> bool:
        return self.steal_percent <= STEAL_MAX_PERCENT


def parse(text: str) -> Boot | None:
    """The boot whose output is `text`; None when it reported no window."""
    text = text.replace("\r", "")
    window, totals, rows = WINDOW.search(text), TOTALS.search(text), CPU.findall(text)
    if not (window and totals and rows) or int(window[1]) == 0 or int(totals[1]) == 0:
        return None
    ms = int(window[1])
    stretches = STRETCHES.search(text)
    longest, cpu, site = max((int(ns or 0), int(cpu), site) for cpu, _, ns, site in rows)
    return Boot(
        cpus=len(rows), ms=ms, cpu0_share=float(totals[3]),
        forwards=1000 * int(totals[2]) / int(totals[1]),
        longest_ns=longest, longest_at=f"CPU {cpu} {site}",
        steal_percent=100 * sum(int(steal) for _, steal, _, _ in rows) / (ms * 1e6 * len(rows)),
        stretches=stretches[1] if stretches else "")


def full_cores(text: str) -> int:
    """How many cores of the host whose `lscpu -e=CPU,CORE,MAXMHZ` is `text`
    are about as fast as its fastest. A host that reports no speeds has
    equal ones."""
    rows = [line.split() for line in text.splitlines()]
    if len(rows) < 2 or rows[0] != ["CPU", "CORE", "MAXMHZ"]:
        raise ValueError(f"not the output of lscpu -e=CPU,CORE,MAXMHZ: {text[:80]!r}")
    speed = {core: 0.0 if mhz == "-" else float(mhz) for _, core, mhz in rows[1:]}
    return sum(mhz >= FULL_CORE_MIN * max(speed.values()) for mhz in speed.values())


@dataclass
class Verdict:
    report: list[str] = field(default_factory=list)
    over: list[str] = field(default_factory=list)
    unjudged: list[str] = field(default_factory=list)
    unfit: list[str] = field(default_factory=list)      # what no boot on this host can settle
    missing: list[str] = field(default_factory=list)
    repeat: list[int] = field(default_factory=list)     # CPU counts of the boots worth repeating

    def hold(self, name: str, cpus: int, boots: list[Boot], figure: Callable[[Boot], float], limit: float, form: str,
             *, floor: bool = False, fit: bool = True, note: Callable[[Boot], str] = lambda _: "") -> None:
        """Hold the best `figure` of `boots`, all at one CPU count, to
        `limit`; past it with no quiet boot, it is the host's. Unless `fit`,
        it is only reported."""
        best = (max if floor else min)(boots, key=figure) if boots else None
        if best is not None:
            value = figure(best)
            line = (f"{name}: {value:{form}}{note(best)}, "
                    f"stored {'floor' if floor else 'ceiling'} {limit:{form}}")
            self.report.append(line)
            if not fit:
                self.unfit.append(line)
                return
            if value >= limit if floor else value <= limit:
                return
            if any(b.quiet for b in boots):
                self.over.append(line)
                self.again(cpus)
                return
            name = line
        self.again(cpus)
        self.unjudged.append(name)

    def again(self, cpus: int) -> None:
        self.repeat = sorted({*self.repeat, cpus})


def judge(boots: list[Boot | None], limits: Limits, cores: int) -> Verdict:
    """Hold `boots`, of a host with `cores` equal full cores, to `limits`."""
    v = Verdict()
    at: dict[int, list[Boot]] = {}
    for boot in boots:
        if boot is not None:
            at.setdefault(boot.cpus, []).append(boot)
    v.missing = [f"{n} CPUs" for n in sorted({1, limits.cpus, *limits.speedup}) if n not in at]
    if v.missing:
        return v
    top = at[limits.cpus]
    v.hold("forwards per 1,000 system calls", limits.cpus, top,
           lambda b: b.forwards, limits.forwards_per_1000_calls, ".1f")
    v.hold("CPU 0's share of all busy time, percent", limits.cpus, [b for b in top if b.quiet],
           lambda b: b.cpu0_share, limits.cpu0_share_percent, ".1f")
    v.hold("longest non-preemptible stretch, ns (its bucket's lower edge)", limits.cpus, top, lambda b: b.longest_ns,
           limits.longest_stretch_ns, "d", note=lambda b: f" on {b.longest_at}")
    alone_ms = min(b.ms * (1 - b.steal_percent / 100) for b in at[1])
    for n, floor in sorted(limits.speedup.items()):
        v.hold(f"speedup at {n} CPUs", n, at[n], lambda b: alone_ms / b.ms, floor, ".2f", floor=True,
               fit=cores >= limits.cpus)
    for n, tried in sorted(at.items()):
        if all(b.stretches for b in tried):
            v.again(n)
            v.unjudged.append(f"stretches over 100 us at {n} CPUs: {tried[-1].stretches}")
    return v


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limits", type=Path, default=LIMITS)
    ap.add_argument("--host", type=Path, required=True, metavar="LSCPU")
    ap.add_argument("logs", nargs="+", type=Path)
    args = ap.parse_args(argv)
    boots = [parse(p.read_text(errors="replace")) for p in args.logs]
    for b in filter(None, boots):
        print(f"boot: {b.cpus} CPUs, build {b.ms} ms, CPU 0 share {b.cpu0_share}%, forwards "
              f"{b.forwards:.1f} per 1,000 calls, longest stretch from {b.longest_ns} ns on "
              f"{b.longest_at}, steal {b.steal_percent:.2f}%")
    limits, cores = load_limits(args.limits), full_cores(args.host.read_text())
    v = judge(boots, limits, cores)
    for line in v.report:
        print(line)
    for name in v.missing:
        print(f"FAIL: no boot reported at {name}")
    for line in v.over:
        print(f"FAIL: {line}")
    if v.unjudged:
        print(f"scaling INCONCLUSIVE: every boot lost over {STEAL_MAX_PERCENT:g}% of its CPU time to the host for "
              + "; ".join(v.unjudged))
    if v.unfit:
        print(f"scaling INCONCLUSIVE: this host has {cores} equal full cores, fewer than the guest's "
              f"{limits.cpus}, for " + "; ".join(v.unfit))
    if v.repeat:
        print("boots to repeat: " + " ".join(map(str, v.repeat)))
    if v.over or v.missing:
        return 1
    return EXIT_INCONCLUSIVE if v.unjudged or v.unfit else 0


if __name__ == "__main__":
    sys.exit(main())
