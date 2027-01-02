"""Harland gives each process its own fd table and releases it on exit (AGAST #2753, from #1844).

Every process used to share one kernel-wide table: vfs.ritz's kernel_fds and
fs/syscall.ritz's fs_file_state, both [64] and indexed by fd. So a child's
first open got the parent's next fd, only 61 fds (3..63) existed for
everyone, and an fd a child left open stayed taken after it exited.
origin/harland-main (3759515e, ed89529c, 7d8658ec, 242fdc09) added fd.ritz's
FdTable and per-pid contexts, but never released a context, so the next child
(children are always pid 2) inherited the last one's open fds.

Now fs/fd.ritz is the FdTable (growing from 16 fds to FD_TABLE_CAP, its own
unit tests are harland/test/test_fd.ritz) and fs/syscall.ritz keeps one FsProc
(an FdTable of per-fd file state) per live process. syscall/runtime/process.ritz
brackets each process: fs_process_start(pid) when it starts (process_enter_init
for init, spawn)
and fs_process_end() when it exits, which closes what it left open, flushing
writes as sys_close does, and makes the parent's table current again.

The behaviour tests compile the real fs/fd.ritz, fs/syscall.ritz, fs/vfs.ritz,
fs/stat.ritz and syscall/errno.ritz into host programs on every compiler, with stand-ins
for serial, the kernel heap (an arena that counts live allocations) and the
namespace: fs/kfs.ritz and the goliath modules fs/syscall.ritz calls (a few
named files; writes are recorded, and so are blob holds: every open holds its
file's blob and its last close must drop it, AGAST #1881). Exit codes name the failed claim. Source-level tests pin where the
process layer calls into fs. The boot-level checks are indium's
fd_table_test, fd_isolation_child (driven by init) and pid_child_test, run
by projects/harland/tools/test_tier1_boot.sh.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

from harland_proc_modules import bsp_exit
from ritz0_inproc import run_ritz0

# The per-CPU hooks proc/table.ritz, fs/syscall.ritz and syscall/dispatch.ritz
# declare `extern`: the kernel's are arch/x86_64/percpu.ritz
# cpu_index and sync/idle.ritz cpu_kick_if_idle. One CPU here.
CPU_HOOKS = """
pub fn cpu_index() -> i32
    0

pub fn cpu_kick_if_idle(cpu: i32)
    return

pub fn cpu_kick(cpu: i32)
    return
"""

# CPU_HOOKS for a program that counts the locks taken under another lock:
# spin_unlock asks for its CPU while it still holds the lock it lets go.
COUNTS_NESTED = CPU_HOOKS.replace("""
pub fn cpu_index() -> i32
    0
""", """
import sync.spin { spin_held_count }

var g_nested: i32 = 0

pub fn cpu_index() -> i32
    if spin_held_count(0) == 2
        g_nested += 1
    0
""")

RITZ0_DIR = Path(__file__).resolve().parents[1]
RITZ_ROOT = RITZ0_DIR.parent
RITZ_START = RITZ_ROOT / "runtime" / "ritz_start.x86_64.o"
PROJECTS = RITZ_ROOT.parent
HARLAND = PROJECTS / "harland"
INDIUM = PROJECTS / "indium"
TIER1 = HARLAND / "tier1"
KERNEL_SRC = HARLAND / "kernel" / "src"

# The kernel is built by ritz0 (build.py --no-runtime): these rows pin kernel
# behaviour, so another compiler adds no rule of its own (TESTING.md, "What a
# ritz0 pytest case costs").
COMPILERS = ["ritz0"]

# --- stand-ins ----------------------------------------------------------------

# The real serial.ritz drives the UART through port I/O (and doesn't parse on
# ritz1); only its StrView is needed here.
# serial.ritz's StrView is ritzlib's, re-exported, as the real module does:
# fs/syscall.ritz also imports ritzlib.span, whose StrView must be the same.
SERIAL_STUB = """\
pub import ritzlib.strview { StrView }
"""

# The kernel logs through klog; these have its signatures and
# do nothing.
KLOG_STUB = """\
import serial { StrView }

pub fn klog(s: StrView) -> i32
    return 0

pub fn klog_cstr(s: *u8) -> i32
    return 0

pub fn klog_dec(n: i64) -> i32
    return 0

pub fn klog_udec(n: u64) -> i32
    return 0

pub fn klog_hex(n: u64) -> i32
    return 0

pub fn klog_hex_width(n: u64, width: i32) -> i32
    return 0

pub fn klog_hex_prefix(n: u64) -> i32
    return 0
"""

# kalloc/kfree from an arena; heap_live() counts allocations not yet freed,
# so a test can see that a process's FsProc, path copies and write buffers
# all go back.
HEAP_STUB = """\
import mm.heap_use { HeapUse }

var g_arena: [16777216]u8
var g_top: u64 = 0
var g_live: i64 = 0

fn take(size: u64) -> *u8
    let n: u64 = (size + 15) & 18446744073709551600
    if g_top + n > 16777216
        return 0 as *u8
    let p: *u8 = @g_arena[0] + g_top
    g_top = g_top + n
    g_live = g_live + 1
    p

# As the kernel's, the memory is not zeroed: a field its caller forgets to
# set reads as 0xA5, a true bool.
pub fn kalloc(size: u64) -> *u8
    let p: *u8 = take(size)
    if p != null
        for i in 0..size
            *(p + i as i64) = 0xA5
    p

pub fn kfree(ptr: *u8) -> i32
    g_live = g_live - 1
    0

pub fn kalloc_for(size: u64, use: HeapUse) -> *u8
    kalloc(size)

pub fn kalloc_for_switching(size: u64, use: HeapUse) -> *u8
    kalloc(size)

pub fn kfree_for(ptr: *u8, size: u64, use: HeapUse) -> bool
    kfree(ptr) == 0

pub fn heap_live() -> i64
    g_live

# ritzlib.memory's page source, as the kernel's platform.ritz gives it:
# the kernel heap. The arena starts zeroed and is never reused.
pub fn ritz_platform_page_map(len: i64) -> *u8
    take(len as u64)

pub fn ritz_platform_page_unmap(p: *u8, len: i64) -> i32
    kfree(p)
"""

# Blob n (1-based) is file n's bytes; its id is hash[0] = n.
BLOB_ID_STUB = """\
pub struct BlobId
    hash: [32]u8

pub fn blob_id_zero() -> BlobId
    var z: BlobId = BlobId {}
    var i: i32 = 0
    while i < 32
        z.hash[i] = 0
        i = i + 1
    z

pub fn blob_id_is_zero(id: *BlobId) -> bool
    var i: i32 = 0
    while i < 32
        if (*id).hash[i] != 0
            return false
        i = i + 1
    true

pub fn blob_id_eq(a: *BlobId, b: *BlobId) -> bool
    var i: i32 = 0
    while i < 32
        if (*a).hash[i] != (*b).hash[i]
            return false
        i = i + 1
    true

pub fn blob_id_copy(src: *BlobId) -> BlobId
    var dst: BlobId = BlobId {}
    var i: i32 = 0
    while i < 32
        dst.hash[i] = (*src).hash[i]
        i = i + 1
    dst
"""

BLOB_STORE_STUB = """\
import goliath.blob_id { BlobId }
import mm.heap { kfree }
import ritzlib.span { Span }

# A heap block, given back unless a store took it; the stub's copies.
pub struct BlobRoom
    bytes: Span<u8>

impl Drop for BlobRoom
    fn drop(self: @&BlobRoom)
        let _ = kfree(self.bytes.ptr)

pub struct MemoryBlobStore
    count: i32

var g_store: MemoryBlobStore
var g_data: [8][64]u8
var g_size: [8]u64

pub fn blob_stub_store() -> *MemoryBlobStore
    @g_store

pub fn memory_store_get(store: *MemoryBlobStore, id: *BlobId) -> *u8
    let n: i32 = (*id).hash[0] as i32
    @g_data[n][0]

pub fn memory_store_get_size(store: *MemoryBlobStore, id: *BlobId) -> u64
    g_size[(*id).hash[0] as i32]

pub fn blob_stub_set(n: i32, data: *u8, size: u64)
    var i: u64 = 0
    while i < size and i < 64
        g_data[n][i as i32] = *(data + i)
        i = i + 1
    g_size[n] = size
"""

# Files by path: /a = "alpha", /b = "bravo"; a write creates or replaces one
# and is counted, so a flush is observable. Holds are counted too.
NAMESPACE_STUB = """\
import serial { StrView }
import goliath.blob_id { BlobId }
import goliath.blob_store {
    BlobRoom, MemoryBlobStore, blob_stub_store, blob_stub_set, memory_store_get,
    memory_store_get_size
}
import goliath.error { ErrorCode }
import ritzlib.span { Span, span_from_ptr }
import ritzlib.result
import ritzlib.option

pub struct Namespace
    count: i32

# goliath's stat record (AGAST #4832): every stub file is a 0644 regular file.
pub struct NsStat
    is_dir: bool
    is_link: bool
    size: u64
    modified: u64
    mode: u32
    file: u64
    links: u32

var g_ns: Namespace
var g_paths: [8][16]u8
var g_lens: [8]i64
var g_files: i32 = 0
var g_writes: i32 = 0
var g_holds: i32 = 0

fn find(path: StrView) -> i32
    var n: i32 = 1
    while n <= g_files
        if g_lens[n] == path.len
            var same: bool = true
            var i: i64 = 0
            while i < path.len
                if g_paths[n][i as i32] != *(path.ptr + i)
                    same = false
                i = i + 1
            if same
                return n
        n = n + 1
    0

fn add(name: *u8, len: i64, data: *u8, size: u64) -> i32
    g_files = g_files + 1
    var i: i64 = 0
    while i < len
        g_paths[g_files][i as i32] = *(name + i)
        i = i + 1
    g_lens[g_files] = len
    blob_stub_set(g_files, data, size)
    g_files

pub fn ns_stub_get() -> *Namespace
    if g_files == 0
        add(c"/a", 2, c"alpha", 5)
        add(c"/b", 2, c"bravo", 5)
        # A file under the /d directory: an openat walk's target (#5234).
        add(c"/d/x", 4, c"ex", 2)
    @g_ns

# "/d" and the image's "/lib" are directories: blob 200, which only
# fs/dirent.ritz's stand-in reads.
fn is_stub_dir(path: StrView) -> bool
    path.eq("/d") or path.eq("/lib")

pub fn namespace_resolve(ns: *Namespace, path: StrView) -> BlobId
    var id: BlobId = BlobId {}
    var i: i32 = 0
    while i < 32
        id.hash[i] = 0
        i = i + 1
    id.hash[0] = find(path) as u8
    if is_stub_dir(path)
        id.hash[0] = 200
    id

pub fn namespace_store(ns: *Namespace) -> *MemoryBlobStore
    blob_stub_store()

pub fn namespace_hold(ns: *Namespace, id: *BlobId) -> bool
    if (*id).hash[0] == 0
        return false
    g_holds = g_holds + 1
    true

pub fn namespace_unhold(ns: *Namespace, id: *BlobId)
    g_holds = g_holds - 1

pub fn ns_stub_write(path: StrView, data: *u8, size: u64) -> i32
    let n: i32 = find(path)
    if n == 0
        add(path.ptr, path.len, data, size)
    else
        blob_stub_set(n, data, size)
    if size > 0
        g_writes = g_writes + 1
    0

# The name `path` goes; its blob stays for whoever holds it.
pub fn ns_stub_remove(path: StrView)
    g_lens[find(path)] = -1

# The file at `from` takes the name `to`, whose own file loses it.
pub fn ns_stub_rename(from: StrView, to: StrView)
    let moved: i32 = find(from)
    ns_stub_remove(to)
    g_lens[moved] = to.len
    for i in 0..to.len
        g_paths[moved][i as i32] = *(to.ptr + i)

impl Namespace
    # A file no path finds, held by the caller.
    pub fn keep_room(self: @&Namespace, room: BlobRoom) -> BlobId
        var id: BlobId = BlobId {}
        id.hash = [0; 32]
        let kept: i32 = add(room.bytes.ptr, 0, room.bytes.ptr, room.bytes.len as u64)
        g_lens[kept] = -1
        id.hash[0] = kept as u8
        g_holds += 1
        id

pub fn namespace_stat(ns: *Namespace, path: StrView) -> Result<NsStat, ErrorCode>
    if is_stub_dir(path)
        return Ok(NsStat { is_dir: true, is_link: false, size: 0, modified: 0, mode: 493, file: 0, links: 1 })
    if find(path) == 0
        return Err(ErrorCode.NotFound)
    Ok(NsStat { is_dir: false, is_link: false, size: 0, modified: 0, mode: 420, file: 0, links: 1 })

pub struct StoredFile
    id: BlobId
    stat: NsStat
    bytes: Span<u8>

pub fn namespace_file(ns: *Namespace, path: StrView) -> Result<StoredFile, ErrorCode>
    let st: NsStat = namespace_stat(ns, path)?
    if st.is_dir
        return Err(ErrorCode.NotAFile)
    var id: BlobId = namespace_resolve(ns, path)
    let store: *MemoryBlobStore = blob_stub_store()
    let size: i64 = memory_store_get_size(store, @id) as i64
    Ok(StoredFile { id: id, stat: st, bytes: span_from_ptr<u8>(memory_store_get(store, @id), size) })

# A link (kfs_link's stand-in) gives its file identity STUB_FILE, whose one
# name is the link's new name; no other identity has a name.
pub const STUB_FILE: u64 = 9
var g_linked: i32 = 0

pub fn ns_stub_link(to: StrView) -> u64
    g_linked = find(to)
    if g_linked == 0
        g_linked = add(to.ptr, to.len, c"", 0)
    STUB_FILE

pub enum NameOfError
    Unnamed     # no entry has the identity
    TooLong     # an entry has it, but no path to one fits the buffer
    NoMemory    # no room to keep the search's place

# Paths here are 16 bytes, so no name can outgrow a real buffer: burying
# stands for a move of a directory above every name of STUB_FILE that took
# them all past AT_PATH_MAX (goliath's own tests build that tree).
var g_buried: bool = false

pub fn ns_stub_bury()
    g_buried = true

pub fn namespace_name_of(ns: *Namespace, file: u64, out: [u8]) -> Result<StrView, NameOfError>
    if file != STUB_FILE or g_linked == 0
        return Err(NameOfError.Unnamed)
    if g_buried or g_lens[g_linked] > out.len
        return Err(NameOfError.TooLong)
    Ok(StrView { ptr: @g_paths[g_linked][0], len: g_lens[g_linked] })

pub fn namespace_identify(ns: @&Namespace, path: StrView) -> Result<u64, ErrorCode>
    Err(ErrorCode.NotFound)

# Writes that carried data, whether `path` now holds `want`, and blob holds
# not yet dropped.
pub fn stub_writes() -> i32
    g_writes

pub fn stub_open_holds() -> i32
    g_holds

pub fn stub_holds(path: *u8, plen: i64, want: *u8, wlen: u64) -> bool
    let p: StrView = StrView { ptr: path, len: plen }
    var id: BlobId = namespace_resolve(@g_ns, p)
    if id.hash[0] == 0
        return false
    let data: *u8 = memory_store_get(blob_stub_store(), @id)
    var i: u64 = 0
    while i < wlen
        if *(want + i) != *(data + i)
            return false
        i = i + 1
    true
"""

KFS_STUB = """\
import serial { StrView }
import ritzlib.span { Span, span_from_ptr }
import goliath.blob_store { BlobRoom }
import mm.heap { kalloc }
import ritzlib.result
import syscall.errno { Errno }
import fs.open_plan { WriteMode }
import goliath.namespace {
    Namespace, NsStat, StoredFile, namespace_file, ns_stub_get, ns_stub_link,
    ns_stub_rename, ns_stub_write
}
import sync.spin { spin_held_count }
import fs.held_file { HeldFile }
import fs.links { Follow }
import fs.route { Tree, route_is_image }

pub const KFS_OK: i32 = 0

pub fn kfs_get() -> *Namespace
    ns_stub_get()

pub fn kfs_image_file(path: StrView) -> Option<StoredFile>
    if not route_is_image(path)
        return None
    match namespace_file(ns_stub_get(), path)
        Ok(found) => Some(found)
        Err(_) => None

pub fn kfs_ns_for(path: StrView) -> *Namespace
    ns_stub_get()

# The stub tree holds no symbolic links: every path resolves to itself.
pub fn kfs_resolve(path: StrView, follow: Follow, buf: [u8]) -> Result<StrView, Errno>
    Ok(path)

# Nor has it a pool, so no open's walk takes a file and no copy is shared.
pub enum PoolWant
    Look

pub enum PoolFile
    Shared(HeldFile)

pub struct OpenAsk
    want: PoolWant
    flags: i32
    may: fn(path: StrView, flags: i32) -> bool

pub struct OpenPath
    path: StrView
    file: Option<PoolFile>

pub fn kfs_resolve_open(path: StrView, follow: Follow, ask: OpenAsk, buf: [u8]) -> Result<OpenPath, Errno>
    Ok(OpenPath { path: path, file: None })

pub fn kfs_held_let_go(copy: @HeldFile)
    pass

pub fn kfs_has_storage() -> bool
    false

# No persistent namespace: fsync never saves here.
pub fn kfs_persist_get() -> *Namespace
    0 as *Namespace

pub fn kfs_is_persist(path: StrView) -> bool
    false

pub fn kfs_persist_write(path: StrView, data: *u8, size: u64) -> i32
    ns_stub_write(path, data, size)

pub fn kfs_persist_create(path: StrView, mode: u32) -> i32
    var empty: u8 = 0
    ns_stub_write(path, @empty, 0)

pub fn kfs_unlink(path: StrView) -> Result<(), Errno>
    Err(Errno.NoEnt)

pub fn kfs_rmdir(path: StrView) -> Result<(), Errno>
    Err(Errno.NoEnt)

pub fn kfs_rename(from: StrView, to: StrView) -> Result<(), Errno>
    Err(Errno.NoEnt)

pub fn kfs_chmod(path: StrView, mode: u32) -> Result<(), Errno>
    Ok(())

pub fn kfs_chmod_dir(file: u64, hint: StrView, mode: u32) -> Result<(), Errno>
    Ok(())

pub fn kfs_persist_mkdir(path: StrView) -> i32
    0

# mkdirat's mode: the last path and mode a create asked for, so a test can
# see that openat/mkdirat composed under the directory fd (#5234).
var g_mkdir_path: [64]u8
var g_mkdir_len: i64 = 0
var g_mkdir_mode: u32 = 0

pub fn kfs_persist_mkdir_mode(path: StrView, mode: u32) -> i32
    var i: i64 = 0
    while i < path.len and i < 64
        g_mkdir_path[i] = *(path.ptr + i)
        i = i + 1
    g_mkdir_len = path.len
    g_mkdir_mode = mode
    0

pub fn stub_mkdir_was(path: StrView) -> bool
    if g_mkdir_len != path.len
        return false
    var i: i64 = 0
    while i < path.len
        if g_mkdir_path[i] != *(path.ptr + i)
            return false
        i = i + 1
    true

pub fn stub_mkdir_mode() -> u32
    g_mkdir_mode

# symlinkat's link: the last name and target a link asked for, as mkdirat's.
var g_link: [128]u8
var g_link_len: i64 = 0

pub fn kfs_symlink(path: StrView, target: StrView) -> Result<(), Errno>
    g_link_len = 0
    for i in 0..path.len
        if g_link_len < 128
            g_link[g_link_len] = *(path.ptr + i)
            g_link_len += 1
    if g_link_len < 128
        g_link[g_link_len] = '>'
        g_link_len += 1
    for i in 0..target.len
        if g_link_len < 128
            g_link[g_link_len] = *(target.ptr + i)
            g_link_len += 1
    Ok(())

# Whether the last link was `path` holding `target`, as "path>target".
pub fn stub_link_was(both: StrView) -> bool
    if g_link_len != both.len
        return false
    for i in 0..both.len
        if g_link[i] != *(both.ptr + i)
            return false
    true

pub fn kfs_write(ns: *Namespace, path: StrView, data: *u8, size: u64) -> i32
    ns_stub_write(path, data, size)

pub fn kfs_mkdir(ns: *Namespace, path: StrView) -> i32
    0

pub fn kfs_save() -> i32
    0

# A directory's mode when mkdir gives none (fs/kfs.ritz's value).
pub const MKDIR_MODE: u32 = 493

pub fn kfs_save_later() -> i32
    0

# What an fd's fsync has yet to report: nothing fails here.
pub struct SyncMark
    seen: u64

# The locks held when the last fd asked for its mark, which each new row does.
var g_mark_locks: u32 = 0

pub fn stub_mark_locks() -> u32
    g_mark_locks

pub fn kfs_sync_mark() -> SyncMark
    g_mark_locks = spin_held_count(0)
    SyncMark { seen: 0 }

pub fn kfs_fsync(tree: Tree, mark: @&SyncMark) -> Result<(), Errno>
    Ok(())

# No /var with storage here: every path is the stub namespace (#4835)
# No /tmp cap here: every size fits.
pub fn kfs_ram_check(path: StrView, old: u64, new: u64) -> Result<(), Errno>
    Ok(())

pub fn kfs_pool_stat(path: StrView) -> Result<NsStat, Errno>
    Err(Errno.NoDev)

pub fn kfs_is_durable(path: StrView) -> bool
    false

# No root pool here: the shipped image is what is read-only.
pub fn kfs_is_read_only(path: StrView) -> bool
    route_is_image(path)

pub fn kfs_commit_durable(path: StrView, data: Span<u8>, mode: WriteMode, excl: bool) -> Result<(), Errno>
    ns_stub_write(path, data.ptr, data.len as u64)
    Ok(())

# What runs in the next kfs_file_room, where the kernel's switch points let
# another thread or process run.
var g_in_pause: Option<fn()> = None

pub fn stub_in_next_pause(run: fn())
    g_in_pause = Some(run)

pub fn kfs_file_room(len: u64, from: u64) -> Option<BlobRoom>
    let p: *u8 = kalloc(len)
    if p == null
        return None
    let bytes: Span<u8> = span_from_ptr<u8>(p, len as i64)
    bytes.from(from as i64).zero()
    let paused: Option<fn()> = g_in_pause
    g_in_pause = None
    match paused
        Some(run) => run()
        None => pass
    Some(BlobRoom { bytes: bytes })

pub fn kfs_commit_room(path: StrView, room: BlobRoom) -> Result<(), Errno>
    ns_stub_write(path, room.bytes.ptr, room.bytes.len as u64)
    Ok(())

# A shared LiveFile's commit: the stub keeps no times.
pub fn kfs_commit_live(path: StrView, data: Span<u8>, mtime: u64) -> Result<(), Errno>
    ns_stub_write(path, data.ptr, data.len as u64)
    Ok(())

# The stub keeps no times: utimensat is NoEnt and statfs is empty. A link
# names the namespace stand-in's one linked file (ns_stub_link).
pub fn kfs_clock() -> u64
    0

pub fn kfs_link(from: StrView, to: StrView) -> Result<u64, Errno>
    Ok(ns_stub_link(to))

pub fn kfs_set_modified(path: StrView, modified: u64) -> Result<(), Errno>
    Err(Errno.NoEnt)

pub fn kfs_check(path: StrView) -> Result<(), Errno>
    Ok(())

pub struct KfsSpace
    fs_type: i64
    block_size: i64
    fragment_size: i64
    blocks: i64
    free: i64
    available: i64
    files: i64
    files_free: i64

pub fn kfs_space(path: StrView) -> Result<KfsSpace, Errno>
    Ok(KfsSpace {
        fs_type: 0, block_size: 4096, fragment_size: 4096,
        blocks: 0, free: 0, available: 0, files: 0, files_free: 0
    })
"""

# fs/dirent.ritz's records come from goliath (harland/test/test_dirent.ritz
# tests them); here directory blob 200 has two entries, one record of 8
# bytes per call, so a test sees the fd's position step and end.
DIRENT_STUB = """\
import ritzlib.span { Span }
import ritzlib.result
import syscall.errno { Errno }
import goliath.namespace { Namespace }
import goliath.blob_id { BlobId }

pub struct DirentFill
    bytes: i64
    next: i32

pub fn dirent_fill(ns: *Namespace, dir: *BlobId, start: i32, out: Span<u8>) -> Result<DirentFill, Errno>
    if (*dir).hash[0] != 200
        return Err(Errno.Io)
    if start >= 2
        return Ok(DirentFill { bytes: 0, next: start })
    if out.len() < 8
        return Err(Errno.Inval)
    Ok(DirentFill { bytes: 8, next: start + 1 })
"""

# fs/syscall.ritz's /sys tree is fs/sysdata.ritz's; these tests
# are about fds, so it is a stand-in: no /sys object exists and every /sys
# open/stat/list is NoEnt/NotDir. /sys itself is covered by
# harland/test/test_sys.ritz on the host and indium's sys_test on a boot.
SYSDATA_STUB = """\
import serial { StrView }
import ritzlib.span { Span }
import ritzlib.result
import ritzlib.option
import syscall.errno { Errno }
import fs.stat { Stat }
import fs.dirent { DirentFill }

pub const SYS_DIR_PERM: u32 = 493

pub struct SysSnapshot
    ptr: *u8
    len: u64

pub fn sys_is_dir(reader: u64, path: StrView) -> bool
    false

pub fn sys_snapshot(reader: u64, path: StrView) -> Result<SysSnapshot, Errno>
    Err(Errno.NoEnt)

pub fn sys_stat_of(reader: u64, path: StrView) -> Result<Stat, Errno>
    Err(Errno.NoEnt)

pub fn sys_dirent_fill(reader: u64, path: StrView, start: i32, out: Span<u8>) -> Result<DirentFill, Errno>
    Err(Errno.NotDir)
"""

# goliath's error enum, as far as the stubs use it.
ERROR_STUB = """\
pub enum ErrorCode: i32
    Ok = 0
    NotFound = 1
    NotADirectory = 8
    NotAFile = 9
    PathTooLong = 12
"""

# fs/store_link.ritz with no storage ring mapped: no fd is lent (boot test:
# harland/tools/test_goliathd_boot.sh).
STORE_LINK_STUB = """\
import ritzlib.option { Option }
import storage_abi.exchange { LentFile }

pub fn store_ring_lent(service: u32, fd: i32) -> Option<@&LentFile>
    None
"""

# fs/served_fs.ritz and fs/served_form.ritz with nothing served: served_path
# never finds a service, so fs/syscall.ritz takes the kernel's own path and
# no other call here is reached. The served mounts have their own host tests
# (harland/test/test_served.ritz, test_served_form.ritz, test_store_proxy.ritz
# and test_link_rows.ritz) and boot test
# (tools/test_goliathd_boot.sh).
SERVED_FS_STUB = """\
import ritzlib.option { Option }
import ritzlib.result { Result }
import serial { StrView }
import syscall.errno { Errno }
import fs.stat { Stat }
import fs.served_form { ServedSyncs }

pub struct ServedPath
    path: StrView

pub struct ServedFile
    service: u32
    handle: u32

pub struct ServedFill
    bytes: i64
    next: u64

pub struct Written
    bytes: i64
    end: u64

pub fn served_path(path: StrView) -> Option<ServedPath>
    None

pub fn served_open(sp: @ServedPath, flags: i32, mode: u32) -> Result<ServedFile, Errno>
    Err(Errno.NoEnt)

pub fn served_give(f: @ServedFile, child_slot: i32, giver: u32) -> Result<(), Errno>
    Err(Errno.Io)

pub fn served_close(f: @ServedFile) -> Result<(), Errno>
    Err(Errno.Io)

pub fn served_read(f: @ServedFile, at: u64, out: [u8]) -> Result<i64, Errno>
    Err(Errno.Io)

pub fn served_write(f: @ServedFile, at: u64, data: [u8]) -> Result<i64, Errno>
    Err(Errno.Io)

pub fn served_append(f: @ServedFile, data: [u8]) -> Result<Written, Errno>
    Err(Errno.Io)

pub fn served_fstat(f: @ServedFile) -> Result<Stat, Errno>
    Err(Errno.Io)

pub fn served_size(f: @ServedFile) -> Result<u64, Errno>
    Err(Errno.Io)

pub fn served_truncate(f: @ServedFile, size: u64) -> Result<(), Errno>
    Err(Errno.Io)

pub fn served_fsync(f: @ServedFile) -> Result<(), Errno>
    Err(Errno.Io)

pub fn served_fchmod(f: @ServedFile, mode: u32) -> Result<(), Errno>
    Err(Errno.Io)

pub fn served_entries(f: @ServedFile, from: u64, out: [u8]) -> Result<ServedFill, Errno>
    Err(Errno.Io)

pub fn served_stat(sp: @ServedPath) -> Result<Stat, Errno>
    Err(Errno.Io)

pub fn served_sync(caller: u32) -> ServedSyncs
    ServedSyncs { mounts: 0 }

pub fn served_mkdir(sp: @ServedPath, mode: u32) -> Result<(), Errno>
    Err(Errno.Io)

pub fn served_unlink(sp: @ServedPath) -> Result<(), Errno>
    Err(Errno.Io)

pub fn served_rmdir(sp: @ServedPath) -> Result<(), Errno>
    Err(Errno.Io)

pub fn served_rename(from: @ServedPath, to: @ServedPath) -> Result<(), Errno>
    Err(Errno.Io)

pub fn served_link(from: @ServedPath, to: @ServedPath) -> Result<(), Errno>
    Err(Errno.Io)

pub fn served_symlink(sp: @ServedPath, target: StrView, mtime_ns: i64) -> Result<(), Errno>
    Err(Errno.Io)

pub fn served_chmod(sp: @ServedPath, mode: u32) -> Result<(), Errno>
    Err(Errno.Io)

pub fn served_set_modified(sp: @ServedPath, mtime_ns: i64) -> Result<(), Errno>
    Err(Errno.Io)
"""

# sync_answer with no served mount: the disk's answer, NoDev without a disk.
SERVED_FORM_STUB = """\
import ritzlib.option { Option }
import syscall.errno { Errno }

pub struct ServedSyncs
    mounts: i64

pub fn sync_answer(disk: Option<i32>, served: @ServedSyncs) -> i32
    match disk
        Some(rc) => rc
        None => Errno.NoDev as i32
"""

# fs/links.ritz's Follow, the one name fs/syscall.ritz and the kfs stub take
# from it: the resolver itself has its own host tests (harland/test/test_links.ritz).
LINKS_STUB = """\
pub enum Follow
    Last
    Parents
"""

# cap/namespace.ritz's subtree gate, open to every path: these tests are
# about fd tables, and the gate has its own host tests
# (harland/test/test_ns_narrow.ritz).
CAP_NAMESPACE_STUB = """\
import ritzlib.strview { StrView }

pub enum NsView
    Reached
    Passage
    Outside

pub fn cap_ns_allows(pid: u32, path: StrView, rights: u32) -> bool
    true

pub fn cap_ns_view(pid: u32, path: StrView, rights: u32) -> NsView
    NsView.Reached
"""

# fs/passage_tree.ritz lists the directories above a narrowed view's mounts;
# the stub gate has none, so it is never called (harland/test/test_passage.ritz
# tests the listing).
PASSAGE_TREE_STUB = """\
import ritzlib.span { Span }
import ritzlib.strview { StrView }
import ritzlib.result
import syscall.errno { Errno }
import fs.dirent { DirentFill }

pub fn tree_passage_fill(pid: u32, dir: StrView, start: i32, out: Span<u8>) -> Result<DirentFill, Errno>
    Err(Errno.NotDir)
"""

POOL_FD_STUB = """\
import serial { StrView }
import ritzlib.span { Span }
import ritzlib.result
import syscall.errno { Errno }
import goliath.namespace { NsStat }
import fs.route { Tree }
import fs.held_file { HeldFile }
import fs.kfs { PoolFile, PoolWant, SyncMark }
import fs.seek { Region, Regions }

# The stub tree has no pool (kfs_is_durable is false): no fd is a pool fd,
# and these are never called.
pub struct PoolOpen
    deferred: bool
    wrote: bool

pub struct PoolList
    tree: Tree
    ino: u64

pub struct PoolWrite
    at: u64
    count: u64

pub enum PoolFd
    NotPool
    File(PoolOpen)
    Dir(PoolList)

impl PoolOpen
    pub fn is_local(self: @PoolOpen) -> bool
        false

    pub fn shared(self: @PoolOpen) -> Option<HeldFile>
        None

    pub fn read(self: @PoolOpen, off: u64, out: [u8]) -> Result<i64, Errno>
        Err(Errno.Io)

    pub fn write(self: @&PoolOpen, off: u64, data: [u8], flags: i32, mark: @&SyncMark) -> Result<PoolWrite, Errno>
        Err(Errno.Io)

    pub fn stat(self: @PoolOpen) -> Result<NsStat, Errno>
        Err(Errno.Io)

    pub fn size(self: @PoolOpen) -> Result<u64, Errno>
        Err(Errno.Io)

    pub fn truncate(self: @&PoolOpen, len: u64) -> Result<(), Errno>
        Err(Errno.Io)

    pub fn chmod(self: @PoolOpen, mode: u32) -> Result<(), Errno>
        Err(Errno.Io)

    pub fn fsync(self: @&PoolOpen, path: StrView, flags: i32, mark: @&SyncMark) -> Result<(), Errno>
        Err(Errno.Io)

    pub fn close(self: PoolOpen, path: StrView, flags: i32, commits: bool) -> Result<(), Errno>
        Err(Errno.Io)

impl Regions for PoolOpen
    fn block_at(self: @&PoolOpen, start: u64) -> Result<Option<Region>, Errno>
        Err(Errno.Io)

impl PoolList
    pub fn chmod(self: @PoolList, mode: u32) -> Result<(), Errno>
        Err(Errno.Io)

pub fn pool_fd_open(path: StrView, flags: i32, mode: u32) -> Result<PoolFd, Errno>
    Err(Errno.NoDev)

pub fn pool_fd_abandon(opened: PoolFd)
    pass

pub fn pool_fd_wants(flags: i32) -> PoolWant
    PoolWant.Look

pub fn pool_fd_on(file: PoolFile) -> PoolOpen
    PoolOpen { deferred: false, wrote: false }
"""

# goliath's file handle, which a shared copy (fs/held_file.ritz) owns.
VOLUME_STUB = """\
pub struct FileHandle
    dataset: u64
    ino: u64
"""

POOL_LIST_STUB = """\
import ritzlib.span { Span }
import ritzlib.result
import syscall.errno { Errno }
import fs.pool_fd { PoolList }

pub struct PoolFill
    bytes: i64
    next: u64

pub fn pool_dirent_fill(dir: @&PoolList, position: u64, out: Span<u8>) -> Result<PoolFill, Errno>
    Err(Errno.Io)
"""

POOL_GLUE_STUB = """\
# Nothing waits here: no fd is a pool fd, so no file call is ever started.
pub fn kfs_call_park() -> bool
    false
"""



def _enum_text(rel, name):
    """`pub enum <name>` and its variants, as the kernel module declares it."""
    lines = (KERNEL_SRC / rel).read_text().splitlines()
    start = lines.index(f"pub enum {name}")
    end = start + 1
    while end < len(lines) and lines[end].startswith("    "):
        end += 1
    return "\n".join(lines[start:end]) + "\n"


# fs/syscall.ritz classes fds and notes the Open branch it takes; the real
# module keeps them per CPU and per process slot (proc.table), which these
# programs don't link. The enums are the kernel's own, so they can't drift.
FWD_KINDS_STUB = (_enum_text("proc/fwd_kinds.ritz", "FdClass") + "\n"
                  + _enum_text("proc/fwd_kinds.ritz", "OpenBranch") + """
pub fn fwd_open_branch_current(branch: OpenBranch)
    pass
""")

# The live files' spin locks (sync/spin.ritz, real) on a host with no IF to
# save: interrupts read as off, so a lock never touches them.
IO_STUB = """\
pub fn interrupts_enabled() -> bool
    false

pub fn disable_interrupts()
    pass

pub fn enable_interrupts()
    pass

pub fn cpu_pause()
    pass
"""

STUBS = {
    "serial.ritz": SERIAL_STUB,
    "proc/fwd_kinds.ritz": FWD_KINDS_STUB,
    "cap/namespace.ritz": CAP_NAMESPACE_STUB,
    "fs/links.ritz": LINKS_STUB,
    "klog.ritz": KLOG_STUB,
    "mm/heap.ritz": HEAP_STUB,
    "goliath/blob_id.ritz": BLOB_ID_STUB,
    "goliath/blob_store.ritz": BLOB_STORE_STUB,
    "goliath/namespace.ritz": NAMESPACE_STUB,
    "goliath/volume.ritz": VOLUME_STUB,
    "fs/kfs.ritz": KFS_STUB,
    "goliath/error.ritz": ERROR_STUB,
    "fs/dirent.ritz": DIRENT_STUB,
    "fs/passage_tree.ritz": PASSAGE_TREE_STUB,
    "fs/sysdata.ritz": SYSDATA_STUB,
    "fs/pool_fd.ritz": POOL_FD_STUB,
    "fs/pool_list.ritz": POOL_LIST_STUB,
    "fs/pool_glue.ritz": POOL_GLUE_STUB,
    "io.ritz": IO_STUB,
    "fs/served_fs.ritz": SERVED_FS_STUB,
    "fs/served_form.ritz": SERVED_FORM_STUB,
    "fs/store_link.ritz": STORE_LINK_STUB,
    "storage_abi/exchange.ritz": "pub import ritzlib.harland.store_exchange\n",
}
REAL = ["mm/heap_use.ritz", "mm/user.ritz", "cap/types.ritz", "fs/fd.ritz", "fs/file_gens.ritz", "fs/file_op.ritz", "fs/held_file.ritz", "fs/lent.ritz", "fs/op_table.ritz", "fs/parked.ritz", "fs/pipe.ritz", "fs/seek.ritz", "fs/syscall.ritz", "fs/wcommit.ritz", "fs/vfs.ritz", "fs/stat.ritz", "fs/open_plan.ritz", "fs/route.ritz", "syscall/errno.ritz", "tty/ldisc.ritz", "tty/pty.ritz",
        "fs/live_file.ritz", "fs/live_table.ritz", "fs/live_open.ritz", "sync/spin.ritz",
        "fs/whole_resize.ritz", "mm/zero_pieces.ritz", "proc/switch_point.ritz",
        "sync/count.ritz", "arch/x86_64/cpu_map.ritz", "proc/holders.ritz"]


def _compile(compiler, tmp_path, path, name, extra=()):
    ll = tmp_path / f"{name}_{compiler}.ll"
    env = dict(os.environ, RITZ_PATH=f"{tmp_path / 'tree'}:{RITZ_ROOT}:{tmp_path}")
    assert compiler in COMPILERS, compiler
    proc = run_ritz0([str(path), "-o", str(ll), *extra], cwd=tmp_path, env=env, timeout=300)
    assert proc.returncode == 0 and ll.exists(), \
        f"{compiler} rejected {name}:\n{proc.stdout}{proc.stderr}"
    return ll


def _run(compiler, tmp_path, src, modules, stubs=None, hooks=CPU_HOOKS):
    """Compile `src` and each module of the stub tree (own object each), link, run.
    `stubs` replaces some of STUBS, by path, for one program, and `hooks` its
    CPU_HOOKS."""
    tree = tmp_path / "tree"
    sources = dict(STUBS, **(stubs or {}))
    for rel in REAL:
        sources[rel] = (KERNEL_SRC / rel).read_text()
    for rel, text in sources.items():
        (tree / rel).parent.mkdir(parents=True, exist_ok=True)
        (tree / rel).write_text(text)
    extra = ("--no-runtime",) if compiler == "ritz0" else ()
    # Each module compiles from its place in the tree, so its imports resolve
    # to the tree's siblings (ritz1 looks next to the importing file first).
    objs = [str(_compile(compiler, tmp_path, tree / rel, rel[:-5].replace("/", "_"), extra))
            for rel in modules]
    (tmp_path / "t.ritz").write_text(src + hooks)
    objs.insert(0, str(_compile(compiler, tmp_path, tmp_path / "t.ritz", "t")))
    if compiler != "ritz0":
        objs.insert(0, str(RITZ_START))
    exe = tmp_path / f"t_{compiler}"
    link = subprocess.run(["clang", "--target=x86_64-unknown-linux-gnu", *objs, "-o", str(exe),
                           "-nostdlib", "-no-pie"], capture_output=True, text=True)
    assert link.returncode == 0, f"{compiler}: link failed:\n{link.stderr[-3000:]}"
    return subprocess.run([str(exe)], capture_output=True, timeout=60).returncode


FS_MODULES = ["serial.ritz", "klog.ritz", "mm/heap.ritz", "mm/heap_use.ritz", "mm/user.ritz", "proc/fwd_kinds.ritz", "proc/holders.ritz", "goliath/blob_id.ritz", "goliath/blob_store.ritz",
              "goliath/error.ritz", "goliath/namespace.ritz", "fs/kfs.ritz", "fs/links.ritz", "fs/dirent.ritz", "fs/fd.ritz",
              "fs/pipe.ritz", "fs/seek.ritz", "fs/syscall.ritz", "fs/wcommit.ritz", "fs/vfs.ritz", "fs/stat.ritz",
              "fs/open_plan.ritz", "fs/file_gens.ritz", "fs/held_file.ritz", "fs/parked.ritz",
              "goliath/volume.ritz",
              "fs/route.ritz", "fs/passage_tree.ritz", "fs/sysdata.ritz", "fs/pool_fd.ritz", "fs/pool_list.ritz",
              "fs/file_op.ritz", "fs/op_table.ritz", "fs/pool_glue.ritz",
              "syscall/errno.ritz",
              # fs/syscall.ritz's served mounts, none served here.
              "fs/served_fs.ritz", "fs/served_form.ritz", "fs/store_link.ritz", "fs/lent.ritz",
              # A shared stdio file's holders (fs/syscall.ritz SharedFile).
              "sync/count.ritz",
              # Every fd on a runtime-tree file shares one LiveFile.
              "fs/live_file.ritz", "fs/live_table.ritz", "fs/live_open.ritz", "sync/spin.ritz", "io.ritz",
              # ftruncate makes a grown file between switch points.
              "fs/whole_resize.ritz", "mm/zero_pieces.ritz", "proc/switch_point.ritz",
              "arch/x86_64/cpu_map.ritz",
              # fs/syscall.ritz's open and mkdirat ask the subtree gate.
              "cap/namespace.ritz", "cap/types.ritz",
              # fs/syscall.ritz binds pty ends.
              "tty/ldisc.ritz", "tty/pty.ritz",
              # fs/pipe.ritz's Span.copy_from calls memmove, ritzlib/str.ritz's
              str(RITZ_ROOT / "ritzlib" / "str.ritz"),
              # fs/route.ritz and fs/syscall.ritz's /sys open call StrView's
              # methods (starts_with, get, skip); they live here.
              str(RITZ_ROOT / "ritzlib" / "strview.ritz"),
              # strview's byte classes.
              str(RITZ_ROOT / "ritzlib" / "ascii.ritz"),
              # fs/syscall.ritz's rename hands a path to span_from_strview.
              str(RITZ_ROOT / "ritzlib" / "span.ritz"),
              # fs/syscall.ritz looks a linked file's name up in a Vec.
              str(RITZ_ROOT / "ritzlib" / "memory.ritz")]

# --- per-process tables (fs/syscall.ritz) -----------------------------------------

FS_PRELUDE = """\
import ritzlib.option
import syscall.errno { Errno }
import fs.seek { Whence }
import fs.syscall
import fs.vfs { O_RDONLY, O_WRONLY, O_CREAT, O_DIRECTORY }
import ritzlib.span { span_from_ptr }
import mm.heap { heap_live }
import goliath.namespace { stub_writes, stub_holds, stub_open_holds }

# open(2) of `path`, with the room its links are followed in.
fn open_path(path: StrView, flags: i32, mode: u32) -> i64
    var room: [4096]u8
    sys_open(path, @room, flags, mode)

fn reads(fd: i32, want: *u8, n: u64) -> bool
    var buf: [16]u8
    if sys_fs_read(fd, @buf[0], n) != n as i64
        return false
    var i: u64 = 0
    while i < n
        if buf[i as i32] != *(want + i)
            return false
        i = i + 1
    true

"""

# init opens /a (fd 3) and spawns a child; the child's first open is also
# fd 3 and reads its own file. It leaves /b and a written /w open and exits:
# both are closed, /w's write is flushed, and init is current again with its
# fd 3 intact and fd 4 free. Nothing stays allocated once init exits.
ISOLATION = FS_PRELUDE + """\
fn main() -> i32
    let base: i64 = heap_live()
    if fs_process_start(1) != 0
        return 1
    if open_path("/a", O_RDONLY, 420) != 3
        return 2
    if fs_process_start(2) != 0 or fs_process_pid() != 2
        return 3
    if open_path("/b", O_RDONLY, 420) != 3
        return 4
    if not reads(3, c"bravo", 5)
        return 5
    if open_path("/w", O_WRONLY | O_CREAT, 420) != 4 or sys_fs_write(4, c"hello", 5) != 5
        return 6
    let writes: i32 = stub_writes()
    if fs_process_end() != 2
        return 7
    if fs_process_pid() != 1
        return 8
    if stub_writes() != writes + 1 or not stub_holds(c"/w", 2, c"hello", 5)
        return 9
    if not reads(3, c"alpha", 5)
        return 10
    if is_fs_fd(4) or sys_close(4) != Errno.BadF as i64
        return 11
    if open_path("/b", O_RDONLY, 420) != 4
        return 12
    if fs_process_end() != 2 or fs_process_pid() != 0 or fs_process_count() != 0
        return 13
    if heap_live() != base
        return 14
    if stub_open_holds() != 0
        return 15
    0
"""

ISOLATION_CLAIMS = {1: "init gets a table", 2: "init's first fd is 3", 3: "child gets a table",
                    4: "child's first fd is 3 (own table)", 5: "child's fd 3 is its own file",
                    6: "child opens and writes /w", 7: "exit closes the child's 2 fds",
                    8: "exit makes the parent current", 9: "exit flushes the child's write",
                    10: "parent's fd 3 still reads its own file",
                    11: "child's fd 4 did not survive in the parent",
                    12: "parent's next fd is 4", 13: "init exit releases its table",
                    14: "FsProcs/paths/write buffers freed",
                    15: "every open's blob hold was dropped"}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_child_has_own_fd_table_released_on_exit(compiler, tmp_path):
    rc = _run(compiler, tmp_path, ISOLATION, FS_MODULES)
    assert rc == 0, f"{compiler}: {ISOLATION_CLAIMS.get(rc, f'exit {rc}')}"


# ftruncate of an O_TRUNC fd makes the grown file where another thread or
# process may run. What that one does to the file meanwhile stands: a write
# or a resize through a dup, the name removed, the fd closed.
RESIZE = FS_PRELUDE + """\
import fs.vfs { O_TRUNC }
import fs.stat { Stat }
import fs.kfs { stub_in_next_pause }
import goliath.namespace { ns_stub_remove }

fn has_size(fd: i32, size: i64) -> bool
    match sys_fstat(fd)
        Ok(st) => st.size as i64 == size
        Err(_) => false

fn write_through_the_dup()
    let _ = sys_fs_write(4, c"XY", 2)

fn cut_through_the_dup()
    let _ = sys_ftruncate(4, 1)

fn remove_the_name()
    ns_stub_remove("/b")

fn close_the_fd()
    let _ = sys_close(3)

fn main() -> i32
    let base: i64 = heap_live()
    if fs_process_start(1) != 0
        return 1
    if open_path("/b", O_WRONLY | O_TRUNC, 420) != 3 or sys_dup(3) != 4
        return 2
    if sys_fs_write(3, c"abc", 3) != 3
        return 2
    stub_in_next_pause(write_through_the_dup)
    if sys_ftruncate(3, 8) != 0 or not has_size(3, 8)
        return 3
    if not stub_holds(c"/b", 2, c"abcXY\\0\\0\\0", 8)
        return 4
    stub_in_next_pause(cut_through_the_dup)
    if sys_ftruncate(3, 10) != 0 or not has_size(4, 10)
        return 5
    if not stub_holds(c"/b", 2, c"a\\0\\0\\0\\0\\0\\0\\0\\0\\0", 10)
        return 6
    let writes: i32 = stub_writes()
    stub_in_next_pause(remove_the_name)
    if sys_ftruncate(3, 12) != 0 or not has_size(3, 12)
        return 7
    if sys_close(3) != 0 or sys_close(4) != 0
        return 8
    if stub_holds(c"/b", 2, c"", 0) or stub_writes() != writes
        return 9
    if open_path("/a", O_WRONLY | O_TRUNC, 420) != 3 or sys_fs_write(3, c"q", 1) != 1
        return 10
    stub_in_next_pause(close_the_fd)
    if sys_ftruncate(3, 8) != Errno.BadF as i64
        return 11
    if fs_process_end() != 0 or stub_open_holds() != 0
        return 12
    if heap_live() != base
        return 13
    0
"""

RESIZE_CLAIMS = {1: "init gets a table", 2: "an O_TRUNC save of /b and a dup of it",
                 3: "ftruncate grows a file written meanwhile",
                 4: "the write is in the file, zeros after it",
                 5: "ftruncate grows a file cut meanwhile",
                 6: "the cut bytes do not come back",
                 7: "ftruncate of a file whose name went meanwhile", 8: "both fds close",
                 9: "the name did not come back", 10: "an O_TRUNC save of /a",
                 11: "ftruncate of an fd closed meanwhile is BadF",
                 12: "every blob hold was dropped", 13: "every room and buffer was freed"}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_ftruncate_keeps_what_others_do_while_the_file_grows(compiler, tmp_path):
    rc = _run(compiler, tmp_path, RESIZE, FS_MODULES)
    assert rc == 0, f"{compiler}: {RESIZE_CLAIMS.get(rc, f'exit {rc}')}"


# The same, when what ran meanwhile renamed another file over the fd's name:
# the fd is still open and has the file to itself, and the name is the other
# file's, at once and after the fd closes.
RESIZE_RENAMED = FS_PRELUDE + """\
import fs.vfs { O_RDWR, O_TRUNC }
import fs.stat { Stat }
import fs.kfs { stub_in_next_pause }
import goliath.namespace { ns_stub_remove, ns_stub_write }

fn is_file_of(fd: i32, want: *u8, size: i64) -> bool
    match sys_fstat(fd)
        Ok(st) =>
            if st.size as i64 != size
                return false
        Err(_) => return false
    sys_lseek(fd, 0, Whence.Set as i32).is_ok() and reads(fd, want, size as u64)

fn rename_over_the_name()
    let _ = sys_rename("/a", "/b")

fn rename_over_the_name_and_write_more()
    let _ = sys_rename("/d/x", "/b")
    let _ = sys_fs_write(4, c"defghijk", 8)

fn rename_to_the_empty_name()
    let _ = sys_rename("/c", "/b")

fn main() -> i32
    let base: i64 = heap_live()
    if fs_process_start(1) != 0
        return 1
    if open_path("/b", O_RDWR | O_TRUNC, 420) != 3 or sys_dup(3) != 4
        return 2
    if sys_fs_write(3, c"abc", 3) != 3
        return 2
    stub_in_next_pause(rename_over_the_name)
    if sys_ftruncate(3, 8) != 0
        return 3
    if not is_file_of(3, c"abc\\0\\0\\0\\0\\0", 8)
        return 4
    if not stub_holds(c"/b", 2, c"alpha", 5)
        return 5
    if sys_fs_write(4, c"Z", 1) != 1 or sys_close(3) != 0 or sys_close(4) != 0
        return 6
    if not stub_holds(c"/b", 2, c"alpha", 5) or stub_writes() != 0
        return 7
    if open_path("/b", O_RDWR | O_TRUNC, 420) != 3 or sys_dup(3) != 4
        return 8
    if sys_fs_write(3, c"abc", 3) != 3
        return 8
    stub_in_next_pause(rename_over_the_name_and_write_more)
    if sys_ftruncate(3, 5) != 0
        return 9
    if not is_file_of(3, c"abcde", 5)
        return 10
    if sys_close(3) != 0 or sys_close(4) != 0
        return 11
    if not stub_holds(c"/b", 2, c"ex", 2) or stub_writes() != 0
        return 12
    if open_path("/b", O_RDWR | O_TRUNC, 420) != 3 or sys_fs_write(3, c"abc", 3) != 3
        return 13
    ns_stub_remove("/b")
    ns_stub_write("/c", c"carol", 5)
    stub_in_next_pause(rename_to_the_empty_name)
    if sys_ftruncate(3, 5) != 0 or not is_file_of(3, c"abc\\0\\0", 5)
        return 14
    if sys_close(3) != 0 or not stub_holds(c"/b", 2, c"carol", 5) or stub_writes() != 1
        return 15
    if fs_process_end() != 0 or stub_open_holds() != 0
        return 16
    if heap_live() != base
        return 17
    0
"""

RESIZE_RENAMED_CLAIMS = {
    1: "init gets a table", 2: "an O_TRUNC save of /b and a dup of it",
    3: "ftruncate of an fd whose name another file took meanwhile",
    4: "the fd has the grown file", 5: "the other file is at the name",
    6: "the fd is written to and both close", 7: "the name is still the other file's",
    8: "a second save of /b", 9: "the name taken and more written than ftruncate keeps",
    10: "the fd has the cut file", 11: "both fds close",
    12: "the name is the third file's", 13: "a third save of /b",
    14: "the name removed first, then taken: the fd has the grown file",
    15: "nothing was written to any name", 16: "every blob hold was dropped",
    17: "every room, path and buffer was freed"}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_ftruncate_of_a_file_whose_name_another_takes_meanwhile(compiler, tmp_path):
    refuses = ("pub fn kfs_rename(from: StrView, to: StrView) -> Result<(), Errno>\n"
               "    Err(Errno.NoEnt)")
    assert KFS_STUB.count(refuses) == 1
    renames = refuses.replace("Err(Errno.NoEnt)", "ns_stub_rename(from, to)\n    Ok(())")
    kfs = KFS_STUB.replace(refuses, renames)
    rc = _run(compiler, tmp_path, RESIZE_RENAMED, FS_MODULES, stubs={"fs/kfs.ritz": kfs})
    assert rc == 0, f"{compiler}: {RESIZE_RENAMED_CLAIMS.get(rc, f'exit {rc}')}"


# open(O_DIRECTORY) and getdents64: a directory fd holds its
# blob and steps its position one record per call to the end; a file is
# NotDir to both, a write flag Inval, read of the directory IsDir; closing
# drops the hold and frees nothing it didn't take.
DIRECTORY = FS_PRELUDE + """\
import ritzlib.result
import ritzlib.span { Span }

# sys_getdents64's bytes, or its Errno as the syscall returns it.
fn listed(fd: i32, out: Span<u8>) -> i64
    match sys_getdents64(fd, out)
        Ok(n) => n
        Err(e) => e as i64

fn main() -> i32
    let base: i64 = heap_live()
    if fs_process_start(1) != 0
        return 1
    let d: i64 = open_path("/d", O_RDONLY | O_DIRECTORY, 0)
    if d != 3 or stub_open_holds() != 1
        return 2
    if open_path("/a", O_RDONLY | O_DIRECTORY, 0) != Errno.NotDir as i64
        return 3
    if open_path("/d", O_WRONLY | O_DIRECTORY, 0) != Errno.Inval as i64
        return 4
    if open_path("/nope", O_RDONLY | O_DIRECTORY, 0) != Errno.NoEnt as i64
        return 5
    var buf: [16]u8
    if sys_fs_read(d as i32, @buf[0], 16) != Errno.IsDir as i64
        return 6
    let out = span_from_ptr<u8>(@buf[0], 16)
    if listed(d as i32, out) != 8 or listed(d as i32, out) != 8
        return 7
    if listed(d as i32, out) != 0
        return 8
    let f: i64 = open_path("/a", O_RDONLY, 0)
    if listed(f as i32, out) != Errno.NotDir as i64
        return 9
    if listed(40, out) != Errno.BadF as i64
        return 10
    if sys_close(d as i32) != 0 or sys_close(f as i32) != 0 or stub_open_holds() != 0
        return 11
    # The slot's next file is a file again: no directory flag left behind
    if open_path("/a", O_RDONLY, 0) != 3 or not reads(3, c"alpha", 5)
        return 12
    if fs_process_end() != 1 or heap_live() != base
        return 13
    0
"""

DIRECTORY_CLAIMS = {1: "init gets a table", 2: "a directory opens and holds its blob",
                    3: "O_DIRECTORY on a file is NotDir", 4: "O_DIRECTORY with a write flag is Inval",
                    5: "O_DIRECTORY on a missing path is NoEnt", 6: "read of a directory fd is IsDir",
                    7: "getdents64 lists one record per call", 8: "then 0 at the end",
                    9: "getdents64 on a file fd is NotDir", 10: "getdents64 on no fd is BadF",
                    11: "close drops the directory's hold", 12: "a reused slot is a file again",
                    13: "nothing left allocated"}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_directory_fd_lists_with_getdents64(compiler, tmp_path):
    rc = _run(compiler, tmp_path, DIRECTORY, FS_MODULES)
    assert rc == 0, f"{compiler}: {DIRECTORY_CLAIMS.get(rc, f'exit {rc}')}"


# openat/mkdirat: an operation names its path relative to an
# O_DIRECTORY fd, the walk ritzlib.confined uses to keep an untrusted name
# under its root. The base is the fd's own absolute path; an absolute name
# ignores it, as openat(2)'s does; mkdirat gives the new directory its mode.
# The flags are Linux's numbers, so one walk is the same code on both.
OPENAT = FS_PRELUDE + """\
import fs.vfs { O_NOFOLLOW, O_CLOEXEC }
import fs.kfs { stub_mkdir_was, stub_mkdir_mode, stub_link_was }

fn main() -> i32
    if O_NOFOLLOW != 131072 or O_CLOEXEC != 524288 or O_DIRECTORY != 65536
        return 1
    let base_live: i64 = heap_live()
    if fs_process_start(1) != 0
        return 2
    let d: i64 = open_path("/d", O_RDONLY | O_DIRECTORY, 0)
    if d != 3
        return 3
    let dpath: StrView = match fs_dir_abs_path(d as i32)
        Some(p) => p
        None => return 4
    if not dpath.eq("/d")
        return 5
    # Only an O_DIRECTORY fd names a base: not the console, not a closed fd.
    if fs_dir_abs_path(1).is_some() or fs_dir_abs_path(99).is_some()
        return 6
    let f: i64 = sys_open_at(dpath, "x", O_RDONLY, 0)
    if f != 4 or not reads(f as i32, c"ex", 2)
        return 7
    # An absolute path ignores the base, as openat(2)'s does.
    let a: i64 = sys_open_at(dpath, "/a", O_RDONLY, 0)
    if a != 5 or not reads(a as i32, c"alpha", 5)
        return 8
    if sys_open_at(dpath, "", O_RDONLY, 0) != Errno.NoEnt as i64
        return 9
    # A file fd is no base; this is what the handler answers BadF for.
    if fs_dir_abs_path(f as i32).is_some()
        return 10
    if sys_mkdir_at(dpath, "made", 493) != 0
        return 11
    if not stub_mkdir_was("/d/made") or stub_mkdir_mode() != 493
        return 12
    if sys_symlink_at(dpath, "ln", "../x").is_err() or not stub_link_was("/d/ln>../x")
        return 15
    match sys_unlink_at(dpath, "x", 1)
        Ok(_) => return 16
        Err(e) =>
            if e as i64 != Errno.Inval as i64
                return 16
    if sys_close(d as i32) != 0 or sys_close(f as i32) != 0 or sys_close(a as i32) != 0
        return 13
    if fs_process_end() != 0 or heap_live() != base_live
        return 14
    0
"""

OPENAT_CLAIMS = {1: "O_NOFOLLOW/O_CLOEXEC/O_DIRECTORY are Linux's numbers",
                 2: "init gets a table", 3: "a directory opens",
                 4: "a directory fd knows its absolute path", 5: "the path is the one opened",
                 6: "only an O_DIRECTORY fd is a base", 7: "openat opens under the base",
                 8: "an absolute path ignores the base", 9: "an empty name is NoEnt",
                 10: "a file fd is no base", 11: "mkdirat creates under the base",
                 12: "mkdirat gives the new directory its mode",
                 15: "symlinkat names the link under the base and keeps the target as given",
                 16: "unlinkat refuses a flag other than AT_REMOVEDIR",
                 13: "the fds close", 14: "nothing left allocated"}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_openat_and_mkdirat_walk_from_a_directory_fd(compiler, tmp_path):
    rc = _run(compiler, tmp_path, OPENAT, FS_MODULES)
    assert rc == 0, f"{compiler}: {OPENAT_CLAIMS.get(rc, f'exit {rc}')}"


# The handlers convert the caller's dirfd once, at the boundary: AT_FDCWD is
# the cwd, a real fd is its own directory path, and anything else is BadF.
def test_openat_and_mkdirat_handlers_resolve_the_base():
    file = KERNEL_SRC / "syscall" / "runtime" / "file.ritz"
    for name in ("sys_openat_handler", "sys_mkdirat_handler"):
        body = _fn(file, name)
        assert "at_base(rdi as i32)" in body, body
        assert "user_cstr_raw(rsi)" in body, body
    base = _fn(file, "at_base")
    assert "proc_cwd()" in base, base
    assert "fs_dir_abs_path(dirfd)" in base, base


# More children than FS_MAX_PROCS, one after another, each leaving an fd open:
# every one starts with fd 3 free, because exit gave the last one's table back.
# A few past the table is the claim; the heap stub here is a bump arena, so a
# large multiple of 128 FsProcs would exhaust it without testing anything more.
SEQUENTIAL = FS_PRELUDE + """\
fn main() -> i32
    if fs_process_start(1) != 0
        return 1
    let base: i64 = heap_live()
    var i: i32 = 0
    while i < FS_MAX_PROCS + 8
        if fs_process_start(2) != 0
            return 2
        if open_path("/a", O_RDONLY, 420) != 3
            return 3
        if fs_process_end() != 1
            return 4
        i = i + 1
    if fs_process_count() != 1 or fs_process_pid() != 1
        return 5
    if heap_live() != base
        return 6
    0
"""

SEQUENTIAL_CLAIMS = {1: "init gets a table", 2: "a table slot is free for the next child",
                     3: "the next child's first fd is 3", 4: "exit closes the leaked fd",
                     5: "only init's table is left", 6: "each child's table is freed"}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_exited_childrens_tables_are_reused(compiler, tmp_path):
    rc = _run(compiler, tmp_path, SEQUENTIAL, FS_MODULES)
    assert rc == 0, f"{compiler}: {SEQUENTIAL_CLAIMS.get(rc, f'exit {rc}')}"


# A context switch finds its process's table by pid, guessing from where the
# pid's low bits were last found: two live pids that share those bits, a pid
# that has exited and one that took its slot are each found as themselves or
# not at all.
SELECT = FS_PRELUDE + """\
fn main() -> i32
    let base: i64 = heap_live()
    if fs_process_start(1) != 0
        return 1
    if fs_process_start(2) != 0 or fs_process_select(1) != 0
        return 2
    if fs_process_start(2 + FS_MAX_PROCS as u64) != 0 or fs_process_select(1) != 0
        return 3
    for _ in 0..3
        if fs_process_select(2) != 0 or fs_process_pid() != 2
            return 4
        if fs_process_select(2 + FS_MAX_PROCS as u64) != 0 or fs_process_pid() != 2 + FS_MAX_PROCS as u64
            return 5
    if fs_process_select(2) != 0 or fs_process_end() != 0 or fs_process_pid() != 1
        return 6
    if fs_process_select(2) != Errno.Srch as i32 or fs_process_pid() != 0
        return 7
    if fs_process_select(2 + 2 * FS_MAX_PROCS as u64) != Errno.Srch as i32 or fs_process_select(0) != Errno.Srch as i32
        return 8
    if fs_process_select(1) != 0 or fs_process_start(7) != 0
        return 9
    if fs_process_select(2) != Errno.Srch as i32 or fs_process_select(7) != 0 or fs_process_pid() != 7
        return 10
    if fs_process_end() != 0 or fs_process_select(2 + FS_MAX_PROCS as u64) != 0 or fs_process_end() != 0
        return 11
    if fs_process_select(1) != 0 or fs_process_end() != 0 or fs_process_count() != 0
        return 12
    if heap_live() != base
        return 13
    0
"""

SELECT_CLAIMS = {1: "init gets a table", 2: "a child gets a table",
                 3: "a second child whose pid shares the first's low bits gets one",
                 4: "the first child is selected as itself",
                 5: "the second child is selected as itself",
                 6: "the first child's exit makes its parent current",
                 7: "an exited pid is not found, and nothing is current",
                 8: "a pid never started is not found, nor pid 0",
                 9: "the freed slot goes to the next child",
                 10: "that child is found under its own pid only",
                 11: "both children exit", 12: "init exits", 13: "every FsProc freed"}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_select_finds_each_process_by_its_own_pid(compiler, tmp_path):
    rc = _run(compiler, tmp_path, SELECT, FS_MODULES)
    assert rc == 0, f"{compiler}: {SELECT_CLAIMS.get(rc, f'exit {rc}')}"


# Every fd up to the cap open at once in one process (the old shared table
# had 61, the old per-process one 256), growing the table as it goes, then
# Errno.MFile; closing them all frees fd 3 again.
CAPACITY = FS_PRELUDE + """\
import fs.fd { FD_TABLE_CAP }

fn main() -> i32
    if fs_process_start(1) != 0
        return 1
    var want: i64 = 3
    while want < FD_TABLE_CAP as i64
        if open_path("/a", O_RDONLY, 420) != want
            return 2
        want = want + 1
    if open_path("/a", O_RDONLY, 420) != Errno.MFile as i64
        return 3
    var fd: i32 = 3
    while fd < FD_TABLE_CAP
        if sys_close(fd) != 0
            return 4
        fd = fd + 1
    if open_path("/a", O_RDONLY, 420) != 3
        return 5
    # stdio is not a filesystem fd
    if is_fs_fd(0) or is_fs_fd(2) or sys_close(1) != Errno.BadF as i64
        return 6
    0
"""

CAPACITY_CLAIMS = {1: "init gets a table", 2: "fds 3..FD_TABLE_CAP-1 open at once",
                   3: "the next is Errno.MFile", 4: "all close", 5: "fd 3 free again",
                   6: "stdio is not an fs fd"}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_process_holds_fds_up_to_the_cap(compiler, tmp_path):
    rc = _run(compiler, tmp_path, CAPACITY, FS_MODULES)
    assert rc == 0, f"{compiler}: {CAPACITY_CLAIMS.get(rc, f'exit {rc}')}"


# A dup'd fd shares its original's open file: the same blob and
# one position (POSIX dup), whichever fd closes first; pending writes flush
# once, when the last fd closes; a dup left open at exit is closed too; and
# nothing is freed twice. stdio and unopened fds don't dup. sys_dup is not
# in the syscall table yet; this pins what wiring it will expose.
DUP = FS_PRELUDE + """\
fn rewinds(fd: i32) -> bool
    match sys_lseek(fd, 0, Whence.Set as i32)
        Ok(at) => at == 0
        Err(_) => false

fn main() -> i32
    let base: i64 = heap_live()
    if fs_process_start(1) != 0
        return 1
    if open_path("/a", O_RDONLY, 420) != 3 or sys_dup(3) != 4
        return 2
    if not reads(4, c"al", 2) or not reads(3, c"pha", 3)
        return 3
    if sys_close(3) != 0 or is_fs_fd(3)
        return 4
    if not rewinds(4) or not reads(4, c"alpha", 5)
        return 5
    if sys_close(4) != 0 or is_fs_fd(4) or sys_close(4) != Errno.BadF as i64
        return 6
    if open_path("/w", O_WRONLY | O_CREAT, 420) != 3 or sys_dup(3) != 4
        return 7
    if sys_fs_write(3, c"he", 2) != 2 or sys_fs_write(4, c"llo", 3) != 3
        return 8
    let writes: i32 = stub_writes()
    if sys_close(4) != 0 or stub_writes() != writes
        return 9
    if sys_close(3) != 0 or stub_writes() != writes + 1 or not stub_holds(c"/w", 2, c"hello", 5)
        return 10
    if sys_dup(1) != Errno.BadF as i64 or sys_dup(9) != Errno.BadF as i64
        return 11
    if open_path("/a", O_RDONLY, 420) != 3 or sys_dup(3) != 4
        return 12
    if fs_process_end() != 2 or heap_live() != base
        return 13
    if stub_open_holds() != 0
        return 14
    0
"""

DUP_CLAIMS = {1: "init gets a table", 2: "open /a as 3, dup as 4",
              3: "the dup reads the same file at one shared position",
              4: "the original closes", 5: "the dup still reads after the original closed",
              6: "the dup closes, once", 7: "open /w as 3, dup as 4",
              8: "both fds write", 9: "closing one fd does not flush",
              10: "the last close flushes both writes once",
              11: "stdio and unopened fds don't dup",
              12: "open /a and dup it again", 13: "exit closes both; nothing leaked or double-freed",
              14: "one blob hold per open file, dropped once by its last close"}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_dup_shares_the_open_file(compiler, tmp_path):
    rc = _run(compiler, tmp_path, DUP, FS_MODULES)
    assert rc == 0, f"{compiler}: {DUP_CLAIMS.get(rc, f'exit {rc}')}"


# A close on an AP (docs/SMP_USER.md §2 "Open files"): a read-only file's
# close may run there, a writable one's may not. It frees the fd but parks
# the blob's hold, which the BSP's settle drops; 16 parked holds fill the
# list, so the next close is not local; exit settles whatever is parked.
PARKED = FS_PRELUDE + """\
fn main() -> i32
    let base: i64 = heap_live()
    if fs_process_start(1) != 0
        return 1
    if open_path("/a", O_RDONLY, 420) != 3 or not fs_close_is_local(3)
        return 2
    if open_path("/w", O_WRONLY | O_CREAT, 420) != 4 or fs_close_is_local(4)
        return 3
    let held: i32 = stub_open_holds()
    if sys_close_parked(3) != 0 or is_fs_fd(3) or stub_open_holds() != held
        return 4
    if fs_settle_parked() != 1 or stub_open_holds() != held - 1
        return 5
    if fs_close_is_local(40) or sys_close_parked(40) != Errno.BadF as i64
        return 6
    for n in 0..16
        if open_path("/a", O_RDONLY, 420) != 3 or sys_close_parked(3) != 0
            return 7
    if open_path("/a", O_RDONLY, 420) != 3 or fs_close_is_local(3)
        return 8
    if fs_process_end() != 2 or heap_live() != base or stub_open_holds() != 0
        return 9
    0
"""

PARKED_CLAIMS = {1: "init gets a table", 2: "a read-only file's close may run on an AP",
                 3: "a writable file's close may not", 4: "the AP close frees the fd and keeps the hold",
                 5: "the settle drops the parked hold", 6: "no fd: not local, and BadF",
                 7: "sixteen closes park their holds", 8: "a full list sends the next close to the BSP",
                 9: "exit settles the parked holds and leaks nothing"}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_close_on_an_ap_parks_its_hold(compiler, tmp_path):
    rc = _run(compiler, tmp_path, PARKED, FS_MODULES)
    assert rc == 0, f"{compiler}: {PARKED_CLAIMS.get(rc, f'exit {rc}')}"


# An open for reading of a shipped file on an AP (docs/SMP_USER.md §2 "Open
# files"): it takes no hold, because the image's own reference never goes,
# so its close parks nothing. What the BSP must open is refused: a path
# outside the image, a directory, a missing name, and flags that could change
# or create a file or that ask for a directory or for no link.
IMAGE_OPEN = FS_PRELUDE + """\
import fs.vfs { O_RDWR, O_TRUNC, O_APPEND, O_NOFOLLOW, O_NONBLOCK }
import fs.kfs { kfs_get, kfs_image_file, kfs_write, stub_mark_locks }

fn opens_image(path: StrView, flags: i32) -> i32
    match kfs_image_file(path)
        Some(file) => fs_open_image(@file, flags).unwrap_or(0)
        None => 0

fn main() -> i32
    let base: i64 = heap_live()
    if fs_process_start(1) != 0
        return 1
    if kfs_write(kfs_get(), "/lib/x", c"image", 5) != 0
        return 2
    if opens_image("/lib/x", O_RDONLY) != 3 or not reads(3, c"image", 5)
        return 3
    if stub_open_holds() != 0
        return 4
    if stub_mark_locks() != 1
        return 17
    if not fs_read_is_local(3) or not fs_close_is_local(3)
        return 5
    if sys_close_parked(3) != 0 or is_fs_fd(3) or fs_settle_parked() != 0
        return 6
    if opens_image("/a", O_RDONLY) != 0 or opens_image("/lib/none", O_RDONLY) != 0
        return 7
    if opens_image("/d", O_RDONLY) != 0 or opens_image("/lib", O_RDONLY) != 0
        return 8
    if not fs_open_only_reads(O_RDONLY) or not fs_open_only_reads(O_NONBLOCK)
        return 9
    if fs_open_only_reads(O_WRONLY) or fs_open_only_reads(O_RDWR) or fs_open_only_reads(O_TRUNC)
        return 10
    if fs_open_only_reads(O_APPEND) or fs_open_only_reads(O_CREAT)
        return 11
    if fs_open_only_reads(O_DIRECTORY) or fs_open_only_reads(O_NOFOLLOW)
        return 12
    for fd in 3..16i32
        if opens_image("/lib/x", O_RDONLY) != fd
            return 13
    if opens_image("/lib/x", O_RDONLY) != 0
        return 13
    if open_path("/a", O_RDONLY, 420) != 16 or opens_image("/lib/x", O_RDONLY) != 17
        return 16
    if sys_close(16) != 0 or sys_close(3) != 0 or stub_open_holds() != 0
        return 14
    if fs_process_end() != 13 or stub_open_holds() != 0 or heap_live() != base
        return 15
    0
"""

IMAGE_OPEN_CLAIMS = {1: "init gets a table", 2: "the image has /lib/x",
                     3: "the open reads the image's bytes", 4: "it holds no blob",
                     5: "its reads and close stay on the AP", 6: "its close parks nothing",
                     7: "a path outside the image, or missing, is the BSP's",
                     8: "a directory is the BSP's", 9: "a read-only open may be local",
                     10: "an open that writes is the BSP's", 11: "an open that may create is the BSP's",
                     12: "an open of a directory, or of no link, is the BSP's",
                     13: "a full fd table is the BSP's to grow", 14: "a close on the BSP drops no hold",
                     15: "exit leaks nothing and drops no hold", 16: "a table the BSP grew has room again",
                     17: "the row is made under the table's own lock"}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_an_ap_opens_a_shipped_file_without_a_hold(compiler, tmp_path):
    rc = _run(compiler, tmp_path, IMAGE_OPEN, FS_MODULES)
    assert rc == 0, f"{compiler}: {IMAGE_OPEN_CLAIMS.get(rc, f'exit {rc}')}"


# Which Lseeks and Fcntls run on the caller's CPU: a file no other process
# holds, and any fd that has no position or flags of its own to change. A
# file two processes hold is one FsFile both would write, and a pipe's flags
# are its end's.
SEEK_LOCAL = FS_PRELUDE + """\
fn main() -> i32
    let base: i64 = heap_live()
    if fs_process_start(1) != 0
        return 1
    if open_path("/a", O_RDONLY, 420) != 3
        return 2
    if not fs_seek_is_local(3, 2) or not fs_flags_are_local(3)
        return 3
    if not fs_seek_is_local(3, 0) or not fs_seek_is_local(3, 1)
        return 3
    if not fs_seek_is_local(0, 2) or not fs_flags_are_local(0) or not fs_seek_is_local(40, 2)
        return 4
    match fs_pipe_open()
        Ok(ends) =>
            if ends.read != 4 or not fs_seek_is_local(4, 2) or not fs_flags_are_local(4)
                return 5
        Err(_) => return 5
    if fs_process_start(2) != 0
        return 6
    if fs_process_select(1) != 0
        return 6
    if fs_process_give_stdio(2, 1, SpawnStdio { stdin: 3, stdout: 1, stderr: 2 }).is_err()
        return 7
    if fs_seek_is_local(3, 2) or fs_process_select(2) != 0
        return 8
    if fs_seek_is_local(0, 2) or fs_flags_are_local(0)
        return 8
    if fs_process_end() < 0 or not fs_seek_is_local(3, 2) or not fs_flags_are_local(3)
        return 9
    if fs_process_end() < 0 or heap_live() != base or stub_open_holds() != 0
        return 10
    0
"""

SEEK_LOCAL_CLAIMS = {1: "init gets a table", 2: "init opens /a", 3: "its own file is local",
                     4: "the console and a number that is no fd are local",
                     5: "a pipe has no position, and any CPU may touch its flags", 6: "a child gets a table",
                     7: "the child's stdin is init's /a", 8: "a file two processes hold is the BSP's",
                     9: "it is local again once the child has exited", 10: "exit leaks nothing"}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_seek_and_fcntl_of_an_unshared_file_are_local(compiler, tmp_path):
    rc = _run(compiler, tmp_path, SEEK_LOCAL, FS_MODULES)
    assert rc == 0, f"{compiler}: {SEEK_LOCAL_CLAIMS.get(rc, f'exit {rc}')}"


# A link gives a file an identity: every fd already open on the
# linked name, in any process, shares one LiveFile that takes it, so the
# commit reaches the file's names (here, the link /l) and not only the path
# it was opened by. The fds share the bytes, and the last writable one to
# close commits them. A dup is the same open file; an fd on another name
# commits to its own path.
LINK = FS_PRELUDE + """\
import serial { StrView }

fn main() -> i32
    let base: i64 = heap_live()
    if fs_process_start(1) != 0
        return 1
    if open_path("/a", O_WRONLY, 420) != 3 or sys_dup(3) != 4
        return 2
    if open_path("/b", O_WRONLY, 420) != 5
        return 3
    if fs_process_start(2) != 0 or open_path("/a", O_WRONLY, 420) != 3
        return 4
    if sys_fs_write(3, c"kid", 3) != 3
        return 5
    let from: StrView = StrView { ptr: c"/a", len: 2 }
    let to: StrView = StrView { ptr: c"/l", len: 2 }
    g_nested = 0
    if sys_link(from, to).is_err()
        return 6
    if g_nested != 2 or spin_held_count(0) != 0
        return 13
    if sys_close(3) != 0 or stub_holds(c"/l", 2, c"kid", 3)
        return 7
    if fs_process_end() != 0 or fs_process_pid() != 1
        return 8
    if sys_fs_write(4, c"hi", 2) != 2 or sys_close(4) != 0 or sys_close(3) != 0
        return 9
    if not stub_holds(c"/l", 2, c"hid", 3) or stub_holds(c"/a", 2, c"hid", 3)
        return 10
    if sys_fs_write(5, c"yo", 2) != 2 or sys_close(5) != 0 or not stub_holds(c"/b", 2, c"yo", 2)
        return 11
    if fs_process_end() != 0 or heap_live() != base or stub_open_holds() != 0
        return 12
    0
"""

LINK_CLAIMS = {1: "init gets a table", 2: "open /a for writing as 3, dup as 4",
               3: "open /b for writing as 5", 4: "a child opens /a for writing as its 3",
               5: "the child writes", 6: "link /a to /l",
               7: "the child's close commits nothing while init's writable fds are open",
               8: "the child exits", 9: "init writes through the dup and closes both",
               10: "the last close commits the shared bytes (the child's and init's) to /l, not /a", 11: "the fd on /b still commits to /b",
               12: "exit leaks nothing",
               13: "the walk read each of the two tables under its own lock, and let both go"}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_link_reaches_every_fd_open_on_its_name(compiler, tmp_path):
    rc = _run(compiler, tmp_path, LINK, FS_MODULES, hooks=COUNTS_NESTED)
    assert rc == 0, f"{compiler}: {LINK_CLAIMS.get(rc, f'exit {rc}')}"


# A linked file whose every name a directory move has taken past AT_PATH_MAX
# still exists, so its bytes are owed somewhere: fsync and close answer
# ENAMETOOLONG and write nothing. A plain open commits through the LiveFile its
# fds share (live_commit), an O_TRUNC save through its own fd (fs_commit_target).
BURIED = FS_PRELUDE + """\
import serial { StrView }
import fs.vfs { O_TRUNC }
import ritzlib.result
import goliath.namespace { ns_stub_bury }

# Whether `r` is the Err `want`.
fn fails_with(r: Result<(), Errno>, want: Errno) -> bool
    match r
        Ok(_) => false
        Err(e) => e as i64 == want as i64

fn main() -> i32
    let base: i64 = heap_live()
    if fs_process_start(1) != 0
        return 1
    if open_path("/a", OPEN_FLAGS, 420) != 3 or sys_fs_write(3, c"kid", 3) != 3
        return 2
    let from: StrView = StrView { ptr: c"/a", len: 2 }
    let to: StrView = StrView { ptr: c"/l", len: 2 }
    if sys_link(from, to).is_err()
        return 3
    ns_stub_bury()
    let writes: i32 = stub_writes()
    if not fails_with(sys_fsync(3), Errno.NameTooLong)
        return 4
    if stub_writes() != writes or stub_holds(c"/l", 2, c"kid", 3)
        return 5
    if sys_close(3) != Errno.NameTooLong as i64
        return 6
    if stub_writes() != writes or is_fs_fd(3)
        return 7
    if fs_process_end() != 0 or heap_live() != base or stub_open_holds() != 0
        return 8
    0
"""

BURIED_CLAIMS = {1: "init gets a table", 2: "open /a for writing as 3 and write",
                 3: "link /a to /l", 4: "fsync is ENAMETOOLONG, not 0",
                 5: "the failed fsync wrote nothing", 6: "close is ENAMETOOLONG, not 0",
                 7: "the failed close wrote nothing, and the fd is gone",
                 8: "exit leaks nothing"}


@pytest.mark.integration
@pytest.mark.parametrize("flags", ["O_WRONLY", "O_WRONLY | O_TRUNC"], ids=["live", "save"])
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_linked_file_named_past_path_max_fails_fsync_and_close(compiler, flags, tmp_path):
    rc = _run(compiler, tmp_path, BURIED.replace("OPEN_FLAGS", flags), FS_MODULES)
    assert rc == 0, f"{compiler}: {BURIED_CLAIMS.get(rc, f'exit {rc}')}"


# --- where the process layer calls fs ---------------------------------------------

def _fn(path, name):
    src = path.read_text()
    m = re.search(rf"^(pub )?fn {name}\(.*?(?=^\S|\Z)", src, re.M | re.S)
    assert m, f"{name} not found in {path}"
    return m.group(0)


PROCESS = KERNEL_SRC / "syscall" / "runtime" / "process.ritz"


def test_exit_releases_the_table_before_the_parent_resumes():
    child = bsp_exit()
    # child: out of its own address space, its fds closed and its pages
    # freed, before it becomes a zombie its parent can reap and the CPU
    # leaves it for good (the scheduler), whether the fds are the BSP's to
    # close or its own CPU's. A flush growing the heap is safe under any CR3.
    assert child.count("fs_process_end()") == 2
    assert child.index("vmm_switch_pml4(g_kernel_pml4)") < child.index("fs_process_end()") \
        <= child.rindex("fs_process_end()") < child.index("space_release(slot)") < child.index("proc_exit_begin(") \
        < child.index("sched_exit()")
    # init exiting: released before the halt
    init = _fn(PROCESS, "sys_exit_impl")
    assert init.index("fs_process_end()") < init.index("halt_loop()")


def test_spawn_gives_the_child_a_table_and_undoes_it_on_failure():
    body = _fn(PROCESS, "spawn_built")
    # made before the switch into the child's page table (kalloc may map
    # heap pages through the identity map, which the child's lacks), and the
    # parent's table is current again straight after: spawn_child_begin,
    # shared with the kernel's own spawn, does both
    begin = _fn(PROCESS, "spawn_child_begin")
    start = begin.index("fs_process_start(child_pid)")
    assert start < begin.index("fs_process_select(parent_pid)") < begin.index("vmm_create_user_pml4()")
    # (a sys_spawn child's capabilities are as `kind` says; the kernel's
    # kernel_plan has ChildCaps.Kernel)
    assert body.index("spawn_child_begin(parent_pid, plan.kind, plan.stdio, plan.caps, plan.job)") < body.index("vmm_switch_pml4(child_pml4)")
    # every later failure path gives it back: spawn_undo ends the child's table
    fails = re.findall(r"vmm_switch_pml4\(parent_pml4\)\n(\s+)(\S.*)\n", body)
    fail_lines = [line for _, line in fails]
    assert fail_lines.count("spawn_undo(slot, parent_pid)") >= 2, fails
    undo = _fn(PROCESS, "spawn_undo")
    assert undo.index("fs_process_select(c.pid)") < undo.index("fs_process_end()") \
        < undo.index("fs_process_select(parent_pid)")
    # the kernel's spawn shares the first half and inherits no
    # ambient capabilities: the kernel grants what it holds
    # (both image spawns share spawn_image; the pinned one names a home,
    # a home)
    assert "spawn_image(image, arg0, arg1, PROC_BSP_CPU, ImageGift.Nothing)" in _fn(PROCESS, "process_spawn_image")
    image = " ".join(_fn(PROCESS, "spawn_image").split())
    assert "spawn_child_begin( parent_pid, ChildCaps.Kernel, gift_stdio(gift), spawn_caps_empty(), ChildJob.Inherited)" in image
    assert begin.index("if kind == ChildCaps.Inherit") < begin.index("cap_inherit_ambient(")
    assert begin.index("spawn_seed_caps(") < begin.index("cap_inherit_ambient("), "seeds precede inheritance"
    # every failure after the child exists gives its slot back, the
    # namespace grant of process_spawn_image_ns's child included
    assert image.count("spawn_undo(slot, parent_pid)") == 3, image
    assert image.index("proc_start(slot)") > image.index("sched_prepare_user(slot, USER_IMAGE_BASE, user_rsp, arg0, arg1, 0)")
    # both spawn syscalls, and spawn_bg, go through it
    for spawn in ("spawn_and_block", "spawn_bg_from_user"):
        assert "spawn_process(" in _fn(PROCESS, spawn), spawn
    for spawn in ("sys_spawn_impl", "sys_spawn_args_impl"):
        assert "spawn_and_block(" in _fn(PROCESS, spawn), spawn


def test_init_gets_a_table_before_it_runs():
    # run_init makes the running process init through process_enter_init
    # (syscall/runtime/process.ritz), before it jumps to /bin/init:
    # process_create_init gives pid 1 its table, then the scheduler
    # starts.
    create = _fn(PROCESS, "process_create_init")
    assert "fs_process_start(1)" in create
    assert "sched_start(" not in create
    enter = _fn(PROCESS, "process_enter_init")
    assert enter.index("process_create_init()") < enter.index("sched_start(")
    body = _fn(KERNEL_SRC / "main.ritz", "run_init")
    assert body.index("process_enter_init()") < body.index("jump_to_userspace(")


def test_a_served_open_adds_its_row_where_no_table_walk_meets_it():
    # fs_identify_open reads every process's table under its `rows`. Nothing
    # that waits or allocates runs under it: a close parks, fs_file may, and
    # a table with no free fd grows before the lock is taken.
    syscall = KERNEL_SRC / "fs" / "syscall.ritz"
    body = _fn(syscall, "fs_open_served")
    assert "fs_served_row(p, file, flags)" in body
    assert "fs_new_file(p)" not in body
    locked = _fn(syscall, "fs_served_row")
    assert (locked.index("if not p.fds.has_room()") < locked.index("spin_lock(@p.rows)")
            < locked.rindex("add_served_row(p, file, flags)")
            < locked.index("spin_unlock(@p.rows, g)"))
    row = _fn(syscall, "add_served_row")
    assert "served_close" not in locked + row
    assert "fs_file(" not in row


def test_a_storage_exchange_brings_its_process_to_the_bsp_to_exit():
    # File calls leave their caller nothing of the BSP's (SYS_LEAVES_NONE),
    # so an exchange says so itself: unmarked, a client that closed its files
    # exits on its AP and the exchange is never given back.
    make = _fn(KERNEL_SRC / "fs" / "store_link.ritz", "link_make")
    assert make.index("proc_note_bsp_rows_of(slot)") < make.index("link_publish(")
    rows = _fn(PROCESS, "exit_bsp_rows")
    steps = ["fs_process_end()", "store_link_process_end(proc_current_slot())",
             "served_table().vacate(", "store_link_service_exited(", "cap_retire_held_shm("]
    at = [rows.index(step) for step in steps]
    assert at == sorted(at), rows


def test_fs_layer_does_not_import_the_process_layer():
    # No import cycle and no same-language `extern fn` (c6dc7be8): the process
    # layer tells fs who runs; fs never asks. The one hook allowed is the
    # arch layer's cpu_index: which CPU's current FsProc, not
    # who runs.
    for rel in ("fs/syscall.ritz", "fs/fd.ritz"):
        src = (KERNEL_SRC / rel).read_text()
        assert not re.search(r"^import syscall\.runtime", src, re.M), rel
        externs = re.findall(r"^extern fn .*$", src, re.M)
        assert externs in ([], ["extern fn cpu_index() -> i32"]), (rel, externs)


def test_no_kernel_wide_fd_table_is_left():
    vfs = (KERNEL_SRC / "fs" / "vfs.ritz").read_text()
    assert "kernel_fds" not in vfs and "fn fd_alloc" not in vfs
    fs = (KERNEL_SRC / "fs" / "syscall.ritz").read_text()
    # one heap FsProc per live process; the BSS keeps only the pointers, the
    # pid index fs_process_select finds a slot by, and each CPU's current index
    index = {
        "fs_procs": r"\[FS_MAX_PROCS\]\*FsProc",
        "fs_pids": r"\[FS_MAX_PROCS\]u64",
        "fs_slot_guess": r"\[FS_MAX_PROCS\]u32",
        "fs_current_by_cpu": r"\[MAX_CPUS\]i32",
    }
    rest = fs
    for name, kind in index.items():
        assert re.search(rf"^var {name}: {kind}$", fs, re.M), name
        rest = rest.replace(f"var {name}:", "")
    assert not re.search(r"^var \w+: \[(\d+|FS_MAX_PROCS|MAX_CPUS)\]", rest, re.M)


def test_init_runs_the_fd_table_tests():
    suite = _fn(INDIUM / "src" / "init.ritz", "run_tier1_tests")
    assert 'run_test("/test/fd_table_test",  "fd_table_test",  0)' in suite
    assert 'run_test("/test/pid_child_test", "pid_child_test", 0)' in suite
    assert "run_fd_isolation_test()" in suite
    # init is the parent and runs the child twice (a second run must get fd 3)
    steps = _fn(INDIUM / "src" / "init.ritz", "fd_isolation_steps")
    assert steps.count('run_program("/test/fd_isolation_child"') == 2
    toml = (TIER1 / "ritz.toml").read_text()
    for name in ("fd_table_test", "fd_isolation_child", "pid_child_test"):
        assert f'name = "{name}"\nentry = "{name}::main"' in toml, name
        assert (TIER1 / "src" / f"{name}.ritz").exists(), name
