"""driver_stub.s mode 15 is sized from driver_abi's NetAddr (AGAST #6292).

Mode 15 (the net-addr boot test's ring-2 service stand-in) is hand-written
assembly: it names NetAddr's field offsets, fills a NetAddr-sized buffer
with 0xEE before each NetAddr call, and keeps that buffer inside its stack
frame. None of that is derived from driver_abi/src/link.ritz, so when
NetAddr grew from 392 to 432 bytes (#6275) the kernel's copy ran past the
stub's frame and the boot test panicked. These checks compute NetAddr's
layout from link.ritz and pin every one of the stub's numbers to it.
"""

import re
from pathlib import Path

import pytest

RITZ0_DIR = Path(__file__).resolve().parents[1]
HARLAND = RITZ0_DIR.parent.parent / "harland"
LINK = HARLAND / "driver_abi" / "src" / "link.ritz"
STUB = HARLAND / "kernel" / "driver_stub.s"

# The stub's offset name for each NetAddr field it reads or writes.
STUB_FIELDS = {
    "NA_DNS_COUNT": "dns_count",
    "NA_NTP_COUNT": "ntp_count",
    "NA_CONFIGURED": "configured",
    "NA_SEARCH_LEN": "search_len",
    "NA_DNS": "dns",
    "NA_NTP": "ntp",
    "NA_GENERATION": "generation",
    "NA_SEARCH": "search",
    "NA_DNS6_COUNT": "dns6_count",
    "NA_ADDRESS6": "address6",
    "NA_LINK_LOCAL6": "link_local6",
    "NA_ROUTER6": "router6",
    "NA_PREFIX6_LEN": "prefix6_len",
}

SCALARS = {"u8": 1, "u16": 2, "u32": 4, "u64": 8}


def _consts(src):
    return {
        m[1]: int(m[2], 0)
        for m in re.finditer(
            r"^pub const (\w+): \w+ = (0x[0-9A-Fa-f]+|\d+)$", src, re.M
        )
    }


def _type_size_align(ty, consts):
    """(size, align) of a NetAddr field type: a scalar or nested arrays of one."""
    m = re.fullmatch(r"\[(\w+)\](.+)", ty)
    if m:
        count = int(m[1]) if m[1].isdigit() else consts[m[1]]
        size, align = _type_size_align(m[2], consts)
        return count * size, align
    assert ty in SCALARS, f"NetAddr field type {ty!r}: teach this test its layout"
    return SCALARS[ty], SCALARS[ty]


def net_addr_layout():
    """({field: offset}, size) of NetAddr, by C layout rules (Ritz structs)."""
    src = LINK.read_text()
    consts = _consts(src)
    body = re.search(r"^pub struct NetAddr\n((?:    .*\n)+)", src, re.M)
    assert body, "no NetAddr in link.ritz"
    offsets, off, max_align = {}, 0, 1
    for line in body[1].splitlines():
        name, ty = re.match(r"\s+(\w+): (\S+)", line).groups()
        size, align = _type_size_align(ty, consts)
        off = -(-off // align) * align
        offsets[name] = off
        off += size
        max_align = max(max_align, align)
    return offsets, -(-off // max_align) * max_align


def stub_equs():
    return {
        m[1]: int(m[2], 0)
        for m in re.finditer(
            r"^\.equ (\w+),\s+(-?0x[0-9A-Fa-f]+|-?\d+)", STUB.read_text(), re.M
        )
    }


@pytest.mark.unit
def test_layout_reader_agrees_with_the_layout_test():
    """test_layout.ritz pins NetAddr at 432 bytes with prefix6_len at 424;
    this reader must compute the same, or its other checks prove nothing."""
    offsets, size = net_addr_layout()
    assert size == 432
    assert offsets["dns6"] == 328 and offsets["prefix6_len"] == 424


@pytest.mark.unit
def test_stub_field_offsets_are_net_addrs():
    offsets, _ = net_addr_layout()
    equs = stub_equs()
    for equ, field in STUB_FIELDS.items():
        assert equ in equs, f"driver_stub.s has no {equ}"
        assert equs[equ] == offsets[field], (
            f"{equ} is {equs[equ]}, NetAddr.{field} is at {offsets[field]}"
        )


@pytest.mark.unit
def test_stub_fill_covers_the_whole_net_addr():
    """The 0xEE fill is what shows a field the kernel's copy skipped."""
    _, size = net_addr_layout()
    assert stub_equs()["ADDR_SIZE_QWORDS"] * 8 == size


@pytest.mark.unit
def test_stub_frame_holds_the_net_addr_buffer():
    """NetAddr copies `size` bytes to ADDR_BUF: past the frame is past the
    stub's stack."""
    _, size = net_addr_layout()
    equs = stub_equs()
    assert equs["ADDR_BUF"] + size <= equs["ADDR_FRAME"]
    assert equs["ADDR_FRAME"] % 16 == 0


@pytest.mark.unit
def test_stub_page_offsets_are_link_ritzs():
    """The seqlock word and the record sit where link.ritz puts them, and
    the record ends before the page's ServiceBoot record (ADDR_BOOT_OFF)."""
    _, size = net_addr_layout()
    equs = stub_equs()
    link = _consts(LINK.read_text())
    for name in ("ADDR_SEQ_OFF", "ADDR_RECORD_OFF"):
        assert equs[name] == link[name], (
            f"{name}: stub {equs[name]:#x}, link.ritz {link[name]:#x}"
        )
    boot = _consts((HARLAND / "driver_abi" / "src" / "boot.ritz").read_text())[
        "ADDR_BOOT_OFF"
    ]
    assert link["ADDR_RECORD_OFF"] + size <= boot
