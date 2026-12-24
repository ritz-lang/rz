#!/usr/bin/env python3
"""elf_strip.py - a program without the sections no segment loads.

A linked Harland program ends with what a debugger reads and the system does
not: `.debug_line`, `.symtab` and `.strtab`, a third to a half of the file.
The kernel loads a program by its program headers alone, so the image ships
each /bin program without them (indium_build.py stage); the file the build
wrote stays whole in the package's build/debug, which is the one rdb and
rprof are given.

`strip(data)` keeps the file up to the last byte a PT_LOAD segment or a
loaded (SHF_ALLOC) section holds, then the bytes of each other segment that
followed the unloaded sections (rld's PT_NOTE), and writes after them a
section table of the sections kept and their names. No loaded byte moves, so
the ELF header's entry and every PT_LOAD hold as they were. Bytes that are
not a 64-bit little-endian ELF, or an ELF with no section table, come back
as they are; a file that says it is such an ELF and is not whole raises
StripError.

  elf_strip.py IN OUT     write IN, stripped, to OUT

Standard library only.
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

MAGIC = b"\x7fELF"
ELFCLASS64 = 2
ELFDATA2LSB = 1
EHDR = struct.Struct("<16sHHIQQQIHHHHHH")
PHDR = struct.Struct("<IIQQQQQQ")
SHDR = struct.Struct("<IIQQQQIIQQ")
PT_LOAD = 1
PAGE = 4096
# Where p_offset sits in a program header.
P_OFFSET_AT = 8
SHT_NOBITS = 8
SHT_REL = 9
SHT_RELA = 4
SHF_ALLOC = 0x2
SHF_INFO_LINK = 0x40
SHSTRTAB = b".shstrtab"
SHT_STRTAB = 3
TABLE_ALIGN = 8
# Where e_shoff, and e_shnum with e_shstrndx, sit in the ELF header.
E_SHOFF_AT = 40
E_SHNUM_AT = 60


class StripError(Exception):
    """The file names itself an ELF and its tables do not fit in it."""


def _is_elf64(data: bytes) -> bool:
    return (len(data) >= EHDR.size and data[:4] == MAGIC
            and data[4] == ELFCLASS64 and data[5] == ELFDATA2LSB)


def _table(data: bytes, offset: int, count: int, entry: struct.Struct, what: str) -> list[tuple]:
    """`count` entries of `entry` at `offset`; StripError when they pass the end."""
    if offset + count * entry.size > len(data):
        raise StripError(f"the {what} table passes the end of the file")
    return [entry.unpack_from(data, offset + i * entry.size) for i in range(count)]


def _name(strings: bytes, at: int) -> bytes:
    end = strings.find(b"\0", at) if at < len(strings) else -1
    if end < 0:
        raise StripError("a section's name passes the end of .shstrtab")
    return strings[at:end]


def strip(data: bytes) -> bytes:
    """`data` without the sections no segment loads (see the module)."""
    if not _is_elf64(data):
        return data
    (_, _, _, _, _, phoff, shoff, _, ehsize, phentsize, phnum,
     shentsize, shnum, shstrndx) = EHDR.unpack_from(data)
    if shoff == 0 or shnum == 0:
        return data
    if shentsize != SHDR.size or (phnum and phentsize != PHDR.size):
        raise StripError("a table entry is not an ELF64 one's size")
    if shstrndx >= shnum:
        raise StripError("e_shstrndx names no section")
    sections = _table(data, shoff, shnum, SHDR, "section")
    segments = _table(data, phoff, phnum, PHDR, "program header")
    names_at, names_size = sections[shstrndx][4], sections[shstrndx][5]
    if names_at + names_size > len(data):
        raise StripError(".shstrtab passes the end of the file")
    strings = data[names_at:names_at + names_size]

    end = max(ehsize, phoff + phnum * PHDR.size)
    for seg in segments:
        if seg[0] == PT_LOAD:
            end = max(end, seg[2] + seg[5])
    for s in sections[1:]:
        if s[2] & SHF_ALLOC and s[1] != SHT_NOBITS:
            end = max(end, s[4] + s[5])
    if end > len(data):
        raise StripError("a segment or a loaded section passes the end of the file")
    out = bytearray(data[:end])

    moved = []      # (where a segment's bytes were, how many, where they are)
    for k, (kind, _, offset, _, _, filesz, _, align) in enumerate(segments):
        if kind == PT_LOAD or filesz == 0 or offset + filesz <= end:
            continue
        if offset < end or offset + filesz > len(data) or align > PAGE:
            raise StripError("a segment that is not loaded does not fit after the loaded bytes")
        out += bytes(-len(out) % max(align, 1))
        struct.pack_into("<Q", out, phoff + k * PHDR.size + P_OFFSET_AT, len(out))
        moved.append((offset, filesz, len(out)))
        out += data[offset:offset + filesz]

    keep = []       # (section index, its offset in the output)
    for i, s in enumerate(sections):
        if i == 0 or s[2] & SHF_ALLOC:
            keep.append((i, s[4]))
            continue
        for was, size, now in moved:
            if s[1] != SHT_NOBITS and was <= s[4] and s[4] + s[5] <= was + size:
                keep.append((i, now + s[4] - was))
                break

    renumbered = {old: new for new, (old, _) in enumerate(keep)}
    names = b"\0"
    headers = []
    for i, offset in keep:
        name, kind, flags, addr, _, size, link, info, align, entsize = sections[i]
        text = _name(strings, name)
        at = 0
        if text:
            at = len(names)
            names += text + b"\0"
        if kind in (SHT_REL, SHT_RELA) or flags & SHF_INFO_LINK:
            info = renumbered.get(info, 0)
        headers.append(SHDR.pack(at, kind, flags, addr, offset, size,
                                 renumbered.get(link, 0), info, align, entsize))
    shstr_name = len(names)
    names += SHSTRTAB + b"\0"
    headers.append(SHDR.pack(shstr_name, SHT_STRTAB, 0, 0, len(out), len(names), 0, 0, 1, 0))

    out += names
    out += bytes(-len(out) % TABLE_ALIGN)
    struct.pack_into("<Q", out, E_SHOFF_AT, len(out))
    struct.pack_into("<HH", out, E_SHNUM_AT, len(headers), len(headers) - 1)
    out += b"".join(headers)
    return bytes(out)


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: elf_strip.py IN OUT", file=sys.stderr)
        return 2
    try:
        Path(argv[2]).write_bytes(strip(Path(argv[1]).read_bytes()))
    except (OSError, StripError) as e:
        print(f"elf_strip: {argv[1]}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
