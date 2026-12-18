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

A boot suite's tests (projects/harland/tools/boot_suite.sh) are
costed the same way in the table's `[tests]`, keyed `suite/test`:
`partition` deals them across a step's N shard boots, longest first onto the
least loaded, and a test missing from the table sorts as the longest too.

    python3 tools/boot_costs.py refresh LOG... [--out PATH]
                                                   # rewrite the table from gate logs
    python3 tools/boot_costs.py makespan [--width N]
                                                   # modelled boot wall, declared vs LPT
    python3 tools/boot_costs.py shard --index K --of N --tier T
                                                   # boot shard K's step ids (main.yml)

`refresh` takes the p50 of each boot's passing runs (`[<step>] END <time>
<secs>s rc=0`, the line ci_local prints for every step) and of each suite
test that did what it should (`  ok  <suite>/<test>  <verdict>  secs=<n>`,
boot_suite.py's line) across the logs given, keeps an existing entry that no
log ran, and drops a step main.yml or a test the suites no longer have.

`shard` deals the boots main.yml's `boots` job runs on GitHub into N
shards of near-equal seconds by the same table and `partition`, one runner
each, and prints shard K's step ids as the `boots` output its steps' `if:`
reads.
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
_HARLAND_TOOLS = Path(__file__).resolve().parents[2] / "harland" / "tools"

T = TypeVar("T")

# ci_local's END line for one step: `[<name>] END <iso time> <secs>s rc=<rc>`.
_END = re.compile(r"\[(Boot [^\]]*)\] END \S+ (\d+(?:\.\d+)?)s rc=(-?\d+)\s*$")
# boot_suite.py's line for a suite test that did what it should.
_TEST_OK = re.compile(r"^\s*ok\s+(\S+/\S+)\s+\S+\s+secs=(\d+(?:\.\d+)?)\s*$")


def load(path: Path = COSTS) -> dict[str, float]:
    """The table's `[boots]` entries: step name -> seconds."""
    with path.open("rb") as f:
        return {name: float(secs) for name, secs in tomllib.load(f)["boots"].items()}


def load_tests(path: Path = COSTS) -> dict[str, float]:
    """The table's `[tests]` entries: `suite/test` -> seconds."""
    with path.open("rb") as f:
        return {key: float(secs) for key, secs in tomllib.load(f).get("tests", {}).items()}


def cost_of(name: str, costs: dict[str, float]) -> float:
    """`name`'s seconds; the table's longest when it has no entry."""
    if name in costs:
        return costs[name]
    return max(costs.values(), default=0.0)


def longest_first(items: Sequence[T], costs: dict[str, float],
                  name: Callable[[T], str]) -> list[T]:
    """`items` by cost, longest first; ties keep their declared order."""
    return sorted(items, key=lambda it: -cost_of(name(it), costs))


def partition(items: Sequence[T], n: int, costs: dict[str, float],
              name: Callable[[T], str]) -> list[list[T]]:
    """`items` dealt into `n` bins by LPT: longest first, each onto the bin
    with the least cost so far (then the fewest items, then the first), so
    unmeasured items still spread.  Each bin keeps `items`' order."""
    bins: list[list[int]] = [[] for _ in range(max(1, n))]
    loads = [0.0] * len(bins)
    order = sorted(range(len(items)), key=lambda i: -cost_of(name(items[i]), costs))
    for i in order:
        b = min(range(len(bins)), key=lambda k: (loads[k], len(bins[k]), k))
        bins[b].append(i)
        loads[b] += cost_of(name(items[i]), costs)
    return [[items[i] for i in sorted(b)] for b in bins]


def shard_ids(steps: Iterable, tier: str, n: int, costs: dict[str, float],
              tier_skips: Callable[[object, str], bool]) -> list[list[str]]:
    """The `boots` job's step ids `tier` runs, `partition`ed into `n` GitHub
    shards.  A suite step ci_local runs as `[shard k/N]` boots is one boot
    on GitHub, so its local shards fold into their id, costing their sum."""
    secs: dict[str, float] = {}
    for s in steps:
        if s.shard_id and not tier_skips(s, tier):
            secs[s.shard_id] = secs.get(s.shard_id, 0.0) + cost_of(s.name, costs)
    return partition(list(secs), n, secs, lambda i: i)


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


def parse_test_runs(text: str) -> dict[str, list[float]]:
    """Each suite test's seconds in one gate log, the runs that did what
    they should only."""
    runs: dict[str, list[float]] = {}
    for line in text.splitlines():
        m = _TEST_OK.match(line)
        if m:
            runs.setdefault(m.group(1), []).append(float(m.group(2)))
    return runs


def p50_costs(logs: dict[str, str], keep: dict[str, float],
              parse: Callable[[str], dict[str, list[float]]] = parse_runs,
              digits: int = 0) -> dict[str, float]:
    """The p50 seconds of everything `parse` finds in the logs (name ->
    text), rounded to `digits` places, over `keep`'s entries for the rest."""
    runs: dict[str, list[float]] = {}
    for text in logs.values():
        for name, secs in parse(text).items():
            runs.setdefault(name, []).extend(secs)
    out = dict(keep)
    out.update({name: float(round(statistics.median(s), digits)) for name, s in runs.items()})
    return out


def render(costs: dict[str, float], sources: Sequence[str],
           tests: dict[str, float] | None = None) -> str:
    """The table's text: a header naming the logs, then one entry per boot
    and one per suite test."""
    head = [
        "# Seconds per boot step: the boot pool starts the longest first",
        "# (tools/boot_costs.py, AGAST #6642).  p50 of each step's passing runs",
        "# in these train gate logs:",
        *(f"#   {s}" for s in sources),
        "# Regenerate: python3 tools/boot_costs.py refresh <gate-logs>/train-*.log",
        "# tools/test_ci_local.py fails when a main.yml boot or a suite test",
        "# (projects/indium/suites/) has no entry here.",
        "",
        "[boots]",
    ]
    body = [f"{_toml_key(n)} = {int(s)}"
            for n, s in sorted(costs.items(), key=lambda kv: (-kv[1], kv[0]))]
    if tests:
        body += ["", "[tests]"] + [
            f"{_toml_key(k)} = {s:.3f}"
            for k, s in sorted(tests.items(), key=lambda kv: (-kv[1], kv[0]))]
    return "\n".join(head + body) + "\n"


def _toml_key(name: str) -> str:
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def suite_tests() -> set[str]:
    """Every `suite/test` the boot suites' manifests list."""
    sys.path.insert(0, str(_HARLAND_TOOLS))
    import boot_suite  # harland's splitter; imports this module

    return set(boot_suite.manifest_keys())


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
    sh = sub.add_parser("shard", help="the step ids of one boot shard, as a "
                        "GITHUB_OUTPUT line (main.yml's boots job)")
    sh.add_argument("--index", type=int, required=True, help="0-based")
    sh.add_argument("--of", type=int, required=True)
    sh.add_argument("--tier", required=True)
    args = p.parse_args(argv)

    if args.cmd == "shard":
        import ci_local  # here, not at the top: ci_local imports this module

        if args.tier not in ci_local.TIERS or not 0 <= args.index < args.of:
            p.error(f"no shard {args.index} of {args.of} in tier {args.tier!r}")
        mine = shard_ids(ci_local.load_steps(), args.tier, args.of, load(),
                         ci_local.tier_skips)[args.index]
        # Spaces around every id, so `contains(..., ' <id> ')` matches whole ids.
        print("boots= " + "".join(f"{i} " for i in mine))
        for i in mine:
            print(f"shard {args.index + 1}/{args.of}: {i}", file=sys.stderr)
        return 0

    if args.cmd == "refresh":
        keep = load(args.out) if args.out.is_file() else {}
        keep_tests = load_tests(args.out) if args.out.is_file() else {}
        logs = {str(log): log.read_text(errors="replace") for log in args.logs}
        boots = {n for group in _boot_groups() for n, _ in group}
        costs = {n: c for n, c in p50_costs(logs, keep).items() if n in boots}
        known = suite_tests()
        tests = {k: c for k, c in p50_costs(logs, keep_tests, parse_test_runs, 3).items()
                 if k in known}
        for n in sorted(boots - costs.keys()) + sorted(known - tests.keys()):
            print(f"no passing run of {n!r}: add its cost by hand", file=sys.stderr)
        args.out.write_text(render(costs, [log.name for log in args.logs], tests))
        print(f"{args.out}: {len(costs)} boot(s) and {len(tests)} suite test(s) "
              f"from {len(logs)} log(s)")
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
