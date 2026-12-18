#!/usr/bin/env python3
"""boot_costs.py -- what each boot costs, and the wall each boot and gate job may take.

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
    python3 tools/boot_costs.py check LOG... [--table PATH]
                                                   # a recorded gate's wall budget
    python3 tools/boot_costs.py shard --index K --of N --tier T
                                                   # boot shard K's step ids (main.yml)

`refresh` takes the p50 of each boot's passing runs (`[<step>] END <time>
<secs>s rc=0`, the line ci_local prints for every step) and of each suite
test that did what it should (`  ok  <suite>/<test>  <verdict>  secs=<n>`,
boot_suite.py's line) across the logs given, keeps an existing entry that no
log ran, and drops a step main.yml or a test the suites no longer have.

Wall budgets.  Each boot's `ceiling` beside its cost, and each
gate job's in `[jobs]`, caps the seconds it may take, so a reverted speed-up
or a new slow boot shows the day it lands rather than when someone next
measures.  A wall is normalised the way the CPU budget is: divided by the
host's CPU factor (the `factor F fixed|measured` of the run's last `test
budget:` line, else the gate header's fixed CPU_FACTOR, else 1) and by its
budget scale (RZ_TEST_BUDGET_SCALE, the header's BUDGET_SCALE), so a slow or
loaded host does not trip it.  `refresh` sets each ceiling to the normalised
p90 of the logs' runs plus 20%, at least a minute over it.  ci_local checks
its own run after the timing table; `check` reads a recorded gate log the same way and exits
EXIT_WALL_BUDGET on a breach.  A breach is never a correctness failure: it
needs a ticket, and a ceiling moves only with one (tools_budget.toml's rule).

`shard` deals the boots main.yml's `boots` job runs on GitHub into N
shards of near-equal seconds by the same table and `partition`, one runner
each, and prints shard K's step ids as the `boots` output its steps' `if:`
reads.
"""

from __future__ import annotations

import argparse
import heapq
import math
import re
import statistics
import sys
import tomllib
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from datetime import datetime
from typing import TypeVar

COSTS = Path(__file__).resolve().with_name("boot_costs.toml")
_HARLAND_TOOLS = Path(__file__).resolve().parents[2] / "harland" / "tools"

T = TypeVar("T")

# ci_local's END line for one step: `[<name>] END <iso time> <secs>s rc=<rc>`.
# A shard's name ends in `[shard k/N]`, so the name runs to the last `] END`.
_END = re.compile(r"\[(Boot .*)\] END \S+ (\d+(?:\.\d+)?)s rc=(-?\d+)\s*$")
# boot_suite.py's line for a suite test that did what it should.
_TEST_OK = re.compile(r"^\s*ok\s+(\S+/\S+)\s+\S+\s+secs=(\d+(?:\.\d+)?)\s*$")


# A run whose only verdict is a wall breach exits this: apart from a failure
# (1), a setup error (3) and the CPU budget (6, check_test_budget.py).
EXIT_WALL_BUDGET = 7

# A ceiling is the normalised p90 plus this headroom, and at least
# MIN_HEADROOM_S over it: with ~75 items each at its own p90, 20% alone
# tripped 7-9 of 30 recorded train gates on noise in a short boot.
HEADROOM = 1.2
MIN_HEADROOM_S = 60.0

# ci_local's parallel runner, one line per job it ran.
_JOB_WALL = re.compile(r"^job wall: (\S+) (\d+(?:\.\d+)?)s$", re.M)
_SECTION = re.compile(r"^\[ci-local\] job section: (\S+)$")
_STAMP = re.compile(r"^\[[^\]]+\] (?:START|END) (\S+)")
# check_test_budget.py's figures: `factor 0.609 fixed` / `factor 0.512 measured`.
_FACTOR = re.compile(r"^test budget:.* factor (\d+(?:\.\d+)?) (fixed|measured)\b", re.M)
# run-gate.sh's header: `CPU_FACTOR=0.609 (host.env)`, `BUDGET_SCALE=1.5`.
_HEADER_FACTOR = re.compile(r"^CPU_FACTOR=(\d+(?:\.\d+)?)\b", re.M)
_HEADER_SCALE = re.compile(r"^BUDGET_SCALE=(\d+(?:\.\d+)?)\s*$", re.M)


def _table(path: Path | None) -> dict:
    with (path or COSTS).open("rb") as f:
        return tomllib.load(f)


def load(path: Path | None = None) -> dict[str, float]:
    """The table's `[boots]` entries: step name -> seconds."""
    return {name: float(e["cost"]) for name, e in _table(path)["boots"].items()}


def load_ceilings(path: Path | None = None) -> tuple[dict[str, float], dict[str, float]]:
    """The wall ceilings, normalised seconds: (gate job -> s, boot -> s).  A
    boot no gate log has run yet has a cost and no ceiling."""
    t = _table(path)
    jobs = {name: float(e["ceiling"]) for name, e in t.get("jobs", {}).items()}
    boots = {name: float(e["ceiling"]) for name, e in t["boots"].items()
             if "ceiling" in e}
    return jobs, boots


def load_tests(path: Path | None = None) -> dict[str, float]:
    """The table's `[tests]` entries: `suite/test` -> seconds."""
    return {key: float(secs) for key, secs in _table(path).get("tests", {}).items()}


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


def job_walls(text: str) -> dict[str, float]:
    """Each gate job's wall in one parallel gate log: its `job wall:` line,
    else (a log from before that line) its section's first START to last
    END."""
    walls = {job: float(secs) for job, secs in _JOB_WALL.findall(text)}
    spans: dict[str, list[float]] = {}
    job = None
    for line in text.splitlines():
        if m := _SECTION.match(line):
            job = m.group(1)
        elif line.startswith("concurrent jobs wall time:"):
            job = None
        elif job is not None and (m := _STAMP.match(line)):
            try:
                t = datetime.fromisoformat(m.group(1)).timestamp()
            except ValueError:
                continue
            spans.setdefault(job, []).append(t)
    for job, ts in spans.items():
        walls.setdefault(job, max(ts) - min(ts))
    return walls


def boot_walls(text: str) -> dict[str, float]:
    """Each boot's longest passing run in one gate log."""
    return {name: max(secs) for name, secs in parse_runs(text).items()}


def host_factor(text: str, fixed: float | None = None) -> tuple[float, str]:
    """The run's CPU factor and how it was had: the last `test budget:`
    line's, else `fixed` (RZ_CPU_FACTOR), else the header's, else 1."""
    if found := _FACTOR.findall(text):
        f, how = found[-1]
        return float(f), f"{float(f):.3f} {how}"
    if fixed is None and (m := _HEADER_FACTOR.search(text)):
        fixed = float(m.group(1))
    if fixed is not None:
        return fixed, f"{fixed:.3f} fixed"
    return 1.0, "1, uncalibrated"


def header_scale(text: str) -> float:
    """The gate header's BUDGET_SCALE, else 1."""
    m = _HEADER_SCALE.search(text)
    return float(m.group(1)) if m else 1.0


def wall_breaches(jobs: dict[str, float], boots: dict[str, float],
                  ceilings: tuple[dict[str, float], dict[str, float]],
                  factor: float, scale: float) -> list[str]:
    """One line per job and boot whose normalised wall is over its ceiling;
    a job or boot with no ceiling is not checked."""
    out = []
    for kind, walls, caps in (("job", jobs, ceilings[0]), ("boot", boots, ceilings[1])):
        for name, raw in walls.items():
            norm = raw / (factor * scale)
            if name in caps and norm > caps[name]:
                out.append(f"  [{kind}] {name}: {raw:.1f}s raw, {norm:.1f}s "
                           f"normalised > ceiling {caps[name]:.0f}s")
    return out


def wall_report(breaches: list[str], how: str, scale: float,
                table: Path | None = None) -> tuple[list[str], int]:
    """The `wall budget:` line, one line per breach, and the exit code."""
    head = (f"wall budget: {len(breaches)} breach(es), factor {how}, "
            f"scale {scale:g} ({(table or COSTS).name})")
    if not breaches:
        return [head], 0
    return [head + ":", *breaches], EXIT_WALL_BUDGET


def check_text(text: str, table: Path | None = None) -> tuple[list[str], int]:
    """A recorded gate log's wall budget, as ci_local printed it."""
    factor, how = host_factor(text)
    scale = header_scale(text)
    found = wall_breaches(job_walls(text), boot_walls(text),
                          load_ceilings(table), factor, scale)
    return wall_report(found, how, scale, table)


def _p90(vals: list[float]) -> float:
    """Nearest rank, as latency.sh's percentiles."""
    vals = sorted(vals)
    return vals[max(0, math.ceil(0.9 * len(vals)) - 1)]


def ceilings_from(logs: dict[str, str]) -> tuple[dict[str, float], dict[str, float]]:
    """(job ceilings, boot ceilings) from gate logs (path -> text): each
    wall over its log's factor x scale; the p90 + HEADROOM, at least
    MIN_HEADROOM_S over it, up to a second.  One gate copied under two
    names (`train-9-<sha>-1.log` and `train-9-<sha>-1@host.log`) counts
    once."""
    jobs: dict[str, list[float]] = {}
    boots: dict[str, list[float]] = {}
    seen: set[str] = set()
    for name, text in logs.items():
        gate = Path(name).name.removesuffix(".log").split("@")[0]
        if gate in seen:
            continue
        seen.add(gate)
        div = host_factor(text)[0] * header_scale(text)
        for into, walls in ((jobs, job_walls(text)), (boots, boot_walls(text))):
            for name, secs in walls.items():
                into.setdefault(name, []).append(secs / div)

    def cap(samples: dict[str, list[float]]) -> dict[str, float]:
        return {n: float(math.ceil(max(_p90(v) * HEADROOM, _p90(v) + MIN_HEADROOM_S)))
                for n, v in samples.items()}

    return cap(jobs), cap(boots)


def render(costs: dict[str, float], sources: Sequence[str],
           ceilings: tuple[dict[str, float], dict[str, float]] = ({}, {}),
           tests: dict[str, float] | None = None) -> str:
    """The table's text: a header naming the logs, each gate job's ceiling,
    then one entry per boot and one per suite test."""
    jobs, boot_caps = ceilings
    head = [
        "# Seconds per boot step: the boot pool starts the longest first",
        "# (tools/boot_costs.py, AGAST #6642).  `cost` is the p50 of each",
        "# step's passing runs; `ceiling`, and each gate job's in [jobs], the",
        "# wall budget: the normalised p90 + 20% (at least 60 s), in seconds",
        "# over the run's CPU factor and budget scale.  From these train gate",
        "# logs:",
        *(f"#   {s}" for s in sources),
        "# Regenerate: python3 tools/boot_costs.py refresh <gate-logs>/train-*.log",
        "# tools/test_ci_local.py fails when a main.yml boot or a suite test",
        "# (projects/indium/suites/) has no entry here.",
        "# A ceiling moves only with a ticket that says why, as tools_budget.toml's.",
        "",
        "[jobs]",
        *(f"{_toml_key(n)} = {{ ceiling = {int(c)} }}" for n, c in sorted(jobs.items())),
        "",
        "[boots]",
    ]

    def entry(n: str, s: float) -> str:
        cap = f", ceiling = {int(boot_caps[n])}" if n in boot_caps else ""
        return f"{_toml_key(n)} = {{ cost = {int(s)}{cap} }}"

    body = [entry(n, s)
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
    c = sub.add_parser("check", help="a recorded gate log's wall budget")
    c.add_argument("logs", nargs="+", type=Path)
    c.add_argument("--table", type=Path, default=None)
    sh = sub.add_parser("shard", help="the step ids of one boot shard, as a "
                        "GITHUB_OUTPUT line (main.yml's boots job)")
    sh.add_argument("--index", type=int, required=True, help="0-based")
    sh.add_argument("--of", type=int, required=True)
    sh.add_argument("--tier", required=True)
    args = p.parse_args(argv)

    if args.cmd == "check":
        worst = 0
        for log in args.logs:
            lines, rc = check_text(log.read_text(errors="replace"), args.table)
            worst = max(worst, rc)
            if len(args.logs) > 1:
                lines[0] = f"{log.name}: {lines[0]}"
            print("\n".join(lines))
        return worst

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
        import ci_local  # here, not at the top: ci_local imports this module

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
        old_jobs, old_boots = load_ceilings(args.out) if args.out.is_file() else ({}, {})
        new_jobs, new_boots = ceilings_from(logs)
        jobs = {n: c for n, c in {**old_jobs, **new_jobs}.items() if n in ci_local.GATE_JOBS}
        caps = {n: c for n, c in {**old_boots, **new_boots}.items() if n in costs}
        for n in sorted(set(ci_local.GATE_JOBS) - jobs.keys()):
            print(f"no run of job {n!r}: add its ceiling by hand", file=sys.stderr)
        args.out.write_text(render(costs, [log.name for log in args.logs], (jobs, caps), tests))
        print(f"{args.out}: {len(costs)} boot(s), {len(tests)} suite test(s), "
              f"{len(caps)} boot and {len(jobs)} job ceiling(s) from {len(logs)} log(s)")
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
