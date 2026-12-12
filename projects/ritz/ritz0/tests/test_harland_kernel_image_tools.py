"""The kernel image tools: kernel_headroom.py reports where the image ends
and pad_kernel_bss.py grows it (AGAST #6326)."""

import importlib.util
import struct
from pathlib import Path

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
