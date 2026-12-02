#!/usr/bin/env python3
"""Cut a fixed compiler release into the release-seed registry (AGAST #5074).

    release_cut.py cut <name> --commit <sha> --descriptor toolchain-<key>.json
                   [--seed <seed>] [--seeds <registry>]
    release_cut.py default <seed> [--seeds <registry>]

`cut` records `release <name> <key> <sha256> <commit>` in
`projects/ritz/release/seeds` only for an artifact that is what it claims:

- its descriptor says the bootstrap's stage-2 == stage-3 check ran
  (`"fixed_point": true`, written by `toolchain_tarball.py export-build`);
- the tarball beside it hashes to the descriptor's sha256;
- its key is the toolchain key of `<commit>` (`builder_src_key.py
  --toolchain`, with `--seed` when a published seed built it), so the name
  can only ever mean the compiler that commit's sources build;
- the name is new: a released name is never rebound.

`default` sets the tree's default SEED, which a release branch (v1.1) points
at the release that seeds it. The procedure around both is
projects/ritz/docs/RELEASE.md.

Exit 0 on success, 2 when the artifact or the registry refuses the change.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
import builder_src_key  # noqa: E402

RITZ_DIR = TOOLS_DIR.parent
REPO_ROOT = RITZ_DIR.parents[1]
REGISTRY = RITZ_DIR / "release" / "seeds"

# The same grammar scripts/release-seed.sh checks; its `check` is the
# authority on the file, and the tests run it on everything written here.
NAME_RE = re.compile(r"[a-z][a-z0-9]*-v[0-9]+(\.[0-9]+)*")
KEY_RE = re.compile(r"[0-9a-f]{1,64}")
COMMIT_RE = re.compile(r"[0-9a-f]{40}")


class Refused(Exception):
    """The artifact or the registry does not allow the change."""


def toolchain_key_of(commit: str, seed: str | None) -> str:
    """The toolchain key `commit`'s sources build under `seed`."""
    if seed is None:
        return builder_src_key.toolchain_key(REPO_ROOT, commit)
    return builder_src_key.toolchain_key(REPO_ROOT, commit, seed=seed)


def _records(registry: Path) -> list[list[str]]:
    rows = []
    for line in registry.read_text().splitlines():
        fields = line.split("#", 1)[0].split()
        if fields:
            rows.append(fields)
    return rows


def released_names(registry: Path) -> list[str]:
    return [r[1] for r in _records(registry) if r[0] == "release" and len(r) > 1]


def _sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def verified_artifact(descriptor: Path) -> tuple[str, str]:
    """(key, sha256) of a descriptor whose tarball and claims check out."""
    try:
        body = json.loads(descriptor.read_text())
    except (OSError, ValueError) as e:
        raise Refused(f"{descriptor}: not a readable descriptor ({e})") from e
    key, sha = body.get("key", ""), body.get("sha256", "")
    if not KEY_RE.fullmatch(key):
        raise Refused(f"{descriptor}: key {key!r} is not a toolchain key")
    if body.get("fixed_point") is not True:
        raise Refused(f"{descriptor}: no fixed-point check recorded; export the "
                      "release from the bootstrap stage (`export-build`)")
    tarball = descriptor.parent / body.get("tarball", f"toolchain-{key}.tar.gz")
    if not tarball.is_file():
        raise Refused(f"{tarball}: missing beside its descriptor")
    actual = _sha256_of(tarball)
    if actual != sha:
        raise Refused(f"{tarball}: sha256 {actual} is not the descriptor's {sha}")
    return key, sha


def cut(name: str, commit: str, descriptor: Path, seed: str | None,
        registry: Path) -> str:
    """Append release `name` to `registry`; return the line written."""
    if not NAME_RE.fullmatch(name):
        raise Refused(f"release name {name!r} is not <compiler>-v<N>[.<M>]")
    if not COMMIT_RE.fullmatch(commit):
        raise Refused(f"commit {commit!r} is not a full 40-hex SHA")
    if name in released_names(registry):
        raise Refused(f"{name} is already released; a released name is never rebound")
    key, sha = verified_artifact(descriptor)
    expected = toolchain_key_of(commit, seed)
    if key != expected:
        raise Refused(f"{descriptor}: key {key} is not {commit[:12]}'s toolchain "
                      f"key {expected} (seed {seed or 'ritz0'})")
    line = f"release {name} {key} {sha} {commit}"
    text = registry.read_text()
    registry.write_text(text + ("" if text.endswith("\n") else "\n") + line + "\n")
    return line


def set_default(seed: str, registry: Path) -> None:
    """Point the registry's `default` record at `seed`."""
    plain = seed in ("ritz0", "auto") or KEY_RE.fullmatch(seed)
    if not plain and seed not in released_names(registry):
        raise Refused(f"default seed {seed} is not ritz0, auto, a toolchain key "
                      "or a recorded release")
    lines = registry.read_text().splitlines()
    for i, line in enumerate(lines):
        if line.split("#", 1)[0].split()[:1] == ["default"]:
            lines[i] = f"default {seed}"
            break
    else:
        raise Refused(f"{registry}: no default record")
    registry.write_text("\n".join(lines) + "\n")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_cut = sub.add_parser("cut", help="record a release")
    p_cut.add_argument("name")
    p_cut.add_argument("--commit", required=True)
    p_cut.add_argument("--descriptor", required=True, type=Path)
    p_cut.add_argument("--seed", help="the seed that built it (default: ritz0)")
    p_cut.add_argument("--seeds", type=Path, default=REGISTRY)
    p_default = sub.add_parser("default", help="set the tree's default seed")
    p_default.add_argument("seed")
    p_default.add_argument("--seeds", type=Path, default=REGISTRY)
    args = parser.parse_args(argv)

    try:
        if args.cmd == "cut":
            line = cut(args.name, args.commit, args.descriptor, args.seed, args.seeds)
            print(line)
            print(f"next: git tag -a {args.name} {args.commit} -m '{args.name}' "
                  f"and push the tag; see projects/ritz/docs/RELEASE.md")
        else:
            set_default(args.seed, args.seeds)
            print(f"default {args.seed}")
    except Refused as e:
        print(f"release_cut: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
