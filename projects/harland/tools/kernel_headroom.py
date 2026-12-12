#!/usr/bin/env python3
"""Print where a kernel ELF's image ends and how much room it has left.

The image is every PT_LOAD segment, .bss included, at its physical address.
It loads where it is linked while it ends below physical 8 MiB, where OVMF
keeps ACPI NVS; past that the UEFI loader places the higher half elsewhere
(docs/SYSTEM.md, "Kernel image"). The line says which of the two a boot
takes, and the headroom left before the first, which is the fast path.

Usage: kernel_headroom.py KERNEL.ELF
"""

import struct
import sys

PT_LOAD = 1
NVS_FLOOR = 0x800000
EHDR = struct.Struct("<16sHHIQQQIHHHHHH")
PHDR = struct.Struct("<IIQQQQQQ")


def image_end(path: str) -> int:
    """The end of the highest PT_LOAD segment's memory, as a physical address."""
    with open(path, "rb") as f:
        ehdr = EHDR.unpack(f.read(EHDR.size))
        phoff, phentsize, phnum = ehdr[5], ehdr[9], ehdr[10]
        end = 0
        for i in range(phnum):
            f.seek(phoff + i * phentsize)
            p_type, _, _, _, p_paddr, _, p_memsz, _ = PHDR.unpack(f.read(PHDR.size))
            if p_type == PT_LOAD:
                end = max(end, p_paddr + p_memsz)
        return end


def report(path: str) -> str:
    end = image_end(path)
    if end <= NVS_FLOOR:
        return f"kernel image ends at {end:#x}: {NVS_FLOOR - end:,} B below physical 8 MiB"
    return f"kernel image ends at {end:#x}: {end - NVS_FLOOR:,} B past physical 8 MiB (the loader places the higher half)"


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    print(report(argv[1]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
