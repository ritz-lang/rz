#!/usr/bin/env python3
"""The developer image's root pool: the system tree on a disk of its own
(projects/harland/docs/ROOT_POOL.md).

  root_pool.py pack --goliath2 BIN [--dataset NAME] TREE.tar POOL
      pack TREE.tar into POOL, a raw Goliath 2 disk image (sparse), unless
      POOL already holds that tree packed by that goliath2. The pool's id is
      the first 32 hex digits of TREE.tar's sha256. --dataset packs the tree
      into a dataset of that name, which the running system can update; the
      pool's bare tree it can't. A new pool replaces the
      old by rename, so a running guest keeps the disk it booted. POOL.key
      records what POOL was packed from.
  root_pool.py rescue --shell RZSH.elf OUT.tar
      the initramfs beside a root pool: /boot/bin/sh, the shell PID 1 runs
      when no disk holds the pool, and an empty /boot/etc. Refused at
      INITRAMFS_MAX bytes: whatever is in it is RAM for the life of the boot.
  root_pool.py cmdline POOL WORDS
      print the kernel command line WORDS naming POOL: `root=<id>` among the
      kernel's words, before the `--` that starts init's.

The Makefile and the boot scripts (tools/root_volume.sh) both build their
volumes with it. Exit: 0; 1 a failure, said on stderr; 2 usage.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import sys
import tarfile
from pathlib import Path

POOL_ID_LEN = 32
# Room for the tree and the pool's own metadata; the image is sparse.
POOL_SIZE = "4G"
INITRAMFS_MAX = 32 * 1024 * 1024
RESCUE_SHELL = "./boot/bin/sh"


class RootPoolError(Exception):
    """A pool, an initramfs or a command line that can't be made."""


def sha256_file(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def key_file(pool: Path) -> Path:
    """What `pool` was packed from, beside the pool itself: a boot volume
    names its pool through a link."""
    real = pool.resolve()
    return real.with_name(real.name + ".key")


def pool_id(pool: Path) -> str:
    try:
        key = key_file(pool).read_text()
    except OSError as e:
        raise RootPoolError(f"{pool}: no key beside it, so no id: {e.strerror}") from e
    return key[:POOL_ID_LEN]


def pack(goliath2: Path, tree: Path, pool: Path, dataset: str | None = None) -> bool:
    """Pack `tree` into `pool`; False when `pool` already holds it."""
    pool = pool.resolve()
    key = f"{sha256_file(tree)} {sha256_file(goliath2)}{f' {dataset}' if dataset else ''}\n"
    stamp = key_file(pool)
    if pool.is_file() and stamp.is_file() and stamp.read_text() == key:
        return False
    new = pool.with_name(pool.name + ".new")
    new.unlink(missing_ok=True)
    cmd = [str(goliath2), "pack", str(new), "--size", POOL_SIZE,
           "--pool-id", key[:POOL_ID_LEN], *(["--dataset", dataset] if dataset else []), str(tree)]
    ran = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
    if ran.returncode != 0:
        new.unlink(missing_ok=True)
        raise RootPoolError(f"goliath2 pack {tree}: exit {ran.returncode}: {ran.stdout.strip()}")
    # A pool without its key is packed again; a key is never beside the
    # wrong pool.
    stamp.unlink(missing_ok=True)
    os.replace(new, pool)
    stamp.write_text(key)
    return True


def rescue(shell: Path, out: Path) -> int:
    """Write the boot payload to `out`; its size in bytes."""
    new = out.with_name(out.name + ".new")
    with tarfile.open(new, "w", format=tarfile.USTAR_FORMAT) as tar:
        for name in ("./boot", "./boot/bin", "./boot/etc"):
            info = tarfile.TarInfo(name)
            info.type = tarfile.DIRTYPE
            info.mode = 0o755
            tar.addfile(info)
        info = tarfile.TarInfo(RESCUE_SHELL)
        info.mode = 0o755
        info.size = shell.stat().st_size
        with open(shell, "rb") as f:
            tar.addfile(info, f)
    size = new.stat().st_size
    if size >= INITRAMFS_MAX:
        new.unlink()
        raise RootPoolError(f"{out}: {size} bytes, not under the {INITRAMFS_MAX} "
                            "an initramfs beside a root pool may take")
    os.replace(new, out)
    return size


def cmdline(pool: Path, words: str) -> str:
    root = f"root={pool_id(pool)}"
    line = words.split()
    if any(w.startswith("root=") for w in line):
        raise RootPoolError(f"the command line names a root pool already: {words}")
    at = line.index("--") if "--" in line else len(line)
    return " ".join(line[:at] + [root] + line[at:])


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="The developer image's root pool.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pack")
    p.add_argument("--goliath2", type=Path, required=True)
    p.add_argument("--dataset", metavar="NAME")
    p.add_argument("tree", type=Path)
    p.add_argument("pool", type=Path)
    p = sub.add_parser("rescue")
    p.add_argument("--shell", type=Path, required=True)
    p.add_argument("out", type=Path)
    p = sub.add_parser("cmdline")
    p.add_argument("pool", type=Path)
    # The words start with `--` as often as not, which argparse would take.
    if argv[:1] == ["cmdline"] and len(argv) == 3:
        args, words = ap.parse_args(argv[:2]), argv[2]
    else:
        args, words = ap.parse_args(argv), None
    try:
        if args.cmd == "pack":
            packed = pack(args.goliath2, args.tree, args.pool, args.dataset)
            print(f"root pool {'packed' if packed else 'unchanged'}: {args.pool} (id {pool_id(args.pool)})")
        elif args.cmd == "rescue":
            print(f"boot initramfs: {args.out}: {rescue(args.shell, args.out)} bytes")
        elif words is None:
            ap.error("cmdline takes POOL WORDS")
        else:
            print(cmdline(args.pool, words))
    except (RootPoolError, OSError) as e:
        print(f"FAIL: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
