"""Every tracked .ritz file under projects/ lexes and parses (AGAST #4042).

No gate checks that a tracked .ritz file parses unless some package builds it,
which is how ~50 dead files that no longer parsed built up unnoticed (#2229,
#3610). This runs ritz0's lexer and parser alone over `git ls-files
'projects/**.ritz'`: no import resolution, no type checking, so a file needs
no package context (--deps, RITZ_PATH, --target-os) to pass. The only skip is
rz.toml's [workspace.exclude] entry for docs/archive (retired code). There is
no allowlist: a file that doesn't parse gets fixed or deleted.

SHARDS test cases, not one per file (docs/TESTING.md, "What a ritz0 pytest
case costs"). Each case parses its share (by a hash of the path, so a new file
moves no other) in one child process, which keeps ritz0's `parser`/`lexer` modules out
of this process's sys.modules. One case was the long pole of `make
tools-ratchets` under xdist (AGAST #4672); the shards let the workers share it.

The child parses its files one after another. It used to fan them out over
its own 4-process pool, on top of xdist's workers: with the corpus at ~6,400
files that oversubscribed the host, and the same parsing cost ~1.7x the
CPU-seconds of the tools/ budget. xdist's workers are the parallelism; more
shards, not a pool, keep each case short.

A file's verdict depends on its text and the parser alone, so the child
remembers the texts that parsed clean in the host's artifact store
(parse_corpus.py): every file is still judged, and only one that changed, or
whose parser did, is parsed.
"""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import tomllib
import zlib
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

WORKSPACE = Path(__file__).resolve().parents[3]
RITZ0 = WORKSPACE / "projects" / "ritz" / "ritz0"
if str(RITZ0.parent) not in sys.path:
    sys.path.insert(0, str(RITZ0.parent))

# Retired code nothing builds (rz.toml [workspace.exclude]).
ARCHIVE = "projects/ritz/docs/archive"

# Runs in a child: parses every path read from stdin that its record does not
# hold, and prints the failures.
CHILD = WORKSPACE / "projects" / "ritz" / "tools" / "parse_corpus.py"


SHARDS = 6


def corpus() -> list[str]:
    files = subprocess.run(
        ["git", "ls-files", "projects/**.ritz"], cwd=WORKSPACE,
        capture_output=True, text=True, check=True,
    ).stdout.split()
    return [f for f in files if not f.startswith(ARCHIVE + "/")]


@pytest.mark.parametrize("shard", range(SHARDS), ids=lambda i: f"shard{i}of{SHARDS}")
def test_every_tracked_ritz_file_parses(shard):
    # The one skip must stay rz.toml's archive exclusion, not drift from it.
    exclude = tomllib.loads((WORKSPACE / "rz.toml").read_text())["workspace"]["exclude"]
    assert ARCHIVE in exclude, f"{ARCHIVE} is no longer in rz.toml [workspace.exclude]"

    files = corpus()
    # Guard the walk: an empty or truncated list would pass vacuously.
    assert len(files) > 1000, f"only {len(files)} tracked .ritz files found"
    mine = [f for f in files if zlib.crc32(f.encode()) % SHARDS == shard]
    assert mine, shard

    cas = importlib.import_module("cas")
    record = cas.default_root() / "parsed" / f"corpus-{shard}of{SHARDS}"
    proc = subprocess.run(
        [sys.executable, str(CHILD), str(RITZ0), str(record)], check=False, cwd=WORKSPACE,
        input="\n".join(mine), capture_output=True, text=True, timeout=300,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert proc.returncode == 0, proc.stderr[-4000:]
    bad = json.loads(proc.stdout)["bad"]
    assert not bad, (
        f"{len(bad)} tracked .ritz file(s) don't parse; fix or delete them "
        "(no allowlist, AGAST #4042):\n" + "\n".join(f"  {m}" for _, m in bad))
