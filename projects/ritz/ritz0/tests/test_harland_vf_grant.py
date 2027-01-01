"""VfGrant (0x80C): the kernel side of giving a service an SR-IOV virtual
function (syscall/runtime/vf.ritz, docs/NETWORK_FASTPATH.md section 2,
tier 3).

The owner of an igb's physical function names one of its VFs and a target
holding CAP_TYPE_VF with ASSIGN; the kernel grants the target the VF's IRQ
(making it the VF's IRQ owner) and its register window. That is a trust
boundary: the owner names the IRQ, the index and the target, and the
kernel hands a device to another process on its word. The test compiles
the real vf.ritz, cap/types.ritz, driver_abi's dma.ritz and errno.ritz
into a host program, with doubles for the capability table, the process
table, the device records and the log, and drives:

* every refusal, each with nothing granted and nobody marked: a bad reply
  pointer (Fault, through the handler), an IRQ the caller doesn't hold,
  doesn't own, or holds as another type (NotOwner), an index past the VFs
  up, one that would truncate, a device with no VFs (NoSuchVf), pid 0,
  above PID_MAX, a zombie and no such process (NoTarget), init and a
  target without VF (NotEntitled), a target holding a VF already
  (TargetBusy, Exist through the handler), a VF another process owns
  or one lent already (VfBusy, Busy through the handler), a VF whose
  quiesce failed (Unfit);
* a grant: both handles in the target's table naming the VF, the target
  the VF's IRQ owner, its MSI-X entries unmasked, the reply copied out;
* a grant whose second insert fails takes the first back: nothing held;
* each way a grant ends: vf_revoke_device and vf_revoke_owner mark the
  target to exit once and touch no grant they don't name; vf_hand_over
  moves the grants to the PF's new owner; vf_target_exited forgets the
  record, and the VF is free again once its IRQ owner is gone;
* vf_register refuses a VF recorded twice and a full table.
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
    "syscall/runtime/vf.ritz": KERNEL_SRC / "syscall" / "runtime" / "vf.ritz",
    "syscall/errno.ritz": KERNEL_SRC / "syscall" / "errno.ritz",
    "cap/types.ritz": KERNEL_SRC / "cap" / "types.ritz",
    "driver_abi/dma.ritz": HARLAND / "driver_abi" / "src" / "dma.ritz",
}

# The capability table: IRQ owners, VF holders, and the entries the kernel
# grants. A table given room (double_room) takes only that many inserts.
CAP_TABLE = """\
import cap.types {
    CapHandle, CAP_TYPE_IRQ, CAP_TYPE_VF, CAP_RIGHT_ASSIGN, cap_handle_init, cap_handle_invalid,
}

var irq_objects: [16]u64
var irq_pids: [16]u32
var irq_count: i32 = 0
var vf_pids: [16]u32
var vf_count: i32 = 0

struct Grant
    pid: u32
    cap_type: u8
    live: bool
    _pad: [2]u8
    rights: u32
    object_id: u64

var grants: [32]Grant
var grant_count: i32 = 0
var room_pid: u32 = 0
var room_left: i32 = 0

pub fn double_irq_owner(object_id: u64, pid: u32)
    for i in 0..irq_count
        if irq_objects[i] == object_id
            irq_pids[i] = pid
            return
    irq_objects[irq_count] = object_id
    irq_pids[irq_count] = pid
    irq_count = irq_count + 1

pub fn double_entitle(pid: u32)
    vf_pids[vf_count] = pid
    vf_count = vf_count + 1

pub fn double_room(pid: u32, inserts: i32)
    room_pid = pid
    room_left = inserts

# `pid`'s table is freed: the IRQs it owns have no owner.
pub fn double_table_freed(pid: u32)
    for i in 0..irq_count
        if irq_pids[i] == pid
            irq_pids[i] = 0

pub fn cap_irq_owner(object_id: u64) -> u32
    for i in 0..irq_count
        if irq_objects[i] == object_id
            return irq_pids[i]
    0

pub fn cap_process_has(pid: u32, cap_type: u8, right: u32) -> bool
    if cap_type != CAP_TYPE_VF or right != CAP_RIGHT_ASSIGN
        return false
    for i in 0..vf_count
        if vf_pids[i] == pid
            return true
    false

pub fn cap_kernel_grant(pid: u32, cap_type: u8, rights: u32, object_id: u64) -> CapHandle
    if pid == room_pid
        if room_left == 0
            return cap_handle_invalid()
        room_left = room_left - 1
    if cap_type == CAP_TYPE_IRQ
        let owner: u32 = cap_irq_owner(object_id)
        if owner != 0 and owner != pid
            return cap_handle_invalid()
        double_irq_owner(object_id, pid)
    grants[grant_count] = Grant { pid: pid, cap_type: cap_type, live: true, _pad: [0, 0], rights: rights, object_id: object_id }
    grant_count = grant_count + 1
    cap_handle_init((grant_count - 1) as u32, 7)

pub fn cap_kernel_take_back(pid: u32, handle: CapHandle) -> bool
    let i: i32 = handle.index as i32
    if i >= grant_count or not grants[i].live or grants[i].pid != pid or handle.generation != 7
        return false
    grants[i].live = false
    if grants[i].cap_type == CAP_TYPE_IRQ and cap_irq_owner(grants[i].object_id) == pid
        double_irq_owner(grants[i].object_id, 0)
    true

# The live entry behind packed handle `packed` in `pid`'s table is
# `cap_type` with `rights` for `object_id`.
pub fn double_holds(pid: u32, packed: u64, cap_type: u8, rights: u32, object_id: u64) -> bool
    let i: i64 = (packed & 0xFFFFFFFF) as i64
    if (packed >> 32) != 7 or i >= grant_count as i64
        return false
    let g: Grant = grants[i]
    g.live and g.pid == pid and g.cap_type == cap_type and g.rights == rights and g.object_id == object_id

pub fn double_live_grants() -> i32
    var n: i32 = 0
    for i in 0..grant_count
        if grants[i].live
            n = n + 1
    n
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
pub fn uptr_check_write(ptr: *u8, len: u64) -> i64
    if (ptr as u64) < 4096
        return -14
    0
"""

PROC_TABLE = """\
import ritzlib.option

pub const PROC_ZOMBIE: u8 = 3
const PROC_READY: u8 = 1

pub struct Proc
    pid: u64
    state: u8
    bsp_rows: bool
    _pad: [6]u8

var procs: [32]Proc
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

# Handles are (pid, packed, type) -> object; a device is unfit once
# double_unfit names it; drv_device_unmask is counted per object.
DRIVER = """\
import ritzlib.option

struct Handle
    pid: u32
    cap_type: u8
    _pad: [3]u8
    packed: u64
    object_id: u64

var handles: [32]Handle
var handle_count: i32 = 0
var unfit: u64 = 0
var unmasked: [16]u64
var unmask_count: i32 = 0

pub fn double_hold(pid: u32, packed: u64, cap_type: u8, object_id: u64)
    handles[handle_count] = Handle { pid: pid, cap_type: cap_type, _pad: [0, 0, 0], packed: packed, object_id: object_id }
    handle_count = handle_count + 1

pub fn double_unfit(object_id: u64)
    unfit = object_id

pub fn double_unmasked(object_id: u64) -> i32
    var n: i32 = 0
    for i in 0..unmask_count
        if unmasked[i] == object_id
            n = n + 1
    n

pub fn held_object(pid: u32, packed: u64, cap_type: u8) -> Option<u64>
    for i in 0..handle_count
        let h: Handle = handles[i]
        if h.pid == pid and h.packed == packed and h.cap_type == cap_type
            return Some(h.object_id)
    None

pub fn drv_device_fit(object_id: u64) -> bool
    object_id != unfit

pub fn drv_device_unmask(object_id: u64)
    unmasked[unmask_count] = object_id
    unmask_count = unmask_count + 1
"""

DOUBLES = {
    "cap/table.ritz": CAP_TABLE,
    "klog.ritz": KLOG,
    "mm/uptr.ritz": UPTR,
    "proc/table.ritz": PROC_TABLE,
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
import cap.types { CAP_TYPE_IRQ, CAP_TYPE_MMIO, CAP_RIGHT_READ, CAP_RIGHT_WRITE }
import cap.table {
    cap_irq_owner, double_irq_owner, double_entitle, double_room, double_table_freed,
    double_holds, double_live_grants,
}
import driver_abi.dma { VfGrantReply }
import proc.table { double_proc, double_current, double_exits_on_bsp }
import syscall.errno { Errno }
import syscall.runtime.driver { double_hold, double_unfit, double_unmasked }
import syscall.runtime.process { double_marked, double_was_marked, double_unmark }
import syscall.runtime.vf {
    VfDevice, VfError, vf_register, vf_grant, sys_vf_grant_handler,
    vf_revoke_owner, vf_revoke_device, vf_hand_over, vf_target_exited,
}

const INIT: u32 = 1
const OWNER: u32 = 10
const OTHER: u32 = 11
const HEIR: u32 = 12
const T1: u32 = 20
const T2: u32 = 21
const T3: u32 = 22
const T4: u32 = 23
const NO_VF: u32 = 30
const ZOMBIE: u32 = 31
const PF_A: u64 = 0x100
const PF_B: u64 = 0x200         # OWNER's, with no VFs
const PF_C: u64 = 0x300         # OTHER's; OWNER holds a handle to it
const H_PF_A: u64 = 1
const H_PF_B: u64 = 2
const H_PF_C: u64 = 3
const H_WINDOW: u64 = 4         # an MMIO handle naming PF_A's object id
const H_UNHELD: u64 = 0x99
const RW: u32 = 3               # CAP_RIGHT_READ | CAP_RIGHT_WRITE

# PF_A's VF n: object 0x1000 + n, window 0x2000 + n, domain 5 + n.
fn vf_obj(n: u64) -> u64
    0x1000 + n

fn vf_window(n: u64) -> u64
    0x2000 + n

fn vf_of(pf: u64, n: u32, object_id: u64) -> VfDevice
    VfDevice { pf: pf, index: n, object_id: object_id, regs: 0x2000 + n as u64, regs_len: 0x4000, dom: 5 + n, vector: 40 + n as u8 }

fn world() -> bool
    double_proc(INIT, false)
    double_proc(OWNER, false)
    double_proc(OTHER, false)
    double_proc(HEIR, false)
    double_proc(T1, false)
    double_proc(T2, false)
    double_proc(T3, false)
    double_proc(T4, false)
    double_proc(NO_VF, false)
    double_proc(ZOMBIE, true)
    double_entitle(INIT)
    double_entitle(T1)
    double_entitle(T2)
    double_entitle(T3)
    double_entitle(T4)
    double_entitle(ZOMBIE)
    double_irq_owner(PF_A, OWNER)
    double_irq_owner(PF_B, OWNER)
    double_irq_owner(PF_C, OTHER)
    double_hold(OWNER, H_PF_A, CAP_TYPE_IRQ, PF_A)
    double_hold(OWNER, H_PF_B, CAP_TYPE_IRQ, PF_B)
    double_hold(OWNER, H_PF_C, CAP_TYPE_IRQ, PF_C)
    double_hold(OWNER, H_WINDOW, CAP_TYPE_MMIO, PF_A)
    double_hold(HEIR, H_PF_A, CAP_TYPE_IRQ, PF_A)
    for n in 0..3
        if not vf_register(vf_of(PF_A, n as u32, vf_obj(n as u64)))
            return false
    # Recorded once: by its PF and index, and by its object.
    if vf_register(vf_of(PF_A, 1, 0x1FFF)) or vf_register(vf_of(PF_C, 0, vf_obj(1)))
        return false
    # VF 2 has an IRQ owner of its own already.
    double_irq_owner(vf_obj(2), OTHER)
    true

fn code(e: VfError) -> i32
    match e
        NotOwner => 1
        NoSuchVf => 2
        NoTarget => 3
        NotEntitled => 4
        TargetBusy => 5
        VfBusy => 6
        Unfit => 7
        NoGrant => 8

fn refused(owner: u32, target: u64, irq: u64, n: u64, want: VfError) -> bool
    match vf_grant(owner, target, irq, n)
        Ok(_) => false
        Err(e) => code(e) == code(want)

fn refused_vf(target: u32, n: u64, want: VfError) -> bool
    refused(OWNER, target as u64, H_PF_A, n, want)

# `target` holds PF_A's VF `n` as the reply names it, and owns its IRQ.
fn holds_vf(target: u32, r: VfGrantReply, n: u64) -> bool
    let irq: bool = double_holds(target, r.irq, CAP_TYPE_IRQ, CAP_RIGHT_READ, vf_obj(n))
    let regs: bool = double_holds(target, r.regs, CAP_TYPE_MMIO, RW, vf_window(n))
    irq and regs and r.regs_len == 0x4000 and cap_irq_owner(vf_obj(n)) == target

fn granted(owner: u32, target: u32, n: u64) -> bool
    match vf_grant(owner, target as u64, H_PF_A, n)
        Ok(r) => holds_vf(target, r, n)
        Err(_) => false

fn main() -> i32
    if not world()
        return 99
    double_current(OWNER)
    if (CAP_RIGHT_READ | CAP_RIGHT_WRITE) != RW
        return 98
    # 1: a reply that is not the caller's memory
    if sys_vf_grant_handler(T1 as u64, H_PF_A, 0, 0x10) != Errno.Fault as i64
        return 1
    # 2: an IRQ the caller doesn't hold, holds but doesn't own, or an MMIO
    # handle naming the PF's object
    if not refused(OWNER, T1 as u64, H_UNHELD, 0, VfError.NotOwner)
        return 2
    if not refused(OWNER, T1 as u64, H_PF_C, 0, VfError.NotOwner)
        return 2
    if not refused(OWNER, T1 as u64, H_WINDOW, 0, VfError.NotOwner)
        return 2
    if not refused(OTHER, T1 as u64, H_PF_A, 0, VfError.NotOwner)
        return 2
    # 3: an index past the VFs up, one that truncates to VF 0, a device
    # with no VFs
    if not refused_vf(T1, 3, VfError.NoSuchVf) or not refused_vf(T1, 0x100000000, VfError.NoSuchVf)
        return 3
    if not refused(OWNER, T1 as u64, H_PF_B, 0, VfError.NoSuchVf)
        return 3
    # 4: no such live process: pid 0, past PID_MAX (it would truncate to
    # T1), a zombie, a pid nobody has
    if not refused(OWNER, 0, H_PF_A, 0, VfError.NoTarget) or not refused(OWNER, 0x100000000 + T1 as u64, H_PF_A, 0, VfError.NoTarget)
        return 4
    if not refused_vf(ZOMBIE, 0, VfError.NoTarget) or not refused_vf(99, 0, VfError.NoTarget)
        return 4
    # 5: init, even holding VF; a target without VF
    if not refused_vf(INIT, 0, VfError.NotEntitled) or not refused_vf(NO_VF, 0, VfError.NotEntitled)
        return 5
    # 6: a VF with an IRQ owner already
    if not refused_vf(T1, 2, VfError.VfBusy)
        return 6
    # 7: a VF whose last quiesce failed; Io through the handler
    double_unfit(vf_obj(1))
    if not refused_vf(T1, 1, VfError.Unfit)
        return 7
    let reply = VfGrantReply { irq: 0, regs: 0, regs_len: 0 }
    if sys_vf_grant_handler(T1 as u64, H_PF_A, 1, @reply as u64) != Errno.Io as i64
        return 7
    double_unfit(0)
    # 8: no refusal granted, unmasked or marked anything
    if double_live_grants() != 0 or double_marked() != 0 or double_unmasked(vf_obj(1)) != 0
        return 8
    if double_exits_on_bsp(T1)
        return 8
    # 9: a grant: both handles in the target naming the VF, the target its
    # IRQ owner, its MSI-X entries unmasked
    if not granted(OWNER, T1, 0) or double_unmasked(vf_obj(0)) != 1
        return 9
    if not double_exits_on_bsp(T1)
        return 9
    # 10: a target holding a VF already; Exist through the handler
    if not refused_vf(T1, 1, VfError.TargetBusy)
        return 10
    if sys_vf_grant_handler(T1 as u64, H_PF_A, 1, @reply as u64) != Errno.Exist as i64
        return 10
    # 11: a VF lent already; Busy through the handler
    if not refused_vf(T2, 0, VfError.VfBusy)
        return 11
    if sys_vf_grant_handler(T2 as u64, H_PF_A, 0, @reply as u64) != Errno.Busy as i64
        return 11
    # 12: a second insert that fails takes the first back: T2 holds
    # nothing and VF 1 has no owner
    double_room(T2, 1)
    if not refused_vf(T2, 1, VfError.NoGrant) or double_live_grants() != 2 or cap_irq_owner(vf_obj(1)) != 0
        return 12
    double_room(0, 0)
    # 13: the handler copies the reply out
    if sys_vf_grant_handler(T2 as u64, H_PF_A, 1, @reply as u64) != 0 or not holds_vf(T2, reply, 1)
        return 13
    # 14: the target exiting forgets the record and marks nobody; the VF
    # is free once its table (and IRQ ownership) is gone
    vf_target_exited(T1)
    if double_marked() != 0 or not refused_vf(T3, 0, VfError.VfBusy)
        return 14
    double_table_freed(T1)
    if not granted(OWNER, T3, 0)
        return 14
    # 15: a revocation names its owner and device
    vf_revoke_device(OTHER, PF_A)
    vf_revoke_device(OWNER, PF_B)
    vf_revoke_owner(OTHER)
    vf_revoke_owner(0)
    if double_marked() != 0
        return 15
    # 16: a handover moves the grants: the old owner's exit marks nobody,
    # and the new owner gives VFs
    vf_hand_over(OWNER, HEIR, PF_A)
    double_irq_owner(PF_A, HEIR)
    vf_revoke_owner(OWNER)
    if double_marked() != 0 or not refused(OWNER, T4 as u64, H_PF_A, 0, VfError.NotOwner)
        return 16
    # 17: the owner's exit marks each target once; the VFs stay busy until
    # the targets have exited
    vf_revoke_owner(HEIR)
    if double_marked() != 2 or not double_was_marked(T2) or not double_was_marked(T3)
        return 17
    vf_revoke_owner(HEIR)
    vf_revoke_device(HEIR, PF_A)
    if double_marked() != 2
        return 17
    if not refused(HEIR, T4 as u64, H_PF_A, 1, VfError.VfBusy)
        return 17
    # 20: one that let its IRQ go but has not exited still maps the window
    double_irq_owner(vf_obj(1), 0)
    if not refused(HEIR, T4 as u64, H_PF_A, 1, VfError.VfBusy)
        return 20
    double_irq_owner(vf_obj(1), T2)
    # 18: once the target has gone, the VF goes to the next; giving up the
    # device marks it
    double_unmark()
    vf_target_exited(T2)
    double_table_freed(T2)
    if not granted(HEIR, T4, 1)
        return 18
    vf_revoke_device(HEIR, PF_A)
    if double_marked() != 1 or not double_was_marked(T4)
        return 18
    # 19: the table holds VF_MAX VFs
    for n in 3..8
        if not vf_register(vf_of(PF_A, n as u32, vf_obj(n as u64)))
            return 19
    if vf_register(vf_of(PF_A, 8, vf_obj(8)))
        return 19
    0
"""

CLAIMS = {
    99: "the test world did not build (a VF registered twice?)",
    98: "READ | WRITE is not 3",
    1: "a bad reply pointer -> Fault", 2: "NotOwner", 3: "NoSuchVf", 4: "NoTarget",
    5: "NotEntitled", 6: "VfBusy (an IRQ owner)", 7: "Unfit",
    8: "a refusal granted, unmasked or marked something", 9: "a grant's handles",
    10: "TargetBusy", 11: "VfBusy (lent)", 12: "a failed second insert undone",
    13: "the handler's reply", 14: "vf_target_exited", 15: "a revocation of no grant",
    16: "vf_hand_over", 17: "vf_revoke_owner", 18: "a VF given again; vf_revoke_device",
    19: "the table's capacity", 20: "VfBusy (revoked, its IRQ let go)",
}


@pytest.mark.integration
def test_vf_grant_refusals_grant_and_revocation(tmp_path):
    rc = _run(tmp_path, PROGRAM)
    assert rc == 0, f"VfGrant claim failed: {CLAIMS.get(rc, f'exit {rc}')}"
