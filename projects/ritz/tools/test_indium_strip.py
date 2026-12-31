#!/usr/bin/env python3
"""A program staged at /bin carries no symbol or line table (projects/indium/tools/elf_strip.py).

Nothing on Harland reads a user program's `.symtab` or `.debug_line`: the
kernel loads a program by its program headers, and rdb and rprof are host
tools that read the unstripped file the build leaves in the package's
build/debug. So `indium_build.py stage` copies a /bin program without the
sections no segment loads. /test keeps them: a host profiler reads a staged
fixture by its path.

Run with:
    python3 -m pytest projects/ritz/tools/test_indium_strip.py -q
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
INDIUM_TOOLS = REPO / "projects" / "indium" / "tools"

sys.path.insert(0, str(INDIUM_TOOLS))
import elf_strip  # noqa: E402
import indium_build  # noqa: E402
from case_table import assert_rows  # noqa: E402

pytestmark = pytest.mark.unit

EHDR = struct.Struct("<16sHHIQQQIHHHHHH")
PHDR = struct.Struct("<IIQQQQQQ")
SHDR = struct.Struct("<IIQQQQIIQQ")
PT_LOAD, PT_NOTE = 1, 4
SHT_PROGBITS, SHT_SYMTAB, SHT_STRTAB, SHT_RELA, SHT_NOTE, SHT_NOBITS, SHT_DYNSYM = 1, 2, 3, 4, 7, 8, 11
SHF_WRITE, SHF_ALLOC, SHF_EXECINSTR, SHF_INFO_LINK = 1, 2, 4, 0x40
IDENT = b"\x7fELF\x02\x01\x01" + bytes(9)
TEXT = bytes(range(1, 41))
DYNSTR = b"\0start\0"
DYNSYM = bytes(24) + struct.pack("<IBBHQQ", 1, 0x12, 0, 1, 0x1000, 40)
RELA = struct.pack("<QQq", 0x1000, 8, 0x1000)
LINES = b"line-table" * 30
SYMTAB = bytes(24) * 9
STRTAB = b"\0" + b"a_long_symbol_name\0" * 9


NOTE = b"harland-abi-note-24bytes"


def program(*, extra: bytes = b"", note: bool = False) -> bytes:
    """A PIE as rld lays one out: the loaded sections, then `.debug_line`,
    `.symtab`, `.strtab` and `.shstrtab`, then the section headers. `.bss`
    takes no file bytes; `.rela.dyn` and `.dynsym` name sections by index.
    With `note`, a PT_NOTE segment and its unloaded `.note.harland` section
    follow `.debug_line`, where rld puts its ABI note."""
    rows = [
        (b"", 0, 0, 0, 0, 0, 0, 0, b""),
        (b".text", SHT_PROGBITS, SHF_ALLOC | SHF_EXECINSTR, 0x1000, 0, 0, 16, 0, TEXT),
        (b".dynstr", SHT_STRTAB, SHF_ALLOC, 0x1100, 0, 0, 1, 0, DYNSTR),
        (b".dynsym", SHT_DYNSYM, SHF_ALLOC, 0x1200, 2, 1, 8, 24, DYNSYM),
        (b".rela.dyn", SHT_RELA, SHF_ALLOC | SHF_INFO_LINK, 0x1300, 3, 1, 8, 24, RELA),
        (b".bss", SHT_NOBITS, SHF_ALLOC | SHF_WRITE, 0x2000, 0, 0, 8, 0, b""),
        (b".debug_line", SHT_PROGBITS, 0, 0, 0, 0, 1, 0, LINES),
    ]
    if note:
        rows.append((b".note.harland", SHT_NOTE, 0, 0, 0, 0, 4, 0, NOTE))
    symtab = len(rows)
    rows += [
        (b".symtab", SHT_SYMTAB, 0, 0, symtab + 1, 1, 8, 24, SYMTAB),
        (b".strtab", SHT_STRTAB, 0, 0, 0, 0, 1, 0, STRTAB),
    ]
    shstrtab, name_at = b"", []
    for row in rows + [(b".shstrtab",)]:
        name_at.append(len(shstrtab))
        shstrtab += row[0] + b"\0"
    rows.append((b".shstrtab", SHT_STRTAB, 0, 0, 0, 0, 1, 0, shstrtab))
    phnum = 3 if note else 2
    at = EHDR.size + phnum * PHDR.size
    offsets = []
    for row in rows:
        offsets.append(at)
        at += len(row[8])
    loaded_end = offsets[5]
    shoff = at + len(extra)
    table = b"".join(
        SHDR.pack(name_at[i], kind, flags, addr, offsets[i],
                  4096 if kind == SHT_NOBITS else len(body), link, info, align, entsize)
        for i, (_, kind, flags, addr, link, info, align, entsize, body) in enumerate(rows))
    ehdr = EHDR.pack(IDENT, 3, 62, 1, 0x1000, EHDR.size, shoff, 0, EHDR.size, PHDR.size, phnum,
                     SHDR.size, len(rows), len(rows) - 1)
    phdrs = (PHDR.pack(PT_LOAD, 5, 0, 0, 0, loaded_end, loaded_end, 0x1000)
             + PHDR.pack(PT_LOAD, 6, loaded_end, 0x2000, 0x2000, 0, 4096, 0x1000))
    if note:
        phdrs += PHDR.pack(PT_NOTE, 4, offsets[7], 0, 0, len(NOTE), len(NOTE), 4)
    return ehdr + phdrs + b"".join(row[8] for row in rows) + extra + table


def sections(image: bytes) -> dict[str, tuple]:
    """{name: (type, flags, offset, size, link, info)} of `image`, with the
    names its own `.shstrtab` gives."""
    h = EHDR.unpack_from(image)
    shoff, shnum, shstrndx = h[6], h[12], h[13]
    raw = [SHDR.unpack_from(image, shoff + i * SHDR.size) for i in range(shnum)]
    strings = image[raw[shstrndx][4]:raw[shstrndx][4] + raw[shstrndx][5]]
    out = {}
    for s in raw:
        name = strings[s[0]:strings.index(b"\0", s[0])].decode()
        out[name] = (s[1], s[2], s[4], s[5], s[6], s[7])
    return out


def order(image: bytes) -> list[str]:
    return list(sections(image))


def test_strip_drops_what_no_segment_loads():
    """`.debug_line`, `.symtab` and `.strtab` go; what a segment loads stays
    where it was, so every program header still holds."""
    image = program()
    out = elf_strip.strip(image)
    assert order(out) == ["", ".text", ".dynstr", ".dynsym", ".rela.dyn", ".bss", ".shstrtab"]
    assert len(out) < len(image) - len(LINES) - len(SYMTAB) - len(STRTAB) + 64
    loaded_end = EHDR.size + 2 * PHDR.size + len(TEXT + DYNSTR + DYNSYM + RELA)
    assert out[EHDR.size:loaded_end] == image[EHDR.size:loaded_end], "headers and loaded bytes"
    was, now = sections(image), sections(out)
    for name in (".text", ".dynstr", ".dynsym", ".rela.dyn", ".bss"):
        assert now[name][:4] == was[name][:4], name
    assert LINES not in out and b"a_long_symbol_name" not in out


def test_strip_renumbers_the_sections_a_kept_one_names():
    """`.dynsym` names its strings and `.rela.dyn` its symbols by section
    index; `.bss` takes no file bytes and the file does not grow for it."""
    out = elf_strip.strip(program())
    names = order(out)
    now = sections(out)
    assert names[now[".dynsym"][4]] == ".dynstr"
    assert names[now[".rela.dyn"][4]] == ".dynsym"
    assert names[now[".rela.dyn"][5]] == ".text", "SHF_INFO_LINK: the section it patches"
    assert now[".bss"][3] == 4096 and len(out) < 4096
    assert names[EHDR.unpack_from(out)[13]] == ".shstrtab"


def test_strip_moves_a_note_segment_from_behind_the_line_table():
    """rld writes its ABI note after every section's bytes, in a PT_NOTE no
    PT_LOAD holds: the note follows the loaded bytes, its program header and
    section say where, and the line table before it is gone."""
    image = program(note=True)
    out = elf_strip.strip(image)
    assert order(out) == ["", ".text", ".dynstr", ".dynsym", ".rela.dyn", ".bss",
                          ".note.harland", ".shstrtab"]
    kind, _, offset, _, _, filesz, _, _ = PHDR.unpack_from(out, EHDR.size + 2 * PHDR.size)
    assert (kind, filesz) == (PT_NOTE, len(NOTE)) and offset % 4 == 0
    assert out[offset:offset + filesz] == NOTE
    assert sections(out)[".note.harland"][2:4] == (offset, len(NOTE))
    assert LINES not in out and len(out) < len(image) - len(LINES)
    assert elf_strip.strip(out) == out
    was = PHDR.unpack_from(image, EHDR.size + 2 * PHDR.size)[2]
    cut = _with(image, EHDR.size + 2 * PHDR.size + 32, "<Q", len(image))   # the note's p_filesz
    with pytest.raises(elf_strip.StripError):
        elf_strip.strip(cut)
    assert was > offset


def test_strip_is_idempotent_and_leaves_a_stripped_file_alone():
    once = elf_strip.strip(program())
    assert elf_strip.strip(once) == once
    no_table = bytearray(program())
    struct.pack_into("<Q", no_table, 40, 0)      # e_shoff
    struct.pack_into("<HH", no_table, 60, 0, 0)  # e_shnum, e_shstrndx
    assert elf_strip.strip(bytes(no_table)) == bytes(no_table)


def test_strip_passes_through_what_is_not_an_elf64():
    def unchanged(data: bytes) -> None:
        assert elf_strip.strip(data) == data

    assert_rows(unchanged, [
        ("empty", (b"",)),
        ("text", (b"ed.harland\n",)),
        ("script", (b"#!/bin/rzsh\n",)),
        ("short", (b"\x7fELF",)),
        ("elf32", (b"\x7fELF\x01\x01\x01" + bytes(60),)),
    ])


def _with(image: bytes, offset: int, fmt: str, *values) -> bytes:
    out = bytearray(image)
    struct.pack_into(fmt, out, offset, *values)
    return bytes(out)


def _shdr_at(image: bytes, index: int) -> int:
    return EHDR.unpack_from(image)[6] + index * SHDR.size


def test_strip_refuses_a_damaged_elf():
    """A file that says it is an ELF and is not whole is a failed link: it
    is refused, never read past its end and never staged as it is."""
    im = program()
    text = _shdr_at(im, 1)

    def refused(damaged: bytes) -> None:
        try:
            elf_strip.strip(damaged)
        except elf_strip.StripError:
            return
        raise AssertionError("stripped, not refused")

    assert_rows(refused, [
        ("shoff", (_with(im, 40, "<Q", len(im) - 8),)),             # e_shoff past the end
        ("shnum", (_with(im, 60, "<H", 0xFFFF),)),                  # e_shnum past the end
        ("shstrndx", (_with(im, 62, "<H", 40),)),                   # e_shstrndx out of range
        ("shentsize", (_with(im, 58, "<H", 8),)),                   # e_shentsize too small
        ("phoff", (_with(im, 32, "<Q", len(im)),)),                 # e_phoff past the end
        ("section", (_with(im, text + 24, "<QQ", 1 << 62, 1 << 62),)),  # .text past the end
        ("name", (_with(im, text, "<I", 1 << 30),)),                # a name past .shstrtab
        ("segment", (_with(im, EHDR.size + 8, "<Q", 1 << 60),)),    # a segment past the end
        ("cut", (im[:len(im) - 40],)),                              # a cut table
    ])


def test_strip_keeps_a_loaded_byte_that_follows_an_unloaded_section():
    """The file is cut after the last byte a segment or a kept section
    holds, wherever the unloaded sections sit."""
    image = program(extra=b"TAIL")
    tail = image.index(b"TAIL")
    moved = _with(image, EHDR.size + PHDR.size + 8, "<Q", tail)        # 2nd segment's p_offset
    moved = _with(moved, EHDR.size + PHDR.size + 32, "<Q", 4)          # its p_filesz
    out = elf_strip.strip(moved)
    assert out[:tail + 4] == moved[:40] + out[40:64] + moved[64:tail + 4]
    assert order(out)[-1] == ".shstrtab" and ".symtab" not in order(out)


def stage_pair(tmp_path, data: bytes, *, strip: bool) -> tuple[Path, Path]:
    src, dest = tmp_path / "cat.elf", tmp_path / "staged.elf"
    src.write_bytes(data)
    assert indium_build.stage_one(src, dest, "", strip=strip)
    return src, dest


def test_stage_strips_a_bin_program_and_leaves_the_build_output(tmp_path):
    image = program()
    src, dest = stage_pair(tmp_path, image, strip=True)
    assert dest.read_bytes() == elf_strip.strip(image)
    assert src.read_bytes() == image, "rdb and rprof read the package's build/debug file"
    assert dest.stat().st_mode & 0o777 == 0o755


def test_stage_keeps_a_test_fixtures_tables(tmp_path):
    image = program()
    _, dest = stage_pair(tmp_path, image, strip=False)
    assert dest.read_bytes() == image


def test_stage_fails_on_a_damaged_program(tmp_path, capsys):
    src, dest = tmp_path / "cat.elf", tmp_path / "staged.elf"
    src.write_bytes(program()[:-40])
    assert not indium_build.stage_one(src, dest, "", strip=True)
    assert "FAIL: cat.elf" in capsys.readouterr().out
    assert not dest.exists()


def test_only_bin_is_stripped():
    assert indium_build.STRIPPED_DIRS == (indium_build.BIN_DIR,)
