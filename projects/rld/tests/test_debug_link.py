"""A debug object keeps its DWARF through the link: `.debug_line` survives
as a non-allocated section whose addresses are relocated to the linked
symbols (AGAST #5628)."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from oracle import (LINUX_BIN_FLAGS, compile_ll, link_rld, read_executable, tool)

SHF_ALLOC = 0x2

DEBUG_IR = """\
target triple = "x86_64-unknown-linux-gnu"

define i32 @_start() !dbg !6 {
entry:
  %x = add i32 1, 2, !dbg !7
  ret i32 %x, !dbg !8
}

!llvm.dbg.cu = !{!0}

!0 = distinct !DICompileUnit(language: DW_LANG_C, file: !1, producer: "ritz1", isOptimized: false, runtimeVersion: 0, emissionKind: FullDebug)
!1 = !DIFile(filename: "hello.ritz", directory: "/src")
!2 = !DISubroutineType(types: !3)
!3 = !{}
!4 = !{i32 7, !"Dwarf Version", i32 5}
!5 = !{i32 2, !"Debug Info Version", i32 3}
!6 = distinct !DISubprogram(name: "_start", scope: !1, file: !1, line: 3, type: !2, scopeLine: 3, spFlags: DISPFlagDefinition, unit: !0)
!7 = !DILocation(line: 4, column: 3, scope: !6)
!8 = !DILocation(line: 5, column: 3, scope: !6)
"""


@pytest.fixture(scope="module")
def rld() -> Path:
    path = tool("RLD", "rld", "rld")
    if path is None:
        pytest.fail("rld is not built: run ./rz build rld first")
    return path


@pytest.fixture(scope="module")
def rllvm() -> Path:
    path = tool("RLLVM", "rllvm", "rllvm")
    if path is None:
        pytest.fail("rllvm is not built: run ./rz build rllvm first")
    return path


def sections(data: bytes) -> dict[str, tuple]:
    shoff = int.from_bytes(data[0x28:0x30], "little")
    shentsize = int.from_bytes(data[0x3a:0x3c], "little")
    shnum = int.from_bytes(data[0x3c:0x3e], "little")
    shstrndx = int.from_bytes(data[0x3e:0x40], "little")
    headers = [struct.unpack_from("<IIQQQQ", data, shoff + i * shentsize)
               for i in range(shnum)]
    table = headers[shstrndx]
    names = data[table[4]:table[4] + table[5]]

    def name(h) -> str:
        end = names.index(b"\0", h[0])
        return names[h[0]:end].decode()

    return {name(h): h for h in headers}


def test_debug_line_survives_the_link(rld, rllvm, tmp_path):
    src = tmp_path / "d.ll"
    src.write_text(DEBUG_IR)
    obj = compile_ll(rllvm, src, LINUX_BIN_FLAGS, tmp_path / "d.o")
    out = tmp_path / "d.out"
    r = link_rld(rld, [obj], out)
    assert r.returncode == 0, f"rld: {r.stderr}"
    data = out.read_bytes()
    s = sections(data)
    assert ".debug_line" in s, ".debug_line survives the link"
    h = s[".debug_line"]
    assert (h[2] & SHF_ALLOC) == 0, "the line table is not loaded"
    off, size = h[4], h[5]
    section = data[off:off + size]
    assert b"hello.ritz" in section, "the file table survived"
    # set_address's operand is the linked _start address, not the object's
    # zero placeholder: rld applied the R_X86_64_64.
    header_length = struct.unpack_from("<I", data, off + 8)[0]
    program = off + 12 + header_length
    assert data[program:program + 3] == bytes([0, 9, 0x02]), "set_address opens the sequence"
    linked_at = struct.unpack_from("<Q", data, program + 3)[0]
    assert linked_at == read_executable(out).symbols["_start"][0], "the sequence starts at _start"
