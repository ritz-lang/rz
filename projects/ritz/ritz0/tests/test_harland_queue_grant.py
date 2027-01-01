"""QueueGrant (0x80B): the kernel side of lending a queue pair
(syscall/runtime/queue.ritz, docs/NETWORK_FASTPATH.md section 2, tier 2).

The NIC's owner lends one queue pair (its DMA runs and the device's
doorbell window) to a process holding CAP_TYPE_QUEUE with ASSIGN. That is a
trust boundary: the owner names the IRQ, the window, the runs and the
target, and the kernel maps another process's memory on its word. The test
compiles the real queue.ritz, window.ritz, dma_runs.ritz, driver_abi's
dma.ritz and errno.ritz into a host program, with doubles for the capability
table, the process table, the page tables and the log, and drives:

* every refusal, each with nothing mapped and nobody marked: a bad request
  pointer (Fault, through the handler), an IRQ the caller doesn't hold or
  doesn't own (NotOwner), no such window (NoWindow), a guarded window, one
  holding the queue registers, one of no device and one of another device
  (NotDoorbells), count 0 and 9 (BadCount), a repeated VA, a VA inside a
  run, another device's run and another pid's run (NotARun), a run already
  lent (RunLent, Busy through the handler), pid 0, above PID_MAX, a zombie
  and no such process (NoTarget), init and a target without QUEUE
  (NotEntitled), a target with DMA or a queue already (TargetBusy), and a
  full table (TableFull);
* a grant: the runs at the owner's VAs and frames, PTE_DEVICE, and the
  doorbell window's pages in the target's MMIO window;
* each way a share ends: queue_revoke_run, queue_revoke_device and
  queue_revoke_owner clear the target's leaves and mark it to exit, and
  touch no share they don't name; queue_target_exited forgets the record
  and marks nobody; each leaves the runs lendable again;
* a map that fails part way unmaps what the call mapped and records nothing.
"""

import os
import subprocess
from pathlib import Path

import pytest

import fast_link
from ritz0_inproc import run_ritz0

RITZ0_DIR = Path(__file__).resolve().parents[1]
RITZ_ROOT = RITZ0_DIR.parent
HARLAND = RITZ_ROOT.parent / "harland"
KERNEL_SRC = HARLAND / "kernel" / "src"

# tree path -> the real source compiled into the program.
REAL = {
    "mm/user.ritz": KERNEL_SRC / "mm" / "user.ritz",
    "syscall/runtime/queue.ritz": KERNEL_SRC / "syscall" / "runtime" / "queue.ritz",
    "drivers/virtio/window.ritz": KERNEL_SRC / "drivers" / "virtio" / "window.ritz",
    "mm/dma_runs.ritz": KERNEL_SRC / "mm" / "dma_runs.ritz",
    "syscall/errno.ritz": KERNEL_SRC / "syscall" / "errno.ritz",
    "cap/types.ritz": KERNEL_SRC / "cap" / "types.ritz",
    "driver_abi/dma.ritz": HARLAND / "driver_abi" / "src" / "dma.ritz",
}

# The capability table: the IRQ owners and the QUEUE holders a test names.
CAP_TABLE = """\
import cap.types { CAP_TYPE_QUEUE, CAP_RIGHT_ASSIGN }

const SLOTS: i32 = 16

var irq_objects: [16]u64
var irq_pids: [16]u32
var irq_count: i32 = 0
var queue_pids: [16]u32
var queue_count: i32 = 0

pub fn double_irq_owner(object_id: u64, pid: u32)
    irq_objects[irq_count] = object_id
    irq_pids[irq_count] = pid
    irq_count = irq_count + 1

pub fn double_entitle(pid: u32)
    queue_pids[queue_count] = pid
    queue_count = queue_count + 1

pub fn cap_irq_owner(object_id: u64) -> u32
    for i in 0..irq_count
        if irq_objects[i] == object_id
            return irq_pids[i]
    0

pub fn cap_process_has(pid: u32, cap_type: u8, right: u32) -> bool
    if cap_type != CAP_TYPE_QUEUE or right != CAP_RIGHT_ASSIGN
        return false
    for i in 0..queue_count
        if queue_pids[i] == pid
            return true
    false
"""

KLOG = """\
import ritzlib.strview { StrView }

pub fn klog(s: StrView)
    pass

pub fn klog_dec(n: i64)
    pass
"""

# A user pointer below the first page is not the caller's memory.
UPTR = """\
pub fn uptr_check_read(ptr: *u8, len: u64) -> i64
    if (ptr as u64) < 4096
        return -14
    0
"""

# The DMA window of one page table (double_dma_busy) holds a run already.
VMM = """\
pub const PTE_DEVICE: u64 = 512
pub const DRV_DMA_BASE: u64 = 0x7E0000000000
pub const DRV_MMIO_BASE: u64 = 0x7E8000000000

var dma_busy_pml4: u64 = 0

pub fn double_dma_busy(pml4: u64)
    dma_busy_pml4 = pml4

pub fn vmm_slot_end(pml4: u64, slot_base: u64) -> u64
    if slot_base == DRV_DMA_BASE and pml4 == dma_busy_pml4
        return slot_base + 4096
    slot_base
"""

PROC_TABLE = """\
import ritzlib.option

pub const PROC_ZOMBIE: u8 = 3
const PROC_READY: u8 = 1
const SLOTS: i32 = 16

pub struct Proc
    pid: u64
    state: u8
    bsp_rows: bool
    _pad: [6]u8

var procs: [16]Proc
var proc_count: i32 = 0
var current: u64 = 0

pub fn double_proc(pid: u32, zombie: bool)
    procs[proc_count] = Proc { pid: pid as u64, state: if zombie then PROC_ZOMBIE else PROC_READY, bsp_rows: false, _pad: [0; 6] }
    proc_count = proc_count + 1

pub fn double_current(pid: u32)
    current = pid as u64

pub fn proc_current_pid() -> u64
    current

pub fn proc_at(slot: i32) -> *Proc
    @procs[slot]

pub fn proc_is_init(p: *Proc) -> bool
    p.pid == 1

pub fn proc_slot_of(pid: u64) -> Option<i32>
    for i in 0..proc_count
        if pid != 0 and procs[i].pid == pid
            return Some(i)
    None

pub fn proc_state(i: i32) -> u8
    procs[i].state

pub fn proc_note_bsp_rows_of(slot: i32)
    procs[slot].bsp_rows = true

# `pid` gives something back on the BSP when it exits.
pub fn double_exits_on_bsp(pid: u32) -> bool
    match proc_slot_of(pid as u64)
        Some(i) => procs[i].bsp_rows
        None => false
"""

NET = """\
import ritzlib.option
import proc.table { proc_slot_of }

# A live process's page table is its pid's page.
pub fn pml4_of(pid: u32) -> u64
    match proc_slot_of(pid as u64)
        Some(_) => (pid as u64) * 4096
        None => 0
"""

PROCESS = """\
import ritzlib.result { Result }

pub enum MarkError
    NoProcess

var marked: [16]u64
var marked_count: i32 = 0

pub fn process_mark_exit(pid: u64) -> Result<(), MarkError>
    marked[marked_count] = pid
    marked_count = marked_count + 1
    Ok(())

pub fn double_marked() -> i32
    marked_count

pub fn double_was_marked(pid: u32) -> bool
    for i in 0..marked_count
        if marked[i] == pid as u64
            return true
    false

pub fn double_unmark()
    marked_count = 0
"""

# Handles are (pid, packed, type) -> object; leaves are recorded per page
# table, and a map of one physical address (double_fail_map_of) fails.
DRIVER = """\
import ritzlib.option
import mm.vmm { PTE_DEVICE, vmm_slot_end }

const HANDLES: i32 = 32
const LEAVES: i32 = 32

struct Handle
    pid: u32
    cap_type: u8
    _pad: [3]u8
    packed: u64
    object_id: u64

pub struct Leaf
    pml4: u64
    vaddr: u64
    phys: u64
    pages: u64
    flags: u64
    live: bool
    _pad: [7]u8

var handles: [32]Handle
var handle_count: i32 = 0
var leaves: [32]Leaf
var fail_phys: u64 = 0
var a_disk: u64 = 0

pub fn double_disk(object_id: u64)
    a_disk = object_id

pub fn drv_device_lends_queues(object_id: u64) -> bool
    object_id != a_disk

pub fn double_hold(pid: u32, packed: u64, cap_type: u8, object_id: u64)
    handles[handle_count] = Handle { pid: pid, cap_type: cap_type, _pad: [0, 0, 0], packed: packed, object_id: object_id }
    handle_count = handle_count + 1

pub fn double_fail_map_of(phys: u64)
    fail_phys = phys

pub fn held_object(pid: u32, packed: u64, cap_type: u8) -> Option<u64>
    for i in 0..handle_count
        let h: Handle = handles[i]
        if h.pid == pid and h.packed == packed and h.cap_type == cap_type
            return Some(h.object_id)
    None

pub fn drv_dma_leaf() -> u64
    0x7

pub fn drv_mmio_leaf() -> u64
    0x1F | PTE_DEVICE

pub fn window_room(pml4: u64, base: u64, pages: u64) -> Option<u64>
    Some(vmm_slot_end(pml4, base))

pub fn map_run(pml4: u64, vaddr: u64, phys: u64, pages: u64, flags: u64) -> bool
    if fail_phys != 0 and phys == fail_phys
        return false
    for i in 0..LEAVES
        if not leaves[i].live
            leaves[i] = Leaf { pml4: pml4, vaddr: vaddr, phys: phys, pages: pages, flags: flags, live: true, _pad: [0, 0, 0, 0, 0, 0, 0] }
            return true
    false

pub fn unmap_run(pid: u32, pml4: u64, vaddr: u64, pages: u64)
    for i in 0..LEAVES
        let l: Leaf = leaves[i]
        if l.live and l.pml4 == pml4 and l.vaddr == vaddr and l.pages == pages
            leaves[i].live = false

pub fn double_leaves_in(pml4: u64) -> i32
    var n: i32 = 0
    for i in 0..LEAVES
        if leaves[i].live and leaves[i].pml4 == pml4
            n = n + 1
    n

pub fn double_leaves() -> i32
    var n: i32 = 0
    for i in 0..LEAVES
        if leaves[i].live
            n = n + 1
    n

pub fn double_leaf_at(pml4: u64, vaddr: u64) -> Option<Leaf>
    for i in 0..LEAVES
        if leaves[i].live and leaves[i].pml4 == pml4 and leaves[i].vaddr == vaddr
            return Some(leaves[i])
    None
"""

DOUBLES = {
    "cap/table.ritz": CAP_TABLE,
    "klog.ritz": KLOG,
    "mm/uptr.ritz": UPTR,
    "mm/vmm.ritz": VMM,
    "proc/table.ritz": PROC_TABLE,
    "syscall/runtime/net.ritz": NET,
    "syscall/runtime/process.ritz": PROCESS,
    "syscall/runtime/driver.ritz": DRIVER,
}


def _compile(tmp_path, path, name, extra=()):
    ll = tmp_path / f"{name}.ll"
    env = dict(os.environ, RITZ_PATH=f"{tmp_path / 'tree'}:{RITZ_ROOT}:{tmp_path}")
    proc = run_ritz0([str(path), "-o", str(ll), *extra], cwd=tmp_path, env=env, timeout=300)
    assert proc.returncode == 0 and ll.exists(), f"ritz0 rejected {name}:\n{proc.stdout}{proc.stderr}"
    return ll


def _run(tmp_path, src):
    """Compile the real modules and the doubles with `src`, link, run: the exit status."""
    tree = tmp_path / "tree"
    sources = dict(DOUBLES)
    sources.update({rel: path.read_text() for rel, path in REAL.items()})
    for rel, text in sources.items():
        (tree / rel).parent.mkdir(parents=True, exist_ok=True)
        (tree / rel).write_text(text)
    (tmp_path / "t.ritz").write_text(src)
    objs = [str(_compile(tmp_path, tmp_path / "t.ritz", "t"))]
    objs += [str(_compile(tmp_path, tree / rel, rel[:-5].replace("/", "_"), ("--no-runtime",)))
             for rel in sources]
    # Span.copy_from's memmove and Span.zero's memset.
    objs.append(str(_compile(tmp_path, RITZ_ROOT / "ritzlib" / "str.ritz", "str", ("--no-runtime",))))
    exe = tmp_path / "t"
    link = fast_link.clang(["clang", "--target=x86_64-unknown-linux-gnu", *objs, "-o", str(exe),
                            "-nostdlib", "-no-pie"], capture_output=True, text=True)
    assert link.returncode == 0, f"link failed:\n{link.stderr[-3000:]}"
    return subprocess.run([str(exe)], capture_output=True, timeout=60, check=False).returncode


# Exit status: the number of the first claim that failed, 0 if all held.
PROGRAM = """\
import ritzlib.option
import ritzlib.result { Result }
import cap.types { CAP_TYPE_IRQ, CAP_TYPE_MMIO }
import cap.table { double_irq_owner, double_entitle }
import driver_abi.dma { QueueGrantReq, QUEUE_GRANT_RUNS_MAX }
import drivers.virtio.window { PhysRange, phys_range, phys_range_none, vio_window_add, vio_window_bind_device }
import mm.dma_runs { DmaRun, dma_run_add }
import mm.vmm { PTE_DEVICE, DRV_DMA_BASE, DRV_MMIO_BASE, double_dma_busy }
import proc.table { double_proc, double_current, double_exits_on_bsp }
import syscall.errno { Errno }
import syscall.runtime.driver { double_disk, Leaf, double_hold, double_fail_map_of, double_leaves, double_leaves_in, double_leaf_at }
import syscall.runtime.net { pml4_of }
import syscall.runtime.process { double_marked, double_was_marked, double_unmark }
import syscall.runtime.queue {
    GrantError, queue_grant, sys_queue_grant_handler,
    queue_revoke_owner, queue_revoke_device, queue_revoke_run, queue_target_exited,
}

const P: u64 = 4096
const INIT: u32 = 1
const OWNER: u32 = 10
const OTHER: u32 = 11
const T1: u32 = 20
const T2: u32 = 21
const T3: u32 = 22
const T4: u32 = 23
const T5: u32 = 24
const T6: u32 = 25
const NO_QUEUE: u32 = 30
const ZOMBIE: u32 = 31
const HAS_DMA: u32 = 32
const NIC_A: u64 = 0x100
const NIC_B: u64 = 0x200
const NIC_C: u64 = 0x300        # OTHER's IRQ; OWNER holds a handle to it
const BAR_A: u64 = 0xF0000000
const BAR_B: u64 = 0xF1000000
const DOORS_A: u64 = 0xF0003000
const H_IRQ_A: u64 = 1
const H_IRQ_B: u64 = 2
const H_IRQ_C: u64 = 3
const H_DOORS_A: u64 = 0x10
const H_DOORS_B: u64 = 0x11
const H_GUARDED: u64 = 0x12
const H_QREGS: u64 = 0x13
const H_UNBOUND: u64 = 0x14
const H_NO_RECORD: u64 = 0x15
const H_UNHELD: u64 = 0x99
const B_RUN: u64 = 10           # device B's run, OWNER's
const OTHER_RUN: u64 = 11       # OTHER's run of device A

# OWNER's runs of device A are 0..=7, two pages each.
fn run_va(k: u64) -> u64
    DRV_DMA_BASE + k * 2 * P

fn run_phys(k: u64) -> u64
    0x100000 + k * 0x10000

fn add_run(pid: u32, object_id: u64, k: u64) -> bool
    dma_run_add(DmaRun { pid: pid, dom: 0, object_id: object_id, vaddr: run_va(k), iova: 0, phys: run_phys(k), pages: 2 })

fn window(phys: u64, table: u64, queue_regs: u64, device: u64) -> Option<u64>
    let t: PhysRange = if table == 0 then phys_range_none() else phys_range(table, 0x100)
    let q: PhysRange = if queue_regs == 0 then phys_range_none() else phys_range(queue_regs, 0x38)
    let id: u64 = vio_window_add(phys, 0x1000, 4, t, phys_range_none(), q, 0x18)?
    if device != 0 and not vio_window_bind_device(id, device)
        return None
    Some(id)

fn world() -> bool
    double_proc(INIT, false)
    double_proc(OWNER, false)
    double_proc(OTHER, false)
    double_proc(T1, false)
    double_proc(T2, false)
    double_proc(T3, false)
    double_proc(T4, false)
    double_proc(T5, false)
    double_proc(T6, false)
    double_proc(NO_QUEUE, false)
    double_proc(ZOMBIE, true)
    double_proc(HAS_DMA, false)
    double_entitle(INIT)
    double_entitle(T1)
    double_entitle(T2)
    double_entitle(T3)
    double_entitle(T4)
    double_entitle(T5)
    double_entitle(T6)
    double_entitle(ZOMBIE)
    double_entitle(HAS_DMA)
    double_dma_busy(pml4_of(HAS_DMA))
    double_irq_owner(NIC_A, OWNER)
    double_irq_owner(NIC_B, OWNER)
    double_irq_owner(NIC_C, OTHER)
    double_hold(OWNER, H_IRQ_A, CAP_TYPE_IRQ, NIC_A)
    double_hold(OWNER, H_IRQ_B, CAP_TYPE_IRQ, NIC_B)
    double_hold(OWNER, H_IRQ_C, CAP_TYPE_IRQ, NIC_C)
    let doors_a: u64 = match window(DOORS_A, 0, BAR_A, NIC_A)
        Some(id) => id
        None => return false
    let doors_b: u64 = match window(BAR_B + 0x3000, 0, BAR_B, NIC_B)
        Some(id) => id
        None => return false
    let guarded: u64 = match window(BAR_A + 0x2000, BAR_A + 0x2800, 0, NIC_A)
        Some(id) => id
        None => return false
    let qregs: u64 = match window(BAR_A, 0, BAR_A + 0x20, NIC_A)
        Some(id) => id
        None => return false
    let unbound: u64 = match window(BAR_A + 0x4000, 0, 0, 0)
        Some(id) => id
        None => return false
    # A window belongs to one device: binding it to another is refused.
    if vio_window_bind_device(doors_a, NIC_B) or not vio_window_bind_device(doors_a, NIC_A) or vio_window_bind_device(999, NIC_A)
        return false
    double_hold(OWNER, H_DOORS_A, CAP_TYPE_MMIO, doors_a)
    double_hold(OWNER, H_DOORS_B, CAP_TYPE_MMIO, doors_b)
    double_hold(OWNER, H_GUARDED, CAP_TYPE_MMIO, guarded)
    double_hold(OWNER, H_QREGS, CAP_TYPE_MMIO, qregs)
    double_hold(OWNER, H_UNBOUND, CAP_TYPE_MMIO, unbound)
    double_hold(OWNER, H_NO_RECORD, CAP_TYPE_MMIO, 999)
    for k in 0..8
        if not add_run(OWNER, NIC_A, k as u64)
            return false
    add_run(OWNER, NIC_B, B_RUN) and add_run(OTHER, NIC_A, OTHER_RUN)

# `count` VAs: runs first, first + 1, ...
fn req(irq: u64, notify: u64, count: u64, first: u64) -> QueueGrantReq
    var vaddrs: [QUEUE_GRANT_RUNS_MAX]u64 = [0; QUEUE_GRANT_RUNS_MAX]
    var i: u64 = 0
    while i < count and i < QUEUE_GRANT_RUNS_MAX
        vaddrs[i] = run_va(first + i)
        i = i + 1
    QueueGrantReq { irq: irq, notify: notify, count: count, vaddrs: vaddrs }

fn lend(count: u64, first: u64) -> QueueGrantReq
    req(H_IRQ_A, H_DOORS_A, count, first)

fn code(e: GrantError) -> i32
    match e
        NotOwner => 1
        NoWindow => 2
        NotDoorbells => 3
        BadCount => 4
        NotARun => 5
        RunLent => 6
        NoTarget => 7
        NotEntitled => 8
        TargetBusy => 9
        TableFull => 10
        NoRoom => 11

fn refused(target: u64, r: QueueGrantReq, want: GrantError) -> bool
    match queue_grant(OWNER, target, @r)
        Ok(_) => false
        Err(e) => code(e) == code(want)

fn granted(target: u32, r: QueueGrantReq) -> bool
    match queue_grant(OWNER, target as u64, @r)
        Ok(vaddr) => vaddr == DRV_MMIO_BASE
        Err(_) => false

# The run's leaf in `target`: the owner's frames at the owner's VA, a
# device leaf its teardown never frees.
fn has_run(target: u32, k: u64) -> bool
    match double_leaf_at(pml4_of(target), run_va(k))
        Some(l) => l.phys == run_phys(k) and l.pages == 2 and (l.flags & PTE_DEVICE) != 0
        None => false

fn has_doorbells(target: u32) -> bool
    match double_leaf_at(pml4_of(target), DRV_MMIO_BASE)
        Some(l) => l.phys == DOORS_A and l.pages == 1
        None => false

fn main() -> i32
    if not world()
        return 99
    double_current(OWNER)
    # 1: a request that is not the caller's memory
    if sys_queue_grant_handler(T1 as u64, 0x10, 0, 0) != Errno.Fault as i64
        return 1
    # 2: an IRQ the caller doesn't hold, holds but doesn't own, or a window
    # handle where the IRQ goes
    if not refused(T1 as u64, req(H_UNHELD, H_DOORS_A, 1, 0), GrantError.NotOwner)
        return 2
    if not refused(T1 as u64, req(H_IRQ_C, H_DOORS_A, 1, 0), GrantError.NotOwner)
        return 2
    if not refused(T1 as u64, req(H_DOORS_A, H_DOORS_A, 1, 0), GrantError.NotOwner)
        return 2
    # 3: no such window: not held, not an MMIO handle, no window record
    if not refused(T1 as u64, req(H_IRQ_A, H_UNHELD, 1, 0), GrantError.NoWindow)
        return 3
    if not refused(T1 as u64, req(H_IRQ_A, H_IRQ_A, 1, 0), GrantError.NoWindow)
        return 3
    if not refused(T1 as u64, req(H_IRQ_A, H_NO_RECORD, 1, 0), GrantError.NoWindow)
        return 3
    # 4: not the IRQ's device's doorbells: the MSI-X table's page, the queue
    # registers' page, a window of no device, a window of another device
    if not refused(T1 as u64, req(H_IRQ_A, H_GUARDED, 1, 0), GrantError.NotDoorbells)
        return 4
    if not refused(T1 as u64, req(H_IRQ_A, H_QREGS, 1, 0), GrantError.NotDoorbells)
        return 4
    if not refused(T1 as u64, req(H_IRQ_A, H_UNBOUND, 1, 0), GrantError.NotDoorbells)
        return 4
    if not refused(T1 as u64, req(H_IRQ_A, H_DOORS_B, 1, 0), GrantError.NotDoorbells)
        return 4
    # 21: the same request for a disk's own queue
    double_disk(NIC_A)
    if not refused(T1 as u64, lend(1, 0), GrantError.NotDoorbells)
        return 21
    double_disk(0)
    # 5: count 0, and one above QUEUE_GRANT_RUNS_MAX
    if not refused(T1 as u64, lend(0, 0), GrantError.BadCount) or not refused(T1 as u64, lend(QUEUE_GRANT_RUNS_MAX + 1, 0), GrantError.BadCount)
        return 5
    # 6: a VA twice, a VA inside a run, another device's run, another pid's run
    var twice: QueueGrantReq = lend(2, 0)
    twice.vaddrs[1] = run_va(0)
    if not refused(T1 as u64, twice, GrantError.NotARun)
        return 6
    var inside: QueueGrantReq = lend(1, 0)
    inside.vaddrs[0] = run_va(0) + P
    if not refused(T1 as u64, inside, GrantError.NotARun)
        return 6
    if not refused(T1 as u64, lend(1, B_RUN), GrantError.NotARun) or not refused(T1 as u64, lend(1, OTHER_RUN), GrantError.NotARun)
        return 6
    # 7: no such live process: pid 0, past PID_MAX (it would truncate to
    # T1), a zombie, a pid nobody has
    if not refused(0, lend(1, 0), GrantError.NoTarget) or not refused(0x100000000 + T1 as u64, lend(1, 0), GrantError.NoTarget)
        return 7
    if not refused(ZOMBIE as u64, lend(1, 0), GrantError.NoTarget) or not refused(99, lend(1, 0), GrantError.NoTarget)
        return 7
    # 8: init, even holding QUEUE; a target without QUEUE
    if not refused(INIT as u64, lend(1, 0), GrantError.NotEntitled) or not refused(NO_QUEUE as u64, lend(1, 0), GrantError.NotEntitled)
        return 8
    # 9: a target with a DMA window of its own
    if not refused(HAS_DMA as u64, lend(1, 0), GrantError.TargetBusy)
        return 9
    # 10: no refusal mapped anything or marked anyone
    if double_leaves() != 0 or double_marked() != 0
        return 10
    if double_exits_on_bsp(T1)
        return 10
    # 11: a grant maps the runs at the owner's VAs and the doorbells first
    # in the target's MMIO window
    if not granted(T1, lend(2, 0))
        return 11
    if not double_exits_on_bsp(T1)
        return 11
    if double_leaves_in(pml4_of(T1)) != 3 or not has_run(T1, 0) or not has_run(T1, 1) or not has_doorbells(T1)
        return 11
    # 12: a target with a queue already
    if not refused(T1 as u64, lend(1, 2), GrantError.TargetBusy)
        return 12
    # 13: a run already lent, to anyone, alone or beside a free one; Busy
    # through the handler
    if not refused(T2 as u64, lend(1, 1), GrantError.RunLent) or not refused(T2 as u64, req(H_IRQ_A, H_DOORS_A, 2, 0), GrantError.RunLent)
        return 13
    let lent_again: QueueGrantReq = lend(2, 1)
    if sys_queue_grant_handler(T2 as u64, @lent_again as u64, 0, 0) != Errno.Busy as i64 or double_leaves_in(pml4_of(T2)) != 0
        return 13
    # 14: the handler copies the request and returns the doorbells' VA
    let through_handler: QueueGrantReq = lend(1, 7)
    if sys_queue_grant_handler(T6 as u64, @through_handler as u64, 0, 0) != DRV_MMIO_BASE as i64 or not has_run(T6, 7)
        return 14
    # 15: the target exiting forgets the share and marks nobody: its runs
    # can be lent again
    queue_target_exited(T1)
    if double_marked() != 0 or not granted(T2, lend(2, 0))
        return 15
    # 16: four live shares fill the table; a fifth is refused, unmapped
    if not granted(T3, lend(1, 2)) or not granted(T4, lend(1, 3))
        return 16
    if not refused(T5 as u64, lend(1, 4), GrantError.TableFull) or double_leaves_in(pml4_of(T5)) != 0
        return 16
    # 17: freeing a run revokes only the share that lent it
    queue_revoke_run(OWNER, NIC_A, run_va(5))
    queue_revoke_run(OWNER, NIC_B, run_va(2))
    queue_revoke_run(OTHER, NIC_A, run_va(2))
    if double_marked() != 0
        return 17
    queue_revoke_run(OWNER, NIC_A, run_va(2))
    if double_marked() != 1 or not double_was_marked(T3) or double_leaves_in(pml4_of(T3)) != 0
        return 17
    if double_leaves_in(pml4_of(T2)) != 3 or double_leaves_in(pml4_of(T4)) != 2
        return 17
    # 18: giving up a device revokes every share of it, and no other
    double_unmark()
    queue_revoke_device(OWNER, NIC_B)
    queue_revoke_device(OTHER, NIC_A)
    if double_marked() != 0
        return 18
    queue_revoke_device(OWNER, NIC_A)
    if double_marked() != 3 or not double_was_marked(T2) or not double_was_marked(T4) or not double_was_marked(T6)
        return 18
    if double_leaves_in(pml4_of(T2)) != 0 or double_leaves_in(pml4_of(T4)) != 0 or double_leaves_in(pml4_of(T6)) != 0
        return 18
    # 19: the owner exiting revokes every share it lent; then all its runs
    # are free to lend again
    double_unmark()
    if not granted(T5, lend(2, 0))
        return 19
    queue_revoke_owner(OTHER)
    if double_marked() != 0
        return 19
    queue_revoke_owner(OWNER)
    if double_marked() != 1 or not double_was_marked(T5) or double_leaves_in(pml4_of(T5)) != 0
        return 19
    # 20: a map that fails after the runs unmaps them and records nothing
    double_unmark()
    double_fail_map_of(DOORS_A)
    if not refused(T3 as u64, lend(3, 0), GrantError.NoRoom) or double_leaves_in(pml4_of(T3)) != 0
        return 20
    double_fail_map_of(0)
    if not granted(T3, lend(3, 0))
        return 20
    0
"""

CLAIMS = {
    99: "the test world did not build (a window bound to two devices?)",
    1: "a bad request pointer -> Fault", 2: "NotOwner", 3: "NoWindow", 4: "NotDoorbells",
    5: "BadCount", 6: "NotARun", 7: "NoTarget", 8: "NotEntitled", 9: "TargetBusy (DMA)",
    10: "a refusal mapped or marked something", 11: "a grant's leaves",
    12: "TargetBusy (a queue already)", 13: "RunLent", 14: "the handler's grant",
    15: "queue_target_exited", 16: "TableFull", 17: "queue_revoke_run",
    18: "queue_revoke_device", 19: "queue_revoke_owner", 20: "a failed map undone",
    21: "a disk lends no queue",
}


@pytest.mark.integration
def test_queue_grant_refusals_grant_and_revocation(tmp_path):
    rc = _run(tmp_path, PROGRAM)
    assert rc == 0, f"QueueGrant claim failed: {CLAIMS.get(rc, f'exit {rc}')}"
