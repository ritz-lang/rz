#!/usr/bin/env python3
"""boot_costs.py -- what each boot costs, so the pool starts the longest first.

ci_local's boot pool (tools/boot_pool.py) starts its jobs in the order it is
given.  With W workers the pool's wall is roughly the start of its last long
boot plus that boot's length, so a 600 s boot declared near the end of
main.yml adds most of its length to the gate.  Longest-processing-time-first
(LPT) is the textbook bound for that makespan: ci_local sorts each pooled
group by the seconds in `boot_costs.toml`.

A boot missing from the table sorts as the table's longest: an unknown boot
is assumed long, so a new one cannot hide at the back of the pool.  A boot
chain is one step (one `BootJob`), so sorting steps never reorders a chain's
stages.

    python3 tools/boot_costs.py refresh LOG... [--out PATH]
                                                   # rewrite the table from gate logs
    python3 tools/boot_costs.py makespan [--width N]
                                                   # modelled boot wall, declared vs LPT

`refresh` takes the p50 of each boot's passing runs (`[<step>] END <time>
<secs>s rc=0`, the line ci_local prints for every step) across the logs given,
keeps an existing entry that no log ran, and drops a step main.yml no longer
has.
"""

from __future__ import annotations

import argparse
import heapq
import re
import statistics
import sys
import tomllib
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import TypeVar

COSTS = Path(__file__).resolve().with_name("boot_costs.toml")

T = TypeVar("T")

# ci_local's END line for one step: `[<name>] END <iso time> <secs>s rc=<rc>`.
_END = re.compile(r"\[(Boot [^\]]*)\] END \S+ (\d+(?:\.\d+)?)s rc=(-?\d+)\s*$")


def load(path: Path = COSTS) -> dict[str, float]:
    """The table's `[boots]` entries: step name -> seconds."""
    with path.open("rb") as f:
        return {name: float(secs) for name, secs in tomllib.load(f)["boots"].items()}


def cost_of(name: str, costs: dict[str, float]) -> float:
    """`name`'s seconds; the table's longest when it has no entry."""
    if name in costs:
        return costs[name]
    return max(costs.values(), default=0.0)


def longest_first(items: Sequence[T], costs: dict[str, float],
                  name: Callable[[T], str]) -> list[T]:
    """`items` by cost, longest first; ties keep their declared order."""
    return sorted(items, key=lambda it: -cost_of(name(it), costs))


def makespan(jobs: Iterable[tuple[float, str | None]], width: int) -> float:
    """The wall of `jobs` ((seconds, lane) in start order) on `width` workers,
    as boot_pool.run_pool schedules them: a free worker takes the first
    pending job whose lane has nothing in flight."""
    pending = list(jobs)
    running: list[tuple[float, int, str | None]] = []  # (end, tiebreak, lane)
    now, seq, width = 0.0, 0, max(1, width)
    while pending or running:
        while len(running) < width:
            busy = {lane for _, _, lane in running if lane is not None}
            pick = next((k for k, (_, lane) in enumerate(pending)
                         if lane is None or lane not in busy), None)
            if pick is None:
                break
            secs, lane = pending.pop(pick)
            heapq.heappush(running, (now + secs, seq, lane))
            seq += 1
        now, _, _ = heapq.heappop(running)
    return now


def parse_runs(text: str) -> dict[str, list[float]]:
    """Each boot's seconds in one gate log, passing runs only."""
    runs: dict[str, list[float]] = {}
    for line in text.splitlines():
        m = _END.search(line)
        if m and m.group(3) == "0":
            runs.setdefault(m.group(1), []).append(float(m.group(2)))
    return runs


def p50_costs(logs: dict[str, str], keep: dict[str, float]) -> dict[str, float]:
    """The p50 seconds of every boot the logs ran (name -> text), rounded to
    a whole second, over `keep`'s entries for the boots they did not."""
    runs: dict[str, list[float]] = {}
    for text in logs.values():
        for name, secs in parse_runs(text).items():
            runs.setdefault(name, []).extend(secs)
    out = dict(keep)
    out.update({name: float(round(statistics.median(s))) for name, s in runs.items()})
    return out


def render(costs: dict[str, float], sources: Sequence[str]) -> str:
    """The table's text: a header naming the logs, then one entry per boot."""
    head = [
        "# Seconds per boot step: the boot pool starts the longest first",
        "# (tools/boot_costs.py, AGAST #6642).  p50 of each step's passing runs",
        "# in these train gate logs:",
        *(f"#   {s}" for s in sources),
        "# Regenerate: python3 tools/boot_costs.py refresh <gate-logs>/train-*.log",
        "# tools/test_ci_local.py fails when a main.yml boot has no entry here.",
        "",
        "[boots]",
    ]
    body = [f"{_toml_key(n)} = {int(s)}"
            for n, s in sorted(costs.items(), key=lambda kv: (-kv[1], kv[0]))]
    return "\n".join(head + body) + "\n"


def _toml_key(name: str) -> str:
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _boot_groups():
    """main.yml's pooled boot groups, each [(name, lane)] in declared order."""
    import ci_local  # here, not at the top: ci_local imports this module

    groups: list[list[tuple[str, str | None]]] = []
    for job in ci_local.jobs_in(steps := ci_local.load_steps()):
        current: list[tuple[str, str | None]] = []
        for s in (x for x in steps if x.job == job):
            if ci_local.is_boot_step(s.name):
                current.append((s.name, ci_local.boot_lane(s)))
            elif current:
                groups.append(current)
                current = []
        if current:
            groups.append(current)
    return groups


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("refresh", help="rewrite boot_costs.toml from gate logs")
    r.add_argument("logs", nargs="+", type=Path)
    r.add_argument("--out", type=Path, default=COSTS)
    m = sub.add_parser("makespan", help="modelled boot wall, declared vs LPT")
    m.add_argument("--width", type=int, default=6)
    args = p.parse_args(argv)

    if args.cmd == "refresh":
        keep = load(args.out) if args.out.is_file() else {}
        logs = {str(log): log.read_text(errors="replace") for log in args.logs}
        boots = {n for group in _boot_groups() for n, _ in group}
        costs = {n: c for n, c in p50_costs(logs, keep).items() if n in boots}
        for n in sorted(boots - costs.keys()):
            print(f"no passing run of {n!r}: add its cost by hand", file=sys.stderr)
        args.out.write_text(render(costs, [log.name for log in args.logs]))
        print(f"{args.out}: {len(costs)} boot(s) from {len(logs)} log(s)")
        return 0

    costs = load()
    for group in _boot_groups():
        declared = [(cost_of(n, costs), lane) for n, lane in group]
        lpt = [(cost_of(n, costs), lane)
               for n, lane in longest_first(group, costs, lambda g: g[0])]
        print(f"{len(group)} boot(s), width {args.width}: "
              f"declared {makespan(declared, args.width):.0f} s, "
              f"longest first {makespan(lpt, args.width):.0f} s "
              f"(sum {sum(c for c, _ in declared):.0f} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
