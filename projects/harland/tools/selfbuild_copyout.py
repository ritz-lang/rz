#!/usr/bin/env python3
"""Take the guest-built ELF off a selfbuild boot's data disk (M1.6, N1).

indium's selfbuild_check (projects/harland/tier1/src/selfbuild_check.ritz)
builds one [[bin]] (ritz1.harland, netd) on the Harland guest, writes it to
/var/<name>, syncs /var to the data disk (virtio-blk device 1) and prints, on
COM1:

    [selfbuild] build ok in <ms> ms
    [selfbuild] elf <bytes> bytes sha256 <hex>
    [selfbuild] saved /var/<name> in <ms> ms

The disk holds /var as a Goliath 2 pool, which the host's goliath2 tool
reads: `goliath2 cat DISK /<name>` writes the file's bytes. The ELF is
accepted only if its size and sha256 are the guest's.

    selfbuild_copyout.py LOG DISK OUT --goliath2 BIN [--name NAME]
        write /var/NAME (default ritz1.harland) to OUT, print the numbers

Exit: 0 written; 1 the log or the disk holds no matching copy (the reason is
printed). Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

# The ELF ritz1's selfbuild saves; the pool's root is /var's contents, so
# /var/<name> is /<name> there.
DEFAULT_NAME = "ritz1.harland"

ELF_RE = re.compile(rb"\[selfbuild\] elf (\d+) bytes sha256 ([0-9a-f]{64})")
BUILD_RE = re.compile(rb"\[selfbuild\] build ok in (\d+) ms")


def saved_re(name: str) -> re.Pattern[bytes]:
    """The guest's line for /var/<name> saved."""
    return re.compile(rb"\[selfbuild\] saved /var/" + re.escape(name.encode()) + rb" in (\d+) ms")


class CopyoutError(Exception):
    """Why the log or the disk holds no matching copy."""


def guest_report(log: bytes, name: str = DEFAULT_NAME) -> tuple[int, str, int | None, int | None]:
    """(size, sha256, build ms, save ms) as the guest printed them."""
    elf = ELF_RE.search(log)
    if not elf:
        raise CopyoutError(f'no "[selfbuild] elf" line: the guest did not build {name}')
    saved = saved_re(name).search(log)
    if not saved:
        raise CopyoutError('no "[selfbuild] saved" line: the guest did not save the ELF')
    build = BUILD_RE.search(log)
    return (int(elf.group(1)), elf.group(2).decode(),
            int(build.group(1)) if build else None, int(saved.group(1)))


def goliath_file(goliath2: str, disk: bytes, path: str) -> bytes:
    """The bytes of `path` in the pool on `disk`, through goliath2 cat."""
    with tempfile.TemporaryDirectory() as tmp:
        image = os.path.join(tmp, "var.img")
        with open(image, "wb") as f:
            f.write(disk)
        cat = subprocess.run([goliath2, "cat", image, path], capture_output=True)
        if cat.returncode != 0:
            raise CopyoutError(f"{path} is not in the disk's pool: "
                               f"{cat.stderr.decode(errors='replace').strip()}")
        return cat.stdout


def copyout(log: bytes, disk: bytes, goliath2: str,
            name: str = DEFAULT_NAME) -> tuple[bytes, str]:
    """/var/<name>, checked against the guest's size and sha256, and a summary."""
    size, sha, build_ms, save_ms = guest_report(log, name)
    elf = goliath_file(goliath2, disk, "/" + name)
    if len(elf) != size:
        raise CopyoutError(f"the disk's {name} is {len(elf)} bytes, the guest's {size}")
    got = hashlib.sha256(elf).hexdigest()
    if got != sha:
        raise CopyoutError(f"the disk's {name} has sha256 {got}, the guest's {sha}")
    summary = (f"selfbuild: guest build {build_ms} ms; saved to /var in {save_ms} ms; "
               f"{name} {size} bytes sha256 {sha}")
    return elf, summary


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("log")
    ap.add_argument("disk")
    ap.add_argument("out")
    ap.add_argument("--goliath2", required=True, help="the host goliath2 tool")
    ap.add_argument("--name", default=DEFAULT_NAME, help="the file the guest saved to /var")
    args = ap.parse_args(argv)
    with open(args.log, "rb") as f:
        log = f.read()
    with open(args.disk, "rb") as f:
        disk = f.read()
    try:
        elf, summary = copyout(log, disk, args.goliath2, args.name)
    except CopyoutError as e:
        print(f"FAIL: copy-out: {e}")
        return 1
    with open(args.out, "wb") as f:
        f.write(elf)
    print(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
