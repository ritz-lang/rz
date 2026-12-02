#!/usr/bin/env python3
"""The OS-image manifest for `out/<compiler>/<profile>/` (AGAST #5062).

The OS layer -- the harland kernel, BOOTX64.EFI, the staged initramfs packages
and the boot media -- is built once per compiler per gate into
`out/<compiler>/<profile>/` and consumed read-only by every boot step. The
MANIFEST records what a boot must check before it runs: the compiler identity
(its name, and the sha256 of its binary when it has one), the object profile,
the source-tree key (the git HEAD the build ran on), and the sha256 of every
file in the directory.

A boot refuses an `out/` whose MANIFEST does not name the tree the boot is
running on, or whose files no longer hash to the values the MANIFEST records.
That is what makes a boot a *consumer*: it can never silently run a stale
image another tree (or another compiler) built.

Subcommands
-----------
tree ROOT
    Print the source-tree key: `git rev-parse HEAD`, or nothing when ROOT is
    not inside a git checkout (a test's fake tree).
write OUT --compiler C --profile P --tree KEY [--compiler-bin BIN] FILE...
    Write OUT/MANIFEST recording C, P, KEY, the sha256 of BIN (the compiler
    binary; empty when not given) and the sha256 of every FILE (relative
    paths as given).
check OUT --tree KEY [--compiler C]
    Exit 0 iff OUT/MANIFEST exists, names KEY (when KEY is not empty; a
    MANIFEST that names no tree is then refused), names C (when C is given),
    and every listed file hashes to its recorded value. Otherwise print one
    refusal line and exit 1.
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


def tree_key(root: Path) -> str:
    r = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        capture_output=True, text=True,
    )
    return r.stdout.strip() if r.returncode == 0 else ""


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
        "files": files,
    }
    (out / "MANIFEST").write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
    print(f"wrote {out / 'MANIFEST'} ({len(files)} files, compiler={args.compiler}, "
          f"tree={args.tree[:12] or '-'})")
    return 0


def cmd_check(args) -> int:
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
                     f"checkout's {args.tree[:12]}; rebuild the OS")
    if args.tree and record.get("source_tree") != args.tree:
        return _fail(f"{out}/MANIFEST was built from tree {record['source_tree'][:12]} "
                     f"but this checkout is {args.tree[:12]}; rebuild the OS")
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
    p.set_defaults(func=lambda a: print(tree_key(Path(a.root))) or 0)

    p = sub.add_parser("write", help="write OUT/MANIFEST")
    p.add_argument("out")
    p.add_argument("--compiler", required=True)
    p.add_argument("--profile", required=True)
    p.add_argument("--tree", required=True)
    p.add_argument("--compiler-bin", default="")
    p.add_argument("files", nargs="*")
    p.set_defaults(func=cmd_write)

    p = sub.add_parser("check", help="verify OUT/MANIFEST matches the tree")
    p.add_argument("out")
    p.add_argument("--tree", default="")
    p.add_argument("--compiler", default="")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("same", help="compare two OS builds' payload")
    p.add_argument("a")
    p.add_argument("b")
    p.set_defaults(func=cmd_same)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
