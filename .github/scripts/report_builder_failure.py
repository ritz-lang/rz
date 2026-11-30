#!/usr/bin/env python3
"""Print a ready-to-file AGAST task for a failed builder-matrix run (AGAST #5194).

    report_builder_failure.py <summary.json> <package-path> [<exit-code> [<run-log>]]

deckard, rythoz and z8 are built and tested by the builder matrix after each
merge, non-blocking (main.yml's builder-matrix job is continue-on-error): a
broken skeleton package must not gate a merge or turn main red while its
epic is filling it in. Instead a failure prints this summary, tagged with
the package's epic (builder_matrix.MATRIX_EPICS).

The dedup key is the package plus its first failing test, so a filing step
updates one task per (package, failure) instead of filing a duplicate on
every push. Filing needs an AGAST token CI does not have yet, so this prints
the task (title, labels, body) and says it was not filed; the token is a
follow-up card. It exits 0 on any input: the failing run is the step's
verdict, and a reporting failure must not hide it.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOLS_DIR = REPO_ROOT / "projects" / "ritz" / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
import builder_matrix  # noqa: E402


#: The builder's failed-files line: "Σ ✗ N of M files FAILED: test/a.ritz
#: (2 failed), ... | ...". One line per run; the first file is the dedup.
_FAILED = re.compile(r"Σ ✗ \d+ of \d+ files FAILED: (.*?) \|")


def first_failed_in_log(text: str) -> str | None:
    """The first file in a captured run log's Σ ✗ line, or None."""
    m = _FAILED.search(text)
    if not m:
        return None
    first = m.group(1).split(",")[0].split(" (")[0].strip()
    return first or None


def package_id(package_path: str) -> str:
    """The matrix package id: the path under projects/, as builder_matrix
    names it ("projects/deckard" -> "deckard")."""
    return package_path.strip("/").removeprefix("projects/")


def first_failure(summary: dict, log_path: str | Path | None = None) -> str:
    """What failed first, as the dedup key's second half: the build, a named
    test file (from the summary or the captured log), test.sh, or the run."""
    test = summary.get("test") or {}
    if (summary.get("build") or {}).get("exit", 0) != 0:
        return "build"
    if test.get("skipped"):
        reason = test.get("reason") or ""
        return "build" if reason == "build failed" else (reason or "run")
    if test.get("failed", 0) > 0:
        name = test.get("first_failed")
        if not name and log_path:
            try:
                name = first_failed_in_log(
                    Path(log_path).read_text(encoding="utf-8", errors="replace"))
            except OSError:
                name = None
        return name or f"{test['failed']} test(s)"
    if test.get("unparsed"):
        return "unparsed test log"
    if test.get("test_sh") == "fail":
        return "test.sh"
    return "run"


def report(summary: dict, package_path: str, log_path=None) -> dict:
    """The task to file: a title, labels, the dedup key and a body."""
    pkg = summary.get("package") or package_id(package_path)
    failure = first_failure(summary, log_path)
    epic = builder_matrix.MATRIX_EPICS.get(pkg)
    labels = ["builder-matrix"]
    epic_line = "unknown package: no epic in builder_matrix.MATRIX_EPICS"
    if epic is not None:
        labels.append(f"AGAST #{epic}")
        epic_line = f"AGAST #{epic}"
    dedup = f"builder-matrix:{pkg}:{failure}"
    body = "\n".join([
        f"Package: projects/{pkg}",
        f"Epic: {epic_line}",
        f"First failure: {failure}",
        f"Dedup: {dedup}",
        "",
        f"The builder matrix (non-blocking) built and tested {pkg} after a "
        "merge to main and it failed.",
        "Fix the failure; a filing step updates the task with this dedup key "
        "instead of filing a duplicate.",
        "",
        "Summary: " + json.dumps(summary, sort_keys=True),
    ])
    return {
        "title": f"builder matrix: {pkg}: {failure}",
        "labels": labels,
        "dedup": dedup,
        "body": body,
    }


def report_text(summary: dict, package_path: str, log_path=None) -> str:
    """The printed, ready-to-file summary of report()."""
    task = report(summary, package_path, log_path)
    return "\n".join([
        f"Title: {task['title']}",
        f"Labels: {', '.join(task['labels'])}",
        f"Dedup: {task['dedup']}",
        "",
        task["body"],
        "",
    ])


def main(argv: list[str]) -> int:
    if len(argv) not in (3, 4, 5):
        print("usage: report_builder_failure.py <summary.json> <package-path> "
              "[<exit-code> [<run-log>]]", file=sys.stderr)
        return 2
    summary_path, package_path = argv[1], argv[2]
    rc = int(argv[3]) if len(argv) >= 4 and argv[3].lstrip("-").isdigit() else 0
    log_path = argv[4] if len(argv) == 5 else None
    try:
        summary = json.loads(Path(summary_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"report_builder_failure: cannot read {summary_path}: {e}",
              file=sys.stderr)
        summary = {"package": None, "ok": False,
                   "build": {"exit": rc},
                   "test": {"skipped": True, "reason": "no summary"}}
    print(report_text(summary, package_path, log_path))
    print("note: AGAST_TOKEN is not set in CI, so this was printed, not filed "
          "(the token is a follow-up card).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
