#!/usr/bin/env python3
"""The OS-image manifest for `out/<compiler>/<profile>/` (AGAST #5062).

The OS layer -- the harland kernel, BOOTX64.EFI, the staged initramfs packages
and the boot media -- is built once per compiler per gate into
`out/<compiler>/<profile>/` and consumed read-only by every boot step. The
MANIFEST records what a boot must check before it runs: the compiler identity
(its name, and the sha256 of its binary when it has one), the object profile,
the source-tree key (the git HEAD the build ran on, plus a digest of any
uncommitted change), and the sha256 of every file in the directory.

A boot refuses an `out/` whose MANIFEST does not name the tree the boot is
running on, or whose files no longer hash to the values the MANIFEST records.
That is what makes a boot a *consumer*: it can never silently run a stale
image another tree (or another compiler) built.

Subcommands
-----------
tree ROOT
    Print the source-tree key: `git rev-parse HEAD` for a clean checkout,
    `<HEAD>-dirty-<digest>` when the working tree differs from HEAD (a
    tracked edit, staged or not, or a new file git does not ignore), or
    nothing when ROOT is not inside a git checkout (a test's fake tree).
    Two different edits of one commit are two keys, so a build of one is
    never taken for the other.
write OUT --compiler C --profile P --tree KEY [--compiler-bin BIN]
      [--image-version V] FILE...
    Write OUT/MANIFEST recording C, P, KEY, the sha256 of BIN (the compiler
    binary; empty when not given), V (the Indium version the kernel is
    stamped with, indium_version.py) and the sha256 of every FILE (relative
    paths as given).
check OUT --tree KEY | --tree-of ROOT [--compiler C] [--image-version V]
    Exit 0 iff OUT/MANIFEST exists, names KEY (when KEY is not empty; a
    MANIFEST that names no tree is then refused), names C (when C is given),
    names V (when V is given: a tag on a commit already built is a new
    version of the same tree), and every listed file hashes to its recorded
    value. Otherwise print one refusal line and exit 1.
same OUT_A OUT_B
    Exit 0 iff the two MANIFESTs list the same files and every one but the
    provenance sidecars (*.manifest.json) has the same sha256: two builds of
    one tree, by the builder image and by a host, made the same OS. A sidecar
    names the build's own paths and clang build, so it always differs.
    Otherwise print each difference and exit 1.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

MANIFEST_VERSION = 1


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


DIRTY = "-dirty-"


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True)


def _dirty_digest(root: Path) -> str:
    """A digest of how ROOT's working tree differs from HEAD, or "" when it
    does not: the binary diff of every tracked file, then each untracked,
    unignored file's path and bytes."""
    diff = _git(root, "diff", "--binary", "--no-ext-diff", "--no-textconv", "HEAD")
    untracked = _git(root, "ls-files", "-z", "--others", "--exclude-standard")
    if diff.returncode != 0 or untracked.returncode != 0:
        raise RuntimeError(f"git could not diff {root}: "
                           f"{(diff.stderr or untracked.stderr).decode(errors='replace').strip()}")
    names = sorted(n for n in untracked.stdout.split(b"\0") if n)
    if not diff.stdout and not names:
        return ""
    h = hashlib.sha256(diff.stdout)
    for name in names:
        h.update(b"\0" + name + b"\0")
        path = root / name.decode(errors="surrogateescape")
        h.update(path.readlink().as_posix().encode() if path.is_symlink()
                 else path.read_bytes())
    return h.hexdigest()[:16]


def tree_key(root: Path) -> str:
    head = _git(root, "rev-parse", "HEAD")
    if head.returncode != 0:
        return ""
    top = Path(_git(root, "rev-parse", "--show-toplevel").stdout.decode().strip())
    key = head.stdout.decode().strip()
    dirty = _dirty_digest(top)
    return f"{key}{DIRTY}{dirty}" if dirty else key


def short_key(key: str) -> str:
    """A key as a refusal prints it: the commit's first 12 digits, and the
    dirty digest when there is one."""
    head, sep, dirty = key.partition(DIRTY)
    return head[:12] + sep + dirty


def cmd_tree(args) -> int:
    try:
        print(tree_key(Path(args.root)))
    except (OSError, RuntimeError) as e:
        return _fail(f"no source-tree key for {args.root}: {e}")
    return 0


def load(out: Path) -> dict | None:
    manifest = out / "MANIFEST"
    try:
        return json.loads(manifest.read_text())
    except (OSError, ValueError):
        return None


def _fail(msg: str) -> int:
    print(f"FAIL: {msg}", file=sys.stderr)
    return 1


def cmd_write(args) -> int:
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    files = {}
    for f in args.files:
        p = Path(f).resolve()
        try:
            rel = p.relative_to(out)
        except ValueError:
            rel = p
        files[str(rel)] = sha256(p)
    record = {
        "version": MANIFEST_VERSION,
        "compiler": args.compiler,
        "compiler_sha256": sha256(Path(args.compiler_bin)) if args.compiler_bin else "",
        "profile": args.profile,
        "source_tree": args.tree,
        "image_version": args.image_version,
        "files": files,
    }
    (out / "MANIFEST").write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
    print(f"wrote {out / 'MANIFEST'} ({len(files)} files, compiler={args.compiler}, "
          f"tree={short_key(args.tree) or '-'})")
    return 0


def cmd_check(args) -> int:
    if args.tree_of:
        try:
            args.tree = tree_key(Path(args.tree_of))
        except (OSError, RuntimeError) as e:
            return _fail(f"no source-tree key for {args.tree_of}: {e}")
    out = Path(args.out)
    record = load(out)
    if record is None:
        return _fail(f"{out} has no MANIFEST (run projects/indium/tools/build_os.sh)")
    if record.get("version") != MANIFEST_VERSION:
        return _fail(f"{out / 'MANIFEST'} has version {record.get('version')}, "
                     f"want {MANIFEST_VERSION}")
    if args.compiler and record.get("compiler") != args.compiler:
        return _fail(f"{out} was built by {record.get('compiler') or 'an unknown compiler'}, "
                     f"not {args.compiler}")
    if args.tree and not record.get("source_tree"):
        return _fail(f"{out}/MANIFEST names no source tree, so it can't be this "
                     f"checkout's {short_key(args.tree)}; rebuild the OS")
    if args.tree and record.get("source_tree") != args.tree:
        return _fail(f"{out}/MANIFEST was built from tree {short_key(record['source_tree'])} "
                     f"but this checkout is {short_key(args.tree)}; rebuild the OS")
    if args.image_version and record.get("image_version") != args.image_version:
        return _fail(f"{out} is stamped {record.get('image_version') or 'with no version'}, "
                     f"not {args.image_version}; rebuild the OS")
    for rel, want in (record.get("files") or {}).items():
        p = out / rel
        if not p.is_file():
            return _fail(f"{out}/{rel} is missing from the OS build")
        if sha256(p) != want:
            return _fail(f"{out}/{rel} does not match its MANIFEST sha256")
    return 0


PROVENANCE_SUFFIX = ".manifest.json"


def cmd_same(args) -> int:
    records = [load(Path(d)) for d in (args.a, args.b)]
    for d, record in zip((args.a, args.b), records):
        if record is None:
            return _fail(f"{d} has no MANIFEST")
    a, b = (r.get("files") or {} for r in records)
    diffs = [f"only in {args.a}: {f}" for f in sorted(a.keys() - b.keys())]
    diffs += [f"only in {args.b}: {f}" for f in sorted(b.keys() - a.keys())]
    diffs += [f"differs: {f}" for f in sorted(a.keys() & b.keys())
              if not f.endswith(PROVENANCE_SUFFIX) and a[f] != b[f]]
    for d in diffs:
        print(d)
    payload = sum(1 for f in a if not f.endswith(PROVENANCE_SUFFIX))
    if diffs:
        return _fail(f"{len(diffs)} difference(s) between {args.a} and {args.b}")
    print(f"same OS: {payload} files byte for byte")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("tree", help="print the source-tree key")
    p.add_argument("root")
    p.set_defaults(func=cmd_tree)

    p = sub.add_parser("write", help="write OUT/MANIFEST")
    p.add_argument("out")
    p.add_argument("--compiler", required=True)
    p.add_argument("--profile", required=True)
    p.add_argument("--tree", required=True)
    p.add_argument("--compiler-bin", default="")
    p.add_argument("--image-version", default="")
    p.add_argument("files", nargs="*")
    p.set_defaults(func=cmd_write)

    p = sub.add_parser("check", help="verify OUT/MANIFEST matches the tree")
    p.add_argument("out")
    tree = p.add_mutually_exclusive_group()
    tree.add_argument("--tree", default="", help="the source-tree key to hold OUT to")
    tree.add_argument("--tree-of", default="", metavar="ROOT", help="... or the checkout to key")
    p.add_argument("--compiler", default="")
    p.add_argument("--image-version", default="")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("same", help="compare two OS builds' payload")
    p.add_argument("a")
    p.add_argument("b")
    p.set_defaults(func=cmd_same)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
