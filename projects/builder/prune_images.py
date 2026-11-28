#!/usr/bin/env python3
"""Remove all but the newest builder images on this host (AGAST #5035).

    prune_images.py [--protect <ref>] [--keep N] [--grace SECONDS] [--state DIR]

Every gate's build-all and bootstrap jobs run resolve_image.sh, which pulls or
builds `rz-builder:src-<key>` (~500 MB) for the commit's compiler-source key
(#4903). A busy host sees a new key about once an hour and nothing removed
the old ones: bangerang ran out of disk on 2026-11-28 holding 17 of them.

This keeps the newest N (default 2, RZ_BUILDER_KEEP) of those tags by LAST
USE and removes the rest. Last use is the mtime of <state>/used/<key>, which
resolve_image.sh touches each time it resolves a key; an image never stamped
counts from its creation time. Spared as well:

  * --protect, the image resolve_image.sh is about to hand its caller;
  * any image used within --grace seconds (default 3600,
    RZ_BUILDER_PRUNE_GRACE): another gate on this host may have resolved it
    and not yet run it.

Only tags matching exactly `rz-builder:src-<16 hex>` are candidates: the name
resolve_image.sh gives the images it pulls or builds. Nothing else (another
project's image, test.sh's rz-builder:<commit>-<sha>, rz-builder:ci, a
registry ref) is ever listed for removal. Removal is `docker image rm <tag>`
without -f: an image a running container uses stays, and an image with another
tag is only untagged.

Housekeeping: a docker error is reported on stderr and the exit status is
still 0, so pruning never fails a gate.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

# The only refs this script may remove: resolve_image.sh's local tag.
OWNED = re.compile(r"rz-builder:src-([0-9a-f]{16})")

LISTING_FORMAT = "{{.Repository}}:{{.Tag}}\t{{.CreatedAt}}"


def parse_listing(text: str) -> list[tuple[str, float]]:
    """(ref, created epoch) per line of `docker image ls --format LISTING_FORMAT`.

    CreatedAt looks like `2026-11-28 14:39:00 -0800 PST`; the zone name after
    the numeric offset is redundant and dropped.
    """
    out = []
    for line in text.splitlines():
        if not line.strip():
            continue
        ref, _, created = line.partition("\t")
        stamp = " ".join(created.split()[:3])
        try:
            when = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S %z").timestamp()
        except ValueError:
            continue  # an unparseable line is never a candidate
        out.append((ref.strip(), when))
    return out


def plan(
    images: list[tuple[str, float]],
    used: dict[str, float],
    keep: int,
    protect: set[str],
    now: float,
    grace: float,
) -> list[str]:
    """The refs to remove: owned tags beyond the newest `keep` by last use,
    except one used within `grace` seconds of `now`. A protected ref is
    never removed and takes one of the `keep` places first."""
    owned = {}
    for ref, created in images:
        if OWNED.fullmatch(ref):
            owned[ref] = max(created, used.get(ref, created))
    newest = sorted(owned, key=lambda r: (r in protect, owned[r]), reverse=True)
    kept = set(newest[:keep]) | protect
    return [r for r in newest if r not in kept and now - owned[r] >= grace]


def last_used(state: Path) -> dict[str, float]:
    """`rz-builder:src-<key>` -> mtime of <state>/used/<key>."""
    d = state / "used"
    if not d.is_dir():
        return {}
    return {
        f"rz-builder:src-{p.name}": p.stat().st_mtime
        for p in d.iterdir()
        if p.is_file()
    }


def _default_state() -> Path:
    cache = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(os.environ.get("RZ_BUILDER_STATE") or Path(cache) / "rz-builder-images")


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--protect", action="append", default=[], metavar="REF")
    p.add_argument(
        "--keep", type=int, default=int(os.environ.get("RZ_BUILDER_KEEP") or 2)
    )
    p.add_argument(
        "--grace",
        type=float,
        default=float(os.environ.get("RZ_BUILDER_PRUNE_GRACE") or 3600),
    )
    p.add_argument("--state", type=Path, default=_default_state())
    args = p.parse_args(argv)

    ls = subprocess.run(
        [
            "docker",
            "image",
            "ls",
            "--filter",
            "reference=rz-builder:src-*",
            "--format",
            LISTING_FORMAT,
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if ls.returncode != 0:
        print(
            f"prune_images: docker image ls failed; nothing pruned: {ls.stderr.strip()}",
            file=sys.stderr,
        )
        return 0
    victims = plan(
        parse_listing(ls.stdout),
        last_used(args.state),
        max(args.keep, 1),
        set(args.protect),
        time.time(),
        args.grace,
    )
    for ref in victims:
        r = subprocess.run(
            ["docker", "image", "rm", ref], check=False, capture_output=True, text=True
        )
        if r.returncode == 0:
            print(f"prune_images: removed {ref}", file=sys.stderr)
            stamp = args.state / "used" / OWNED.fullmatch(ref).group(1)
            stamp.unlink(missing_ok=True)
        else:
            print(f"prune_images: kept {ref}: {r.stderr.strip()}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
