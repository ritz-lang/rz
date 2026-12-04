#!/usr/bin/env python3
"""Stage the compiler source tree M1.6 builds on Harland (AGAST #5233).

The Harland guest has no git and no TCP yet, so the inputs a self-hosted
build needs ship inside the image.  This stages exactly those inputs under
`/src/rz`, mirroring the workspace below `projects/` so the paths the build
reads resolve unchanged:

    /src/rz/projects/ritz/ritz1/            ritz.toml and src/*.ritz
    /src/rz/projects/ritz/ritzlib/          the modules (tests excluded)
    /src/rz/projects/ritz/runtime/          ritz_start.harland.x86_64.ll
    /src/rz/projects/ritz/runtime/harland/linker_pie.ld   ritz1.harland's linker script
    /src/rz/rz.toml                         the workspace header `rz` reads
    /src/rz/MANIFEST.sha256                 sha256sum lines for every file above

`ritz1/ritz.toml` names its linker script as
`../../ritz/runtime/harland/linker_pie.ld`, so the tree keeps the `projects/ritz/...` depth rather than
flattening to `/src/rz/ritz1`.  The workspace header names just the two
packages in the image, and its `projects/` root is what `rz` resolves
RITZ_PATH from (`projects/ritz`, the parent of `ritzlib/`).

The manifest is `sha256sum` format, paths relative to the image root, sorted:
a guest (harland/tier1/src/src_check.ritz) recomputes each digest and names the
first file that does not match.

    selfhost_src.py stage --root REPO --out DIR   stage DIR/rz + its manifest
    selfhost_src.py check DIR                     verify a staged DIR/rz

Exit: 0 staged or verified; 1 a mismatch; 3 a required input is missing.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from pathlib import Path

MANIFEST = "MANIFEST.sha256"
EXIT_SETUP = 3

# The trees a build of ritz1 for Harland reads. ritzlib's own manifest
# excludes tests the same way (`sources = [".", "!tests"]`).
RITZ1 = "projects/ritz/ritz1"
RITZLIB = "projects/ritz/ritzlib"
RUNTIME = "projects/ritz/runtime"
LINKER = "projects/ritz/runtime/harland/linker_pie.ld"

# The workspace header `rz` reads, naming only the packages the image holds.
# `projects/ritz` is the RITZ_PATH entry that finds ritzlib/.
WORKSPACE = """\
# The self-host workspace (AGAST #5233): the compiler sources a build on
# Harland reads. Staged by projects/harland/tools/selfhost_src.py.
[workspace]
name = "ritz-selfhost"
version = "0.1.0"
description = "The Ritz compiler sources the Harland guest builds"
members = ["projects/ritz/ritzlib", "projects/ritz/ritz1"]
"""


def _files(root: Path) -> list[Path]:
    """The build inputs under `root`, sorted by their root-relative path."""
    files: list[Path] = []

    def add(rel: str) -> None:
        path = root / rel
        if not path.is_file():
            raise SystemExit(f"selfhost_src: missing input: {rel}")
        files.append(path)

    add(f"{RITZ1}/ritz.toml")
    for path in sorted((root / RITZ1 / "src").rglob("*.ritz")):
        files.append(path)
    add(f"{RITZLIB}/ritz.toml")
    for path in sorted((root / RITZLIB).rglob("*.ritz")):
        if path.relative_to(root / RITZLIB).parts[0] == "tests":
            continue
        files.append(path)
    add(f"{RUNTIME}/ritz_start.harland.x86_64.ll")
    add(LINKER)
    return sorted(files, key=lambda p: p.relative_to(root).as_posix())


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def stage(root: Path, out: Path) -> tuple[int, int]:
    """Write out/rz (the source tree) and out/rz/MANIFEST.sha256.

    Returns (files, bytes). The manifest hashes the staged copies, so it
    describes the image, not the checkout it came from.
    """
    dest = (out / "rz").resolve()
    if dest.exists():
        shutil.rmtree(dest)
    files = _files(root)
    total = 0
    for src in files:
        rel = src.relative_to(root)
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, target)
        total += target.stat().st_size
    (dest / "rz.toml").write_text(WORKSPACE)
    total += (dest / "rz.toml").stat().st_size
    rels = [src.relative_to(root).as_posix() for src in files] + ["rz.toml"]
    lines = [f"{_sha256(dest / rel)}  {rel}" for rel in sorted(rels)]
    (dest / MANIFEST).write_text("\n".join(lines) + "\n")
    return len(rels), total


def check(staged: Path) -> int:
    """Verify every file the manifest names still hashes as it records.

    Prints the first mismatch and returns 1; prints `OK N files` and returns
    0 otherwise.
    """
    manifest = staged / MANIFEST
    try:
        text = manifest.read_text()
    except OSError:
        print(f"FAIL: {manifest} is missing", file=sys.stderr)
        return 1
    count = 0
    for n, line in enumerate(text.splitlines(), 1):
        if not line:
            continue
        if len(line) <= 66 or line[64:66] != "  " or any(
                c not in "0123456789abcdef" for c in line[:64]):
            print(f"FAIL: {manifest}:{n}: not `sha256sum` format: {line!r}",
                  file=sys.stderr)
            return 1
        want, rel = line[:64], line[66:]
        target = Path(rel)
        if target.is_absolute() or ".." in target.parts:
            print(f"FAIL: {manifest}:{n}: path escapes /src/rz: {rel!r}",
                  file=sys.stderr)
            return 1
        path = staged / target
        if not path.is_file():
            print(f"FAIL: {rel} is missing", file=sys.stderr)
            return 1
        if _sha256(path) != want:
            print(f"FAIL: {rel} does not match its MANIFEST sha256", file=sys.stderr)
            return 1
        count += 1
    print(f"OK {count} files")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("stage", help="stage the tree and its manifest")
    p.add_argument("--root", type=Path, required=True, help="the workspace root")
    p.add_argument("--out", type=Path, required=True,
                   help="the directory to write rz/ into")
    p = sub.add_parser("check", help="verify a staged rz/ tree")
    p.add_argument("staged", type=Path)
    args = parser.parse_args(argv)

    if args.cmd == "stage":
        try:
            files, total = stage(args.root.resolve(), args.out.resolve())
        except SystemExit as e:
            print(e, file=sys.stderr)
            return EXIT_SETUP
        print(f"selfhost_src: {files} files, {total} bytes -> "
              f"{(args.out / 'rz').resolve()}")
        return 0
    return check(args.staged)


if __name__ == "__main__":
    sys.exit(main())
