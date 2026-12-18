#!/usr/bin/env python3
"""shard_plan.py -- split one gate's ci-local jobs into balanced shards.

A train gate's ci-local jobs are independent once their `needs:` have run
(each gets its own checkout under --parallel), so the jobs can be spread
over several hosts (AGAST #5644).  This module writes the plan: which jobs
run where, balanced by what each job has cost on recent train gates.
`ci_local.py --shard-plan N` prints it; running it is a separate step.

Job costs live in `job_costs.toml` (`[jobs]`, name -> seconds): the p50
wall time of each job's passing runs in train gate logs, from the job's
first step START to its last step END in the log's job section.  A job
missing from the table costs as much as the table's longest, so a new job
is never assumed cheap.

The partition is longest-processing-time-first (LPT): jobs by cost, longest
first, each onto the shard with the least load so far.  Ties break by the
job's position in the run order and by the shard's index, so the same
inputs always give the same plan.  A job is never split: a boot step and
the rest of its job stay on one host.

The manifest (JSON, `FORMAT` = 1):

    {
      "format": 1,
      "sha": "<commit under test>",
      "diff_base": "<--diff-base REV, or null>",
      "tier": "<--tier>",
      "jobs": ["<job>", ...],          # a single-host run's order
      "needs": {"<job>": ["<job>", ...], ...},
      "shards": [
        {"jobs": ["<job>", ...],       # run order: the single-host order
         "seconds": <int>,             # predicted: the sum of its job costs
         "needs": ["<job>", ...]},     # jobs it waits for on another shard
        ...
      ]
    }

Each job is in exactly one shard, and the shards' jobs together are `jobs`.
`needs` maps each job to the selected jobs it needs; a shard's own `needs`
lists those that sit in another shard, whose output (the toolchain
hand-off) it must receive before its jobs start.  At most N shards: never
an empty one.  N=1 is one shard holding `jobs` in order.

    python3 tools/shard_plan.py refresh LOG... [--out PATH]
                                   # rewrite job_costs.toml from gate logs
"""

from __future__ import annotations

import argparse
import re
import statistics
import sys
import tomllib
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

COSTS = Path(__file__).resolve().with_name("job_costs.toml")
FORMAT = 1

_SECTION = re.compile(r"^\[ci-local\] job section: (\S+)\s*$")
_SECTIONS_END = re.compile(r"^concurrent jobs wall time: ")
_START = re.compile(r"^\[.+\] START (\S+)\s*$")
_END = re.compile(r"^\[.+\] END (\S+) \d+(?:\.\d+)?s rc=(-?\d+)\s*$")
# A step's exits that ran it in full: 0, and ci_local.EXIT_BUDGET (correct,
# only over its CPU budget).
PASSING_RCS = (0, 6)


def load(path: Path = COSTS) -> dict[str, float]:
    """The table's `[jobs]` entries: job name -> seconds."""
    with path.open("rb") as f:
        return {name: float(secs) for name, secs in tomllib.load(f)["jobs"].items()}


def cost_of(job: str, costs: dict[str, float]) -> float:
    """`job`'s seconds; the table's longest when it has no entry."""
    if job in costs:
        return costs[job]
    return max(costs.values(), default=0.0)


def partition(jobs: Sequence[str], costs: dict[str, float],
              shards: int) -> list[list[str]]:
    """`jobs` (in run order) as at most `shards` non-empty sets, by LPT.

    Each set keeps the run order of `jobs`."""
    if shards < 1:
        raise ValueError(f"shards must be at least 1, got {shards}")
    position = {job: i for i, job in enumerate(jobs)}
    width = min(shards, len(jobs))
    loads = [0.0] * width
    members: list[list[str]] = [[] for _ in range(width)]
    for job in sorted(jobs, key=lambda j: (-cost_of(j, costs), position[j])):
        target = min(range(width), key=lambda k: (loads[k], k))
        loads[target] += cost_of(job, costs)
        members[target].append(job)
    return [sorted(m, key=position.__getitem__) for m in members]


def manifest(jobs: Sequence[str], needs: dict[str, list[str]],
             costs: dict[str, float], shards: int, *, sha: str,
             diff_base: str | None, tier: str) -> dict:
    """The shard manifest (the module docstring's format) for `jobs`."""
    selected = set(jobs)
    job_needs = {j: [n for n in needs.get(j, []) if n in selected] for j in jobs}
    out = []
    for members in partition(jobs, costs, shards):
        own = set(members)
        external = [n for n in jobs
                    if n not in own and any(n in job_needs[j] for j in members)]
        out.append({
            "jobs": members,
            "seconds": int(round(sum(cost_of(j, costs) for j in members))),
            "needs": external,
        })
    return {
        "format": FORMAT,
        "sha": sha,
        "diff_base": diff_base,
        "tier": tier,
        "jobs": list(jobs),
        "needs": job_needs,
        "shards": out,
    }


# --------------------------------------------------------------------------
# job_costs.toml from gate logs
# --------------------------------------------------------------------------

def parse_runs(text: str) -> dict[str, float]:
    """Each passing job's wall seconds in one gate log's job sections.

    A job passed when its section has at least one step END and every END
    exited one of PASSING_RCS; its wall is its last END less its first START."""
    sections: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in text.splitlines():
        m = _SECTION.match(line)
        if m:
            current = sections.setdefault(m.group(1), [])
        elif _SECTIONS_END.match(line):
            current = None
        elif current is not None:
            current.append(line)
    runs: dict[str, float] = {}
    for job, lines in sections.items():
        starts = [datetime.fromisoformat(m.group(1))
                  for m in map(_START.match, lines) if m]
        ends = [m for m in map(_END.match, lines) if m]
        if not starts or not ends or any(int(m.group(2)) not in PASSING_RCS for m in ends):
            continue
        last = max(datetime.fromisoformat(m.group(1)) for m in ends)
        runs[job] = (last - min(starts)).total_seconds()
    return runs


def p50_costs(logs: dict[str, str], keep: dict[str, float]) -> dict[str, float]:
    """The p50 seconds of every job the logs (name -> text) passed, rounded
    to a whole second, over `keep`'s entries for the jobs they did not."""
    runs: dict[str, list[float]] = {}
    for text in logs.values():
        for job, secs in parse_runs(text).items():
            runs.setdefault(job, []).append(secs)
    out = dict(keep)
    out.update({job: float(round(statistics.median(s))) for job, s in runs.items()})
    return out


def render(costs: dict[str, float], sources: Sequence[str]) -> str:
    """The table's text: a header naming the logs, then one entry per job."""
    head = [
        "# Seconds per ci-local job: the gate's shard plan balances by these",
        "# (tools/shard_plan.py).  p50 wall of each job's passing",
        "# runs (first START to last END of its job section) in these train",
        "# gate logs:",
        *(f"#   {s}" for s in sources),
        "# Regenerate: python3 tools/shard_plan.py refresh <gate-logs>/train-*.log",
        "",
        "[jobs]",
    ]
    body = [f'"{n}" = {int(s)}'
            for n, s in sorted(costs.items(), key=lambda kv: (-kv[1], kv[0]))]
    return "\n".join(head + body) + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("refresh", help="rewrite the cost table from gate logs")
    r.add_argument("logs", nargs="+", type=Path)
    r.add_argument("--out", type=Path, default=COSTS)
    args = p.parse_args(argv)

    keep = load(args.out) if args.out.is_file() else {}
    logs = {log.name: log.read_text(errors="replace") for log in args.logs}
    used = [name for name, text in logs.items() if parse_runs(text)]
    if not used:
        print("no passing job sections in the logs given", file=sys.stderr)
        return 1
    args.out.write_text(render(p50_costs(logs, keep), used))
    print(f"{args.out}: {len(used)} log(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
