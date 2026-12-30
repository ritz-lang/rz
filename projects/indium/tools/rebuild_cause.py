#!/usr/bin/env python3
"""Name the inputs that make `rz build` rebuild a binary it built before.

rz reuses a binary only while its `<binary>.manifest.json` is the record a
build would write now (projects/rz/src/build_free.ritz, free_is_current):
the same source and `.s` hashes, the same compiler fingerprint and the same
producer binaries (rllvm, rld, razm). When one of those moves, rz recompiles
the binary, and because the shared object cache is keyed on the compiler
and rllvm digests too, a moved compiler or rllvm makes the rebuild cold.

This reads the manifest and prints one line per recorded input that no
longer matches the tree, so a build that should have reused everything can
stop and say why it did not, instead of running on for minutes.

    rebuild_cause.py <binary> [--root projects/ritz] [--ritz1 <ritz1 binary>]
                     [--manifest <record>]

--manifest reads a copy of the manifest taken before a build ran. A
rebuild that finishes before it is stopped rewrites the binary and its
manifest to record the moved inputs, so the manifest beside the binary
then names nothing. Read from a copy, the binary's own bytes are not
checked: the rebuild being explained rewrote them.

Exit: 0 when every recorded input still matches; 1 when one moved (each is
printed); 2 on bad usage.
"""

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

# The build drivers build_fingerprint.ritz folds into the compiler
# fingerprint, with the tag each is prefixed by, in its order.
DRIVER_FILES = (
    ("build.py", "build-driver"),
    ("resolve.py", "build-driver-resolve"),
    ("build_pipeline.py", "build-driver-pipeline"),
    ("manifest.py", "build-driver-manifest"),
    ("cas.py", "build-driver-cas"),
    ("packages.py", "build-driver-packages"),
    ("package_link.py", "build-driver-package-link"),
)

SHORT = 12


def sha256_file(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def root_key(root: Path) -> str:
    """The directory name build_tools.ritz's producer_dir gives `root`."""
    return hashlib.sha256(str(root).encode()).hexdigest()[:SHORT]


def ritz1_compiler_hash(root: Path, ritz1: Path) -> str:
    """build_fingerprint.ritz's compiler_hash for ritz1 at `ritz1`."""
    buf = b"compiler=ritz1\n"
    for name, tag in DRIVER_FILES:
        driver = root / name
        if driver.is_file():
            buf += tag.encode() + b"\0" + driver.read_bytes()
    if not ritz1.is_file():
        return "ritz1-missing"
    buf += b"ritz1-binary\0" + ritz1.read_bytes()
    return hashlib.sha256(buf).hexdigest()


def producer_candidates(root: Path, name: str) -> list[Path]:
    """The copies build_tools.ritz's ensure_tool tries, in its order."""
    return [root / "build" / "producers" / root_key(root) / name,
            root.parent / name / "build" / "debug" / name]


def describe(path: Path, digest: str | None) -> str:
    """`path` with its digest and modification time, for a cause line."""
    if digest is None:
        return f"{path} (missing)"
    stamp = time.strftime("%H:%M:%S", time.gmtime(path.stat().st_mtime))
    return f"{path} ({digest[:SHORT]}, modified {stamp}Z)"


def pair_causes(kind: str, pairs: list) -> list[str]:
    """A cause per `[path, sha256, ...]` record whose file moved."""
    out = []
    for record in pairs:
        path, recorded = Path(record[0]), record[1]
        now = sha256_file(path)
        if now != recorded:
            out.append(f"{kind} {describe(path, now)}: recorded "
                       f"{(recorded or 'none')[:SHORT]}")
    return out


def producer_cause(root: Path, name: str, recorded: str) -> str | None:
    """A cause when no copy ensure_tool could pick holds `recorded`.

    ensure_tool serves the first copy whose own manifest proves it current;
    the kernel stays current while the one it serves has the recorded bytes.
    Reading the producer manifests would repeat that judgement; a candidate
    holding the recorded bytes is the case that keeps the kernel current.
    """
    candidates = producer_candidates(root, name)
    digests = [sha256_file(c) for c in candidates]
    if recorded in digests:
        return None
    now = "; ".join(describe(c, d) for c, d in zip(candidates, digests))
    return f"producer {name}: recorded {recorded[:SHORT]}, now {now}"


def causes(binary: Path, root: Path, ritz1: Path | None,
           record: Path | None = None) -> list[str]:
    """One line per input `binary`'s manifest records that has moved.

    `record` is a copy of that manifest taken before a build (see --manifest);
    None reads the one beside the binary and checks the binary's bytes too.
    """
    manifest_path = record if record is not None else Path(f"{binary}.manifest.json")
    try:
        manifest = json.loads(manifest_path.read_text())
    except (OSError, ValueError) as e:
        return [f"manifest {manifest_path}: unreadable ({e.__class__.__name__})"]

    out = []
    if record is None:
        now = sha256_file(binary)
        if now != manifest.get("binary_sha256"):
            out.append(f"binary {describe(binary, now)}: not the bytes its manifest records")
    out += pair_causes("source", manifest.get("sources", []))
    out += pair_causes("runtime", manifest.get("runtime", []))
    out += pair_causes("asm", manifest.get("asm", []))
    script = manifest.get("linker_script")
    if script:
        out += pair_causes("linker script", [script])

    if manifest.get("compiler") == "ritz1" and ritz1 is not None:
        if ritz1_compiler_hash(root, ritz1) != manifest.get("compiler_hash"):
            out.append(f"compiler ritz1 {describe(ritz1, sha256_file(ritz1))}: "
                       f"its fingerprint is not the recorded one")

    producers = manifest.get("producer", {})
    if producers.get("rllvm"):
        out.append(producer_cause(root, "rllvm", producers["rllvm"]))
    rld = manifest.get("linker", {}).get("rld")
    if rld:
        out.append(producer_cause(root, "rld", rld))
    razm = {r[3]["razm"] for r in manifest.get("asm", []) if r[3].get("razm")}
    for recorded in sorted(razm):
        out.append(producer_cause(root, "razm", recorded))
    return [c for c in out if c is not None]


def main(argv: list[str]) -> int:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("binary", type=Path)
    parser.add_argument("--root", type=Path, default=here.parent.parent / "ritz",
                        help="the compiler root (default: projects/ritz)")
    parser.add_argument("--ritz1", type=Path, default=None,
                        help="the ritz1 binary (default: <root>/ritz1/build/ritz1)")
    parser.add_argument("--manifest", type=Path, default=None,
                        help="a copy of the binary's manifest taken before the build")
    args = parser.parse_args(argv)
    root = Path(os.path.abspath(args.root))
    ritz1 = args.ritz1 if args.ritz1 is not None else root / "ritz1" / "build" / "ritz1"

    found = causes(Path(os.path.abspath(args.binary)), root, ritz1, args.manifest)
    for cause in found:
        print(f"  moved: {cause}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
