"""Harland's initramfs survives big archives, file-before-directory TARs and flaky reads (AGAST #2754, from #1844).

The kernel's blob store had a fixed 256-slot table: once full, every write
answered NoSpc and initramfs.ritz quietly skipped the file. initramfs.ritz
also dropped a file whose directory had no TAR entry yet (NoEnt) and failed
the boot on a single transient virtio read error. origin/harland-main fixed
these in abc28b2a (read retries, parent dirs created on demand), 8e7b4c82
(store growth) and 0eda5329 (default capacity 4096).

Since #1881 the kernel's namespace is goliath itself (fs/kfs.ritz), and store
growth is goliath's own test (test_store_grows_past_initial_capacity). This
test builds the real initramfs.ritz, tar.ritz and kfs.ritz, with goliath and
cryptosec as package dependencies, into a host program, with stand-ins for
serial, io, the kernel heap (an arena) and the virtio-blk driver: it serves a
TAR this test writes and fails every 4th read once. Exit codes name the
failed claim. The boot-level check is
projects/harland/tools/test_tier1_boot.sh.

The program is built as the kernel is, by ritz1: under ritz0 every module
importing goliath re-emits its ~2,000 generic instances in Python, ~1,000
CPU-s that timed out in a loaded unit suite (#7555). Its objects are
unoptimized (rllvm): clang -O2 of the same IR cost ~160 CPU-s more.
"""

import io
import os
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

# The scenarios share one build (`program`), so one worker runs them.
pytestmark = pytest.mark.xdist_group("harland_initramfs_load")

RITZ0_DIR = Path(__file__).resolve().parents[1]
RITZ_ROOT = RITZ0_DIR.parent
PROJECTS = RITZ_ROOT.parent
KERNEL_SRC = PROJECTS / "harland" / "kernel" / "src"

# --- stand-ins ----------------------------------------------------------------

# The kernel's serial re-exports ritzlib's StrView: a second
# declaration would own the type, and ritzlib.strview's impls may only sit
# where it is declared.
SERIAL_STUB = """\
pub import ritzlib.strview { StrView }
"""

# The kernel logs through klog; these have its signatures and
# do nothing.
KLOG_STUB = """\
import serial { StrView }

pub fn klog(s: StrView)
    pass

pub fn klog_cstr(s: *u8) -> i32
    return 0

pub fn klog_uptime_ns() -> u64
    0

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

# initramfs_load "panics" through halt_loop; here it returns and counts the
# call, so the test sees that the load failed.
IO_STUB = """\
var g_halts: i32 = 0

pub fn halt_loop() -> i32
    g_halts = g_halts + 1
    0

pub fn halt_count() -> i32
    g_halts

pub fn disable_interrupts()
    return

pub fn enable_interrupts()
    return

# The crypt layer's AES-NI guard asks; a host program never runs with IF.
pub fn interrupts_enabled() -> bool
    false

# kfs.ritz's publication wait spins on it; no reader runs here.
pub fn cpu_pause()
    return

# kfs.ritz's save gate parks on proc/waitq.ritz, declared extern there; one
# thread here, so the gate is never held.
pub fn waitq_park_for(_reason: u8, _tag: u64) -> bool
    false

pub fn waitq_can_park() -> bool
    false

# kfs.ritz's pool calls run on the BSP only, declared extern there; this
# host is the BSP.
pub fn cpu_index() -> i32
    0
"""

# A 96 MiB bump arena (frees are dropped): each write stores a copy of every
# directory on its path, and a disk file over 64 MiB is read into one block.
HEAP_STUB = """\
import mm.heap_use { HeapUse }

const ARENA_BYTES: u64 = 100663296
var g_arena: [100663296]u8
var g_top: u64 = 0

pub fn kalloc(size: u64) -> *u8
    let n: u64 = (size + 15) & 18446744073709551600
    if g_top + n > ARENA_BYTES
        return 0 as *u8
    let p: *u8 = @g_arena[0] + g_top
    g_top = g_top + n
    p

pub fn kfree(ptr: *u8) -> i32
    0

pub fn kalloc_for(size: u64, use: HeapUse) -> *u8
    kalloc(size)

pub fn kalloc_for_switching(size: u64, use: HeapUse) -> *u8
    kalloc(size)

pub fn kfree_for(ptr: *u8, size: u64, use: HeapUse) -> bool
    kfree(ptr) == 0

pub fn heap_get_free() -> u64
    ARENA_BYTES - g_top

pub fn heap_check() -> i32
    0
"""

# The frame allocator as kfs reads it: 2 GiB of RAM, so the /tmp cap and
# the pool's node budget are a real machine's, and none free outside the
# arena above.
PMM_STUB = """\
pub const PAGE_SIZE: u64 = 4096

pub fn pmm_get_total_pages() -> u64
    524288

pub fn pmm_get_free_pages() -> u64
    0
"""

# Serves sectors of the disk image blk_stub_set gave it; every 4th read fails
# (once: the retry is the next call).
BLK_STUB = """\
import ritzlib.option { Option }

pub struct VirtioBlkDevice
    capacity: u64

var g_dev: VirtioBlkDevice
var g_disk: *u8
var g_disk_len: u64 = 0
var g_calls: i32 = 0
var g_injected: i32 = 0
var g_inject_failures: bool = true

pub fn blk_stub_set(disk: *u8, len: u64)
    g_disk = disk
    g_disk_len = len
    g_dev.capacity = len / 512

pub fn blk_stub_dev() -> *VirtioBlkDevice
    @g_dev

# Read errors are what the initramfs retry test injects; a test that saves a
# goliath image turns them off.
pub fn blk_stub_inject(on: bool)
    g_inject_failures = on

pub fn blk_stub_injected() -> i32
    g_injected

pub fn virtio_blk_get_device() -> *VirtioBlkDevice
    @g_dev

# The one disk is block device 0; the root pool's scan asks for others.
pub fn virtio_blk_init_nth(n: i32) -> *VirtioBlkDevice
    if n == 0
        return @g_dev
    null

pub fn virtio_blk_is_ami_data(dev: *VirtioBlkDevice) -> bool
    false

pub fn virtio_blk_number(dev: *VirtioBlkDevice) -> Option<i32>
    if dev == @g_dev then Some(0) else None

pub fn virtio_blk_is_read_only(dev: *VirtioBlkDevice) -> bool
    false

pub fn virtio_blk_read(dev: *VirtioBlkDevice, sector: u64, count: u32, buf: *u8) -> i32
    g_calls = g_calls + 1
    if g_inject_failures and g_calls % 4 == 0
        g_injected = g_injected + 1
        return -5
    let start: u64 = sector * 512
    let n: u64 = count as u64 * 512
    var i: u64 = 0
    while i < n
        if start + i < g_disk_len
            *(buf + i) = *(g_disk + start + i)
        else
            *(buf + i) = 0
        i = i + 1
    0

pub fn virtio_blk_write(dev: *VirtioBlkDevice, sector: u64, count: u32, buf: *u8) -> i32
    let start: u64 = sector * 512
    let n: u64 = count as u64 * 512
    if start + n > g_disk_len
        return -5
    var i: u64 = 0
    while i < n
        *(g_disk + start + i) = *(buf + i)
        i = i + 1
    0

pub fn virtio_blk_flush(dev: *VirtioBlkDevice) -> i32
    0
"""

# kfs.ritz debounces a save on close with time_ns and reports cipher time
# by tsc_hz; this harness never saves or reads /sys, so a clock that never
# advances is enough to compile.
# The save gate's wait reasons and its wake: one thread, so nobody waits.
PROC_TABLE_STUB = """\
pub const BLOCK_IRQ: u8 = 3
pub const BLOCK_STORAGE_GATE: u8 = 12
pub const BLOCK_ROOT_GATE: u8 = 13

pub fn proc_wake_first(_reason: u8) -> bool
    false

pub fn proc_wake_first_tagged(_reason: u8, _mask: u64, _bits: u64) -> bool
    false
"""

TSC_STUB = """\
pub fn time_ns() -> u64
    0

pub fn tsc_hz() -> u64
    0
"""

# kfs.ritz stamps a commit with the wall clock when one is set; this
# harness has none, so the file clock runs on its image base.
RTC_STUB = """\
import ritzlib.option { Option }

pub fn realtime_ns_now() -> Option<u64>
    None
"""

# kfs.ritz opens a pool on the kernel's deep stack (syscall/deep_stack.ritz);
# a host process's stack holds it, so the body runs in place.
DEEP_STACK_STUB = """\
import ritzlib.result { Result }

pub enum DeepStackError
    Busy
    NoMemory

pub fn on_deep_stack<T>(body: fn(@&T), arg: @&T) -> Result<(), DeepStackError>
    body(arg)
    Ok(())
"""

# kfs.ritz sizes /tmp's cap and the pool's node budget from the RAM: 2 GiB.
STUBS = {
    "serial.ritz": SERIAL_STUB,
    "mm/pmm.ritz": PMM_STUB,
    "syscall/deep_stack.ritz": DEEP_STACK_STUB,
    "klog.ritz": KLOG_STUB,
    "io.ritz": IO_STUB,
    "mm/heap.ritz": HEAP_STUB,
    "drivers/virtio/blk.ritz": BLK_STUB,
    "arch/x86_64/tsc.ritz": TSC_STUB,
    "proc/table.ritz": PROC_TABLE_STUB,
    "drivers/rtc.ritz": RTC_STUB,
}
REAL = ["boot_options.ritz", "mm/user.ritz", "arch/x86_64/cpu_map.ritz", "fs/scrub_pace.ritz", "fs/lost_files.ritz", "fs/kfs.ritz", "fs/file_clock.ritz", "fs/epoch.ritz", "sync/epoch.ritz", "fs/file_gens.ritz", "fs/held_file.ritz", "fs/path_stats.ritz", "fs/persist.ritz", "fs/save_gate.ritz", "fs/homes.ritz", "fs/home_keys.ritz", "fs/layout.ritz", "fs/route.ritz", "fs/open_plan.ritz", "fs/vfs.ritz", "fs/storage_claim.ritz", "fs/disk_contents.ritz", "fs/storage_detect.ritz", "fs/storage_setup.ritz", "fs/g2.ritz", "fs/pool_glue.ritz", "fs/root_pool.ritz", "fs/system_sets.ritz", "fs/trees.ritz", "fs/tree_sets.ritz", "fs/root_seed.ritz", "fs/root_disk.ritz", "fs/links.ritz", "fs/served.ritz", "fs/tar.ritz", "fs/initramfs.ritz", "fs/block_key.ritz", "fs/crypt_block.ritz", "fs/storage_crypt.ritz", "fs/crypt_volume.ritz", "fs/sealed_pool.ritz", "fs/space.ritz", "fs/ram_cap.ritz", "syscall/errno.ritz", "mm/heap_use.ritz", "mm/zero_pieces.ritz", "proc/switch_point.ritz", "fs/live_file.ritz", "fs/seek.ritz", "fs/live_table.ritz", "sync/spin.ritz"]


# Each scenario is a module whose `run_<name>` is the scenario's program; `t`
# runs the one its first argument names.  They share one build: the
# kernel's fs modules with goliath and cryptosec are the cost of this file.
SCENARIOS = {"initramfs": "s_initramfs", "borrowed": "s_borrowed", "two_phase": "s_two_phase",
             "home_import": "s_two_phase", "sealed": "s_two_phase", "large_disk": "s_large",
             "large_memory": "s_large"}

MAIN = "import ritzlib.span { Span }\nimport serial { StrView }\n" + "".join(
    f"import {mod} {{ run_{name} }}\n" for name, mod in SCENARIOS.items()) + """
pub fn main(args: Span<StrView>) -> i32
    if args.len != 2
        return 127
    let which: StrView = args[1]
""" + "".join(f"""    if which.eq("{name}")
        return run_{name}()
""" for name in SCENARIOS) + "    127\n"


def _build(pkg, scenarios):
    """Build the stub tree, the REAL kernel modules and `scenarios` (module
    name -> source) as a package depending on boot_abi, goliath and
    cryptosec (as harland's ritz.toml does), with ritz1 at opt-level 0: the
    executable."""
    sources = dict(STUBS)
    for rel in REAL:
        sources[rel] = (KERNEL_SRC / rel).read_text()
    for mod, src in scenarios.items():
        sources[f"{mod}.ritz"] = src
    sources["t.ritz"] = MAIN
    for rel, text in sources.items():
        (pkg / "src" / rel).parent.mkdir(parents=True, exist_ok=True)
        (pkg / "src" / rel).write_text(text)
    (pkg / "ritz.toml").write_text(f"""[package]
name = "t"
version = "0.1.0"
sources = ["src"]

[dependencies]
boot_abi = {{ path = "{PROJECTS / 'harland' / 'boot_abi'}" }}
goliath = {{ path = "{PROJECTS / 'goliath'}" }}
cryptosec = {{ path = "{PROJECTS / 'cryptosec'}" }}

[[bin]]
name = "t"
entry = "t::main"

[bin.t.flags]
opt-level = 0
""")
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    build = subprocess.run([sys.executable, str(RITZ_ROOT / "build.py"), "build", "--compiler", "ritz1",
                            str(pkg)],
                           cwd=RITZ_ROOT, env=env, capture_output=True, text=True, timeout=600)
    exe = pkg / "build" / "debug" / "t"
    assert build.returncode == 0 and exe.exists(), f"build failed:\n{build.stdout[-3000:]}{build.stderr[-3000:]}"
    return exe


@pytest.fixture(scope="module")
def program(tmp_path_factory, ritz1, rllvm):
    """The one build every scenario in this file runs."""
    return _build(tmp_path_factory.mktemp("pkg"),
                  {SCENARIOS["initramfs"]: INITRAMFS, SCENARIOS["borrowed"]: KFS_BORROWED,
                   SCENARIOS["two_phase"]: TWO_PHASE + HOME_IMPORT + SEALED,
                   SCENARIOS["large_disk"]: LARGE})


def _run(program, tmp_path, scenario):
    """Run `scenario` in tmp_path: its exit code."""
    return subprocess.run([str(program), scenario], cwd=tmp_path, capture_output=True, timeout=120).returncode


# --- initramfs load ------------------------------------------------------------

DIRS = 20
FILES = 15


def _letter(n):
    return chr(ord("a") + n)


def _tar(path):
    """Orphans first (no dir entry, or file before its dir), then DIRS x FILES ordered files.

    Each file's content is its own absolute path.
    """
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        def add_file(name):
            data = name[1:].encode()  # "./x/y" -> "/x/y"
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))

        def add_dir(name):
            info = tarfile.TarInfo(name=name)
            info.type = tarfile.DIRTYPE
            tar.addfile(info)

        for f in range(5):
            add_file(f"./late/x/f{_letter(f)}")   # no entry for ./late or ./late/x
        add_file("./post/fa")                    # its dir entry comes after it
        add_dir("./post")
        for d in range(DIRS):
            add_dir(f"./d{_letter(d)}")
            for f in range(FILES):
                add_file(f"./d{_letter(d)}/f{_letter(f)}")
    path.write_bytes(buf.getvalue())


INITRAMFS = f"""\
import ritzlib.sys
import serial {{ StrView }}
import drivers.virtio.blk {{ VirtioBlkDevice, blk_stub_set, blk_stub_injected }}
import fs.storage_claim {{ FormatConsent }}
import fs.kfs {{ kfs_init, kfs_get, kfs_read, kfs_blob_count, StorageMode, OlderSubtree }}
import fs.initramfs {{ initramfs_load }}
import io {{ halt_count }}

var g_image: [4194304]u8

# Does `path` hold its own bytes?
fn holds(path: *u8, len: i64) -> bool
    var size: u64 = 0
    let data: *u8 = kfs_read(kfs_get(), StrView {{ ptr: path, len: len }}, @size)
    if data == 0 as *u8 or size != len as u64
        return false
    var i: i64 = 0
    while i < len
        if *(data + i) != *(path + i)
            return false
        i = i + 1
    true

pub fn run_initramfs() -> i32
    let fd: i32 = sys_open(c"initramfs.tar", 0)
    if fd < 0
        return 90
    var len: i64 = 0
    while true
        let n: i64 = sys_read(fd, @g_image[0] + len, 4194304 - len)
        if n <= 0
            break
        len = len + n
    sys_close(fd)
    blk_stub_set(@g_image[0], len as u64)

    # No storage device: an empty namespace
    if kfs_init(0 as *VirtioBlkDevice, FormatConsent.Never, StorageMode.Plain, OlderSubtree.Var) != 0
        return 91
    initramfs_load()
    if halt_count() != 0
        return 1
    if blk_stub_injected() == 0
        return 93

    # files whose directories had no entry (or a later one)
    var late: [16]u8
    var p: *u8 = c"/late/x/fa"
    var i: i64 = 0
    while i < 10
        late[i] = *(p + i)
        i = i + 1
    var f: i32 = 0
    while f < 5
        late[9] = 97 + f as u8
        if not holds(@late[0], 10)
            return 2
        f = f + 1
    if not holds(c"/post/fa", 8)
        return 2

    # every ordered file, well past the old 256-blob store
    var path: [8]u8
    path[0] = 47
    path[1] = 100
    path[3] = 47
    path[4] = 102
    var d: i32 = 0
    while d < {DIRS}
        path[2] = 97 + d as u8
        f = 0
        while f < {FILES}
            path[5] = 97 + f as u8
            if not holds(@path[0], 6)
                return 3
            f = f + 1
        d = d + 1
    if kfs_blob_count() <= 256
        return 92
    0
"""

INITRAMFS_CLAIMS = {1: "load succeeds through transient read errors",
                    2: "a file whose directory has no (or a later) TAR entry is loaded",
                    3: "every file loads once the archive needs more than 256 blobs",
                    90: "test setup: open initramfs.tar", 91: "test setup: kfs_init",
                    93: "test setup: no read error was injected",
                    92: "test setup: archive stayed under 256 blobs"}


@pytest.mark.integration
def test_initramfs_loads_large_unordered_archive_through_read_errors(program, tmp_path):
    _tar(tmp_path / "initramfs.tar")
    rc = _run(program, tmp_path, "initramfs")
    assert rc == 0, f"initramfs claim failed: {INITRAMFS_CLAIMS.get(rc, f'exit {rc}')}"

# --- borrowed writes ------------------------------------------------------------

# kfs_write_borrowed adopts the caller's bytes: the initramfs loader stores a
# boot-image file without copying or hashing it.
KFS_BORROWED = """\
import ritzlib.sys
import serial { StrView }
import drivers.virtio.blk { VirtioBlkDevice }
import fs.storage_claim { FormatConsent }
import fs.kfs { kfs_init, kfs_get, kfs_read, kfs_write_borrowed, StorageMode, OlderSubtree }

pub fn run_borrowed() -> i32
    if kfs_init(0 as *VirtioBlkDevice, FormatConsent.Never, StorageMode.Plain, OlderSubtree.Var) != 0
        return 91
    var data: [4]u8 = [97, 98, 99, 100]
    if kfs_write_borrowed(kfs_get(), "/f", @data[0], 4) != 0
        return 1
    # A change to the source is what the file reads: nothing was copied.
    data[0] = 122
    var size: u64 = 0
    let got: *u8 = kfs_read(kfs_get(), "/f", @size)
    if got == 0 as *u8 or size != 4 or *got != 122
        return 2
    0
"""

KFS_BORROWED_CLAIMS = {1: "kfs_write_borrowed stores the file",
                       2: "the file reads the adopted bytes, nothing was copied",
                       91: "test setup: kfs_init"}


# --- a file over 64 MiB --------------------------------------------------------

# A Go program the lx suites run (terraform, 130 MB) is past the 64 MiB the
# loader once took; byte `i` of the big file is `i % 251`, so a short or
# shifted read shows.
BIG_PATH = "./usr/bin/big"
BIG_SIZE = 64 * 1024 * 1024 + 4097
BIG_PERIOD = 251

LARGE = f"""\
import ritzlib.fs {{ read_file }}
import ritzlib.string {{ String }}
import serial {{ StrView }}
import drivers.virtio.blk {{ VirtioBlkDevice, blk_stub_set, blk_stub_inject }}
import fs.storage_claim {{ FormatConsent }}
import fs.kfs {{ kfs_init, kfs_get, kfs_read, StorageMode, OlderSubtree }}
import fs.initramfs {{ initramfs_set_boot_image, initramfs_load }}
import io {{ halt_count }}

# Load `image` from the disk or from boot memory; the exit code of the
# claim that failed, or 0.
fn load_big(image: @String, from_memory: bool) -> i32
    let tar: StrView = image.as_view()
    if from_memory
        initramfs_set_boot_image(tar.ptr as u64, tar.len as u64)
    else
        blk_stub_inject(false)
        blk_stub_set(tar.ptr, tar.len as u64)
    if kfs_init(0 as *VirtioBlkDevice, FormatConsent.Never, StorageMode.Plain, OlderSubtree.Var) != 0
        return 91
    initramfs_load()
    if halt_count() != 0
        return 1
    var size: u64 = 0
    let data: *u8 = kfs_read(kfs_get(), "{BIG_PATH[1:]}", @size)
    if data == null or size != {BIG_SIZE}
        return 2
    for i in 0..{BIG_SIZE}
        if *(data + i) != (i % {BIG_PERIOD}) as u8
            return 3
    0

fn run_large(from_memory: bool) -> i32
    match read_file("large.tar")
        Ok(image) => load_big(@image, from_memory)
        Err(_) => 90

pub fn run_large_disk() -> i32
    run_large(false)

pub fn run_large_memory() -> i32
    run_large(true)
"""

LARGE_CLAIMS = {1: "the load succeeds", 2: "the file over 64 MiB is stored, at its full size",
                3: "the file over 64 MiB reads its own bytes", 90: "test setup: read large.tar",
                91: "test setup: kfs_init"}


def _large_tar(path):
    """A TAR holding /usr/bin/small and /usr/bin/big, BIG_SIZE bytes of the
    BIG_PERIOD pattern."""
    pattern = bytes(range(BIG_PERIOD))
    data = (pattern * (BIG_SIZE // BIG_PERIOD + 1))[:BIG_SIZE]
    with tarfile.open(path, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for name in ("./usr", "./usr/bin"):
            info = tarfile.TarInfo(name=name)
            info.type = tarfile.DIRTYPE
            tar.addfile(info)
        small = b"small\n"
        info = tarfile.TarInfo(name="./usr/bin/small")
        info.size = len(small)
        tar.addfile(info, io.BytesIO(small))
        info = tarfile.TarInfo(name=BIG_PATH)
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))


@pytest.mark.integration
@pytest.mark.parametrize("source", ["disk", "memory"])
def test_initramfs_loads_a_file_over_64_mib_whole(program, tmp_path, source):
    _large_tar(tmp_path / "large.tar")
    rc = _run(program, tmp_path, f"large_{source}")
    assert rc == 0, f"large file claim failed ({source}): {LARGE_CLAIMS.get(rc, f'exit {rc}')}"


@pytest.mark.integration
def test_kfs_write_borrowed_adopts_the_callers_bytes(program, tmp_path):
    rc = _run(program, tmp_path, "borrowed")
    assert rc == 0, f"borrowed write claim failed: {KFS_BORROWED_CLAIMS.get(rc, f'exit {rc}')}"

# --- two-phase mount ---------------------------------------------

# kfs_init makes the namespace the initramfs loads into. kfs_mount attaches
# the saved image afterwards, which is what an encrypted volume waits to
# do until BlockKeyInstall has installed the key. The image is an older
# single-subtree one holding a stale /bin/init and the old boot count at its
# root; the mount moves them under /var, must not shadow the initramfs
# binary, and must count and save the boot.
TWO_PHASE = """\
import ritzlib.sys
import ritzlib.span { Span, span_from_ptr }
import serial { StrView }
import drivers.virtio.blk {
    VirtioBlkDevice, virtio_blk_read, virtio_blk_write, virtio_blk_flush,
    blk_stub_set, blk_stub_dev, blk_stub_inject,
}
import fs.storage_claim { FormatConsent }
import fs.kfs {
    kfs_init, kfs_mount, kfs_key_installed, kfs_get, kfs_read, kfs_has_storage,
    kfs_pool_open, kfs_pool_read, kfs_pool_close, StorageMode, OlderSubtree,
}
import goliath.volume { FileHandle }
import fs.route { Tree }
import ritzlib.gvec { Vec }
import fs.initramfs { initramfs_set_boot_image, initramfs_load }
import io { halt_count }
import goliath.hosted { memory_store_new }
import goliath.blob_store { MemoryBlobStore }
import goliath.block_store { BlockDevice, block_store_save, block_store_load }
import ritzlib.result
import goliath.namespace { Namespace, namespace_new, namespace_write, namespace_mkdir }
import goliath.error { ErrorCode }
import fs.g2 { KernelVolume, g2_open }
import fs.block_key { block_key_install }
import fs.crypt_block { CryptDevice }
import fs.crypt_volume { BlockHeaders, volume_attach }
import cryptosec.fde_header { CipherId, Header, KdfId, MasterKey, headers_write }
import syscall.errno { Errno }

var g_store_disk: [25165824]u8
var g_boot_tar: [65536]u8
var g_boot_tar_len: u64 = 0

# The storage image's block callbacks: the virtio stub is the one device.
fn disk_read(ctx: *u8, lba: u64, count: u32, buf: *u8) -> i32
    virtio_blk_read(blk_stub_dev(), lba, count, buf)

fn disk_write(ctx: *u8, lba: u64, count: u32, buf: *u8) -> i32
    virtio_blk_write(blk_stub_dev(), lba, count, buf)

fn disk_flush(ctx: *u8) -> i32
    virtio_blk_flush(blk_stub_dev())

# A goliath image holding a stale /bin/init and boot count 1, as an earlier
# boot's save could leave behind, saved to `dev`.
fn write_image_to(dev: @BlockDevice) -> i32
    let store: MemoryBlobStore = memory_store_new()
    var ns: Namespace = namespace_new(@store)
    var stale: [6]u8 = [115, 116, 97, 108, 101, 33]     # stale!
    var one: [1]u8 = [49]                               # 1
    let stale_bytes: Span<u8> = span_from_ptr<u8>(@stale[0], 6)
    let one_bytes: Span<u8> = span_from_ptr<u8>(@one[0], 1)
    if namespace_mkdir(@ns, "/bin") != ErrorCode.Ok
        return 40
    if namespace_write(@ns, "/bin/init", @stale_bytes) != ErrorCode.Ok
        return 41
    if namespace_write(@ns, "/boots", @one_bytes) != ErrorCode.Ok
        return 42
    if block_store_save(dev, @ns).is_err()
        return 43
    0

# The storage device as the stub serves it, with no cipher.
fn raw_disk() -> BlockDevice
    BlockDevice { dev: 0 as *u8, sectors: 49152, read: disk_read, write: disk_write, flush: disk_flush }

# The image on the plain disk.
fn write_image() -> i32
    let dev: BlockDevice = raw_disk()
    write_image_to(@dev)

# The key the encrypted scenario's volume is under. The kernel checks no
# keyslot, so any 32 bytes stand for the one the unlock client derives.
fn volume_key() -> [32]u8
    [0x6B; 32]

# The image on an encrypted volume: its FDE header in both regions, and the
# image saved through the crypt layer under volume_key().
fn write_encrypted_image() -> i32
    var headers: BlockHeaders = BlockHeaders { dev: raw_disk() }
    let master: MasterKey = MasterKey.from_bytes([0x4D; 32])
    let header: Header = match Header.format([0x55; 16], 512, 48896, CipherId.ChaCha20,
                                             KdfId.Argon2id, @master)
        Ok(h) => h
        Err(_) => return 44
    if headers_write(@&headers, @header).is_err()
        return 44
    var key: [32]u8 = volume_key()
    var crypt: CryptDevice = CryptDevice.unattached()
    let dev: BlockDevice = match volume_attach(@crypt, raw_disk(), @key)
        Ok(attached) => attached
        Err(_) => return 45
    write_image_to(@dev)

fn file_is(ns: *Namespace, path: StrView, want: StrView) -> bool
    var size: u64 = 0
    let data: *u8 = kfs_read(ns, path, @size)
    if data == 0 as *u8 or size != want.len as u64
        return false
    var i: i64 = 0
    while i < want.len
        if *(data + i) != want.get(i)
            return false
        i = i + 1
    true

# The pool file at `path` holds `want` (the kernel serves /var and /home
# from the pool, read on demand).
fn pool_file_is(path: StrView, want: StrView) -> bool
    let h: FileHandle = match kfs_pool_open(path)
        Ok(found) => found
        Err(_) => return false
    var buf: [64]u8
    let n: i64 = kfs_pool_read(Tree.Persist, @h, 0, span_from_ptr<u8>(@buf[0], 64)).unwrap_or(-1)
    let _ = kfs_pool_close(Tree.Persist, h)
    if n != want.len
        return false
    var i: i64 = 0
    while i < n
        if buf[i] != want.get(i)
            return false
        i = i + 1
    true

# The pool on the plain stub disk, opened as the next boot opens it, holds
# `path` = `want`.
fn saved_file_is(path: StrView, want: StrView) -> bool
    saved_file_on(raw_disk(), path, want)

# The pool on `dev`, opened as the next boot opens it, holds `path` =
# `want`.
fn saved_file_on(dev: BlockDevice, path: StrView, want: StrView) -> bool
    match g2_open(@dev, 1)
        Ok(opened) =>
            var again: KernelVolume = opened
            match again.v.read(path)
                Ok(got) =>
                    if got.len() != want.len
                        return false
                    var i: i64 = 0
                    while i < want.len
                        if got.get(i) != want.get(i)
                            return false
                        i = i + 1
                    true
                Err(_) => false
        Err(_) => false

pub fn run_two_phase() -> i32
    let fd: i32 = sys_open(c"initramfs.tar", 0)
    if fd < 0
        return 90
    var len: i64 = 0
    while true
        let n: i64 = sys_read(fd, @g_boot_tar[0] + len, 65536 - len)
        if n <= 0
            break
        len = len + n
    sys_close(fd)
    g_boot_tar_len = len as u64
    if g_boot_tar_len == 0
        return 95

    blk_stub_inject(false)
    blk_stub_set(@g_store_disk[0], 25165824)
    let built: i32 = write_encrypted_image()
    if built != 0
        return built

    initramfs_set_boot_image(@g_boot_tar[0] as u64, g_boot_tar_len)
    # Phase 1: the namespace exists and carries the initramfs, and no image
    # is mounted yet.
    if kfs_init(blk_stub_dev(), FormatConsent.Never, StorageMode.Encrypted, OlderSubtree.Var) != 0
        return 91
    initramfs_load()
    if halt_count() != 0
        return 96
    if not file_is(kfs_get(), "/bin/init", "boot!")
        return 1
    if kfs_has_storage()
        return 2
    # Phase 2 before the key is installed: an encrypted volume refuses.
    if kfs_mount() != Errno.Perm as i32
        return 3
    if not file_is(kfs_get(), "/bin/init", "boot!")
        return 4
    # The key is installed: the install mounts the volume through the crypt
    # layer, the image loads, the boot is counted and saved, and the
    # initramfs binary still wins over the image's stale one.
    var key: [32]u8 = volume_key()
    if block_key_install(@key).is_err()
        return 5
    if kfs_key_installed() != 0
        return 6
    if not kfs_has_storage()
        return 7
    if not file_is(kfs_get(), "/bin/init", "boot!")
        return 8
    if not pool_file_is("/var/boots", "2")
        return 9
    # The save left, under the key, the same pool the next boot would open,
    # and no pool a reader without the key could open.
    let raw: BlockDevice = raw_disk()
    match g2_open(@raw, 1)
        Ok(_) => return 12
        Err(_) => pass
    var crypt: CryptDevice = CryptDevice.unattached()
    let dev: BlockDevice = match volume_attach(@crypt, raw_disk(), @key)
        Ok(attached) => attached
        Err(_) => return 10
    if not saved_file_on(dev, "/var/boots", "2")
        return 11
    0
"""

# A pool from before /home and /var both persisted, booted with the older
# home-mount word that mounted its one subtree at /home: its files move under
# /home, where the user had them, and the boot is counted in a new /var.
# It shares TWO_PHASE's module, and with it the disk and the image builder.
HOME_IMPORT = """
pub fn run_home_import() -> i32
    blk_stub_inject(false)
    blk_stub_set(@g_store_disk[0], 25165824)
    let built: i32 = write_image()
    if built != 0
        return built
    if kfs_init(blk_stub_dev(), FormatConsent.Never, StorageMode.Plain, OlderSubtree.Home) != 0
        return 91
    if kfs_mount() != 0
        return 1
    if not kfs_has_storage()
        return 2
    if not pool_file_is("/home/bin/init", "stale!") or not pool_file_is("/home/boots", "1")
        return 3
    if not pool_file_is("/var/boots", "1")
        return 4
    if not saved_file_is("/home/bin/init", "stale!") or not saved_file_is("/var/boots", "1")
        return 6
    0
"""

# A pool sealed under a machine key: another key leaves it locked with that
# key wiped, its own key mounts it, and a reopen after a failed commit opens
# it with the key still installed.
SEALED = """
import goliath.combined_writes { CombinedWrites }
import goliath.pool { FormatOptions, pool_format_sealed }
import goliath.pool_key { MachineKey }
import ritzlib.gvec { vec_new }
import ritzlib.span { span_from_vec }
import fs.block_key { block_key_installed }
import fs.g2 { KernelDisk }
import fs.kfs { kfs_mount_boot, kfs_reopen_due, kfs_volume_live }

type SealedDisk = CombinedWrites<KernelDisk>

var g_salt: u8 = 0

fn next_salt() -> Option<[16]u8>
    g_salt += 1
    Some([g_salt; 16])

fn write_sealed_pool() -> bool
    let dev: BlockDevice = raw_disk()
    let opts: FormatOptions = FormatOptions { pool_id: [9; 16], time_ns: 1 }
    let key: MachineKey = MachineKey.new(volume_key())
    var one: Vec<SealedDisk> = vec_new<SealedDisk>()
    one.push(CombinedWrites.new(KernelDisk.new(@dev)))
    let set: [SealedDisk] = span_from_vec<SealedDisk>(@one)
    pool_format_sealed<SealedDisk>(set, @opts, @key, [0xF0; 16]).is_ok()

pub fn run_sealed() -> i32
    blk_stub_inject(false)
    blk_stub_set(@g_store_disk[0], 25165824)
    if not write_sealed_pool()
        return 90
    if kfs_init(blk_stub_dev(), FormatConsent.AnyDisk, StorageMode.Sealed, OlderSubtree.Var) != 0
        return 91
    kfs_mount_boot(next_salt)
    if kfs_has_storage() or kfs_mount() != Errno.Perm as i32
        return 1
    let other: [32]u8 = [0x6C; 32]
    if block_key_install(@other).is_err()
        return 92
    if kfs_key_installed() != Errno.Acces as i32
        return 2
    if block_key_installed() or kfs_volume_live() or kfs_has_storage()
        return 3
    let key: [32]u8 = volume_key()
    if block_key_install(@key).is_err()
        return 92
    if kfs_key_installed() != 0
        return 4
    if not kfs_volume_live() or not pool_file_is("/var/boots", "1")
        return 5
    kfs_reopen_due()
    if not pool_file_is("/var/boots", "1")
        return 6
    0
"""

SEALED_CLAIMS = {
    1: "a sealed pool waits for its key",
    2: "another pool's key is Acces",
    3: "after a refused key the pool is locked and the key wiped",
    4: "its own key mounts it, storage-format or not",
    5: "the pool is live and the boot is counted",
    6: "a reopen finds the key still installed",
    90: "test setup: format the sealed pool",
    91: "test setup: kfs_init",
    92: "test setup: install a key",
}

HOME_IMPORT_CLAIMS = {
    1: "the older image mounts",
    2: "the volume is mounted",
    3: "the older image's files are under /home",
    4: "the boot is counted in a new /var",
    6: "the saved pool holds the moved files and the new count",
    40: "test setup: make /bin in the storage image",
    41: "test setup: write the stale binary to the storage image",
    42: "test setup: write the old boot count",
    43: "test setup: save the storage image",
    91: "test setup: kfs_init",
}

TWO_PHASE_CLAIMS = {
    1: "the initramfs binary resolves before the mount",
    2: "no storage is mounted before the key is installed",
    3: "an encrypted volume refuses to mount without its key",
    4: "the initramfs binary still resolves after the refused mount",
    5: "test setup: install the volume key",
    6: "the key install mounts the volume",
    7: "the volume is mounted after the key install",
    8: "the mounted image did not shadow the initramfs binary",
    9: "the mount moved the older image under /var and counted the boot there",
    10: "the saved pool opens through the crypt layer",
    11: "the save holds the counted boot",
    12: "the pool on the disk is ciphertext: it does not open without the key",
    44: "test setup: write the FDE header",
    45: "test setup: attach the crypt layer to write the image",
    90: "test setup: open initramfs.tar",
    91: "test setup: kfs_init",
    40: "test setup: make /bin in the storage image",
    41: "test setup: write the stale binary to the storage image",
    42: "test setup: write the old boot count",
    43: "test setup: save the storage image",
    95: "test setup: read initramfs.tar",
    96: "test setup: the initramfs loads",
}


def _tiny_tar(path):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        info = tarfile.TarInfo(name="./bin")
        info.type = tarfile.DIRTYPE
        tar.addfile(info)
        data = b"boot!"
        info = tarfile.TarInfo(name="./bin/init")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    path.write_bytes(buf.getvalue())


@pytest.mark.integration
def test_kfs_mount_waits_for_the_key_and_never_shadows_the_initramfs(program, tmp_path):
    _tiny_tar(tmp_path / "initramfs.tar")
    rc = _run(program, tmp_path, "two_phase")
    assert rc == 0, f"two-phase mount claim failed: {TWO_PHASE_CLAIMS.get(rc, f'exit {rc}')}"


@pytest.mark.integration
def test_kfs_mount_moves_an_older_home_pool_under_home(program, tmp_path):
    rc = _run(program, tmp_path, "home_import")
    assert rc == 0, f"home import claim failed: {HOME_IMPORT_CLAIMS.get(rc, f'exit {rc}')}"


@pytest.mark.integration
def test_kfs_mounts_a_sealed_pool_with_its_own_key_only(program, tmp_path):
    rc = _run(program, tmp_path, "sealed")
    assert rc == 0, f"sealed pool claim failed: {SEALED_CLAIMS.get(rc, f'exit {rc}')}"
