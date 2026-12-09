"""No host unit test calls the global sync(2).

sync(2) flushes every mounted file system, not the test's own files.  On a
host with a slow or wedged mount (WSL's 9p drvfs under /mnt/c) it waits
behind that mount's flush in uninterruptible sleep: the test binary outlives
its timeout and SIGKILL, and holds its gate unit's cgroup until the host
reboots (AGAST #6079, #6088).

A test that needs its data on storage flushes what it owns: `Fd.fsync` or
`TempFile.fsync` on its sandbox file (fsync(2) touches one file system).
`ritzlib.fs.sync` itself is exercised where it is the only sync there is,
in Harland's boot tests (tier1 `tmp_test`, `selfbuild_check`, Buddhafinger's
console test), which this guard does not scan.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

RITZ_ROOT = Path(__file__).resolve().parent.parent
PROJECTS = RITZ_ROOT.parent

# ritzlib.fs's `sync()` and ritzlib.sys's `sys_sync()`, called as free
# functions.  A method (`g.sync()`, goliath's transaction-group flush) is a
# different function and is not matched.
GLOBAL_SYNC = re.compile(r"(?<![.\w])(?:sys_)?sync\s*\(")


def host_test_files() -> list[Path]:
    """Every .ritz file a host `rz test` runs: ritzlib's tests and each
    project's test/ and tests/ trees."""
    files = set((RITZ_ROOT / "ritzlib" / "tests").rglob("*.ritz"))
    for project in PROJECTS.iterdir():
        if not project.is_dir() or project.is_symlink():
            continue
        for name in ("test", "tests"):
            files.update((project / name).rglob("*.ritz"))
    return sorted(files)


def global_sync_calls(path: Path) -> list[str]:
    """`path:line: text` for each global sync call outside a comment."""
    name = path.relative_to(PROJECTS) if path.is_relative_to(PROJECTS) else path
    hits = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        code = line.split("#", 1)[0]
        if GLOBAL_SYNC.search(code):
            hits.append(f"{name}:{number}: {line.strip()}")
    return hits


# A line, and whether it is a global sync call.
PATTERN_ROWS = [
    ("    assert sync().is_ok()", True),
    ("    let rc: i32 = sys_sync()", True),
    ("    match g.sync()", False),
    ("    c.begin_sync()", False),
    ("    assert f.fsync().is_ok()", False),
    ("    # sync() flushes every mount", False),
]


def test_no_host_test_calls_global_sync(tmp_path):
    # One test, not a matrix: tools/ is at its test-count cap
    # (tools_budget.toml).
    names = {p.name for p in host_test_files()}
    assert {"test_fs_ops.ritz", "test_fd.ritz"} <= names, (
        "the scan lost the ritzlib tests"
    )
    src = tmp_path / "t.ritz"
    for line, calls in PATTERN_ROWS:
        src.write_text(line + "\n", encoding="utf-8")
        assert bool(global_sync_calls(src)) == calls, line

    hits = [hit for path in host_test_files() for hit in global_sync_calls(path)]
    assert not hits, (
        "host unit tests must not call sync(2), which flushes every mount and "
        "can block unkillably on a stuck one; fsync the test's own fd instead:\n"
        + "\n".join(hits)
    )
