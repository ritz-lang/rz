#!/usr/bin/env python3
"""Grow a kernel ELF's last PT_LOAD segment's p_memsz by N bytes, in place.

The UEFI loader zeroes a segment up to p_memsz and sizes the range it claims
from it, so the kernel image ends N bytes later without a rebuild. The kernel
never reads the padding. Used by test_esp_initramfs_boot.sh (mode big) to boot
an image that ends past 8 MiB, where OVMF keeps ACPI NVS.

Usage: pad_kernel_bss.py KERNEL.ELF BYTES
"""

import struct
import sys

PT_LOAD = 1
EHDR = struct.Struct("<16sHHIQQQIHHHHHH")
PHDR = struct.Struct("<IIQQQQQQ")


def pad(path: str, extra: int) -> int:
    """Pad the last PT_LOAD of the ELF64 at path; return its new p_memsz."""
    with open(path, "r+b") as f:
        ehdr = EHDR.unpack(f.read(EHDR.size))
        phoff, phentsize, phnum = ehdr[5], ehdr[9], ehdr[10]
        last = None
        for i in range(phnum):
            at = phoff + i * phentsize
            f.seek(at)
            ph = list(PHDR.unpack(f.read(PHDR.size)))
            if ph[0] == PT_LOAD and (last is None or ph[3] >= last[1][3]):
                last = (at, ph)
        if last is None:
            raise SystemExit(f"{path}: no PT_LOAD segment")
        at, ph = last
        ph[6] += extra
        f.seek(at)
        f.write(PHDR.pack(*ph))
        return ph[6]


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    print(f"{argv[1]}: last PT_LOAD p_memsz now {pad(argv[1], int(argv[2]))}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
