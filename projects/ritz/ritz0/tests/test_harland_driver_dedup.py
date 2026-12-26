"""Harland's duplicated driver/kernel code is collapsed to one copy (AGAST #1884).

LARB v4 review/4/harland.md M4/M5 listed copy-pasted clusters. Several were
already folded by the time #1884 ran (vq_submit's fence, ENA on io.ritz's
barriers, virtio-net on virtio/common, one spawn path, one PD-fill loop).
This file pins the rest, at source level:

* virtio-blk: virtio_blk_read and virtio_blk_write were 100-line twins that
  differed in the request type, the data descriptor's WRITE flag and which way
  the bounce copy goes. One blk_request builds and submits a request (a read,
  a write or a flush); virtio_blk_rw splits a longer transfer into its DMA
  window, virtio_blk_flush sends the flush, and the two public names are
  wrappers over virtio_blk_rw.
* APIC: apic_init_with_mb and apic_init_from_bootinfo differed only in the
  ACPI call. The LAPIC/IOAPIC/PIC bring-up after it is one function.
* User stack: alloc_user_stack's two unwind loops and free_user_stack were
  three copies of "unmap and free N pages" that sys_mmap_impl's rollback
  already had. All four use the one helper.

Behaviour is unchanged by construction. test_harland_virtio_blk_timeout.py
runs both blk paths on a host-compiled fake device; the OVMF Tier-1 boot
(tools/test_tier1_boot.sh) is the runtime check of the rest.
"""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

RITZ0_DIR = Path(__file__).resolve().parents[1]
KERNEL_SRC = RITZ0_DIR.parents[1] / "harland" / "kernel" / "src"
BLK = KERNEL_SRC / "drivers" / "virtio" / "blk.ritz"
APIC = KERNEL_SRC / "arch" / "x86_64" / "apic.ritz"
MEMORY = KERNEL_SRC / "syscall" / "runtime" / "memory.ritz"


def _bodies(path):
    """{fn name: body text}, comments stripped. A body runs to the next top-level line."""
    code = [line.split("#", 1)[0].rstrip() for line in path.read_text().splitlines()]
    bodies, name = {}, None
    for line in code:
        m = re.match(r"^(?:pub\s+)?fn\s+(\w+)\s*\(", line)
        if m:
            name = m.group(1)
            bodies[name] = []
        elif line and not line[0].isspace():
            name = None
        elif name:
            bodies[name].append(line)
    return {k: "\n".join(v) for k, v in bodies.items()}


def _callers(bodies, callee):
    return sorted(n for n, b in bodies.items() if re.search(rf"\b{callee}\s*\(", b))


def test_one_virtio_blk_request_path():
    b = _bodies(BLK)
    assert "virtio_blk_rw" in b, "blk.ritz has no virtio_blk_rw"
    assert _callers(b, "vq_submit") == ["blk_request"], \
        f"virtio-blk requests are built in more than one place: {_callers(b, 'vq_submit')}"
    # The burst self-test holds the device lock across its read and both
    # writes, so it issues its requests itself.
    assert _callers(b, "blk_request") == ["blk_flush", "blk_transfer", "virtio_blk_burst_self_test"], \
        f"blk_request is reached from {_callers(b, 'blk_request')}, not only blk_transfer, blk_flush and the burst self-test"
    # virtio_blk_rw and virtio_blk_flush time the device's work for its
    # counters; each does that work in one private function of its own.
    for entry, work in (("virtio_blk_rw", "blk_transfer"), ("virtio_blk_flush", "blk_flush")):
        assert _callers(b, work) == [entry], f"{work} is reached from {_callers(b, work)}, not only {entry}"
    for wrapper in ("virtio_blk_read", "virtio_blk_write"):
        body = [ln for ln in b[wrapper].splitlines() if ln.strip()]
        assert len(body) == 1 and "virtio_blk_rw(" in body[0], \
            f"{wrapper} is not a one-line wrapper over virtio_blk_rw:\n{b[wrapper]}"


def test_one_apic_bring_up():
    b = _bodies(APIC)
    for step in ("apic_map_registers", "apic_select_mode", "ioapic_init", "pic_disable"):
        callers = _callers(b, step)
        assert len(callers) == 1 and callers[0] not in ("apic_init_with_mb", "apic_init_from_bootinfo"), \
            f"{step} is called from {callers}: the bring-up after ACPI is not shared"
    shared = _callers(b, "ioapic_init")[0]
    for entry in ("apic_init_with_mb", "apic_init_from_bootinfo"):
        assert re.search(rf"\b{shared}\s*\(", b[entry]), f"{entry} does not call {shared}"


def test_one_unmap_and_free_loop():
    b = _bodies(MEMORY)
    # munmap and every rollback/teardown go through the one helper, which
    # frees a frame only when the space owned it (vmm_release_pages).
    assert not _callers(b, "vmm_unmap_page")
    loops = _callers(b, "vmm_release_pages")
    assert len(loops) == 1, f"unmap-and-free is open-coded in {loops}"
    helper = loops[0]
    # unmap_range is the helper with the file mappings cut out first.
    assert re.search(rf"\b{helper}\s*\(", b["unmap_range"])
    for user in ("sys_mmap_impl", "sys_munmap_impl"):
        assert re.search(r"\bunmap_range\s*\(", b[user]), f"{user} does not call unmap_range"
    assert re.search(rf"\b{helper}\s*\(", b["sys_mmap_impl"]), f"sys_mmap_impl does not call {helper}"
    # The user stack is demand pages of its process's space: its frames go
    # with the space (space_free), so no stack code unmaps or frees one.
    for stack_fn in ("user_stack_reserve", "alloc_user_stack"):
        assert not re.search(rf"\b{helper}\s*\(", b[stack_fn]), f"{stack_fn} unmaps by hand"
    assert "free_user_stack" not in b, "the stack is freed with its space, not on its own"
