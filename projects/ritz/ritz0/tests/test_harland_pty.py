"""Harland pseudo-terminals: a pair, two line disciplines, window size
(AGAST #5300, Prism PT1).

tty/pty.ritz is the pure engine, so this compiles it into a host program with
tty/ldisc.ritz and syscall/errno.ritz and drives a pair directly:

  * a write to the master is typed input for the slave, through the slave's
    line discipline; cooked input is edited and echoed, the echo readable
    from the master;
  * raw mode reads each byte at once and echoes nothing;
  * the slave's writes are readable from the master;
  * window size starts at 24x80 and can be set and read back;
  * a closed master gives the slave EOF, a write to the slave without a
    master is EIO, and the pair is freed when both ends are;
  * two pairs keep separate state.

The kernel test is pipes' sibling: projects/harland/tier1/src/pty_test.ritz spawns
rzsh on a slave and reads its prompt and command output from the master.
"""

import os
import subprocess
from pathlib import Path

import pytest

from ritz0_inproc import run_ritz0

RITZ0_DIR = Path(__file__).resolve().parents[1]
RITZ_ROOT = RITZ0_DIR.parent
PROJECTS = RITZ_ROOT.parent
KERNEL_SRC = PROJECTS / "harland" / "kernel" / "src"
LDISC = KERNEL_SRC / "tty" / "ldisc.ritz"
PTY = KERNEL_SRC / "tty" / "pty.ritz"
ERRNO = KERNEL_SRC / "syscall" / "errno.ritz"
# Each compiled as a module of its own, at its place in the tree.
MODULES = ["syscall/errno.ritz", "tty/ldisc.ritz", "tty/pty.ritz", "sync/spin.ritz", "io.ritz",
           "arch/x86_64/cpu_map.ritz", "mm/user.ritz"]

# The kernel heap, as a bump pool: pty.ritz takes a pair's memory from it.
HEAP_STUB = """\
var pool: [4194304]u8
var used: u64 = 0

pub fn kalloc(size: u64) -> *u8
    let at: u64 = used
    used = used + ((size + 15) & 0xFFFFFFFFFFFFFFF0)
    if used > 4194304
        return 0 as *u8
    @pool[at]

pub fn kfree(ptr: *u8) -> i32
    0
"""

PROGRAM = """\
import ritzlib.result { Result }
import ritzlib.span { Span, span_from_ptr, span_from_strview }
import ritzlib.strview { StrView }
import syscall.errno { Errno }
import sync.spin { spin_held_count }
import tty.ldisc { TTY_FLAGS_DEFAULT }
import tty.pty { PtyEnd, PtyFg, PtySide, PtyWinsize, pty_create, pty_master, pty_slave,
    pty_hold, pty_release, pty_master_write, pty_master_read, pty_slave_read,
    pty_slave_write, pty_readable, pty_writable, pty_get_flags, pty_set_flags,
    pty_set_fg, pty_fg, pty_take_intr, pty_irqsave, PTY_HOLD_BYTES,
    pty_winsize, pty_set_winsize, pty_count, PTY_MAX,
    PTY_ROWS_DEFAULT, PTY_COLS_DEFAULT }

var rbuf: [512]u8
var g_paste: [2000]u8

pub fn cpu_index() -> i32
    0

fn out(s: StrView) -> Span<u8>
    span_from_strview(s)

# Read the master into rbuf; n, or -1 for an error.
fn read_master(pty: i32, max: i64) -> i64
    var n: i64 = -1
    match pty_master_read(pty, span_from_ptr<u8>(@rbuf[0], max))
        Ok(k) => n = k
        Err(_) => n = -1
    n

fn read_slave(pty: i32, max: i64) -> i64
    var n: i64 = -1
    match pty_slave_read(pty, span_from_ptr<u8>(@rbuf[0], max))
        Ok(k) => n = k
        Err(_) => n = -1
    n

fn write_master(pty: i32, s: StrView) -> bool
    match pty_master_write(pty, out(s))
        Ok(_) => true
        Err(_) => false

fn write_slave(pty: i32, s: StrView) -> i64
    var n: i64 = -1
    match pty_slave_write(pty, out(s))
        Ok(k) => n = k
        Err(_) => n = -1
    n

fn read_is(n: i64, s: StrView) -> bool
    if n != s.len
        return false
    var i: i64 = 0
    while i < n
        if rbuf[i] != s.get(i)
            return false
        i = i + 1
    true

fn flags(pty: i32) -> u32
    match pty_get_flags(pty)
        Some(f) => f
        None => 4294967295

fn pair() -> i32
    match pty_create()
        Ok(p) => p
        Err(_) => -1

fn main() -> i32
    # Ring 3: the pairs' locks leave IF alone.
    pty_irqsave(false)
    # A fresh pair: cooked and echoing, 24x80.
    let a: i32 = pair()
    if a < 0
        return 1
    if flags(a) != TTY_FLAGS_DEFAULT
        return 2
    match pty_winsize(a)
        Some(ws) =>
            if ws.rows != PTY_ROWS_DEFAULT or ws.cols != PTY_COLS_DEFAULT
                return 3
        None => return 3
    # Cooked input through the slave's line discipline: a line is completed
    # as NL, and its echo (CR NL at the end) comes back out of the master.
    if not write_master(a, "hi\\r")
        return 4
    if not read_is(read_slave(a, 512), "hi\\n")
        return 5
    if not read_is(read_master(a, 512), "hi\\r\\n")
        return 6
    # The slave's own writes are readable from the master.
    if write_slave(a, "out") != 3
        return 7
    if not read_is(read_master(a, 512), "out")
        return 8
    # Raw: each byte at once, no echo. The slave sees "ab"; the master has
    # nothing to read.
    pty_set_flags(a, 0)
    if flags(a) != 0
        return 9
    if not write_master(a, "ab")
        return 10
    if not read_is(read_slave(a, 512), "ab")
        return 11
    if read_master(a, 512) != -1
        return 12
    # Window size: set and read back.
    pty_set_winsize(a, PtyWinsize { rows: 40, cols: 132 })
    match pty_winsize(a)
        Some(ws) =>
            if ws.rows != 40 or ws.cols != 132
                return 13
        None => return 13
    # A second pair keeps its own flags and lines.
    let b: i32 = pair()
    if b < 0 or b == a
        return 14
    if flags(b) != TTY_FLAGS_DEFAULT or pty_count() != 2
        return 15
    if not write_master(b, "yo\\r")
        return 16
    if read_slave(b, 512) != 3
        return 17
    if flags(a) != 0
        return 18
    # A closed master gives the slave EOF, and a slave write is EIO.
    pty_release(pty_master(a))
    if read_slave(a, 512) != 0
        return 19
    if write_slave(a, "x") != -1
        return 20
    # With the last slave fd gone the pair is freed; the count follows.
    pty_release(pty_slave(a))
    if pty_count() != 1
        return 21
    # b still works: hold/release counts fds, and a spawn's inherited fd is a
    # hold.
    pty_hold(pty_slave(b))
    pty_release(pty_slave(b))
    pty_set_flags(b, 0)
    if not write_master(b, "z") or read_slave(b, 512) != 1 or rbuf[0] != 122
        return 22
    pty_release(pty_master(b))
    pty_release(pty_slave(b))
    if pty_count() != 0
        return 23
    # Ctrl-C under ISIG is not input: it raises the pair's interrupt for the
    # foreground tty_setfg named, and echoes ^C.
    let c: i32 = pair()
    if c < 0
        return 24
    match pty_fg(c)
        Some(_) => return 25
        None => pass
    pty_set_fg(c, 42, true)
    match pty_fg(c)
        Some(fg) =>
            if fg.pid != 42 or not fg.root_in
                return 26
        None => return 26
    if pty_take_intr(c)
        return 27
    if not write_master(c, "\\x03")
        return 28
    if not pty_take_intr(c)
        return 29
    if pty_take_intr(c)
        return 30
    if not read_is(read_master(c, 512), "^C\\r\\n")
        return 31
    if read_slave(c, 512) != -1
        return 32
    # ISIG off: the byte is ordinary input and raises nothing.
    pty_set_flags(c, 0)
    if not write_master(c, "\\x03") or pty_take_intr(c)
        return 33
    if read_slave(c, 512) != 1 or rbuf[0] != 3
        return 34
    pty_release(pty_master(c))
    pty_release(pty_slave(c))
    if pty_count() != 0
        return 35
    # A desktop holds PTY_MAX pairs: a terminal per window plus tools that
    # make their own. Fill every slot, refuse one more, then free them all.
    var ids: [PTY_MAX]i32 = [0; PTY_MAX]
    for n in 0..PTY_MAX
        let p: i32 = pair()
        if p < 0
            return 36
        ids[n] = p
    if pty_count() != PTY_MAX
        return 37
    match pty_create()
        Ok(_) => return 38
        Err(e) =>
            if e != Errno.NFile
                return 38
    for m in 0..PTY_MAX
        pty_release(pty_master(ids[m]))
        pty_release(pty_slave(ids[m]))
    if pty_count() != 0
        return 39
    # A paste goes in a bounded piece at a time, and none is lost.
    let d: i32 = pair()
    pty_set_flags(d, 0)
    for k in 0..2000
        g_paste[k] = (k % 251) as u8
    let paste: Span<u8> = @g_paste
    match pty_master_write(d, paste)
        Ok(n) =>
            if n != PTY_HOLD_BYTES
                return 40
        Err(_) => return 40
    match pty_master_write(d, paste.from(PTY_HOLD_BYTES))
        Ok(n) =>
            if n != 2000 - PTY_HOLD_BYTES
                return 41
        Err(_) => return 41
    var seen: i64 = 0
    while seen < 2000
        let n: i64 = read_slave(d, 512)
        if n <= 0
            return 42
        for j in 0..n
            if rbuf[j] != ((seen + j) % 251) as u8
                return 42
        seen += n
    # Every path out of the module let its lock go.
    if spin_held_count(0) != 0
        return 43
    0
"""

CLAIMS = {
    1: "a new pair",
    2: "cooked and echoing by default",
    3: "a new pty is 24x80",
    4: "a master write is typed input",
    5: "the slave reads a completed line as NL",
    6: "the line's echo is readable from the master",
    7: "the slave's writes reach the master",
    8: "... in order and whole",
    9: "raw mode is settable",
    10: "a raw master write is input",
    11: "raw: each byte readable at once",
    12: "raw: nothing echoed",
    13: "window size set and read back",
    14: "a second pair",
    15: "pairs keep separate flags",
    16: "each pair takes its own input",
    17: "... into its own slave",
    18: "... without changing the other's flags",
    19: "a closed master gives the slave EOF",
    20: "a write to the slave without a master is EIO",
    21: "the pair is freed when both ends are",
    22: "holds are counted per end",
    23: "closing the last ends frees every pair",
    24: "a third pair",
    25: "a new pty names no foreground",
    26: "tty_setfg names the foreground",
    27: "nothing raised yet",
    28: "a master write of Ctrl-C is taken",
    29: "ISIG raises the pair's interrupt",
    30: "take_intr clears it",
    31: "Ctrl-C echoes ^C",
    32: "Ctrl-C is not input",
    33: "ISIG off takes Ctrl-C as input",
    34: "... the byte itself",
    35: "the third pair is freed",
    36: "PTY_MAX pairs can be created",
    37: "the count reaches PTY_MAX",
    38: "one more pair is refused with NFile",
    39: "freeing every pair empties the table",
    40: "one master write takes PTY_HOLD_BYTES",
    41: "the next takes the rest",
    42: "the slave reads the whole paste in order",
    43: "no path keeps the pair's lock",
}


@pytest.mark.integration
def test_pty_pair(tmp_path):
    tree = tmp_path / "tree"
    for rel in MODULES:
        (tree / rel).parent.mkdir(parents=True, exist_ok=True)
        (tree / rel).write_text((KERNEL_SRC / rel).read_text())
    (tree / "mm").mkdir(exist_ok=True)
    (tree / "mm" / "heap.ritz").write_text(HEAP_STUB)
    (tree / "boot_abi").mkdir()
    (tree / "boot_abi" / "portio.ritz").write_text((PROJECTS / "harland/boot_abi/src/portio.ritz").read_text())
    (tmp_path / "t.ritz").write_text(PROGRAM)
    env = dict(os.environ, RITZ_PATH=f"{tree}:{RITZ_ROOT}:{tmp_path}")
    # Span.copy_from's memmove is ritzlib/str.ritz's, and the tests' StrView
    # helpers need span/strview, as the pipes host test links them.
    units = [(tmp_path / "t.ritz", "t", ())] + [
        (tree / rel, Path(rel).stem, ("--no-runtime",)) for rel in MODULES] + [
        (tree / "mm" / "heap.ritz", "heap", ("--no-runtime",)),
        (tree / "boot_abi" / "portio.ritz", "portio", ("--no-runtime",))] + [
        (RITZ_ROOT / "ritzlib" / name, name[:-5], ("--no-runtime",))
        for name in ("str.ritz", "span.ritz", "ascii.ritz", "strview.ritz")]
    objs = []
    for src, name, extra in units:
        ll = tmp_path / f"{name}.ll"
        proc = run_ritz0([str(src), "-o", str(ll), *extra], cwd=tmp_path, env=env, timeout=300)
        assert proc.returncode == 0 and ll.exists(), f"ritz0 rejected {name}:\n{proc.stdout}{proc.stderr}"
        objs.append(str(ll))
    exe = tmp_path / "t"
    link = subprocess.run(["clang", "--target=x86_64-unknown-linux-gnu", *objs, "-o", str(exe),
                           "-nostdlib", "-no-pie"], capture_output=True, text=True)
    assert link.returncode == 0, link.stderr[-3000:]
    rc = subprocess.run([str(exe)], capture_output=True, timeout=60).returncode
    assert rc == 0, f"exit {rc}: {CLAIMS.get(rc, 'crash')}"


def test_pty_is_the_only_pty_state():
    """The console's line discipline and each pty's are separate instances
    (#5300): the console's input side (tty/rx.ritz) owns one, tty/pty.ritz
    owns one per pair, and no ldisc globals remain."""
    ldisc = LDISC.read_text()
    assert "var g_ldisc_flags" not in ldisc, "the line discipline has no globals"
    assert "pub struct Ldisc" in ldisc
    rx = (KERNEL_SRC / "tty" / "rx.ritz").read_text()
    assert "ldisc: Ldisc" in rx and "var g_rx: ConsoleRx" in rx
    pty = PTY.read_text()
    assert "ld: Ldisc" in pty, "a pty owns its own line discipline"


# --- the kernel wiring (source pins) ---------------------------------------

import re

RUNTIME = KERNEL_SRC / "syscall" / "runtime"
FILE = RUNTIME / "file.ritz"
POLL = RUNTIME / "poll.ritz"
ENTRY = RUNTIME / "entry.ritz"
NUMBERS = RITZ_ROOT / "ritzlib" / "harland" / "abi.ritz"
PROC = RUNTIME / "process.ritz"
FS_SYSCALL = KERNEL_SRC / "fs" / "syscall.ritz"
SYS = RITZ_ROOT / "ritzlib" / "sys.ritz"


def _code(path):
    return "\n".join(line.split("#", 1)[0].rstrip() for line in path.read_text().splitlines())


PROCESS = KERNEL_SRC / "syscall" / "runtime" / "process.ritz"


def _fn(path, name):
    m = re.search(rf"^(?:pub )?fn {name}\(.*?(?=^\S)", _code(path) + "\nEND", re.S | re.M)
    assert m, f"fn {name} not found in {path}"
    return m.group(0)


def test_pty_syscalls_numbered_and_registered():
    nums = NUMBERS.read_text()
    assert re.search(r"^\s*PtyOpen = 0x604\b", nums, re.M)
    assert re.search(r"^\s*TtyGetwinsize = 0x605\b", nums, re.M)
    assert re.search(r"^\s*TtySetwinsize = 0x606\b", nums, re.M)
    entry = ENTRY.read_text()
    assert re.search(r"Syscall\.PtyOpen,\s*sys_pty_open_handler", entry)
    assert re.search(r"Syscall\.TtyGetwinsize,\s*sys_tty_getwinsize_handler", entry)
    assert re.search(r"Syscall\.TtySetwinsize,\s*sys_tty_setwinsize_handler", entry)
    sys = SYS.read_text()
    assert re.search(r"const SYS_PTY_OPEN: i64 = 0x604\b", sys)
    assert re.search(r"const SYS_TTY_GETWINSIZE: i64 = 0x605\b", sys)
    assert re.search(r"const SYS_TTY_SETWINSIZE: i64 = 0x606\b", sys)


def test_pty_syscalls_run_on_the_callers_cpu():
    # Decided per call (syscall/callsite.ritz): PtyOpen is local while the
    # table has room for its two fds, the calls that take an fd on a pty end.
    local = set(re.findall(r"syscall_mark_local\(Syscall\.(\w+)\)", ENTRY.read_text()))
    assert "fs_pair_is_local()" in _fn(KERNEL_SRC / "syscall" / "callsite.ritz", "call_runs_local")
    reach = {"PtyOpen", "TtyGetwinsize", "TtySetwinsize", "TtyGetattr", "TtySetattr", "TtySetfg", "Read", "Write", "Close"}
    assert not (local & reach), local & reach
    assert "Poll" in local
    # An exit and a spawn are local, and move themselves to the BSP when a pty
    # end is in it: fs_ends_here lets only the console and the null device by.
    fs = KERNEL_SRC / "fs" / "syscall.ritz"
    ends = _fn(fs, "fs_ends_here")
    assert "p.fds.kind(fd).is_none() or fs_kind_is(p, fd, FdKind.Stdio)" in ends
    assert "if not own and not fs_is_null(p, fd)\n            return false" in ends
    assert "fs_ends_here()" in _fn(PROCESS, "exits_alone")
    assert re.search(r"if [^\n]*fs_is_pty\(p, src\)[^\n]*\n            return false", _fn(fs, "fs_gives_stdio_here"))
    assert "Some(map) => fs_gives_stdio_here(map)" in _fn(PROCESS, "plan_builds_anywhere")


def test_read_write_close_route_pty_fds_before_the_console():
    for name, call in (("sys_read_handler", "pty_read_wait("), ("sys_write_handler", "pty_write_wait(")):
        body = _fn(FILE, name)
        assert call in body, f"{name} never reaches a pty"
        console = "tty_console_read(" if name == "sys_read_handler" else "console_write("
        assert body.index(call) < body.index(console), name
    assert "fs_pty_end(" in _fn(FILE, "sys_close_handler")
    assert "is_pty_fd(" in _fn(FILE, "tty_fd_ok")


def test_tty_attrs_and_winsize_name_the_fd_terminal():
    get = _fn(FILE, "sys_tty_getattr_handler")
    assert "fs_pty_get_flags(" in get and "tty_console_get_flags()" in get
    setattr = _fn(FILE, "sys_tty_setattr_handler")
    assert "fs_pty_set_flags(" in setattr and "tty_console_set_flags(" in setattr
    win = _fn(FILE, "sys_tty_getwinsize_handler")
    assert "fs_pty_winsize(" in win
    assert "resize_pty(" in _fn(FILE, "sys_tty_setwinsize_handler")
    # a new size is set on the pty and wakes its window's waits
    resize = _fn(FILE, "resize_pty")
    assert resize.index("fs_pty_set_winsize(") < resize.index("pty_changed(")


def test_poll_reports_and_waits_on_pty_ends():
    body = _fn(POLL, "poll_revents")
    assert "fs_pty_end(" in body and "pty_revents(" in body
    # fd 0 that is a pty slave is not the console
    assert body.index("fs_pty_end(") < body.index("fd == 0")
    # a poll watches the ptys it lists, and no other
    assert "fd_pty_bit(" in _fn(POLL, "poll_ptys")


def test_spawn_hands_the_child_pty_ends():
    assert "fs_is_pty(" in _fn(FS_SYSCALL, "fs_stdio_source_ok")
    body = _fn(FS_SYSCALL, "fs_give_stdio_one")
    assert "pty_hold(" in body and "fs_bind_pty(" in body
    # the child's exit releases them
    assert "fs_close_pty(" in _fn(FS_SYSCALL, "fs_process_end")


def test_console_line_discipline_is_cooked_at_boot():
    """A zeroed Ldisc is raw; boot must reset the console's before the
    receive interrupt is enabled."""
    main = (KERNEL_SRC / "main.ritz").read_text()
    assert "tty_console_init()" in _fn(KERNEL_SRC / "main.ritz", "init_ipc_and_capabilities")
    console = KERNEL_SRC / "tty" / "console.ritz"
    assert "held.ldisc().reset()" in _fn(console, "tty_console_init")
    assert "var g_rx: ConsoleRx" in (KERNEL_SRC / "tty" / "rx.ritz").read_text()


def test_pty_ctrl_c_reaches_its_foreground():
    """A write to the master that raises the slave's Ctrl-C delivers it to
    the pair's foreground: tty_setfg names it, and the syscall layer marks
    it to exit, because the terminal's owner is not the process that exits."""
    handler = _fn(FILE, "sys_tty_setfg_handler")
    assert "fs_pty_set_fg(" in handler, "a pty end keeps its own foreground"
    setfg = _fn(FS_SYSCALL, "fs_pty_set_fg")
    assert "pty_set_fg(" in setfg
    for mode in ("TTY_FG_NONE", "TTY_FG_CHILDREN", "TTY_FG_PID"):
        assert mode in setfg, mode
    # the foreground is marked on the BSP
    deliver = _fn(RUNTIME / "pty.ritz", "pty_deliver_intr")
    assert deliver.index("sched_forward()") < deliver.index("proc_mark_exit_fg(") < deliver.index("sched_return_home()")
    assert "pty_deliver_intr(" in _fn(RUNTIME / "pty.ritz", "pty_write_wait")


def test_the_pty_table_is_sized_for_a_desktop():
    """Prism M0 (#5552): a desktop opens a terminal per window plus tools
    that make their own pairs. The one constant sizes the table and the
    allocator that scans it."""
    pty = PTY.read_text()
    assert re.search(r"^pub const PTY_MAX: i32 = 64$", pty, re.M)
    assert re.search(r"^var g_ptys: \[PTY_MAX\]\*Pty$", pty, re.M), \
        "one Pty per pair, allocated on open, indexed by the number pty_create returns"
    create = _fn(PTY, "pty_create")
    assert "in 0..PTY_MAX" in create and "Err(Errno.NFile)" in create


def test_a_parked_pty_call_loses_no_wake():
    # Announce, look again, then sleep: the other end may be on another CPU.
    runtime = RUNTIME / "pty.ritz"
    park = _fn(runtime, "pty_park")
    steps = [park.index(s) for s in ("proc_block(BLOCK_PTY", "pty_ready(", "proc_unblock_current()", "sched_block()")]
    assert steps == sorted(steps)
    changed = _fn(runtime, "ptys_changed")
    assert changed.index("fence()") < changed.index("proc_wake_tagged(")
    for name, move in (("pty_read_wait", "PtyMove.Read"), ("pty_write_wait", "PtyMove.Write")):
        assert f"pty_park(end, {move})" in _fn(runtime, name), name
