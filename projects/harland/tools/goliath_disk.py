#!/usr/bin/env python3
"""Read the goliath tree a kfs storage disk holds, on the host.

kfs saves a persistent subtree (/var, /home) to a block device through
goliath's block_store (projects/goliath/src/block_store.ritz): two slot
headers at sectors 0 and 1, the valid one with the highest generation naming
a chain of goliath images (format version 3; version 2 named one image, a
chain of one). The chain's first image is the whole tree; each later one, on
the sector after the previous one's end, holds the blobs one save changed,
and the last one's root is the tree's root. This module is the one host-side
decoder of that format: selfbuild_copyout.py and test_tier1_boot.sh both
use it.

    goliath_disk.py entries RAW
        print the tree's paths (directories end in "/"), one per line,
        indented two spaces, under a summary line

Exit: 0 printed; 1 the disk holds no readable tree (the reason is printed).
Standard library only.
"""

from __future__ import annotations

import struct
import sys
from collections.abc import Iterator

SECTOR = 512
MAGIC = b"GOLIATHB"
# 3: the header names a chain of images (2: one image, a chain of one)
VERSIONS = (2, 3)
HEADERS = 2
CHECKSUM_AT = 504
FNV_OFFSET = 0xCBF29CE484222325
FNV_PRIME = 0x100000001B3
U64 = (1 << 64) - 1

IMAGE_MAGIC = b"GOLIATHS"
IMAGE_VERSION = 1
IMAGE_HEADER = struct.Struct("<8sII32s")  # magic, version, count, root
BLOB_HEADER = struct.Struct("<32sQ")  # id, size

# A directory blob (goliath tree): a u32 count, then fixed-size entries of a
# NUL-padded name, a kind byte (1: directory) and the child's blob id.
DIR_COUNT = struct.Struct("<I")
DIR_ENTRY = 320
DIR_NAME = 256
DIR_KIND_AT = 257
DIR_ID_AT = 258
KIND_DIR = 1


class DiskError(Exception):
    """Why the disk holds no readable tree."""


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
    if struct.unpack_from("<Q", sector, CHECKSUM_AT)[0] != fnv1a64(
        sector[:CHECKSUM_AT]
    ):
        return None
    version, size, gen, lba, length = struct.unpack_from("<IIQQQ", sector, 8)
    if version not in VERSIONS or size != SECTOR:
        return None
    if gen == 0 or length == 0 or lba < HEADERS or lba + -(-length // SECTOR) > sectors:
        return None
    return gen, lba, length


def newest_header(disk: bytes) -> tuple[int, int, int]:
    """The newest valid slot header's (generation, chain_lba, chain_len)."""
    sectors = len(disk) // SECTOR
    found = [
        h
        for h in (
            header(disk[i * SECTOR : (i + 1) * SECTOR], sectors)
            for i in range(min(HEADERS, sectors))
        )
        if h
    ]
    if not found:
        raise DiskError("the disk holds no valid goliath slot header (was it saved?)")
    return max(found)


def disk_image(disk: bytes) -> bytes:
    """The chain of goliath images the disk's newest valid slot header names."""
    _, lba, length = newest_header(disk)
    return disk[lba * SECTOR : lba * SECTOR + length]


def chain_blobs(chain: bytes) -> tuple[bytes, dict[bytes, bytes]]:
    """(root, blobs) of a chain: every blob of its images, each image
    starting on a sector boundary and the last ending at the chain's end,
    under the last one's root. A later image's blob replaces an earlier one
    of the same id (the same bytes: ids are content hashes)."""
    blobs: dict[bytes, bytes] = {}
    at = 0
    while True:
        if len(chain) - at < IMAGE_HEADER.size:
            raise DiskError(f"the chain is cut short at byte {at}")
        magic, version, count, root = IMAGE_HEADER.unpack_from(chain, at)
        if magic != IMAGE_MAGIC or version != IMAGE_VERSION:
            raise DiskError(f"no goliath image at byte {at} of the chain")
        off = at + IMAGE_HEADER.size
        for _ in range(count):
            if len(chain) - off < BLOB_HEADER.size:
                raise DiskError(f"the chain is cut short at byte {off}")
            blob_id, size = BLOB_HEADER.unpack_from(chain, off)
            off += BLOB_HEADER.size
            if size > len(chain) - off:
                raise DiskError(f"a blob at byte {off} runs past the chain's end")
            blobs[blob_id] = chain[off : off + size]
            off += size
        if off == len(chain):
            return root, blobs
        at = -(-off // SECTOR) * SECTOR
        if at >= len(chain):
            raise DiskError(f"the chain ends inside the padding after byte {off}")


def chain_image(chain: bytes) -> bytes:
    """One goliath image holding a chain's tree, as the goliath CLI loads a
    store file. The blobs the tree no longer reaches go too; loading frees
    them."""
    root, blobs = chain_blobs(chain)
    out = [IMAGE_HEADER.pack(IMAGE_MAGIC, IMAGE_VERSION, len(blobs), root)]
    for blob_id, data in blobs.items():
        out += [BLOB_HEADER.pack(blob_id, len(data)), data]
    return b"".join(out)


def entries(root: bytes, blobs: dict[bytes, bytes]) -> Iterator[str]:
    """Every path under `root`, depth first, a directory's ending in "/".
    A directory whose blob is missing or cut short lists what it holds."""

    def walk(blob: bytes, path: str, seen: frozenset[bytes]) -> Iterator[str]:
        if len(blob) < DIR_COUNT.size:
            return
        (n,) = DIR_COUNT.unpack_from(blob, 0)
        for i in range(n):
            e = blob[
                DIR_COUNT.size + i * DIR_ENTRY : DIR_COUNT.size + (i + 1) * DIR_ENTRY
            ]
            if len(e) < DIR_ENTRY:
                return
            name = e[:DIR_NAME].split(b"\0", 1)[0].decode(errors="replace")
            kind, child = e[DIR_KIND_AT], e[DIR_ID_AT : DIR_ID_AT + 32]
            p = path + "/" + name
            yield p + ("/" if kind == KIND_DIR else "")
            if kind == KIND_DIR and child in blobs and child not in seen:
                yield from walk(blobs[child], p, seen | {child})

    yield from walk(blobs.get(root, b""), "", frozenset({root}))


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] != "entries":
        print("usage: goliath_disk.py entries RAW", file=sys.stderr)
        return 2
    with open(argv[1], "rb") as f:
        disk = f.read()
    try:
        gen, _, length = newest_header(disk)
        root, blobs = chain_blobs(disk_image(disk))
    except DiskError as e:
        print(f"no readable goliath tree on the disk: {e}")
        return 1
    print(f"goliath chain: generation {gen}, {length} bytes, {len(blobs)} blobs")
    for path in entries(root, blobs):
        print("  " + path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
