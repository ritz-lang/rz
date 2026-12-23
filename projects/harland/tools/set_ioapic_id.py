#!/usr/bin/env python3
"""Give a QEMU guest's I/O APIC another ID in its ACPI tables.

QEMU's I/O APIC is ID 0 and no option changes it, but real machines have IDs
past 15 (the Acer A315-24PT's are 33 and 34). The kernel looks the ID up in
the IVRS to find the I/O APIC's requester ID, so an ID of 0 hides a wrong
lookup: 0 is right even when the ID was cut short or never read.

  set_ioapic_id.py --gdb SOCK --kernel ELF --id N [--timeout S]
      QEMU must have been started stopped, with
      `-S -gdb unix:SOCK,server=on,wait=off`. Runs the guest to kernel_main,
      when the loader is done and the kernel has read no table yet, gives the
      MADT's first I/O APIC and its IVRS special entries ID N, and lets the
      guest go.

The I/O APIC's own ID register keeps QEMU's 0: the tables are what names it.

Exit: 0 the tables were changed and the guest runs; 1 they were not.
"""

from __future__ import annotations

import argparse
import socket
import struct
import subprocess
import sys
import time

ACPI_HEADER_LEN = 36
ACPI_CHECKSUM_OFF = 9
MADT_ENTRIES_OFF = 44
MADT_IO_APIC = 1
IVRS_BLOCKS_OFF = 48
# IVHD block type -> where its device entries start (AMD 48882, 5.2.2)
IVHD_ENTRIES_OFF = {0x10: 24, 0x11: 40, 0x40: 40}
IVHD_SPECIAL = 0x48
IVHD_ACPI_HID = 0xF0
SPECIAL_IOAPIC = 1

# HarlandBootInfo.rsdp_addr (boot_abi/src/handoff.ritz; boot_abi's
# test_layout.ritz holds it there)
BOOT_INFO_RSDP_OFF = 48
# RDI's place in the stub's x86-64 `g` packet: rax rbx rcx rdx rsi rdi ...
RDI_INDEX = 5


class PatchError(Exception):
    """Why the guest's tables were left as they were."""


def _with_checksum(table: bytearray) -> bytes:
    table[ACPI_CHECKSUM_OFF] = 0
    table[ACPI_CHECKSUM_OFF] = -sum(table) & 0xFF
    return bytes(table)


def set_madt_id(madt: bytes, new: int) -> tuple[bytes, int]:
    """`madt` with its first I/O APIC's ID set to `new`, and the ID it had."""
    t = bytearray(madt)
    off = MADT_ENTRIES_OFF
    while off + 2 <= len(t) and t[off + 1] != 0:
        if t[off] == MADT_IO_APIC:
            old, t[off + 2] = t[off + 2], new
            return _with_checksum(t), old
        off += t[off + 1]
    raise PatchError("the MADT lists no I/O APIC")


def _ivhd_entry_len(t: bytearray, off: int) -> int:
    kind = t[off]
    if kind < 0x40:
        return 4
    if kind < 0x80:
        return 8
    if kind == IVHD_ACPI_HID:
        return 22 + t[off + 21]
    raise PatchError(f"unknown IVHD entry type {kind:#x}")


def set_ivrs_id(ivrs: bytes, old: int, new: int) -> bytes:
    """`ivrs` with every special entry for I/O APIC `old` naming `new`."""
    t = bytearray(ivrs)
    found = 0
    block = IVRS_BLOCKS_OFF
    while block + 4 <= len(t):
        length = struct.unpack_from("<H", t, block + 2)[0]
        if length == 0:
            break
        off = block + IVHD_ENTRIES_OFF.get(t[block], length)
        while off < block + length:
            if t[off] == IVHD_SPECIAL and t[off + 7] == SPECIAL_IOAPIC and t[off + 4] == old:
                t[off + 4] = new
                found += 1
            off += _ivhd_entry_len(t, off)
        block += length
    if not found:
        raise PatchError(f"the IVRS has no special entry for I/O APIC {old}")
    return _with_checksum(t)


class Gdb:
    """The few gdb remote-protocol requests this needs, over a unix socket."""

    # QEMU's packet buffer is 4096 characters, two per byte.
    CHUNK = 1024

    def __init__(self, path: str, timeout: float):
        deadline = time.monotonic() + timeout
        while True:
            self.sock = socket.socket(socket.AF_UNIX)
            try:
                self.sock.connect(path)
                break
            except OSError as e:
                self.sock.close()
                if time.monotonic() > deadline:
                    raise PatchError(f"no gdb stub at {path}: {e}") from e
                time.sleep(0.1)
        self.sock.settimeout(timeout)
        self.buf = b""

    def _byte(self) -> bytes:
        if not self.buf:
            self.buf = self.sock.recv(4096)
            if not self.buf:
                raise PatchError("QEMU closed the gdb connection")
        b, self.buf = self.buf[:1], self.buf[1:]
        return b

    def request(self, body: str) -> str:
        data = body.encode()
        self.sock.sendall(b"$" + data + b"#%02x" % (sum(data) & 0xFF))
        while self._byte() != b"$":
            pass
        reply = b""
        while (b := self._byte()) != b"#":
            reply += b
        self._byte(), self._byte()
        self.sock.sendall(b"+")
        return reply.decode()

    def expect_ok(self, body: str) -> None:
        reply = self.request(body)
        if reply != "OK":
            raise PatchError(f"the gdb stub answered {body.split(',')[0]!r} with {reply!r}")

    def read(self, addr: int, n: int) -> bytes:
        out = b""
        while len(out) < n:
            want = min(self.CHUNK, n - len(out))
            reply = self.request(f"m{addr + len(out):x},{want:x}")
            if len(reply) != 2 * want:
                raise PatchError(f"can't read guest memory at {addr + len(out):#x}: {reply!r}")
            out += bytes.fromhex(reply)
        return out

    def write(self, addr: int, data: bytes) -> None:
        for i in range(0, len(data), self.CHUNK):
            part = data[i:i + self.CHUNK]
            self.expect_ok(f"M{addr + i:x},{len(part):x}:{part.hex()}")

    def read_u64(self, addr: int) -> int:
        return struct.unpack("<Q", self.read(addr, 8))[0]


def symbol_address(elf: str, name: str) -> int:
    out = subprocess.run(["nm", elf], capture_output=True, text=True, check=True).stdout
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[2] == name:
            return int(parts[0], 16)
    raise PatchError(f"{elf} has no symbol {name}")


def acpi_tables(gdb: Gdb, rsdp: int) -> dict[bytes, tuple[int, bytes]]:
    """The guest's tables by signature: address and bytes."""
    signature, _, _, revision, rsdt = struct.unpack("<8sB6sBI", gdb.read(rsdp, 20))
    if signature != b"RSD PTR ":
        raise PatchError(f"no RSDP at {rsdp:#x}: {signature!r}")
    # Revision 0 has the RSDT only, of 32-bit addresses.
    root, address = (gdb.read_u64(rsdp + 24), "<Q") if revision >= 2 else (rsdt, "<I")
    length = struct.unpack("<I", gdb.read(root + 4, 4))[0]
    entries = gdb.read(root, length)[ACPI_HEADER_LEN:]
    tables = {}
    for (addr,) in struct.iter_unpack(address, entries):
        header = gdb.read(addr, 8)
        tables[header[:4]] = (addr, gdb.read(addr, struct.unpack("<I", header[4:])[0]))
    return tables


def patch_guest(gdb: Gdb, entry: int, new: int) -> int:
    """Run to `entry`, renumber the I/O APIC, let the guest go. The old ID."""
    gdb.expect_ok(f"Z1,{entry:x},1")
    stop = gdb.request("c")
    if stop[:1] not in ("T", "S"):
        raise PatchError(f"the guest did not stop at the kernel's entry: {stop!r}")
    gdb.expect_ok(f"z1,{entry:x},1")
    regs = bytes.fromhex(gdb.request("g")[:16 * (RDI_INDEX + 1)])
    boot_info = struct.unpack_from("<Q", regs, 8 * RDI_INDEX)[0]
    rsdp = gdb.read_u64(boot_info + BOOT_INFO_RSDP_OFF)
    # ACPI addresses are physical.
    gdb.expect_ok("Qqemu.PhyMemMode:1")
    tables = acpi_tables(gdb, rsdp)
    for sig in (b"APIC", b"IVRS"):
        if sig not in tables:
            raise PatchError(f"the guest has no {sig.decode()} table, only {sorted(tables)}")
    madt_addr, madt = tables[b"APIC"]
    ivrs_addr, ivrs = tables[b"IVRS"]
    new_madt, old = set_madt_id(madt, new)
    new_ivrs = set_ivrs_id(ivrs, old, new)
    gdb.write(madt_addr, new_madt)
    gdb.write(ivrs_addr, new_ivrs)
    gdb.expect_ok("D")
    return old


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--gdb", required=True, help="QEMU's gdb stub, a unix socket")
    ap.add_argument("--kernel", required=True, help="the kernel ELF the guest boots")
    ap.add_argument("--id", required=True, type=int, choices=range(256), metavar="0..255")
    ap.add_argument("--timeout", type=float, default=60, help="seconds to reach the kernel")
    args = ap.parse_args()
    try:
        old = patch_guest(Gdb(args.gdb, args.timeout),
                          symbol_address(args.kernel, "kernel_main"), args.id)
    except (PatchError, OSError, subprocess.CalledProcessError) as e:
        print(f"set_ioapic_id: {e}", file=sys.stderr)
        return 1
    print(f"set_ioapic_id: I/O APIC {old} is now {args.id} in the MADT and IVRS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
