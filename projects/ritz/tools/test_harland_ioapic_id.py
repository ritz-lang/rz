"""projects/harland/tools/set_ioapic_id.py: renumbering a guest's I/O APIC.

The amdvi boot of test_irq_dest_boot.sh runs it on a live QEMU. These tests
check the table edits on the MADT and IVRS captured from the Acer A315-24PT,
which has three IVHD block types, ACPI HID entries and a second I/O APIC to
leave alone.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

HARLAND = Path(__file__).resolve().parents[2] / "harland"
ACPI = HARLAND / "docs/hardware/acer-aspire-a315-24pt/hwinv/acpi"

spec = importlib.util.spec_from_file_location("set_ioapic_id", HARLAND / "tools/set_ioapic_id.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

pytestmark = pytest.mark.unit


def _changed(before: bytes, after: bytes) -> dict[int, tuple[int, int]]:
    """Offset -> (old, new) of each byte that differs, the checksum aside."""
    assert len(before) == len(after) and sum(after) % 256 == 0
    return {i: (a, b) for i, (a, b) in enumerate(zip(before, after))
            if a != b and i != tool.ACPI_CHECKSUM_OFF}


def test_only_the_first_ioapic_is_renumbered_in_the_madt():
    madt = (ACPI / "APIC").read_bytes()
    after, old = tool.set_madt_id(madt, 77)
    assert old == 33
    assert _changed(madt, after) == {madt.index(b"\x01\x0c\x21") + 2: (33, 77)}


def test_every_ivhd_block_names_the_new_id():
    ivrs = (ACPI / "IVRS").read_bytes()
    after = tool.set_ivrs_id(ivrs, 33, 77)
    # one special entry per IVHD type (10h, 11h, 40h); I/O APIC 34 stays
    changed = _changed(ivrs, after)
    assert len(changed) == 3 and set(changed.values()) == {(33, 77)}, changed


def test_tables_without_the_ioapic_are_refused():
    madt = (ACPI / "APIC").read_bytes()
    with pytest.raises(tool.PatchError, match="no I/O APIC"):
        tool.set_madt_id(madt[:tool.MADT_ENTRIES_OFF], 77)
    with pytest.raises(tool.PatchError, match="no special entry for I/O APIC 5"):
        tool.set_ivrs_id((ACPI / "IVRS").read_bytes(), 5, 77)
