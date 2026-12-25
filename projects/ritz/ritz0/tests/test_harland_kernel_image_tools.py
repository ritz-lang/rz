"""The kernel image tools: kernel_headroom.py reports where the image ends,
pad_kernel_bss.py grows it (AGAST #6326), and instance_copies.py bounds the
copies of one generic instance (AGAST #7092)."""

import importlib.util
import struct
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[3] / "harland" / "tools"
PT_LOAD = 1


def _load(name):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _elf(path, segments):
    """An ELF64 header and program headers only; segments are (paddr, memsz)."""
    ehdr = struct.pack("<16sHHIQQQIHHHHHH", b"\x7fELF" + bytes(12), 2, 62, 1, 0, 64, 0, 0, 64, 56,
                       len(segments), 0, 0, 0)
    body = b"".join(struct.pack("<IIQQQQQQ", PT_LOAD, 7, 0, p, p, 0, m, 4096) for p, m in segments)
    path.write_bytes(ehdr + body)


def test_headroom_below_8_mib(tmp_path):
    elf = tmp_path / "k.elf"
    _elf(elf, [(0x100000, 0x1000), (0x500000, 0x100000)])
    line = _load("kernel_headroom").report(str(elf))
    assert "ends at 0x600000" in line
    assert f"{0x800000 - 0x600000:,} B below physical 8 MiB" in line


def test_headroom_past_8_mib_names_the_loader(tmp_path):
    elf = tmp_path / "k.elf"
    _elf(elf, [(0x100000, 0x1000), (0x500000, 0x500000)])
    line = _load("kernel_headroom").report(str(elf))
    assert f"{0xA00000 - 0x800000:,} B past physical 8 MiB" in line
    assert "loader places" in line


def test_pad_grows_only_the_last_segment(tmp_path):
    elf = tmp_path / "k.elf"
    _elf(elf, [(0x100000, 0x1000), (0x500000, 0x100000)])
    assert _load("pad_kernel_bss").pad(str(elf), 0x600000) == 0x700000
    assert _load("kernel_headroom").image_end(str(elf)) == 0x500000 + 0x700000


def _elf_with_symbols(path, text_size, functions):
    """An ELF64 with a .text of `text_size` and the functions (name, size),
    one after another."""
    shstr = b"\0.text\0.symtab\0.strtab\0"
    strtab, symtab, at = b"\0", bytes(24), 0x1000
    for name, size in functions:
        symtab += struct.pack("<IBBHQQ", len(strtab), 2, 0, 1, at, size)
        strtab += name.encode() + b"\0"
        at += size
    body = strtab + symtab + shstr
    ehdr = struct.pack("<16sHHIQQQIHHHHHH", b"\x7fELF" + bytes(12), 2, 62, 1, 0, 0,
                       64 + len(body), 0, 64, 0, 0, 64, 5, 4)

    def section(name, kind, offset, size, link=0):
        return struct.pack("<IIQQQQIIQQ", shstr.index(name), kind, 0, 0, offset, size, link, 0, 1, 0)

    headers = bytes(64) + section(b".text", 1, 64, text_size) + section(b".strtab", 3, 64, len(strtab))
    headers += section(b".symtab", 2, 64 + len(strtab), len(symtab), link=2)
    headers += section(b".strtab", 3, 64 + len(strtab) + len(symtab), len(shstr))
    path.write_bytes(ehdr + body + headers)


A, B = "log$Dev__" + "a" * 16, "log$Dev__" + "b" * 16

COPIES = {
    # functions, exit status, the spare bytes reported
    "one_copy": ([(A, 400), ("main", 9)], 0, "0 B (0.00%)"),
    "few": ([(A, 30), (B, 20)], 0, "20 B (2.00%)"),
    "many": ([(A, 400), (B, 300)], 1, "300 B (30.00%)"),
    "ritz0": ([("log$Dev", 400), ("log$Dev", 300)], 0, "300 B (30.00%)"),
}


@pytest.mark.parametrize("case", sorted(COPIES))
def test_instance_copies_bounds_the_spare_ones(case, tmp_path, capsys):
    functions, status, said = COPIES[case]
    elf = tmp_path / "k.elf"
    _elf_with_symbols(elf, 1000, functions)
    assert _load("instance_copies").main(["instance_copies.py", str(elf)]) == status
    shown = capsys.readouterr()
    assert said in shown.out
    assert ("log$Dev" in shown.err) == (status == 1)
