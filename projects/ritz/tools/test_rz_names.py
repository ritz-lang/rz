"""The workspace CLI's names: `rz` is the tool, `rz0` its Python bootstrap.

`rz` is the Ritz program in projects/rz, and `./rz` runs it. `rz0` is the
Python bootstrap of the build tool: it builds `rz` on a fresh clone and runs
the commands `rz` does not implement yet (tools/rz-routes), until that list
is empty. The Ritz `rz` was named `rzrz` until #5101; its one-release alias
binary is gone, and so is the name.

Outside dated history (projects/larb/review, any docs/archive) a tracked text
file may say `rzrz` on one line, a note of the rename, and nowhere else.

Run with:
    python3 -m pytest projects/ritz/tools/test_rz_names.py -q
"""

from __future__ import annotations

import subprocess
import tomllib
from pathlib import Path

import pytest

WORKSPACE = Path(__file__).resolve().parents[3]

pytestmark = pytest.mark.unit

OLD_NAME = "rzrz"

# Dated history keeps the names it was written with.
HISTORY = (":!projects/larb/review", ":!**/docs/archive/**")

# This file names the old name to forbid it.
SELF = Path(__file__).resolve().relative_to(WORKSPACE).as_posix()

# A rename note says when the name changed.
RENAME_WORDS = ("rename", "until #5101", "then named", "was named", "was `rzrz`")


def _mentions() -> dict[str, list[str]]:
    """Each tracked text file outside history that says `rzrz`, with its lines."""
    out = subprocess.run(
        ["git", "grep", "-I", "-i", "-n", OLD_NAME, "--", ".", *HISTORY],
        cwd=WORKSPACE, capture_output=True, text=True,
    )
    assert out.returncode in (0, 1), out.stderr
    found: dict[str, list[str]] = {}
    for line in out.stdout.splitlines():
        path, _, rest = line.partition(":")
        if path != SELF:
            found.setdefault(path, []).append(rest)
    return found


@pytest.mark.integration
def test_old_cli_name_only_in_rename_notes():
    bad = {
        path: lines for path, lines in _mentions().items()
        if len(lines) > 1 or not any(w in lines[0].lower() for w in RENAME_WORDS)
    }
    assert bad == {}, (
        "`rzrz` is the old name of `rz`: say `rz`, or keep one line noting the "
        f"rename (#5101). Offending files: {bad}"
    )


def test_rz_package_builds_no_alias_binary():
    manifest = tomllib.loads((WORKSPACE / "projects/rz/ritz.toml").read_text())
    names = [b["name"] for b in manifest.get("bin", [])]
    assert "rz" in names
    assert OLD_NAME not in names
