#!/usr/bin/env python3
"""Take the guest-built ritz1 off a selfbuild boot's data disk (M1.6).

indium's selfbuild_check (projects/harland/tier1/src/selfbuild_check.ritz)
builds ritz1 on the Harland guest, writes it to /var/ritz1.harland, syncs /var
to the data disk (virtio-blk device 1) and prints, on COM1:

    [selfbuild] build ok in <ms> ms
    [selfbuild] elf <bytes> bytes sha256 <hex>
    [selfbuild] saved /var/ritz1.harland in <ms> ms

The disk holds kfs's goliath image of /var behind two slot headers
(projects/goliath/src/block_store.ritz): the valid header with the highest
generation names the image. That image is a goliath CLI store, so
`goliath ls /ritz1.harland` gives the file's blob id and `goliath get` its
bytes. The ELF is accepted only if its size and sha256 are the guest's.

    selfbuild_copyout.py LOG DISK OUT --goliath BIN
        write the ELF to OUT, print the numbers

Exit: 0 written; 1 the log or the disk holds no matching copy (the reason is
printed). Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import struct
import subprocess
import sys
import tempfile

SECTOR = 512
MAGIC = b"GOLIATHB"
# 3: the header names a chain of images (2: one image, a chain of one)
VERSIONS = (2, 3)
HEADERS = 2
CHECKSUM_AT = 504
FNV_OFFSET = 0xCBF29CE484222325
FNV_PRIME = 0x100000001B3
U64 = (1 << 64) - 1
# The file's path in the image: the image's root is /var's contents.
IMAGE_PATH = "/ritz1.harland"

ELF_RE = re.compile(rb"\[selfbuild\] elf (\d+) bytes sha256 ([0-9a-f]{64})")
BUILD_RE = re.compile(rb"\[selfbuild\] build ok in (\d+) ms")
SAVED_RE = re.compile(rb"\[selfbuild\] saved /var/ritz1\.harland in (\d+) ms")


class CopyoutError(Exception):
    """Why the log or the disk holds no matching copy."""


def fnv1a64(data: bytes) -> int:
    h = FNV_OFFSET
    for b in data:
        h = ((h ^ b) * FNV_PRIME) & U64
    return h


def header(sector: bytes, sectors: int) -> tuple[int, int, int] | None:
    """(generation, chain_lba, chain_len) of a valid slot header, else None:
    goliath's block_store header_read, the same checks in the same order."""
    if sector[:8] != MAGIC:
        return None
    if struct.unpack_from("<Q", sector, CHECKSUM_AT)[0] != fnv1a64(sector[:CHECKSUM_AT]):
        return None
    version, size, gen, lba, length = struct.unpack_from("<IIQQQ", sector, 8)
    if version not in VERSIONS or size != SECTOR:
        return None
    if gen == 0 or length == 0 or lba < HEADERS or lba + -(-length // SECTOR) > sectors:
        return None
    return gen, lba, length


def disk_image(disk: bytes) -> bytes:
    """The chain of goliath images the disk's newest valid slot header names."""
    sectors = len(disk) // SECTOR
    found = [h for h in (header(disk[i * SECTOR:(i + 1) * SECTOR], sectors)
                         for i in range(min(HEADERS, sectors))) if h]
    if not found:
        raise CopyoutError("the data disk holds no valid goliath slot header (was /var saved?)")
    _, lba, length = max(found)
    return disk[lba * SECTOR:lba * SECTOR + length]


IMAGE_MAGIC = b"GOLIATHS"
IMAGE_VERSION = 1
IMAGE_HEADER = struct.Struct("<8sII32s")      # magic, version, count, root
BLOB_HEADER = struct.Struct("<32sQ")          # id, size


def chain_image(chain: bytes) -> bytes:
    """One goliath image holding a chain's tree: every blob of its images
    (each starting on a sector boundary, the last ending at the chain's end)
    under the last one's root, as the goliath CLI loads a store file. The
    blobs the tree no longer reaches go too; loading frees them."""
    blobs: dict[bytes, bytes] = {}
    at = 0
    while True:
        if len(chain) - at < IMAGE_HEADER.size:
            raise CopyoutError(f"the chain is cut short at byte {at}")
        magic, version, count, root = IMAGE_HEADER.unpack_from(chain, at)
        if magic != IMAGE_MAGIC or version != IMAGE_VERSION:
            raise CopyoutError(f"no goliath image at byte {at} of the chain")
        off = at + IMAGE_HEADER.size
        for _ in range(count):
            if len(chain) - off < BLOB_HEADER.size:
                raise CopyoutError(f"the chain is cut short at byte {off}")
            blob_id, size = BLOB_HEADER.unpack_from(chain, off)
            off += BLOB_HEADER.size
            if size > len(chain) - off:
                raise CopyoutError(f"a blob at byte {off} runs past the chain's end")
            blobs[blob_id] = chain[off:off + size]
            off += size
        if off == len(chain):
            break
        at = -(-off // SECTOR) * SECTOR
        if at >= len(chain):
            raise CopyoutError(f"the chain ends inside the padding after byte {off}")
    out = [IMAGE_HEADER.pack(IMAGE_MAGIC, IMAGE_VERSION, len(blobs), root)]
    for blob_id, data in blobs.items():
        out += [BLOB_HEADER.pack(blob_id, len(data)), data]
    return b"".join(out)


def guest_report(log: bytes) -> tuple[int, str, int | None, int | None]:
    """(size, sha256, build ms, save ms) as the guest printed them."""
    elf = ELF_RE.search(log)
    if not elf:
        raise CopyoutError('no "[selfbuild] elf" line: the guest did not build ritz1')
    saved = SAVED_RE.search(log)
    if not saved:
        raise CopyoutError('no "[selfbuild] saved" line: the guest did not save the ELF')
    build = BUILD_RE.search(log)
    return (int(elf.group(1)), elf.group(2).decode(),
            int(build.group(1)) if build else None, int(saved.group(1)))


def goliath_file(goliath: str, image: bytes, path: str) -> bytes:
    """The bytes of `path` in a goliath image, through the goliath CLI."""
    with tempfile.TemporaryDirectory() as tmp:
        store = os.path.join(tmp, "var.store")
        with open(store, "wb") as f:
            f.write(image)
        env = dict(os.environ, GOLIATH_STORE=store)
        ls = subprocess.run([goliath, "ls", path], env=env, capture_output=True)
        fields = ls.stdout.split()
        if ls.returncode != 0 or len(fields) < 3:
            raise CopyoutError(f"{path} is not in the disk's image: "
                               f"{(ls.stderr or ls.stdout).decode(errors='replace').strip()}")
        get = subprocess.run([goliath, "get", fields[0].decode()], env=env, capture_output=True)
        if get.returncode != 0:
            raise CopyoutError(f"goliath get {path} failed: "
                               f"{get.stderr.decode(errors='replace').strip()}")
        return get.stdout


def copyout(log: bytes, disk: bytes, goliath: str) -> tuple[bytes, str]:
    """The ELF, checked against the guest's size and sha256, and a summary."""
    size, sha, build_ms, save_ms = guest_report(log)
    elf = goliath_file(goliath, chain_image(disk_image(disk)), IMAGE_PATH)
    if len(elf) != size:
        raise CopyoutError(f"the disk's ritz1.harland is {len(elf)} bytes, the guest's {size}")
    got = hashlib.sha256(elf).hexdigest()
    if got != sha:
        raise CopyoutError(f"the disk's ritz1.harland has sha256 {got}, the guest's {sha}")
    summary = (f"selfbuild: guest build {build_ms} ms; saved to /var in {save_ms} ms; "
               f"ritz1.harland {size} bytes sha256 {sha}")
    return elf, summary


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("log")
    ap.add_argument("disk")
    ap.add_argument("out")
    ap.add_argument("--goliath", required=True, help="the host goliath CLI")
    args = ap.parse_args(argv)
    with open(args.log, "rb") as f:
        log = f.read()
    with open(args.disk, "rb") as f:
        disk = f.read()
    try:
        elf, summary = copyout(log, disk, args.goliath)
    except CopyoutError as e:
        print(f"FAIL: copy-out: {e}")
        return 1
    with open(args.out, "wb") as f:
        f.write(elf)
    print(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
