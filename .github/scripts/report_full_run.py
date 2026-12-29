#!/usr/bin/env python3
"""File a red scheduled full run on main as an AGAST task (AGAST #7359).

    report_full_run.py [--file]

A train gate sweeps only the packages its cars reach
(projects/ritz/tools/gate_scope.py), so a break it did not look for can
land.  main.yml's scheduled run sweeps every package and runs every
compiler step on main; when one of its gate jobs fails, its
full-run-report job runs this.  NEEDS is the job's `toJSON(needs)`,
GITHUB_SHA the commit and RUN_URL the run.

The dedup key is the set of red jobs, so a run red the same way as the last
one updates that task instead of filing another.  Filing is
report_builder_failure.file_task's: AGAST_TOKEN (a CI secret) or a printed
task.  It exits 0 on any input: the red run is the verdict, and a reporting
failure must not hide it.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from report_builder_failure import file_task, task_text

# A need's results that mean the job did not pass.
RED = ("failure", "cancelled")


def red_jobs(needs: dict) -> list[str]:
    """The jobs in a `toJSON(needs)` object whose result is red, sorted."""
    return sorted(j for j, v in needs.items() if (v or {}).get("result") in RED)


def report(needs: dict, sha: str, run_url: str) -> dict:
    """The task to file for a red full run (report_builder_failure's shape)."""
    jobs = red_jobs(needs) or ["(no job reported red)"]
    dedup = "full-run:main:" + ",".join(jobs)
    body = "\n".join([
        f"Commit: {sha}",
        f"Run: {run_url}",
        f"Red jobs: {', '.join(jobs)}",
        f"Dedup: {dedup}",
        "",
        ("The scheduled full run on main (main.yml `schedule:`: every package "
         "swept, every compiler step) failed. A train gate tests only the "
         "packages its cars reach (projects/ritz/tools/gate_scope.py), so this "
         "may be a break a train did not look for: find the car that landed "
         "it, and if gate_scope.py missed a reader, fix the rule with a test."),
    ])
    return {
        "title": f"[ci] scheduled full run on main is red: {', '.join(jobs)}",
        "labels": ["full-run"],
        "dedup": dedup,
        "epic": None,
        "body": body,
    }


def main(argv: list[str]) -> int:
    try:
        needs = json.loads(os.environ.get("NEEDS") or "{}")
    except ValueError:
        needs = {}
    task = report(needs, os.environ.get("GITHUB_SHA", "?"), os.environ.get("RUN_URL", "?"))
    print(task_text(task))
    if "--file" not in argv[1:]:
        print("note: --file was not given, so this was printed, not filed.")
        return 0
    result = file_task(task, token=os.environ.get("AGAST_TOKEN"))
    if result["action"] in ("printed", "error"):
        print(f"note: not filed ({result.get('reason')}); printed above.")
    else:
        print(f"filed: {result['action']} AGAST task {result['id']}: {task['title']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
