"""The resolver's filesystem calls on one fixed import graph stay inside a budget.

A cold compile used to lstat a source once per private function and
readlink it once per import resolve. The budget is this host count, taken
with strace; without strace the test skips. A guest's forwarded-call total
is a different measurement. That the remembered answers leave the IR as it
was is the bootstrap's to check: ritz1 compiles itself through them.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parent
GRAPH = TOOLS / "probe_graph"
COMPILER = TOOLS.parents[1] / "ritz1" / "build" / "ritz1_bootstrap"

# lstat + open + openat + close + read + readlink. The same graph before
# the cut was 771 of these (648 of them lstat). After the cut a repeat
# call lstats only the marker that decided the symbol key, and the total
# is about 170. 220 leaves room for a few extra libc opens and still fails if
# the per-function ancestor walk comes back.
BUDGET = 220
COUNTED = ("lstat", "open", "openat", "close", "read", "readlink")


def _compile(root: Path) -> dict[str, int]:
    if not COMPILER.is_file():
        pytest.fail(f"no ritz1_bootstrap at {COMPILER}")
    if shutil.which("strace") is None:
        pytest.skip("strace is not on PATH")
    for name in ("main.ritz", "lib/a.ritz", "lib/b.ritz", "lib/c.ritz"):
        dest = root / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(GRAPH / name, dest)
    (root / ".git").mkdir()
    (root / "miss1").mkdir()
    (root / "miss2").mkdir()
    cache = root / "cache"
    cache.mkdir()
    ll = root / "out.ll"
    trace = root / "strace.txt"
    env = {
        "PATH": "/usr/bin:/bin",
        "RITZ_CACHE_DIR": str(cache),
        "RITZ_PATH": f"{root / 'miss1'}:{root / 'miss2'}:{root}",
    }
    cmd = [
        "strace", "-f",
        "-e", "trace=open,openat,close,read,readlink,lstat,stat,newfstatat",
        "-o", str(trace),
        str(COMPILER), str(root / "main.ritz"), "-o", str(ll),
    ]
    run = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=120)
    if run.returncode != 0:
        pytest.fail(f"compile failed ({run.returncode}): {run.stderr[-800:]}")
    counts = {name: 0 for name in COUNTED}
    for line in trace.read_text(errors="replace").splitlines():
        rest = line.split(" ", 1)[1] if " " in line else line
        name = rest.split("(", 1)[0]
        if name in counts:
            counts[name] += 1
    return counts


def test_import_graph_fs_calls_stay_within_budget(tmp_path: Path) -> None:
    counts = _compile(tmp_path / "graph")
    total = sum(counts.values())
    assert total <= BUDGET, (
        f"resolver filesystem calls grew back: {counts} total {total}, budget {BUDGET}"
    )
