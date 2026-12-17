#!/usr/bin/env python3
"""Fail when the retired compiler name `ritz1_selfhosted` is still spelled.

AGAST #5068 renamed the self-hosted compiler to `ritz1`; `ritz1_selfhosted`
survives for one release as a `--compiler` alias (projects/ritz/
compiler_names.py) and in historical documents.  Anywhere else it is a
stale name that may silently mean the wrong compiler, so this check fails
the gate and names every live occurrence.

Usage:
    python3 tools/check_compiler_names.py [ROOT]

ROOT defaults to the workspace root.  Exits 0 when clean, 1 when a live
reference is found, 2 when ROOT does not exist.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

NAME = "ritz1_selfhosted"
ROOT = Path(__file__).resolve().parents[3]

# The alias itself, the tests that pin it, and the documentation that
# explains it are the only live places the retired name may appear.
ALLOWED = frozenset(
    {
        "projects/ritz/compiler_names.py",
        "projects/ritz/tools/check_compiler_names.py",
        "projects/ritz/tools/test_check_compiler_names.py",
        "projects/ritz/tools/test_compiler_names.py",
        "known-failures/README.md",
        # rz takes the same --compiler values; build_one parses them,
        # cache_key names them and its test pins the alias.
        "projects/rz/src/build_one.ritz",
        "projects/rz/lib/cache_key.ritz",
        "projects/rz/test/test_build_one.ritz",
        # ./rz maps each --compiler value to the binary it brings up to date
        # before rz runs; test.sh pins the alias there.
        "rz",
        "projects/rz/test.sh",
        # A frozen capture from an earlier tree, the delta codec test's input;
        # its bytes are fixed by the precomputed delta and result beside it.
        "projects/deckard/test/fixtures/delta_git_0_base.bin",
    }
)

# Frozen snapshots of earlier eras may legitimately name the old compiler;
# they are not rewritten.
HISTORY_PREFIXES = (
    "projects/ritz/docs/archive/",
    "docs/archive/",
    "projects/larb/",
)


def is_allowed(rel: str) -> bool:
    """Whether the workspace-relative path `rel` may name the old compiler."""
    rel = rel.replace("\\", "/")
    return rel in ALLOWED or any(rel.startswith(p) for p in HISTORY_PREFIXES)


def tracked_files(root: Path) -> list[Path]:
    """Every tracked file under `root`, in path order; without git, every
    file that is not build output or a cache."""
    r = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z"],
        capture_output=True,
        check=False,
    )
    if r.returncode == 0:
        return sorted(root / rel for rel in r.stdout.decode("utf-8", "replace").split("\0") if rel)
    # No git (an exported tarball): walk, skipping build output and caches.
    skip = {".git", "build", "__pycache__", ".pytest_cache"}
    return sorted(
        p
        for p in root.rglob("*")
        if p.is_file()
        and not any(part in skip or part.startswith(".ritz-cache") for part in p.parts)
    )


def find_violations(root: Path, files: list[Path] | None = None) -> list[tuple[Path, int, str]]:
    """`(path, line number, line)` for every live `NAME` occurrence."""
    violations: list[tuple[Path, int, str]] = []
    for path in (tracked_files(root) if files is None else sorted(files)):
        try:
            rel = path.relative_to(root).as_posix()
        except ValueError:
            rel = path.as_posix()
        if is_allowed(rel):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            if NAME in line:
                violations.append((path, lineno, line.rstrip()))
    return violations


def main() -> int:
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT
    if not root.exists():
        print(f"check_compiler_names.py: root {root} does not exist", file=sys.stderr)
        return 2
    violations = find_violations(root)
    if not violations:
        return 0
    print(f'ERROR: {NAME} is retired (AGAST #5068); use "ritz1".')
    print("       It survives only as a --compiler alias and in history docs.")
    print()
    for path, lineno, line in violations:
        print(f"  {path}:{lineno}: {line}")
    print()
    print(f"{len(violations)} violation(s).")
    return 1


if __name__ == "__main__":
    sys.exit(main())
