#!/usr/bin/env python3
"""File a failed builder-matrix run as an AGAST task (AGAST #5194, #5235).

    report_builder_failure.py <summary.json> <package-path>
                             [<exit-code> [<run-log>]] [--file]

deckard, rythoz and z8 are built and tested by the builder matrix after each
merge, non-blocking: a broken skeleton package must not gate a merge or turn
main red while its epic is filling it in. Instead a failure is filed as an
AGAST task tagged with the package's epic (builder_matrix.MATRIX_EPICS).

The dedup key is the package plus its first failing test, so filing updates
one task per (package, failure) instead of filing a duplicate on every push.
With --file this searches the AGAST REST API for the key and PATCHes the task
that carries it, or POSTs a new one under project 1 and the package's epic.
It needs AGAST_TOKEN (a CI secret, never in the repo); without one it prints
the task and says so. It exits 0 on any input: the failing run is the step's
verdict, and a reporting failure must not hide it.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.parse
import urllib.request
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
        "epic": epic,
        "body": body,
    }


def report_text(summary: dict, package_path: str, log_path=None) -> str:
    """The printed, ready-to-file summary of report()."""
    task = report(summary, package_path, log_path)
    return task_text(task)


def task_text(task: dict) -> str:
    """The printed summary of a task from report()."""
    return "\n".join([
        f"Title: {task['title']}",
        f"Labels: {', '.join(task['labels'])}",
        f"Dedup: {task['dedup']}",
        "",
        task["body"],
        "",
    ])


#: The AGAST REST API's tasks endpoint, and the project a filed task lives
#: under (AGAST #5235; the briefing's `project:1`).
AGAST_API_URL = "https://stage.agast.lab.amazingland.live"
AGAST_PROJECT_ID = 1
AGAST_TIMEOUT = 20


def task_payload(task: dict) -> dict:
    """The REST body that files a report()'s task: project 1, under the
    package's epic when builder_matrix.MATRIX_EPICS names one."""
    payload = {
        "title": task["title"],
        "description": task["body"],
        "project": AGAST_PROJECT_ID,
    }
    if task.get("epic") is not None:
        payload["parent_task"] = task["epic"]
    return payload


def _request(method: str, url: str, token: str, payload=None):
    """One JSON call to the AGAST API with a Bearer token. Returns
    (status, parsed body); raises on a transport or HTTP error."""
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    })
    with urllib.request.urlopen(req, timeout=AGAST_TIMEOUT) as r:
        body = r.read()
        return r.status, (json.loads(body) if body else None)


def _find_filed(results, dedup: str):
    """The task in a search response whose description carries
    `Dedup: <dedup>`, or None. The API's `query` is a substring search over
    title and description, so this confirms the key rather than trusting a
    hit."""
    marker = f"Dedup: {dedup}"
    for task in results or []:
        if marker in (task.get("description") or ""):
            return task
    return None


def file_task(task: dict, *, token: str | None = None, base_url: str | None = None,
              http=None) -> dict:
    """File `task` (from report()) with the AGAST API, or update the task
    whose dedup key it carries.

    Returns `{"action": "created"|"updated", "id": n}`, `{"action":
    "printed"}` when no token is set, or `{"action": "error", "reason": ...}`.
    Never raises: a reporting failure must not change the run's verdict.
    """
    if not token:
        return {"action": "printed", "reason": "AGAST_TOKEN is not set"}
    http = http or _request
    base = base_url or os.environ.get("AGAST_API_URL") or AGAST_API_URL
    tasks_url = base.rstrip("/") + "/api/tasks/"
    try:
        search = tasks_url + "?" + urllib.parse.urlencode({"query": task["dedup"]})
        status, found = http("GET", search, token)
        if status >= 400:
            raise RuntimeError(f"search returned HTTP {status}")
        existing = _find_filed((found or {}).get("results"), task["dedup"])
        if existing is not None:
            target = f"{tasks_url}{existing['id']}/"
            payload = task_payload(task)
            if existing.get("completed"):
                payload["completed"] = False
            status, _ = http("PATCH", target, token, payload)
            if status >= 400:
                raise RuntimeError(f"update returned HTTP {status}")
            return {"action": "updated", "id": existing["id"]}
        status, created = http("POST", tasks_url, token, task_payload(task))
        if status >= 400:
            raise RuntimeError(f"create returned HTTP {status}")
        return {"action": "created", "id": (created or {}).get("id")}
    except Exception as e:  # noqa: BLE001 - the failing run is the verdict
        return {"action": "error", "reason": str(e)}


def main(argv: list[str]) -> int:
    file_mode = "--file" in argv[1:]
    args = [a for a in argv[1:] if a != "--file"]
    if len(args) not in (2, 3, 4):
        print("usage: report_builder_failure.py <summary.json> <package-path> "
              "[<exit-code> [<run-log>]] [--file]", file=sys.stderr)
        return 2
    summary_path, package_path = args[0], args[1]
    rc = int(args[2]) if len(args) >= 3 and args[2].lstrip("-").isdigit() else 0
    log_path = args[3] if len(args) == 4 else None
    try:
        summary = json.loads(Path(summary_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"report_builder_failure: cannot read {summary_path}: {e}",
              file=sys.stderr)
        summary = {"package": None, "ok": False,
                   "build": {"exit": rc},
                   "test": {"skipped": True, "reason": "no summary"}}
    task = report(summary, package_path, log_path)
    print(task_text(task))
    if not file_mode:
        print("note: --file was not given, so this was printed, not filed.")
        return 0
    result = file_task(task, token=os.environ.get("AGAST_TOKEN"))
    if result["action"] == "printed":
        print("note: AGAST_TOKEN is not set, so this was printed, not filed.")
    elif result["action"] == "error":
        print(f"note: filing failed ({result['reason']}); printed, not filed.")
    else:
        print(f"filed: {result['action']} AGAST task {result['id']}: "
              f"{task['title']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
