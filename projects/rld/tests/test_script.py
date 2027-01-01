"""rld -T SCRIPT against ld.lld -T SCRIPT (../../razm/DESIGN.md "Linker
scripts", "rld tests").

Each link is done by both, and the two executables must agree on the entry,
the PT_LOAD table (virtual and physical address, permissions, file and memory
size), which section each segment holds, and every segment's bytes, with no
masks. The kernel link is the eight kernel `.s` objects plus
`freestanding/kernel.ll` through the real `harland/kernel/linker.ld`.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

import pytest

from oracle import (CORPUS, PF_R, PF_W, PF_X, PT_LOAD, PROJECTS, RLLVM_CORPUS,
                    assemble, compile_ll, run, run_tool, tool)

SCRIPTS = CORPUS / "scripts"
KERNEL_SCRIPT = PROJECTS / "harland" / "kernel" / "linker.ld"
# The kernel files, in the order projects/harland/ritz.toml assembles them:
# razm's frozen copies, which its oracle already proves `as` and razm agree on.
KERNEL_S = PROJECTS / "razm" / "tests" / "corpus" / "kernel"
KERNEL_FILES = ["boot", "isr_stubs", "ap_trampoline", "syscall_entry",
                "proc_switch", "user_program", "driver_stub", "smp_user_stub"]
# freestanding_target for harland's kernel (rllvm's `kernel` profile).
KERNEL_FLAGS = ["-c", "-ffreestanding", "-fno-builtin", "-march=native", "-msha",
                "--target=x86_64-none-elf", "-mcmodel=kernel", "-mno-red-zone"]
# The `large` profile: the code-model = "large" bins, linked with runtime/harland/linker.ld.
LARGE_FLAGS = ["-c", "-ffreestanding", "-fno-builtin", "-march=native", "-msha",
               "--target=x86_64-unknown-none", "-mcmodel=large"]
# The Harland runtime shim (rllvm's `shim` profile is `-c` alone).
SHIM_FLAGS = ["-c"]
# The scripts the tree links with, besides the kernel's (DESIGN "Linker scripts").
RUNTIME_HARLAND = PROJECTS / "ritz" / "runtime" / "harland"
TREE_SCRIPTS = {
    "harland-linker_pie": RUNTIME_HARLAND / "linker_pie.ld",
    "prism-linker_pie": PROJECTS / "prism" / "linker_pie.ld",
    "harland-linker": RUNTIME_HARLAND / "linker.ld",
    "harland-user": RUNTIME_HARLAND / "user.ld",
    "harland-linker_spawned": RUNTIME_HARLAND / "linker_spawned.ld",
}
# The PIE script every Harland program links with, and the copies prism and
# rzsh keep beside their manifests.
PIE_SCRIPTS = [RUNTIME_HARLAND / "linker_pie.ld", PROJECTS / "prism" / "linker_pie.ld",
               PROJECTS / "rzsh" / "linker_pie.ld"]
PIE = ("--pie", "--no-dynamic-linker")
MULTIBOOT2_MAGIC = struct.pack("<I", 0xE85250D6)
MULTIBOOT_SEARCH = 32 * 1024
SHT_NOBITS = 8
SHF_ALLOC = 2


@dataclass(frozen=True)
class Section:
    name: str
    stype: int
    flags: int
    addr: int
    offset: int
    size: int


@dataclass(frozen=True)
class Load:
    flags: int
    offset: int
    vaddr: int
    paddr: int
    filesz: int
    memsz: int
    align: int


@dataclass(frozen=True)
class Elf:
    data: bytes
    entry: int
    loads: list[Load]
    sections: list[Section]
    symbols: dict[str, int]     # every named symbol: its value


def read_elf(path: Path) -> Elf:
    data = path.read_bytes()
    assert data[:4] == b"\x7fELF", f"{path}: not ELF"
    entry, phoff, shoff = struct.unpack_from("<QQQ", data, 24)
    phentsize, phnum, shentsize, shnum, shstrndx = struct.unpack_from("<HHHHH", data, 54)
    loads = []
    for i in range(phnum):
        ptype, *rest = struct.unpack_from("<IIQQQQQQ", data, phoff + i * phentsize)
        if ptype == PT_LOAD:
            loads.append(Load(*rest))
    headers = [struct.unpack_from("<IIQQQQIIQQ", data, shoff + i * shentsize)
               for i in range(shnum)]

    def name_at(table: int, at: int) -> str:
        off = headers[table][4] + at
        return data[off:data.index(b"\0", off)].decode()

    sections = [Section(name_at(shstrndx, h[0]), h[1], h[2], h[3], h[4], h[5])
                for h in headers[1:]]
    symbols = {}
    for h in headers:
        if h[1] != 2:   # SHT_SYMTAB
            continue
        for i in range(1, h[5] // 24):
            name, _, _, _, value, _ = struct.unpack_from("<IBBHQQ", data, h[4] + i * 24)
            if name:
                symbols[name_at(h[6], name)] = value
    return Elf(data, entry, loads, sections, symbols)


def load_table(e: Elf) -> list[tuple]:
    return [(p.vaddr, p.paddr, p.flags, p.filesz, p.memsz) for p in e.loads]


def segment_map(e: Elf) -> list[list[str]]:
    """Per PT_LOAD, the allocated sections with bytes or memory inside it."""
    out = []
    for p in e.loads:
        out.append([s.name for s in e.sections
                    if s.flags & SHF_ALLOC and s.size > 0
                    and p.vaddr <= s.addr and s.addr + s.size <= p.vaddr + p.memsz])
    return out


def segment_bytes(e: Elf) -> list[bytes]:
    return [e.data[p.offset:p.offset + p.filesz] for p in e.loads]


ABI_NOTE = struct.pack("<III", 8, 4, 1) + b"Harland\x00" + struct.pack("<I", 1)
SHT_NOTE = 7
PT_NOTE = 4


def abi_note_section(e: Elf) -> Section | None:
    found = [s for s in e.sections if s.name == ".note.harland"]
    if not found:
        return None
    assert len(found) == 1
    return found[0]


def program_notes(data: bytes) -> list[tuple[int, bytes]]:
    """Each PT_NOTE as (file offset, bytes)."""
    phoff, = struct.unpack_from("<Q", data, 32)
    phentsize, phnum = struct.unpack_from("<HH", data, 54)
    out = []
    for i in range(phnum):
        p_type, _, p_offset, _, _, p_filesz, _, _ = struct.unpack_from(
            "<IIQQQQQQ", data, phoff + i * phentsize)
        if p_type == PT_NOTE:
            out.append((p_offset, data[p_offset:p_offset + p_filesz]))
    return out


def assert_same_image(want: Elf, got: Elf) -> None:
    assert got.entry == want.entry, f"entry {got.entry:#x} vs {want.entry:#x}"
    assert load_table(got) == load_table(want)
    assert segment_map(got) == segment_map(want)
    for i, (a, b) in enumerate(zip(segment_bytes(want), segment_bytes(got))):
        assert a == b, f"PT_LOAD {i}: bytes differ"
    for p in got.loads:
        assert p.align == 0x1000 and p.offset % 0x1000 == p.vaddr % 0x1000
    # The allocated sections, the empty ones ld.lld keeps among them.
    assert alloc_table(got) == alloc_table(want)


def alloc_table(e: Elf) -> list[tuple]:
    return [(s.name, s.stype, s.flags, s.addr, s.size)
            for s in e.sections if s.flags & SHF_ALLOC]


@pytest.fixture(scope="module")
def rld() -> Path:
    path = tool("RLD", "rld", "rld")
    if path is None:
        pytest.fail("rld is not built: run ./rz build rld first")
    return path


def link_both(rld: Path, script: Path, objs: list[Path], tmp: Path,
              mode: tuple[str, ...] = ()):
    want, got = tmp / "lld.out", tmp / "rld.out"
    r = run_tool(["ld.lld", *mode, "-T", script, "-o", want, *objs])
    assert r.returncode == 0, f"ld.lld: {r.stderr}"
    r = run_tool([rld, *mode, "-T", script, "-o", got, *objs])
    assert r.returncode == 0, f"rld: exit {r.returncode}: {r.stderr}"
    return read_elf(want), read_elf(got), r


def assembler(name: str) -> Path | str:
    if name == "as":
        return "as"
    path = tool("RAZM", "razm", "razm")
    if path is None:
        pytest.xfail("razm is not built: run ./rz build razm")
    return path


def kernel_objects(producer: str, tmp: Path) -> list[Path]:
    asm = assembler(producer)
    objs = [assemble(asm, KERNEL_S / f"{f}.s", tmp / f"{f}.o") for f in KERNEL_FILES]
    objs.append(compile_ll("clang", RLLVM_CORPUS / "freestanding" / "kernel.ll",
                           KERNEL_FLAGS, tmp / "kernel.o"))
    objs.append(assemble("as", CORPUS / "kernel_stubs.s", tmp / "stubs.o"))
    return objs


@pytest.mark.parametrize("producer", ["as", "razm"])
def test_kernel_links_like_lld(rld, tmp_path, producer):
    want, got, r = link_both(rld, KERNEL_SCRIPT, kernel_objects(producer, tmp_path), tmp_path)
    assert r.stdout == "" and r.stderr == "", "the kernel script leaves no orphan"
    assert_same_image(want, got)
    # The boot sections run where they load; the kernel's load below its VMA.
    assert [p.vaddr == p.paddr for p in got.loads] == [p.vaddr == p.paddr for p in want.loads]
    at = got.data.find(MULTIBOOT2_MAGIC, 0, MULTIBOOT_SEARCH)
    assert at >= 0 and at % 8 == 0, "Multiboot2 header in the first 32 KiB, 8-aligned"
    assert at == want.data.find(MULTIBOOT2_MAGIC, 0, MULTIBOOT_SEARCH)
    # Every symbol the script assigns or provides has ld.lld's value.
    script_syms = {n for n in want.symbols if n.startswith("__") and n not in
                   ("__ritz_overflow_trap", "__ritz_sret_copy", "__ritz_sret_zero",
                    "__stack_chk_fail", "__stack_chk_guard")}
    assert script_syms, "ld.lld wrote the script's symbols"
    assert {n: got.symbols.get(n) for n in script_syms} == {n: want.symbols[n] for n in script_syms}


def program(tmp: Path) -> list[Path]:
    return [assemble("as", SCRIPTS / "program.s", tmp / "program.o")]


def program_and_provide(tmp: Path) -> list[Path]:
    return program(tmp) + [assemble("as", SCRIPTS / "provide.s", tmp / "provide.o")]


@pytest.mark.parametrize("name", list(TREE_SCRIPTS))
def test_tree_scripts_link_like_lld(rld, tmp_path, name):
    want, got, r = link_both(rld, TREE_SCRIPTS[name], program(tmp_path), tmp_path)
    assert_same_image(want, got)
    assert r.stderr == ""
    # .mydata is matched by no pattern in any of them: one line for it.
    orphans = [line for line in r.stdout.splitlines() if "orphan" in line]
    assert len(orphans) == 1 and ".mydata" in orphans[0], r.stdout


@pytest.mark.parametrize("name", list(TREE_SCRIPTS))
def test_debug_sections_are_no_orphans(rld, tmp_path, name):
    """Every Ritz object carries `.debug_line`. A section that is not
    allocated takes no address, so there is nothing for a script to place:
    rld reports only the allocated .mydata."""
    objs = program(tmp_path) + [assemble("as", SCRIPTS / "debug.s", tmp_path / "debug.o")]
    want, got, r = link_both(rld, TREE_SCRIPTS[name], objs, tmp_path)
    assert_same_image(want, got)
    assert ".debug_line" in [s.name for s in got.sections]
    orphans = [line for line in r.stdout.splitlines() if "orphan" in line]
    assert len(orphans) == 1 and ".mydata" in orphans[0], r.stdout


@pytest.mark.parametrize("script", PIE_SCRIPTS, ids=lambda p: p.parent.name)
def test_harland_pie_link_prints_nothing(rld, tmp_path, script):
    """A Harland program's link (`rld --pie --no-dynamic-linker -T
    linker_pie.ld`): the script places the dynamic sections the linker makes
    for a PIE, so rld places them as ld.lld does and prints nothing."""
    objs = [assemble("as", SCRIPTS / "debug.s", tmp_path / "debug.o")]
    want, got, r = link_both(rld, script, objs, tmp_path, PIE)
    assert_same_image(want, got)
    assert r.stdout == "" and r.stderr == "", "a Harland link leaves no orphan"


def test_harland_pie_scripts_are_one_script():
    """prism and rzsh link with their own copy of the runtime's script."""
    texts = {p.read_text() for p in PIE_SCRIPTS}
    assert len(texts) == 1, "the linker_pie.ld copies differ"


def test_scripted_freestanding_link_emits_the_abi_note(rld, tmp_path):
    """rld appends .note.harland on a scripted freestanding link. ld.lld
    does not. The note is not a byte of any PT_LOAD, so the load image
    still matches."""
    want, got, _ = link_both(rld, TREE_SCRIPTS["harland-linker"], program(tmp_path), tmp_path)
    assert_same_image(want, got)
    assert abi_note_section(want) is None
    assert program_notes(want.data) == []
    note = abi_note_section(got)
    assert note is not None
    assert note.stype == SHT_NOTE and note.flags == 0 and note.addr == 0
    assert note.size == len(ABI_NOTE)
    assert got.data[note.offset:note.offset + note.size] == ABI_NOTE
    assert program_notes(got.data) == [(note.offset, ABI_NOTE)]
    for load in got.loads:
        assert note.offset >= load.offset + load.filesz or note.offset + note.size <= load.offset


def gc_program(tmp: Path) -> list[Path]:
    return [assemble("as", SCRIPTS / "gc.s", tmp / "gc.o")]


def section_bytes(e: Elf, name: str) -> bytes:
    return b"".join(e.data[s.offset:s.offset + s.size] for s in e.sections if s.name == name)


@pytest.mark.parametrize("script, mode", [
    (RUNTIME_HARLAND / "linker_pie.ld", PIE),
    (SCRIPTS / "gc_keep.ld", ()),
], ids=["harland-linker_pie", "keep"])
def test_gc_sections_under_a_script_links_like_lld(rld, tmp_path, script, mode):
    """A section a function and a data object, collected: the same bytes at
    the same addresses as ld.lld's, so nothing dropped still takes room."""
    want, got, _ = link_both(rld, script, gc_program(tmp_path), tmp_path,
                             (*mode, "--gc-sections"))
    assert_same_image(want, got)
    loaded = b"".join(segment_bytes(got))
    assert b"kept-marker" in loaded
    assert b"dead-marker" not in loaded and b"plain-marker" not in loaded
    assert (b"keep-marker" in loaded) == (script.name == "gc_keep.ld"), \
        "a KEEP is a root; linker_pie.ld has none, and .keep_me is an orphan nothing reaches"
    assert {"dead", "dead_too", "dead_str", "dead_count"}.isdisjoint(got.symbols)
    assert got.symbols["used"] == want.symbols["used"]


def test_gc_sections_marks_a_dropped_function_in_the_line_table(rld, tmp_path):
    """The line table stays for the function the link kept, and the address
    of the one it dropped is all ones, where a link without --gc-sections
    has dead's address. ld.lld writes 0 there, which a Harland program
    cannot tell from code: its image is linked from address 0."""
    script = RUNTIME_HARLAND / "linker_pie.ld"
    want, got, _ = link_both(rld, script, gc_program(tmp_path), tmp_path,
                             (*PIE, "--gc-sections"))
    assert struct.unpack("<QQ", section_bytes(got, ".debug_line")) == (
        got.symbols["used"], 0xFFFFFFFFFFFFFFFF)
    assert struct.unpack("<QQ", section_bytes(want, ".debug_line")) == (
        want.symbols["used"], 0)
    _, plain, _ = link_both(rld, script, gc_program(tmp_path), tmp_path, PIE)
    assert struct.unpack("<QQ", section_bytes(plain, ".debug_line")) == (
        plain.symbols["used"], plain.symbols["dead"])


def test_at_offset_carries_forward(rld, tmp_path):
    want, got, _ = link_both(rld, SCRIPTS / "carry.ld", program_and_provide(tmp_path), tmp_path)
    assert_same_image(want, got)
    # .rodata loads at 0x9000; .data and .bss keep its VMA-to-LMA offset.
    rodata, data = got.loads[1], got.loads[2]
    assert rodata.paddr == 0x9000
    assert data.vaddr - data.paddr == rodata.vaddr - rodata.paddr
    assert data.memsz > data.filesz, "the NOLOAD sections add memory, not file bytes"
    assert next(s for s in got.sections if s.name == ".noload").stype == SHT_NOBITS


def test_provide_defines_only_what_is_referenced(rld, tmp_path):
    want, got, _ = link_both(rld, SCRIPTS / "carry.ld", program_and_provide(tmp_path), tmp_path)
    assert got.symbols["__provided_used"] == want.symbols["__provided_used"] == 0x1234
    assert "__provided_unused" not in got.symbols
    assert "__provided_unused" not in want.symbols


def test_orphan_rank_tie_takes_the_later_anchor(rld, tmp_path):
    objs = [assemble("as", SCRIPTS / "tie.s", tmp_path / "tie.o")]
    want, got, _ = link_both(rld, SCRIPTS / "tie.ld", objs, tmp_path)
    assert_same_image(want, got)
    assert [s.name for s in got.sections if s.flags & SHF_ALLOC][-1] == ".ldata"


def test_got_entry_goes_where_the_script_puts_got(rld, tmp_path):
    objs = [assemble("as", CORPUS / "got.s", tmp_path / "got.o"),
            assemble("as", CORPUS / "got_norelax.s", tmp_path / "norelax.o",
                     ["-mrelax-relocations=no"])]
    for script in ("harland-linker_pie", "harland-linker"):
        want, got, _ = link_both(rld, TREE_SCRIPTS[script], objs, tmp_path)
        assert_same_image(want, got)
        assert [s.name for s in got.sections if s.name == ".got"] == [".got"]
        if script == "harland-linker":
            assert run(tmp_path / "rld.out") == run(tmp_path / "lld.out")


def test_large_model_bin_places_like_lld(rld, tmp_path):
    """freestanding/large.ll after the Harland shim, through runtime/harland/linker.ld:
    .ltext, .lrodata and .ldata are orphans, placed as ld.lld ranks them, and
    the segments hold the same sections. ld.lld rewrites .eh_frame (merged
    CIEs, a zero terminator), which moves what follows it, so addresses and
    bytes are not compared.

    The shim contributes no .rodata since AGAST #5094 (its newline is stack
    storage), so .ltext is the first orphan and ld.lld ranks it before
    .lrodata and .text (RF_LARGE_EXEC): .ltext has a PT_LOAD of its own,
    .lrodata and .eh_frame share a read-only one, then .text's, then
    .data's."""
    objs = [compile_ll("clang", RLLVM_CORPUS / "freestanding" / "harland_start.ll",
                       SHIM_FLAGS, tmp_path / "shim.o"),
            compile_ll("clang", RLLVM_CORPUS / "freestanding" / "large.ll",
                       LARGE_FLAGS, tmp_path / "large.o"),
            assemble("as", RLLVM_CORPUS / "extra" / "freestanding.s", tmp_path / "extra.o")]
    want, got, r = link_both(rld, TREE_SCRIPTS["harland-linker"], objs, tmp_path)

    def alloc(e: Elf) -> list[str]:
        return [s.name for s in e.sections if s.flags & SHF_ALLOC]
    assert alloc(got) == alloc(want)
    assert [p.flags for p in got.loads] == [p.flags for p in want.loads] == [
        PF_R | PF_X, PF_R, PF_R | PF_X, PF_R | PF_W]
    assert segment_map(got) == segment_map(want)
    assert got.entry == want.entry
    assert len([line for line in r.stdout.splitlines() if "orphan" in line]) == 5


@pytest.mark.parametrize("text, message", [
    ("SECTIONS { .text : { *(.text) } } INCLUDE x.ld", "line 1: unsupported command INCLUDE"),
    ("SECTIONS {\n  .text : { foo.o(.text) }\n}", "line 2: an input pattern's file part must be *"),
    ("SECTIONS { . = 4 * 2; }", "line 1: expected ;"),
    ("SECTIONS { .text : { *(.text) } }\nSECTIONS { }", "line 2: a second SECTIONS"),
    ("ENTRY(_start", "line 1: expected )"),
    ("SECTIONS { .text : { *(.text) } ", "line 1: expected }"),
    ("/* never closed", "line 1: unterminated comment"),
])
def test_script_errors_exit_1(rld, tmp_path, text, message):
    script = tmp_path / "bad.ld"
    script.write_text(text)
    r = run_tool([rld, "-T", script, "-o", tmp_path / "out", *program(tmp_path)])
    assert r.returncode == 1, r
    assert message in r.stderr
    assert not (tmp_path / "out").exists()


def test_an_error_names_its_token_after_a_long_script(rld, tmp_path):
    """AGAST #5009: the error's token is a view into the script's text, which
    rld freed before printing it; the kernel script plus one bad command
    printed a blank token or crashed (SIGSEGV)."""
    script = tmp_path / "long.ld"
    script.write_text("/* " + "x" * 200_000 + " */\n"
                      "SECTIONS { .text : { *(.text) } }\nBAR(1);\n")
    r = run_tool([rld, "-T", script, "-o", tmp_path / "out", *program(tmp_path)])
    assert r.returncode == 1, r
    assert "line 3: unsupported command BAR" in r.stderr, r.stderr


ASSERT_SCRIPT = """\
BASE = 0x10000;
SECTIONS
{
    . = BASE;
    .text : { *(.text) }
    _end = .;
    ASSERT(_end >= BASE, "inside SECTIONS")
}
ASSERT(%s, "the image is too big: %s");
"""


@pytest.mark.parametrize("cond", [
    "_end - BASE <= 0x100000", "_end - BASE < 0x100000", "_end > BASE",
    "_end >= BASE", "BASE == 0x10000", "_end != BASE",
    "(_end - BASE) + 1 <= 0x100000",
])
def test_a_true_assert_links_like_lld(rld, tmp_path, cond):
    """AGAST #5009: harland's linker.ld ends in an ASSERT on the image's end."""
    script = tmp_path / "ok.ld"
    script.write_text(ASSERT_SCRIPT % (cond, cond))
    want, got, r = link_both(rld, script, program(tmp_path), tmp_path)
    assert_same_image(want, got)
    assert r.stderr == ""


@pytest.mark.parametrize("cond", [
    "_end - BASE < 1", "_end < BASE", "BASE > _end", "BASE >= _end",
    "BASE == 0x20000", "BASE != 0x10000",
    # Unsigned, as ld compares: a higher-half address is not below 0.
    "0xFFFFFFFF80000000 < 0x1000",
])
def test_a_false_assert_fails_with_its_message(rld, tmp_path, cond):
    script = tmp_path / "bad.ld"
    script.write_text(ASSERT_SCRIPT % (cond, cond))
    lld = run_tool(["ld.lld", "-T", script, "-o", tmp_path / "lld.out", *program(tmp_path)])
    assert lld.returncode != 0, "ld.lld accepted a false ASSERT"
    r = run_tool([rld, "-T", script, "-o", tmp_path / "out", *program(tmp_path)])
    assert r.returncode == 1, r
    assert f"the image is too big: {cond}" in r.stderr, r.stderr
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("cond, missed", [
    ("BASE + 5 <= BASE", 5), ("BASE + 5 < BASE", 6), ("BASE < BASE", 1),
    ("BASE >= BASE + 7", 7), ("BASE > BASE + 7", 8),
    # Unsigned: the distance between a higher-half address and a low one.
    ("0xFFFFFFFF80000000 <= 0x1000", 0xFFFFFFFF80000000 - 0x1000),
])
def test_a_false_bound_says_how_far_it_was_missed(rld, tmp_path, cond, missed):
    script = tmp_path / "bad.ld"
    script.write_text(ASSERT_SCRIPT % (cond, "bound"))
    r = run_tool([rld, "-T", script, "-o", tmp_path / "out", *program(tmp_path)])
    assert r.returncode == 1, r
    assert r.stderr.rstrip().endswith(f"the image is too big: bound (missed by {missed} bytes)"), r.stderr


@pytest.mark.parametrize("cond", ["BASE == 0x20000", "BASE != 0x10000", "BASE - BASE"])
def test_a_false_assert_with_no_bound_gives_no_distance(rld, tmp_path, cond):
    script = tmp_path / "bad.ld"
    script.write_text(ASSERT_SCRIPT % (cond, "no bound"))
    r = run_tool([rld, "-T", script, "-o", tmp_path / "out", *program(tmp_path)])
    assert r.returncode == 1, r
    assert r.stderr.rstrip().endswith("the image is too big: no bound"), r.stderr


@pytest.mark.parametrize("text, message", [
    ('SECTIONS { .text : { *(.text) } }\nASSERT(1 <= 2)', "line 2: expected ,"),
    ('SECTIONS { .text : { *(.text) } }\nASSERT(1, never closed)', 'line 2: expected "'),
    ('SECTIONS { .text : { *(.text) } }\nASSERT(1 < 2 < 3, "x");', "line 2: expected ,"),
])
def test_assert_syntax_errors(rld, tmp_path, text, message):
    script = tmp_path / "bad.ld"
    script.write_text(text)
    r = run_tool([rld, "-T", script, "-o", tmp_path / "out", *program(tmp_path)])
    assert r.returncode == 1, r
    assert message in r.stderr, r.stderr


def test_missing_script_exits_1(rld, tmp_path):
    r = run_tool([rld, "-T", tmp_path / "none.ld", "-o", tmp_path / "out", *program(tmp_path)])
    assert r.returncode == 1
    assert "none.ld: cannot read file" in r.stderr


def test_T_needs_a_path(rld):
    r = run_tool([rld, "-T"])
    assert r.returncode == 1 and "-T needs a path" in r.stderr
