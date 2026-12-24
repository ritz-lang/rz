"""-ffunction-sections and -fdata-sections (DESIGN.md "Object contract").

With the flags each function is in `.text.<symbol>` and each data object in
`.rodata.<symbol>`, `.data.<symbol>` or `.bss.<symbol>`, so a link's
`--gc-sections` drops what nothing reaches: a function nothing calls, and
with it the constants only it names, because the one relocation that
reached them is gone. Without the flags the module is laid out as before.
The optimizer drops an internal data object nothing names, flags or not.
The code under test is `own_section` (gen.ritz), which `emit_function` and
`data_section` (compile.ritz) call, and `drop_unused` (opt_size.ritz).
"""

from __future__ import annotations

import struct
import subprocess
from pathlib import Path

import pytest

import corpus as c
from conftest import run
from test_corpus import RUNS
from test_win64 import OBJDUMP

SECTION_FLAGS = ["-ffunction-sections", "-fdata-sections"]
PIC = ["-c", "--target=x86_64-unknown-none", "-ffreestanding", "-fno-builtin", "-fPIC"]

MODULE = """\
@.used = private unnamed_addr constant [4 x i8] c"used"
@.dead = private unnamed_addr constant [11 x i8] c"dead-marker"
@table = internal constant [2 x i32] [i32 1, i32 2]
@counter = internal global i32 7
@zeroed = internal global [16 x i8] zeroinitializer
@entry = internal constant ptr @counter
@orphan = internal constant [13 x i8] c"orphan-marker"

define internal i32 @helper(ptr %p) noinline {
entry:
  %b = load i8, ptr %p
  %w = zext i8 %b to i32
  ret i32 %w
}

define internal ptr @dead() noinline {
entry:
  ret ptr @.dead
}

define i32 @_start() {
entry:
  %a = call i32 @helper(ptr @.used)
  %t = load i32, ptr @table
  %c = load i32, ptr @counter
  %z = load i8, ptr @zeroed
  %e = load ptr, ptr @entry
  %ab = add i32 %a, %t
  %abc = add i32 %ab, %c
  ret i32 %abc
}
"""


def sections(obj: Path) -> dict[str, tuple[int, int]]:
    """Each section of `obj`: its name to (sh_type, sh_size)."""
    data = obj.read_bytes()
    shoff, = struct.unpack_from("<Q", data, 0x28)
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", data, 0x3A)
    shdrs = [struct.unpack_from("<IIQQQQIIQQ", data, shoff + i * shentsize)
             for i in range(shnum)]
    names = shdrs[shstrndx][4]
    out = {}
    for h in shdrs[1:]:
        name = data[names + h[0]:data.index(b"\0", names + h[0])].decode()
        assert name not in out, f"two sections named {name}"
        out[name] = (h[1], h[5])
    return out


def compile_module(rllvm_bin, tmp_path: Path, flags: list[str], text: str = MODULE) -> Path:
    src = tmp_path / "m.ll"
    src.write_text(text)
    obj = tmp_path / "m.o"
    p = run([rllvm_bin, *PIC, *flags, str(src), "-o", str(obj)])
    assert p.returncode == 0, p.stderr
    return obj


def test_function_sections_gives_each_function_its_own_section(rllvm_bin, tmp_path):
    obj = compile_module(rllvm_bin, tmp_path, ["-ffunction-sections"])
    names = sections(obj)
    assert {".text._start", ".text.helper", ".text.dead"} <= set(names)
    assert ".text" not in names
    assert ".rodata" in names, "the data stays together without -fdata-sections"
    calls = [r for r in c.read_elf(obj).relocs
             if r.section == ".text._start" and r.type == c.R_X86_64_PLT32]
    assert [r.symbol.name for r in calls] == [".text.helper"], \
        "the call crosses sections, so the linker resolves it"


def test_data_sections_names_each_object_for_its_kind(rllvm_bin, tmp_path):
    obj = compile_module(rllvm_bin, tmp_path, ["-fdata-sections"])
    names = sections(obj)
    assert {".rodata..used", ".rodata..dead", ".rodata.table", ".rodata.orphan",
            ".data.counter", ".bss.zeroed"} <= set(names)
    assert ".data.entry" in names, "a constant holding an address is not read-only"
    assert names[".bss.zeroed"] == (8, 16), "SHT_NOBITS, its sixteen bytes"
    assert not {".rodata", ".data", ".bss"} & set(names)
    assert ".text" in names, "the functions stay together without -ffunction-sections"


def test_without_the_flags_the_module_shares_its_sections(rllvm_bin, tmp_path):
    obj = compile_module(rllvm_bin, tmp_path, [])
    names = sections(obj)
    assert {".text", ".rodata", ".data", ".bss"} <= set(names)
    assert not [n for n in names if n.startswith((".text.", ".rodata.", ".data.", ".bss."))]
    assert not [r for r in c.read_elf(obj).relocs if r.type == c.R_X86_64_PLT32], \
        "a call inside .text needs no relocation"


def linked(obj: Path, out: Path, *flags: str) -> bytes:
    p = run(["ld.lld", "--pie", "--no-dynamic-linker", *flags, str(obj), "-o", str(out)])
    assert p.returncode == 0, p.stderr
    return out.read_bytes()


def test_a_dead_function_takes_its_constants_with_it(rllvm_bin, tmp_path):
    obj = compile_module(rllvm_bin, tmp_path, SECTION_FLAGS)
    kept = linked(obj, tmp_path / "all")
    collected = linked(obj, tmp_path / "gc", "--gc-sections")
    assert b"dead-marker" in kept and b"orphan-marker" in kept
    assert b"dead-marker" not in collected, "only dead() named it"
    assert b"orphan-marker" not in collected
    assert b"used" in collected
    assert len(collected) < len(kept)


def test_a_dead_function_keeps_its_constants_without_the_flags(rllvm_bin, tmp_path):
    obj = compile_module(rllvm_bin, tmp_path, [])
    assert b"dead-marker" in linked(obj, tmp_path / "gc", "--gc-sections"), \
        "one .rodata lives or dies as a whole"


def test_optimizer_drops_internal_data_nothing_names(rllvm_bin, tmp_path):
    obj = compile_module(rllvm_bin, tmp_path, ["-O2"])
    data = obj.read_bytes()
    assert b"orphan-marker" not in data
    assert "orphan" not in {s.name for s in c.read_elf(obj).symbols}
    assert b"used" in data, "what a kept function names stays"
    plain = compile_module(rllvm_bin, tmp_path, [])
    assert b"orphan-marker" in plain.read_bytes(), "-O0 leaves the module alone"


def test_optimizer_drops_the_data_of_a_dropped_function(rllvm_bin, tmp_path):
    obj = compile_module(rllvm_bin, tmp_path, ["-O2"])
    assert b"dead-marker" not in obj.read_bytes(), \
        "dead() goes first, then the string only it named"


def test_optimizer_keeps_data_an_initializer_names(rllvm_bin, tmp_path):
    text = MODULE.replace("@orphan = internal constant [13 x i8] c\"orphan-marker\"",
                          "@orphan = internal constant [13 x i8] c\"orphan-marker\"\n"
                          "@holder = global ptr @orphan")
    obj = compile_module(rllvm_bin, tmp_path, ["-O2"], text)
    assert b"orphan-marker" in obj.read_bytes()


@pytest.mark.parametrize("flag", SECTION_FLAGS)
def test_section_flags_leave_coff_alone(rllvm_bin, tmp_path, flag):
    src = tmp_path / "m.ll"
    src.write_text("define i32 @f() {\nentry:\n  ret i32 0\n}\n"
                   "define i32 @g() {\nentry:\n  ret i32 1\n}\n")
    obj = tmp_path / "m.obj"
    p = run([rllvm_bin, "-c", "--target=x86_64-unknown-windows-gnu", flag,
             str(src), "-o", str(obj)])
    assert p.returncode == 0, p.stderr
    dumped = subprocess.run([OBJDUMP, "-h", str(obj)], capture_output=True,
                            text=True, check=True).stdout
    assert " .text " in dumped
    assert ".text$" not in dumped and ".text.f" not in dumped


# One past the functions and data objects a module gives sections of their
# own (compile.ritz MAX_OWN_SECTIONS): an ELF header counts sections in 16
# bits, and each function is up to two.
TOO_MANY = 30001


def test_a_module_too_large_for_own_sections_shares_them(rllvm_bin, tmp_path):
    text = "".join(f"define void @f{i}() {{\nentry:\n  ret void\n}}\n" for i in range(TOO_MANY))
    obj = compile_module(rllvm_bin, tmp_path, SECTION_FLAGS, text)
    names = sections(obj)
    assert ".text" in names and ".text.f0" not in names


@pytest.mark.parametrize("name", RUNS)
def test_corpus_runs_alike_with_sections_collected(rllvm_bin, tmp_path, name):
    """Each runnable corpus program, a section a function and a data object
    and the link collecting them, prints and exits as clang's does."""
    ours: list[Path] = []
    oracle: list[Path] = []
    for rel in RUNS[name][0]:
        entry = c.entry(rel)
        flags = [*c.PROFILE_FLAGS[entry.profile], *SECTION_FLAGS]
        obj = tmp_path / f"{entry.stem}.sections.o"
        p = run([rllvm_bin, *flags, str(entry.path), "-o", str(obj)])
        assert p.returncode == 0, f"rllvm {rel}: {p.stderr}"
        assert c.check_relocations(obj, entry.profile, c.asm_symbols(entry.path)) == []
        ours.append(obj)
        clang_obj = tmp_path / f"{entry.stem}.clang.o"
        p = run(["clang", *flags, str(entry.path), "-o", str(clang_obj)])
        assert p.returncode == 0, f"clang {rel}: {p.stderr}"
        oracle.append(clang_obj)
    shim = c.clang_compile(c.entry("hosted/shim.ll"), tmp_path / "shim.o")
    extra = c.assemble("hosted", tmp_path / "extra.o")

    def program(objs: list[Path], out: Path) -> c.RunResult:
        p = run(["clang", "-nostdlib", "-Wl,--gc-sections", str(shim),
                 *map(str, objs), str(extra), "-o", str(out)])
        assert p.returncode == 0, p.stderr
        return c.run(out)

    assert program(ours, tmp_path / "ours") == program(oracle, tmp_path / "clang")
