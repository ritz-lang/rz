"""Harland's tagged-TLB bookkeeping (AGAST #4878, SMP_USER.md §3 "PCID").

The privileged half of PCID (CR4.PCIDE, CR3 bit 63, INVPCID) needs ring 0 and
a CPU that has the features, so its proof is the owner-unmap boot test with
PCID on (`[tlb] owner unmap OK`, run here under `-accel kvm -cpu host`) and
the plain-CR3 fallback on the default CPU. This host program exercises the
bookkeeping the invalidation story rests on, which is ordinary memory:

- a space's PCID is stable and unique while it lives;
- the free ring hands every ID out once (1..4095) before reusing one, and a
  recycled ID's generation is bumped so old entries are stale;
- a generation bump marks every CPU stale until it records the new one;
- the live table refuses a 65th space (the caller then writes a flushing
  CR3, which is correct but loses the cache) and takes one again once a
  space is released.

The source pins check the parts a host program cannot run: the CPUID gate
(PCID + INVPCID), the CR3 encoding (bit 63 and the 12-bit ID), the INVPCID
types, and that vmm_free_pml4 retires the PCID before its frames can be
reused.
"""

import re

import pytest

from test_harland_syscall_dispatch import KERNEL_SRC, _run
from test_harland_mmio_window import VMM_MODULES

VMM_SRC = KERNEL_SRC / "mm" / "vmm.ritz"
TLB_SRC = KERNEL_SRC / "mm" / "tlb.ritz"

PCID_MODULES = VMM_MODULES

# Exit code i names the i-th failing check (see the program).
PROGRAM = """\
import ritzlib.option
import mm.vmm { PCID_LIVE_MAX, vmm_pcid_enabled, vmm_set_pcid_seen, vmm_pcid_assign, vmm_pcid_of, vmm_pcid_release, vmm_pcid_changed, vmm_pcid_stale, vmm_pcid_synced }

# Fake PML4 physical addresses: the bookkeeping only compares them.
fn fake(i: u64) -> u64
    0x10000000000 + i * 4096

# pc_seen's storage for 64 CPUs, which vmm_set_pcid_seen takes from the kernel
# heap at boot; the host program holds it as a global.
var g_pc_seen: [1048576]u8

fn main() -> i32
    # Nothing is recorded until pc_seen is installed, when every PCID reads
    # stale; install it so the generations have somewhere to live.
    vmm_set_pcid_seen(@g_pc_seen[0], 64)
    # Off until vmm_init finds the features: the host program takes the
    # plain path.
    if vmm_pcid_enabled()
        return 1
    # PCID 0 is the kernel's, and is not in the table.
    if vmm_pcid_assign(0) != 0
        return 2
    if vmm_pcid_of(fake(0)) != 0
        return 3

    # Two live spaces get distinct, non-zero, stable IDs.
    let a: u32 = vmm_pcid_assign(fake(0))
    let b: u32 = vmm_pcid_assign(fake(1))
    if a == 0 or b == 0 or a == b
        return 4
    if vmm_pcid_of(fake(0)) != a or vmm_pcid_of(fake(1)) != b
        return 5
    if vmm_pcid_assign(fake(0)) != a
        return 6

    # A generation bump marks every CPU that had synced stale; recording the
    # new generation clears it for that CPU alone.
    vmm_pcid_synced(0, a)
    vmm_pcid_synced(1, a)
    if vmm_pcid_stale(0, a) or vmm_pcid_stale(1, a)
        return 7
    vmm_pcid_changed(a)
    if not vmm_pcid_stale(0, a) or not vmm_pcid_stale(1, a)
        return 8
    vmm_pcid_synced(0, a)
    if vmm_pcid_stale(0, a) or not vmm_pcid_stale(1, a)
        return 9

    # The live table holds PCID_LIVE_MAX spaces; one more falls back (assign
    # answers 0). That is at least one per process slot plus a test's tables.
    var i: u64 = 2
    while i < PCID_LIVE_MAX as u64
        if vmm_pcid_assign(fake(i)) == 0
            return 10
        i = i + 1
    if vmm_pcid_assign(fake(PCID_LIVE_MAX as u64)) != 0
        return 11
    # Releasing one makes room for the next; a released PML4 is gone.
    vmm_pcid_release(fake(2))
    if vmm_pcid_of(fake(2)) != 0
        return 12
    let c: u32 = vmm_pcid_assign(fake(PCID_LIVE_MAX as u64))
    if c == 0
        return 13
    # Release the rest so the free-ring sweep starts from a clean live set.
    i = 0
    while i <= PCID_LIVE_MAX as u64
        vmm_pcid_release(fake(i))
        i = i + 1
    if vmm_pcid_of(fake(0)) != 0
        return 14

    # Releasing a space bumps its ID's generation, so a CPU that had synced
    # it must flush before the ID is reused (the frames are gone).
    let d: u32 = vmm_pcid_assign(fake(2000))
    vmm_pcid_synced(0, d)
    if vmm_pcid_stale(0, d)
        return 19
    vmm_pcid_release(fake(2000))
    if not vmm_pcid_stale(0, d)
        return 20

    # FIFO reuse: one live space at a time, 4095 allocations see every ID
    # once; the 4096th gets the first one back, with a bumped generation.
    var seen: [4096]bool = [false; 4096]
    var first: u32 = 0
    var n: u64 = 0
    while n < 4096
        let id: u32 = vmm_pcid_assign(fake(1000 + n))
        if id == 0
            return 15
        if n < 4095
            if seen[id]
                return 16
            seen[id] = true
        else
            if id != first
                return 17
        if n == 0
            first = id
        vmm_pcid_release(fake(1000 + n))
        if vmm_pcid_of(fake(1000 + n)) != 0
            return 18
        n = n + 1
    0
"""


@pytest.mark.integration
def test_pcid_bookkeeping(tmp_path):
    rc = _run("ritz0", tmp_path, PROGRAM, PCID_MODULES)
    assert rc == 0, f"PCID bookkeeping check {rc} failed (see PROGRAM)"


def _fn_body(src: str, name: str) -> str:
    m = re.search(rf"^(?:pub )?fn {name}\(.*?(?=^\S|\Z)", src, re.S | re.M)
    assert m, f"{name} not found"
    return m.group(0)


def _pin_cpuid_gate():
    """PCID is enabled only with both CPUID.01H:ECX[17] and CPUID.07H:EBX[10]
    (INVPCID), or the invalidation story has no way to flush a non-current
    PCID."""
    src = VMM_SRC.read_text()
    assert re.search(r"CPUID1_ECX_PCID: u32 = 1 << 17", src)
    assert re.search(r"CPUID7_EBX_INVPCID: u32 = 1 << 10", src)
    detect = _fn_body(src, "vmm_pcid_detect")
    assert "cpuid(1, 0)" in detect and "cpuid(7, 0)" in detect
    assert "CPUID1_ECX_PCID" in detect and "CPUID7_EBX_INVPCID" in detect
    # And it is only turned on for the boot (BSP) and every AP.
    assert "vmm_enable_pcid()" in _fn_body(src, "vmm_init")
    assert "pcid_enable_here()" in _fn_body(src, "vmm_cpu_init")


def _pin_cr3_encodes_pcid():
    """A switch sets CR3[63] (keep other PCIDs) and the 12-bit ID; only a
    space with no PCID gets a flushing CR3."""
    body = _fn_body(VMM_SRC.read_text(), "pcid_cr3_for")
    assert "CR3_PCID_NOFLUSH" in body
    assert "(id as u64)" in body
    assert "PTE_ADDR_MASK" in body
    # The stale mark is acted on before the load.
    assert body.find("vmm_pcid_stale") < body.find("INVPCID_SINGLE")
    # vmm_switch_pml4 goes through it when enabled.
    switch = _fn_body(VMM_SRC.read_text(), "vmm_switch_pml4")
    assert "pcid_cr3_for" in switch and "g_pcid_enabled" in switch


def _pin_invpcid_types():
    """Type 2 for a whole-CPU flush (every PCID, globals included), type 1
    for a recycled/stale space, type 0 for individual pages."""
    src = VMM_SRC.read_text()
    assert re.search(r"INVPCID_INDIV: u64 = 0", src)
    assert re.search(r"INVPCID_SINGLE: u64 = 1", src)
    assert re.search(r"INVPCID_ALL: u64 = 2", src)
    flush_all = _fn_body(src, "vmm_flush_tlb_all")
    assert "INVPCID_ALL" in flush_all
    space = _fn_body(src, "vmm_flush_space")
    assert "INVPCID_SINGLE" in space and "INVPCID_INDIV" in space
    # A kernel-half unmap cannot pick one PCID: tlb_flush_here flushes all.
    kernel = _fn_body(TLB_SRC.read_text(), "tlb_flush_here")
    assert "vmm_pcid_enabled()" in kernel and "vmm_flush_tlb_all()" in kernel


def _pin_unmap_flushes_the_space_not_just_the_current_one():
    """With PCID this CPU keeps a space's tagged entries after it leaves, so
    an unmap must flush its PCID even when it is not current, and mark the
    space stale for every other CPU."""
    here = _fn_body(TLB_SRC.read_text(), "tlb_unmap_here")
    assert "vmm_flush_space(pml4, vaddr, pages)" in here
    assert "vmm_get_current_pml4()" not in here
    space = _fn_body(VMM_SRC.read_text(), "vmm_flush_space")
    assert "vmm_pcid_changed(id)" in space and "vmm_pcid_synced(vmm_cpu(), id)" in space


def _pin_free_retires_the_pcid():
    body = _fn_body(VMM_SRC.read_text(), "vmm_free_pml4")
    release = body.find("vmm_pcid_release(pml4)")
    assert release != -1
    assert release < body.find("vmm_free_user_pages(pml4)"), \
        "the PCID must be retired before its frames can be reused"


def _pin_live_table_written_only_by_create_and_free():
    """The live table is the one PCID structure the SMP design does not
    otherwise guard: a process may first run on an AP (#4881), so a switch
    must only look a PCID up. Assignment belongs to create, release to free,
    both on the CPU that owns address spaces."""
    src = VMM_SRC.read_text()
    assert "vmm_pcid_assign(new_pml4)" in _fn_body(src, "vmm_create_user_pml4")
    cr3 = _fn_body(src, "pcid_cr3_for")
    assert "vmm_pcid_of(pml4)" in cr3
    assert "vmm_pcid_assign" not in cr3


def _pin_live_table_fits_every_process():
    """A live address space per process slot: a table smaller than MAX_PROCS
    makes a running process switch without its PCID, losing the cache the
    table exists for."""
    cap = re.search(r"^pub const PCID_LIVE_MAX: i32 = (\d+)$", VMM_SRC.read_text(), re.M)
    slots = re.search(r"^pub const MAX_PROCS: i32 = (\d+)$",
                      (KERNEL_SRC / "proc" / "table.ritz").read_text(), re.M)
    assert cap and slots, "PCID_LIVE_MAX and MAX_PROCS are named constants"
    assert int(cap.group(1)) >= int(slots.group(1)), \
        f"PCID_LIVE_MAX {cap.group(1)} < MAX_PROCS {slots.group(1)}"


SOURCE_PINS = [
    _pin_cpuid_gate,
    _pin_live_table_fits_every_process,
    _pin_cr3_encodes_pcid,
    _pin_invpcid_types,
    _pin_unmap_flushes_the_space_not_just_the_current_one,
    _pin_free_retires_the_pcid,
    _pin_live_table_written_only_by_create_and_free,
]


@pytest.mark.unit
def test_source_pins():
    failed = []
    for pin in SOURCE_PINS:
        try:
            pin()
        except AssertionError as e:
            failed.append(f"{pin.__name__}: {e}")
    assert not failed, "\n".join(failed)
