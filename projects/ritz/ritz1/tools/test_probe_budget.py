"""The resolver's filesystem calls on one fixed import graph stay inside a budget.

The graph has three files in one directory, each with private types, and
an alias that makes the driver parse the closure twice. A cold compile of
it once walked every ancestor per private type, opened each source three
times and its interface twice, and made every directory of each cache
path. The budgets are this host's counts, taken with strace; without
strace the test skips. A guest's forwarded-call total is a different
measurement. That the remembered answers leave the IR as it was is the
bootstrap's to check: ritz1 compiles itself through them.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parent
GRAPH = TOOLS / "probe_graph"
COMPILER = TOOLS.parents[1] / "ritz1" / "build" / "ritz1_bootstrap"

# Each kind's ceiling, one over what a cold compile of the graph makes,
# with the calls on directories above the test's root left out: a
# directory's ancestors are walked once for all its files and its real
# path resolved once (lstat), a source is opened once, by the probe that
# finds it, which reads its canonical path and its bytes from that open
# (open, close, read, readlink), and a cache directory is made only when it
# is missing (lstat and mkdir: plus one per name in the root, as the sig's
# directory mirrors the source's path and each missing level of it is
# looked at, then made). Before these cuts the graph made 137 lstat,
# 60 open, 55 close, 23 read, 31 readlink and 28 mkdir.
CEILINGS = {
    "lstat": 26,
    "open": 27,
    "openat": 2,
    "close": 22,
    "read": 12,
    "readlink": 14,
    "mkdir": 4,
    "rename": 5,
    "write": 6,
}
BUDGET = 120   # with two per name in the root added: lstat's and mkdir's
COUNTED = tuple(CEILINGS)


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
        "-e", "trace=" + ",".join(COUNTED),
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
        if name in counts and not _above(rest, root):
            counts[name] += 1
    return counts


def _above(call: str, root: Path) -> bool:
    """True when the call's path is a directory above `root`.

    How many there are depends on where pytest puts `root`, not on ritz1.
    """
    match = re.search(r'\("([^"]*)"', call)
    if match is None:
        return False
    path = match.group(1).rstrip("/") or "/"
    return path == "/" or str(root).startswith(path + "/")


def test_import_graph_fs_calls_stay_within_budget(tmp_path: Path) -> None:
    root = tmp_path / "graph"
    counts = _compile(root)
    depth = len(root.parts)
    ceilings = dict(CEILINGS, lstat=CEILINGS["lstat"] + depth,
                    mkdir=CEILINGS["mkdir"] + depth)
    total = sum(counts.values())
    grown = {k: n for k, n in counts.items() if n > ceilings[k]}
    assert not grown, f"filesystem calls grew back: {grown} over {ceilings}"
    budget = BUDGET + 2 * depth
    assert total <= budget, (
        f"resolver filesystem calls grew back: {counts} total {total}, budget {budget}"
    )
