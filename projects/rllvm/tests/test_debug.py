"""Debug metadata reaches the object: a module with DWARF compile-unit,
subprogram and location records compiles to an object holding a DWARF 5
`.debug_line`, and a module without them holds none (AGAST #5628)."""

from __future__ import annotations

from pathlib import Path

from conftest import run

# The shape ritz1 emits (projects/ritz/ritz1/src/emitter_debug.ritz): one
# compile unit, one file, one subprogram, a location per statement.
DEBUG_IR = """\
target triple = "x86_64-unknown-linux-gnu"

define i32 @main() !dbg !6 {
entry:
  %x = add i32 1, 2, !dbg !7
  ret i32 %x, !dbg !8
}

!llvm.dbg.cu = !{!0}
!llvm.module.flags = !{!4, !5}

!0 = distinct !DICompileUnit(language: DW_LANG_C, file: !1, producer: "ritz1", isOptimized: false, runtimeVersion: 0, emissionKind: FullDebug)
!1 = !DIFile(filename: "hello.ritz", directory: "/src")
!2 = !DISubroutineType(types: !3)
!3 = !{}
!4 = !{i32 7, !"Dwarf Version", i32 5}
!5 = !{i32 2, !"Debug Info Version", i32 3}
!6 = distinct !DISubprogram(name: "main", scope: !1, file: !1, line: 3, type: !2, scopeLine: 3, spFlags: DISPFlagDefinition, unit: !0)
!7 = !DILocation(line: 4, column: 3, scope: !6)
!8 = !DILocation(line: 5, column: 3, scope: !6)
"""

PLAIN_IR = """\
target triple = "x86_64-unknown-linux-gnu"

define i32 @main() {
entry:
  ret i32 0
}
"""

SHF_ALLOC = 0x2
DW_LNE_set_address = 0x02


def sections(path: Path) -> tuple[bytes, dict[str, tuple]]:
    """The bytes of an ELF64 image and its section headers by name."""
    data = path.read_bytes()
    assert data[:4] == b"\x7fELF", f"{path}: not ELF"
    shoff = int.from_bytes(data[0x28:0x30], "little")
    shentsize = int.from_bytes(data[0x3a:0x3c], "little")
    shnum = int.from_bytes(data[0x3c:0x3e], "little")
    shstrndx = int.from_bytes(data[0x3e:0x40], "little")
    headers = [tuple(int.from_bytes(data[shoff + i * shentsize + at:][:width], "little")
                     for at, width in ((0, 4), (4, 4), (8, 8), (16, 8), (24, 8), (32, 8)))
               for i in range(shnum)]
    table = headers[shstrndx]
    names = data[table[4]:table[4] + table[5]]

    def name(h) -> str:
        end = names.index(b"\0", h[0])
        return names[h[0]:end].decode()

    return data, {name(h): h for h in headers}


def compile(rllvm_bin, tmp_path: Path, text: str) -> Path:
    src = tmp_path / "m.ll"
    src.write_text(text)
    obj = tmp_path / "m.o"
    p = run([rllvm_bin, "-c", "--target=x86_64-unknown-linux-gnu", "-ffreestanding", str(src), "-o", str(obj)])
    assert p.returncode == 0, p.stderr
    return obj


def test_debug_metadata_makes_a_dwarf5_line_table(rllvm_bin, tmp_path):
    data, s = sections(compile(rllvm_bin, tmp_path, DEBUG_IR))
    assert ".debug_line" in s, "a module with DI has .debug_line"
    h = s[".debug_line"]
    assert (h[2] & SHF_ALLOC) == 0, ".debug_line is not allocated"
    off: int = h[4]
    size: int = h[5]
    unit_length = int.from_bytes(data[off:off + 4], "little")
    version = int.from_bytes(data[off + 4:off + 6], "little")
    address_size = data[off + 6]
    segment = data[off + 7]
    assert version == 5, "DWARF 5"
    assert address_size == 8, "64-bit addresses"
    assert segment == 0, "no segments"
    assert unit_length == size - 4, "the unit fills the section"
    assert b"hello.ritz" in data[off:off + size], "the file table names the source"
    # The program starts after the header and opens with a set_address whose
    # width is the address size.
    header_length = int.from_bytes(data[off + 8:off + 12], "little")
    program = off + 12 + header_length
    assert data[program:program + 3] == bytes([0, 9, DW_LNE_set_address]), "set_address opens the sequence"


def test_no_debug_metadata_makes_no_line_table(rllvm_bin, tmp_path):
    _, s = sections(compile(rllvm_bin, tmp_path, PLAIN_IR))
    assert ".debug_line" not in s, "no DI, no line table"
