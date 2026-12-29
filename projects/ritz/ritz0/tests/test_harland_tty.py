"""Harland's serial console is a terminal: blocking read(0), a line
discipline, tcgetattr/tcsetattr and Ctrl-C (AGAST #4254).

read(0) used to poll COM1 and return 0 when nothing had arrived, so the shell
spun on it with sys_yield; the tty attribute calls were stubs; Ctrl-C was just a
byte. Now:

  * tty/ldisc.ritz is the line discipline: TTY_ECHO / TTY_ICANON / TTY_ISIG,
    canonical line editing (rubout, CR -> NL, Ctrl-D) and Ctrl-C. It is pure
    Ritz, so the behaviour test compiles it into a host program and types at
    it; the exit code names the failed claim.
  * tty/console.ritz feeds it COM1's bytes from the IRQ 4 handler, and
    read(0) sleeps (sti; hlt) until the line discipline has something.
  * Ctrl-C kills the foreground process (the running Proc, never init) with
    status 130: from the IRQ when it interrupted ring 3, else at the end of
    the syscall it interrupted, or in the read it wakes.
  * sys_tty_getattr / sys_tty_setattr are syscalls 18 and 19; the shell
    turns echo, canonical mode and ISIG off while it edits a line and restores
    them while a command runs, so Ctrl-C reaches the command and not the shell
    (projects/ritz/tools has the shell-side check).

The runtime check is the scripted serial session boot test (backspace in a
cooked `cat`, Ctrl-C during a long-running program).
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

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

RITZ0_DIR = Path(__file__).resolve().parents[1]
RITZ_ROOT = RITZ0_DIR.parent
PROJECTS = RITZ_ROOT.parent
KERNEL_SRC = PROJECTS / "harland" / "kernel" / "src"
LDISC = KERNEL_SRC / "tty" / "ldisc.ritz"
CONSOLE = KERNEL_SRC / "tty" / "console.ritz"
RX = KERNEL_SRC / "tty" / "rx.ritz"
FILE_RT = KERNEL_SRC / "syscall" / "runtime" / "file.ritz"
EXCEPTIONS = KERNEL_SRC / "arch" / "x86_64" / "exceptions.ritz"
ENTRY = KERNEL_SRC / "syscall" / "runtime" / "entry.ritz"
NUMBERS = RITZ_ROOT / "ritzlib" / "harland" / "abi.ritz"
SYS = RITZ_ROOT / "ritzlib" / "sys.ritz"
TERMSESSION = RITZ_ROOT / "ritzlib" / "termsession.ritz"

# The kernel is built by ritz0 only, so one compiler row (TESTING.md, "What a
# ritz0 pytest case costs").

PROGRAM = """\
import tty.ldisc

# Two terminals' line disciplines: the console's and a second, to prove they
# share no state (#5300).
var ld: Ldisc
var ld2: Ldisc

var rbuf: [512]u8
var ebuf: [512]u8

fn type_str(s: *u8) -> i32
    var p: *u8 = s
    var raised: i32 = 0
    while *p != 0
        raised = raised + ld.input(*p)
        p = p + 1
    raised

# The bytes a read of up to max returns equal s (exactly).
fn read_is(max: i64, s: *u8) -> bool
    let n: i64 = ld.read(@rbuf[0], max)
    var i: i64 = 0
    while *(s + i) != 0
        if i >= n or rbuf[i] != *(s + i)
            return false
        i = i + 1
    i == n

# StrView forms of type_str / read_is: the length comes from the view, no NUL
# (S-TEXT-1). New checks use these; the *u8 forms above predate them.
fn type_view(s: StrView) -> i32
    var raised: i32 = 0
    var i: i64 = 0
    while i < s.len
        raised = raised + ld.input(*(s.ptr + i))
        i = i + 1
    raised

fn read_is_view(max: i64, s: StrView) -> bool
    let n: i64 = ld.read(@rbuf[0], max)
    if n != s.len
        return false
    var i: i64 = 0
    while i < n
        if rbuf[i] != *(s.ptr + i)
            return false
        i = i + 1
    true

fn echo_is(s: *u8) -> bool
    let n: i64 = ld.take_echo(@ebuf[0], 512)
    var i: i64 = 0
    while *(s + i) != 0
        if i >= n or ebuf[i] != *(s + i)
            return false
        i = i + 1
    i == n

fn main() -> i32
    ld.reset()
    if ld.get_flags() != (TTY_ECHO | TTY_ICANON | TTY_ISIG)
        return 1
    # Canonical: nothing readable until the line ends; CR ends it as NL.
    type_str(c"ab")
    if ld.readable()
        return 2
    type_str(c"\\r")
    if not ld.readable() or not read_is(100, c"ab\\n")
        return 3
    if ld.readable()
        return 4
    # Echo: the bytes, then CR NL for the line end.
    if not echo_is(c"ab\\r\\n")
        return 5
    # Rubout: DEL and BS each erase one byte, echoed as BS SP BS.
    type_str(c"abX\\x7fc\\r")
    if not read_is(100, c"abc\\n")
        return 6
    if not echo_is(c"abX\\x08 \\x08c\\r\\n")
        return 7
    type_str(c"x\\x08\\x08\\x08y\\n")
    if not read_is(100, c"y\\n")
        return 8
    if not echo_is(c"x\\x08 \\x08y\\r\\n")
        return 9
    # Ctrl-C (ISIG): no input, the line is dropped, ^C echoed, interrupt up.
    if type_str(c"sleep\\x03") != 1
        return 10
    if ld.readable() or not ld.intr_pending()
        return 11
    if not echo_is(c"sleep^C\\r\\n")
        return 12
    if not ld.take_intr() or ld.take_intr()
        return 13
    type_str(c"ok\\r")
    if not read_is(100, c"ok\\n")
        return 14
    echo_is(c"")
    # A canonical read returns one line at a time.
    type_str(c"one\\rtwo\\r")
    if not read_is(100, c"one\\n") or not read_is(100, c"two\\n")
        return 15
    # ... and no more than asked for.
    type_str(c"abcdef\\r")
    if not read_is(4, c"abcd") or not read_is(100, c"ef\\n")
        return 16
    # Ctrl-D: on an empty line read returns 0 once; else it ends the line.
    type_str(c"\\x04")
    if not ld.readable() or ld.read(@rbuf[0], 100) != 0 or ld.readable()
        return 17
    type_str(c"hi\\x04")
    if not read_is(100, c"hi")
        return 18
    echo_is(c"")
    # A long line keeps 255 bytes and its NL.
    var i: i32 = 0
    while i < 300
        ld.input(120)
        i = i + 1
    ld.input(13)
    if ld.read(@rbuf[0], 512) != 256 or rbuf[254] != 120 or rbuf[255] != 10
        return 19
    ld.take_echo(@ebuf[0], 512)
    # No ECHO: nothing echoed, editing still works.
    ld.set_flags(TTY_ICANON | TTY_ISIG)
    type_str(c"ab\\x7fc\\r")
    if not read_is(100, c"ac\\n") or not echo_is(c"")
        return 20
    # Raw (the shell's line editor): every byte readable at once, Ctrl-C, DEL and
    # CR are data, nothing echoed, no interrupt.
    ld.set_flags(0)
    if ld.get_flags() != 0
        return 21
    if type_str(c"a\\x03\\x7f\\r") != 0 or ld.intr_pending()
        return 22
    if not read_is(2, c"a\\x03") or not read_is(100, c"\\x7f\\r") or not echo_is(c"")
        return 23
    # Raw with ECHO echoes the byte as it is.
    ld.set_flags(TTY_ECHO)
    type_str(c"q")
    if not echo_is(c"q") or not read_is(100, c"q")
        return 24
    # Leaving canonical mode makes a half-edited line readable.
    ld.set_flags(TTY_FLAGS_DEFAULT)
    type_str(c"half")
    ld.set_flags(0)
    if not read_is(100, c"half")
        return 25
    # Turning ISIG off drops an undelivered interrupt; unknown bits dropped.
    ld.set_flags(TTY_FLAGS_DEFAULT)
    type_str(c"\\x03")
    ld.set_flags(TTY_ECHO | TTY_ICANON)
    if ld.intr_pending()
        return 26
    ld.set_flags(0xFFFF)
    if ld.get_flags() != TTY_FLAGS_ALL
        return 27
    # A small echo take leaves the rest queued.
    echo_is(c"")
    type_str(c"wxyz")
    if ld.take_echo(@ebuf[0], 2) != 2 or ebuf[1] != 120 or not echo_is(c"yz")
        return 28
    # The raw queue holds a 16 KiB paste (#4831) with nobody reading ...
    ld.reset()
    ld.set_flags(0)
    i = 0
    while i < 16384
        ld.input((97 + i % 26) as u8)
        i = i + 1
    if ld.overruns() != 0
        return 29
    # ... and each byte past it is dropped and counted, not lost silently.
    ld.input(33)
    ld.input(33)
    if ld.overruns() != 2
        return 30
    var total: i64 = 0
    var in_order: bool = true
    var n: i64 = ld.read(@rbuf[0], 512)
    while n > 0
        var j: i64 = 0
        while j < n
            if rbuf[j] != (97 + (total + j) % 26) as u8
                in_order = false
            j = j + 1
        total = total + n
        n = ld.read(@rbuf[0], 512)
    if total != 16384 or not in_order
        return 31
    # Room again: input is taken, and the count stays (it only grows).
    ld.input(120)
    if not read_is_view(100, "x") or ld.overruns() != 2
        return 32
    # A completed canonical line that does not fit is counted the same.
    i = 0
    while i < 16380
        ld.input(120)
        i = i + 1
    ld.set_flags(TTY_ICANON)
    type_view("abcdef\\r")
    if ld.overruns() != 5
        return 33
    ld.reset()
    if ld.overruns() != 0 or ld.readable()
        return 34
    # Two instances do not share input, echo or flags (#5300).
    ld2.reset()
    ld.set_flags(0)
    ld2.set_flags(0)
    ld.input(97)
    ld2.input(98)
    if not ld.readable() or not ld2.readable()
        return 35
    if ld.read(@rbuf[0], 10) != 1 or rbuf[0] != 97
        return 36
    if ld.readable()
        return 37
    if ld2.read(@rbuf[0], 10) != 1 or rbuf[0] != 98
        return 38
    ld2.set_flags(TTY_ECHO)
    if ld.get_flags() != 0 or ld2.get_flags() != TTY_ECHO
        return 39
    # The input owner. A discipline is attached from reset, so a key that
    # arrives before anyone reads is kept for the first reader (init's).
    ld.reset()
    ld.set_flags(0)
    if not ld.is_attached()
        return 40
    ld.input(97)
    if not read_is_view(100, "a")
        return 41
    # Prism's sequence: keys typed during the splash, then the session claims
    # the terminal at the login (flush) and finds the password field empty.
    type_view("password\\r")
    ld.flush()
    if ld.readable() or ld.intr_pending() or ld.take_echo(@ebuf[0], 512) != 0
        return 42
    ld.input(120)
    if not read_is_view(100, "x")
        return 43
    # Detached, nothing a device sends is kept.
    ld.set_attached(false)
    if ld.is_attached()
        return 44
    type_view("password\\r")
    if ld.readable() or ld.intr_pending() or ld.take_echo(@ebuf[0], 512) != 0
        return 45
    # Detaching drops unread input, so it cannot leak to the next owner.
    ld.set_attached(true)
    type_view("leak")
    ld.set_attached(false)
    ld.set_attached(true)
    if ld.readable()
        return 46
    # A second attach is a no-op: typed-ahead input survives it.
    ld.input(121)
    ld.set_attached(true)
    if not read_is_view(100, "y")
        return 47
    # A fresh discipline (a pty's) is attached from creation.
    ld2.reset()
    if not ld2.is_attached()
        return 48
    0
"""

CLAIMS = {1: "cooked by default", 2: "canonical: no partial line readable",
          3: "CR completes a line, read as NL", 4: "a line is read once",
          5: "echo: bytes, CR NL at the end", 6: "DEL rubs out", 7: "rubout echoes BS SP BS",
          8: "BS rubs out, not past the line start", 9: "rubout on an empty line echoes nothing",
          10: "Ctrl-C raises an interrupt", 11: "Ctrl-C drops the line and is pending",
          12: "Ctrl-C echoes ^C", 13: "take_intr clears it", 14: "input works after Ctrl-C",
          15: "a canonical read returns one line", 16: "a short read keeps the rest",
          17: "Ctrl-D on an empty line: one read of 0", 18: "Ctrl-D ends a partial line",
          19: "a long line keeps 255 bytes and its NL", 20: "no ECHO: edit without echo",
          21: "flags 0 is raw", 22: "raw: Ctrl-C is data, no interrupt",
          23: "raw: bytes readable at once, no echo", 24: "raw + ECHO echoes",
          25: "leaving canonical flushes the line", 26: "ISIG off drops the interrupt",
          27: "unknown flag bits dropped", 28: "a short echo take keeps the rest",
          29: "the raw queue holds a 16 KiB paste", 30: "bytes past the queue are counted",
          31: "the queued paste reads back whole, in order",
          32: "input is taken again once read; the count stays",
          33: "a canonical line that does not fit is counted",
          34: "reset clears the queue and the count",
          35: "two instances buffer separately",
          36: "the first instance reads its own byte",
          37: "... and does not see the second's",
          38: "the second instance reads its own byte",
          39: "two instances keep separate flags",
          40: "a discipline is attached from reset",
          41: "a key sent before anyone reads is kept for the first reader",
          42: "flush drops keys typed before a session claims the terminal",
          43: "keys typed after the flush arrive",
          44: "a terminal can be detached",
          45: "keys typed while detached are dropped, not buffered",
          46: "detaching drops unread input",
          47: "a second attach is a no-op and keeps typed-ahead keys",
          48: "a fresh discipline (a pty's) is attached"}


@pytest.mark.integration
def test_line_discipline(tmp_path):
    tree = tmp_path / "tree" / "tty"
    tree.mkdir(parents=True)
    (tree / "ldisc.ritz").write_text(LDISC.read_text())
    (tmp_path / "t.ritz").write_text(PROGRAM)
    env = dict(os.environ, RITZ_PATH=f"{tmp_path / 'tree'}:{RITZ_ROOT}:{tmp_path}")
    objs = []
    for src, name, extra in [(tmp_path / "t.ritz", "t", ()),
                             (tree / "ldisc.ritz", "ldisc", ("--no-runtime",))]:
        ll = tmp_path / f"{name}.ll"
        proc = run_ritz0([str(src), "-o", str(ll), *extra], cwd=tmp_path, env=env, timeout=300)
        assert proc.returncode == 0 and ll.exists(), f"ritz0 rejected {name}:\n{proc.stdout}{proc.stderr}"
        objs.append(str(ll))
    exe = tmp_path / "t"
    link = subprocess.run(["clang", "--target=x86_64-unknown-linux-gnu", *objs, "-o", str(exe), "-nostdlib", "-no-pie"],
                          capture_output=True, text=True)
    assert link.returncode == 0, link.stderr[-3000:]
    rc = subprocess.run([str(exe)], capture_output=True, timeout=60).returncode
    assert rc == 0, f"exit {rc}: {CLAIMS.get(rc, 'crash')}"


# --- source level: the kernel goes through it ------------------------------

def _code(path):
    return "\n".join(line.split("#", 1)[0].rstrip() for line in path.read_text().splitlines())


def _body(code, name):
    m = re.search(rf"^(?:pub )?fn {name}(?:<[^>]*>)?\(.*?(?=^\S)", code + "\nEND", re.S | re.M)
    assert m, f"fn {name} not found"
    return m.group(0)


def _method(code, name):
    m = re.search(rf"^    (?:pub )?fn {name}\(.*?(?=^    \S|^\S)", code + "\nEND", re.S | re.M)
    assert m, f"method {name} not found"
    return m.group(0)


def test_ldisc_is_pure():
    assert "import" not in _code(LDISC), "the host test compiles ldisc.ritz alone"


def test_read_zero_sleeps_on_the_console():
    read = _body(_code(FILE_RT), "sys_read_handler")
    assert "tty_console_read" in read
    assert "serial_poll" not in read and "serial_buf_read_many" not in read
    loop = _body(_code(CONSOLE), "tty_console_read")
    # sleeps in the scheduler until COM1's interrupt wakes it: other
    # processes run meanwhile, or the CPU halts; no busy loop
    assert "proc_block(BLOCK_TTY, 0)" in loop and "sched_block()" in loop, \
        "read(0) sleeps until an interrupt, no busy loop"
    assert "yield" not in loop and "cpu_pause" not in loop
    # COM1's interrupt, and every keyboard, wake it through the one console
    # input entry.
    assert "rx_pull(" in _body(_code(CONSOLE), "tty_console_irq")
    assert "held.input(" in _body(_code(RX), "rx_drain")
    assert "held.input(" in _body(_code(CONSOLE), "tty_console_input")
    entry = _method(_code(RX), "input")
    assert "proc_wake(BLOCK_TTY)" in entry, "console input wakes the reader"


def test_a_reader_blocks_before_it_lets_the_console_go():
    """Input is fed under the console's lock (tty/rx.ritz) on whichever CPU
    took it. A reader that found nothing announces its block while it still
    holds the lock, so input fed by another CPU after the check finds it
    BLOCKED and wakes it; the lock is let go before the scheduler runs."""
    for name, block in (("tty_console_read", "proc_block(BLOCK_TTY, 0)"),
                        ("tty_console_wait", "proc_block(BLOCK_WAIT, 0)")):
        body = _body(_code(CONSOLE), name)
        at = body.index(block)
        after = body[at:]
        assert "held.release()" in after and "sched_block()" in after, name
        assert after.index("held.release()") < after.index("sched_block()"), \
            f"{name}: the lock goes after the block is announced, before the switch"
        before = body[:at]
        hold = max(before.rfind("rx_hold()"), before.rfind("hold_drained()"))
        assert hold >= 0, f"{name}: the block is announced under the console's lock"
        lines = [ln.strip() for ln in before[hold:].splitlines() if ln.strip()]
        for i, ln in enumerate(lines):
            if ln.startswith("held.release(") or ln.startswith("return take_into("):
                assert i + 1 < len(lines) and lines[i + 1].split()[0] in ("break", "return") \
                    or ln.startswith("return"), \
                    f"{name}: only a path that leaves lets the lock go before the block"


def test_irq4_feeds_the_line_discipline_and_delivers_ctrl_c():
    irq = _body(_code(EXCEPTIONS), "irq_serve")
    assert "tty_console_irq(" in irq
    assert "serial_poll" not in irq
    pull = _body(_code(RX), "rx_drain")
    assert "held.input(" in pull
    assert "g_rx.ldisc.input(" in _method(_code(RX), "input")
    kill = _body(_code(CONSOLE), "kill_foreground")
    assert "process_kill_current(TTY_INTR_STATUS)" in kill
    assert kill.index("held.release()") < kill.index("process_kill_current("), \
        "the console's lock is let go before the kill, which never returns"
    assert re.search(r"TTY_INTR_STATUS: i32 = 130\b", _code(LDISC))
    due = _method(_code(RX), "intr_due")
    assert "tty_fg_is_current()" in due, "only the foreground; init never (tty/fg.ritz)"


def test_syscall_exit_delivers_a_pending_ctrl_c():
    handler = _body(_code(ENTRY), "syscall_handler")
    assert "tty_console_check_intr()" in handler


# --- input attachment ------------------------------------------------------
#
# The console is the one event source: COM1's IRQ 4, the PS/2 keyboard's
# IRQ 1 and the xHCI HID keyboard all call tty_console_input. That source
# delivers bytes only while a session is attached. The console is attached
# to init from boot, so a key sent before init reads it is kept (the tier-1
# boot's injected key); a raw-mode session (Prism, after the splash) claims
# it, which flushes what was typed before, so a splash key cannot reach the
# login. The behaviour is in the line discipline; this test holds the kernel
# wiring.

I8042 = KERNEL_SRC / "drivers" / "i8042" / "kbd.ritz"
HID_KBD = KERNEL_SRC / "drivers" / "usb" / "hid_boot.ritz"


def test_console_input_is_attached_to_a_session():
    ldisc = _code(LDISC)
    inp = re.search(r"^    pub fn input\(.*?(?=^    (?:pub )?fn )", ldisc + "\nEND", re.S | re.M)
    assert inp and "if not self.attached" in inp.group(0), \
        "a detached terminal drops its input"
    init = _body(_code(CONSOLE), "tty_console_init")
    assert "set_attached" not in init, \
        "the console is attached from boot: a key sent before init reads it is init's"
    attach = _body(_code(CONSOLE), "tty_console_attach")
    assert "tty_restore_set_attach" in attach, "attachment is saved for its owner's death"
    assert "ld.flush()" in attach, "a session claiming the console starts clean"
    assert "g_attach_writers.forget(pid)" in _body(_code(RESTORE), "tty_restore_exit")
    # Every device path goes through the console's one input source.
    assert "held.input(" in _body(_code(RX), "rx_drain"), "COM1"
    assert "tty_console_input(" in _body(_code(I8042), "i8042_irq"), "PS/2"
    assert "tty_console_input(" in _body(_code(HID_KBD), "deliver"), "xHCI HID"
    # Entering raw mode claims the input; Prism enters it after the splash.
    # resume() does not, so typed-ahead input survives a child's turn.
    ts = _code(TERMSESSION)
    assert "attach_input(fd)?" in _body(ts, "term_state_raw"), \
        "term_state_raw / term_enter_raw claim the terminal's input"
    harland_attach = ts.split('[[target_os = "harland"]]\nfn attach_input', 1)[1]
    assert "sys_tty_attach" in harland_attach.split("\n\n", 1)[0], "on Harland, by tty_attach"
    harland_raw = ts.split('[[target_os = "harland"]]\nfn attrs_set_raw', 1)[1]
    assert "attach" not in harland_raw.split("\n\n", 1)[0], \
        "resume() re-enters raw mode without flushing typed-ahead input"
    # The syscall exists in the one ABI and is dispatched.
    assert re.search(r"TtyAttach = 0x607\b", _code(NUMBERS))
    assert "syscall_register(Syscall.TtyAttach, sys_tty_attach_handler)" in _code(ENTRY)
    sys = _code(SYS)
    assert re.search(r"SYS_TTY_ATTACH: i64 = 0x607\b", sys)
    assert "SYS_TTY_ATTACH" in _body(sys, "sys_tty_attach")
    handler = _body(_code(FILE_RT), "sys_tty_attach_handler")
    assert "tty_console_attach(" in handler


VIRTIO_INPUT = KERNEL_SRC / "drivers" / "virtio" / "input.ritz"
INPUT_RT = KERNEL_SRC / "syscall" / "runtime" / "input.ritz"


def test_input_events_are_attached_with_the_console():
    """The virtio keyboard's event records (input_read, what Prism polls when
    the machine has an input device) belong to the console too: read while
    detached, they are drained and none is handed out; an attach or detach
    drains what the device holds, so a splash key never reaches the login.
    The console is attached from boot, so an event before init reads it is
    kept."""
    drain = _body(_code(VIRTIO_INPUT), "virtio_input_discard")
    assert "poll_devices()" in drain and "ring_init()" in drain, \
        "the drain takes what the device holds, then empties the ring"
    rt = _code(INPUT_RT)
    for name in ("sys_input_read_impl", "sys_input_poll_impl"):
        body = _body(rt, name)
        assert "tty_console_attached()" in body, f"{name} asks whether a session owns input"
        assert "virtio_input_discard()" in body, f"{name} drops events while detached"
        assert "pointer_discard()" in body, f"{name} drops the USB mouse's records too"
    assert "held.ldisc().is_attached()" in _body(_code(CONSOLE), "tty_console_attached")
    attach = _body(_code(CONSOLE), "tty_console_attach")
    assert "virtio_input_discard()" in attach, "a change of owner drains the device"
    assert "pointer_discard()" in attach, "and the USB mouse's queued records"


def test_tty_syscalls_numbered_and_registered():
    nums = _code(NUMBERS)
    assert re.search(r"TtyGetattr = 0x602\b", nums) and re.search(r"TtySetattr = 0x603\b", nums)
    entry = _code(ENTRY)
    assert "syscall_register(Syscall.TtyGetattr, sys_tty_getattr_handler)" in entry
    assert "syscall_register(Syscall.TtySetattr, sys_tty_setattr_handler)" in entry
    sys = _code(SYS)
    assert re.search(r"SYS_TTY_GETATTR: i64 = 0x602\b", sys) and re.search(r"SYS_TTY_SETATTR: i64 = 0x603\b", sys)
    get = _body(sys, "sys_tty_getattr")
    assert "SYS_TTY_GETATTR" in get, "no stub: a real syscall"
    assert "SYS_TTY_SETATTR" in _body(sys, "sys_tty_setattr")
    # The bytes the line discipline dropped (its queue full) are a
    # counter that tty_getattr reports in TtyAttrs' second word, and
    # termsession's KeyReader turns into take_overruns().
    get = _body(_code(FILE_RT), "sys_tty_getattr_handler")
    assert "uptr_check_write(rsi as *u8, 8)" in get, "TtyAttrs is 8 bytes: flags, overruns"
    assert "tty_console_overruns()" in get
    assert "held.ldisc().overruns()" in _body(_code(CONSOLE), "tty_console_overruns")
    attrs = re.search(r"pub struct TtyAttrs\n((?:    .*\n)+)", sys + "\n").group(1)
    assert re.findall(r"^    (\w+): u32", attrs, re.M) == ["flags", "overruns"]
    ts = _code(TERMSESSION)
    assert "take_overruns" in ts and "overruns_seen" in ts
    harland = ts.split('[[target_os = "harland"]]\nfn tty_overruns')[1].split("[[target_os")[0]
    assert "sys_tty_getattr" in harland and ".overruns" in harland


# --- the console's foreground ---------------------------------------
#
# rzsh turns ISIG back on (tty_setattr) a few syscalls before it spawns the
# command. A Ctrl-C typed in between would be delivered at the end of
# rzsh's own syscall, when the running process is rzsh: it would be killed.
# So the console has a foreground (tty/fg.ritz) that the shell sets, as
# tcsetpgrp does: TTY_FG_CHILDREN hands the console to the caller's
# descendants (spawn is blocking, so the shell can't name the child's pid
# ahead), TTY_FG_PID to a pid and its descendants, TTY_FG_NONE back to
# the "running process". A Ctrl-C for a process outside the
# foreground is dropped, as for init.

FG = KERNEL_SRC / "tty" / "fg.ritz"
PROC_TABLE = KERNEL_SRC / "proc" / "table.ritz"
PROC_JOB = KERNEL_SRC / "proc" / "job.ritz"
RUNCLOCK = KERNEL_SRC / "proc" / "runclock.ritz"
TSC_CALC = KERNEL_SRC / "arch" / "x86_64" / "tsc_calc.ritz"
ERRNO = KERNEL_SRC / "syscall" / "errno.ritz"

FG_PROGRAM = """\
import ritzlib.result { Result }
import syscall.errno { Errno }
import proc.table
import tty.fg

# tty_fg_set's answers (Result<(), Errno>).
fn ok(r: Result<(), Errno>) -> bool
    match r
        Ok(_) => true
        Err(_) => false

fn inval(r: Result<(), Errno>) -> bool
    match r
        Ok(_) => false
        Err(e) => e == Errno.Inval

# What spawn and the scheduler do (#3629): a new child runs; an exiting
# process hands the CPU back to its parent's slot.
fn spawn() -> i32
    let slot: i32 = proc_new_child()
    proc_start(slot)
    proc_set_current(slot)
    slot

fn exit_to(code: i64, parent: i32)
    proc_exit_current(code)
    proc_set_current(parent)

fn main() -> i32
    proc_table_reset()
    tty_fg_reset()
    if tty_fg_is_current()
        return 1
    proc_enter_init(4096)
    let init: i32 = proc_current_slot()
    if tty_fg_is_current()
        return 2
    # rzsh, pid 2. Nothing set: the running process (#4254).
    let rzsh: i32 = spawn()
    if not tty_fg_is_current()
        return 3
    # rzsh hands the console to its children: from here on a Ctrl-C while
    # rzsh runs (tty_setattr .. spawn) is not rzsh's.
    if not ok(tty_fg_set(TTY_FG_CHILDREN, 0)) or tty_fg_is_current()
        return 4
    # the command, pid 3, and what it spawns, pid 4
    let cmd: i32 = spawn()
    if not tty_fg_is_current()
        return 5
    spawn()
    if not tty_fg_is_current()
        return 6
    exit_to(0, cmd)
    exit_to(130, rzsh)
    if proc_current_pid() != 2 or tty_fg_is_current()
        return 7
    # A pid: that process and its descendants, not its parent.
    let five: i32 = spawn()
    if proc_current_pid() != 5 or not ok(tty_fg_set(TTY_FG_PID, 5)) or not tty_fg_is_current()
        return 8
    spawn()
    if not tty_fg_is_current()
        return 9
    # A named foreground's Ctrl-C marks each of its processes, wherever
    # they run: pid 5 and its child.
    if not tty_fg_named() or tty_fg_mark_exit(130) != 2
        return 16
    exit_to(0, five)
    exit_to(0, rzsh)
    if tty_fg_is_current()
        return 10
    # A pid that is not running matches nothing.
    if not ok(tty_fg_set(TTY_FG_PID, 99)) or tty_fg_is_current()
        return 11
    # TTY_FG_NONE: the running process again; anything else is EINVAL.
    if not ok(tty_fg_set(TTY_FG_NONE, 0)) or not tty_fg_is_current()
        return 12
    # No foreground named: nothing to mark.
    if tty_fg_named() or tty_fg_mark_exit(130) != 0
        return 17
    if not inval(tty_fg_set(3, 0)) or not inval(tty_fg_set(TTY_FG_PID, 0))
        return 13
    if not tty_fg_is_current()
        return 13
    # init is never the foreground, not even by its pid.
    exit_to(0, init)
    if proc_current_pid() != 1 or not ok(tty_fg_set(TTY_FG_PID, 1)) or tty_fg_is_current()
        return 14
    if not ok(tty_fg_set(TTY_FG_CHILDREN, 0)) or tty_fg_is_current()
        return 15
    0
"""

FG_CLAIMS = {1: "nothing running: no foreground", 2: "init alone: no foreground",
             3: "unset: the running process is the foreground",
             4: "TTY_FG_CHILDREN: the shell itself is not the foreground (the window)",
             5: "TTY_FG_CHILDREN: the shell's child is", 6: "... and its child",
             7: "back in the shell: still not the foreground",
             8: "a pid: that process is", 9: "a pid: its child is",
             10: "a pid: its parent is not", 11: "a dead pid matches nothing",
             12: "TTY_FG_NONE: the running process again", 13: "a bad mode or pid 0 is EINVAL, and changes nothing",
             14: "init is never the foreground by pid", 15: "init is never the foreground",
             16: "a named foreground's Ctrl-C marks each of its processes",
             17: "with no foreground named, a Ctrl-C marks nothing"}


@pytest.mark.integration
def test_foreground_group(tmp_path):
    tree = tmp_path / "tree"
    for src, rel in [(ERRNO, "syscall/errno.ritz"), (RUNCLOCK, "proc/runclock.ritz"),
                     (TSC_CALC, "arch/x86_64/tsc_calc.ritz"),
                     (PROC_JOB, "proc/job.ritz"), (PROC_TABLE, "proc/table.ritz"),
                     (LDISC, "tty/ldisc.ritz"), (FG, "tty/fg.ritz")]:
        (tree / rel).parent.mkdir(parents=True, exist_ok=True)
        (tree / rel).write_text(src.read_text())
    (tmp_path / "t.ritz").write_text(FG_PROGRAM + CPU_HOOKS)
    env = dict(os.environ, RITZ_PATH=f"{tree}:{RITZ_ROOT}:{tmp_path}")
    objs = []
    for src, name, extra in [(tmp_path / "t.ritz", "t", ()),
                             (tree / "syscall/errno.ritz", "errno", ("--no-runtime",)),
                             (tree / "proc/runclock.ritz", "runclock", ("--no-runtime",)),
                             (tree / "arch/x86_64/tsc_calc.ritz", "tsc_calc", ("--no-runtime",)),
                             (tree / "proc/job.ritz", "job", ("--no-runtime",)),
                             (tree / "proc/table.ritz", "table", ("--no-runtime",)),
                             (tree / "tty/ldisc.ritz", "ldisc", ("--no-runtime",)),
                             (tree / "tty/fg.ritz", "fg", ("--no-runtime",))]:
        ll = tmp_path / f"{name}.ll"
        proc = run_ritz0([str(src), "-o", str(ll), *extra], cwd=tmp_path, env=env, timeout=300)
        assert proc.returncode == 0 and ll.exists(), f"ritz0 rejected {name}:\n{proc.stdout}{proc.stderr}"
        objs.append(str(ll))
    exe = tmp_path / "t"
    link = subprocess.run(["clang", "--target=x86_64-unknown-linux-gnu", *objs, "-o", str(exe), "-nostdlib", "-no-pie"],
                          capture_output=True, text=True)
    assert link.returncode == 0, link.stderr[-3000:]
    rc = subprocess.run([str(exe)], capture_output=True, timeout=60).returncode
    assert rc == 0, f"exit {rc}: {FG_CLAIMS.get(rc, 'crash')}"


def test_ctrl_c_goes_only_to_the_foreground():
    due = _method(_code(RX), "intr_due")
    assert "tty_fg_is_current()" in due, "the console asks tty/fg.ritz whose Ctrl-C it is"
    assert "g_rx.ldisc.take_intr()" in due, "a Ctrl-C outside the foreground is dropped"
    assert "proc." not in _code(FG).replace("import proc.table", ""), \
        "fg.ritz keeps pids, not Proc pointers (#3629 rewrites the table)"


def test_tty_setfg_syscall():
    assert re.search(r"TtySetfg = 0x601\b", _code(NUMBERS))
    assert "syscall_register(Syscall.TtySetfg, sys_tty_setfg_handler)" in _code(ENTRY)
    handler = _body(_code(FILE_RT), "sys_tty_setfg_handler")
    assert "tty_fd_ok(" in handler and "tty_console_set_fg(" in handler
    sys = _code(SYS)
    assert re.search(r"SYS_TTY_SETFG: i64 = 0x601\b", sys)
    assert "SYS_TTY_SETFG" in _body(sys, "sys_tty_setfg")
    for code in (sys, _code(LDISC)):
        for name, n in (("NONE", 0), ("CHILDREN", 1), ("PID", 2)):
            assert re.search(rf"TTY_FG_{name}: u64 = {n}\b", code), name


# A process killed by Ctrl-C (TTY_ISIG), a fault or PROC_REAP
# never runs the code that puts the console back, so an editor killed in raw
# mode would leave the shell a raw console, and a program that named
# itself the foreground would leave it on a dead pid. tty/restore.ritz saves, per
# setting, the value each writer replaced, newest on top; sys_exit_impl
# (every exit path) hands the dying pid to tty_restore_exit, which puts back
# what it replaced if its write is the last, and passes its saved value up
# if someone wrote after it. One host program walks set-then-exit,
# set-then-reap, nested setters and a setter that restored itself.

RESTORE = KERNEL_SRC / "tty" / "restore.ritz"
PROCESS_RT = KERNEL_SRC / "syscall" / "runtime" / "process.ritz"

RESTORE_PROGRAM = """\
import ritzlib.result { Result }
import syscall.errno { Errno }
import proc.table
import tty.ldisc
import tty.fg
import tty.restore

var ld: Ldisc

# tty_fg_set's answers (Result<(), Errno>).
fn ok(r: Result<(), Errno>) -> bool
    match r
        Ok(_) => true
        Err(_) => false

fn inval(r: Result<(), Errno>) -> bool
    match r
        Ok(_) => false
        Err(e) => e == Errno.Inval

fn spawn() -> i32
    let slot: i32 = proc_new_child()
    proc_start(slot)
    proc_set_current(slot)
    slot

# sys_exit_impl's order: the console first, then the table; the CPU goes
# back to the parent's slot.
fn exit_to(code: i64, parent: i32)
    tty_restore_exit(proc_current_pid())
    proc_exit_current(code)
    proc_set_current(parent)

fn fg_is(pid: u64, root_in: bool) -> bool
    tty_fg_get().same(TtyFg { pid: pid, root_in: root_in })

fn main() -> i32
    proc_table_reset()
    ld.reset()
    tty_fg_reset()
    tty_restore_reset()
    proc_enter_init(4096)
    let init: i32 = proc_current_slot()
    let rzsh: i32 = spawn()
    # rzsh edits a line raw, then restores the cooked console itself before
    # a command: its record goes (the setter restored itself).
    tty_restore_set_attrs(@&ld, 0)
    if ld.get_flags() != 0 or tty_restore_depth() != 1
        return 1
    tty_restore_set_attrs(@&ld, TTY_FLAGS_DEFAULT)
    if ld.get_flags() != TTY_FLAGS_DEFAULT or tty_restore_depth() != 0
        return 2
    if not ok(tty_restore_set_fg(TTY_FG_CHILDREN, 0)) or not fg_is(2, false)
        return 3

    # Set then exit (a Ctrl-C's kill): the editor, pid 3, goes raw and names
    # itself the foreground; its death gives rzsh back the cooked console and
    # rzsh's own foreground.
    let ed: i32 = spawn()
    tty_restore_set_attrs(@&ld, 0)
    if not ok(tty_restore_set_fg(TTY_FG_PID, 3)) or not fg_is(3, true)
        return 4
    exit_to(130, rzsh)
    if ld.get_flags() != TTY_FLAGS_DEFAULT
        return 5
    if not fg_is(2, false)
        return 6

    # A refused tty_setfg saves nothing.
    spawn()
    if not inval(tty_restore_set_fg(9, 0)) or tty_restore_depth() != 1
        return 7

    # Set then reap: pid 4 goes raw; the kernel marks it PROC_REAP and its
    # next return to user exits through sys_exit_impl like any exit.
    tty_restore_set_attrs(@&ld, TTY_ECHO)
    match proc_mark_exit(4)
        Ok(_) => pass
        Err(_) => return 8
    if proc_reap_current() != 1
        return 8
    exit_to(137, rzsh)
    if ld.get_flags() != TTY_FLAGS_DEFAULT or tty_restore_depth() != 1
        return 9

    # Nested setters unwind LIFO: pid 5 sets echo only, its child pid 6 goes
    # raw; 6's death gives back echo only, then 5's the cooked console.
    let outer: i32 = spawn()
    tty_restore_set_attrs(@&ld, TTY_ECHO)
    spawn()
    tty_restore_set_attrs(@&ld, 0)
    exit_to(130, outer)
    if ld.get_flags() != TTY_ECHO
        return 10
    exit_to(130, rzsh)
    if ld.get_flags() != TTY_FLAGS_DEFAULT or tty_restore_depth() != 1
        return 11

    # Out of order: pid 7 sets echo only, pid 8 (its child) goes raw, and 7
    # dies first. 8's write stands; 8's death goes back to before 7.
    let seven: i32 = spawn()
    tty_restore_set_attrs(@&ld, TTY_ECHO)
    let eight: i32 = spawn()
    tty_restore_set_attrs(@&ld, 0)
    proc_set_current(seven)
    exit_to(130, eight)
    if ld.get_flags() != 0
        return 12
    exit_to(130, rzsh)
    if ld.get_flags() != TTY_FLAGS_DEFAULT or tty_restore_depth() != 1
        return 13

    # A setter that restored itself is not restored again: pid 9 goes raw
    # and back, then rzsh goes raw (for its line editor); 9's death leaves
    # rzsh's raw console alone.
    let nine: i32 = spawn()
    tty_restore_set_attrs(@&ld, 0)
    tty_restore_set_attrs(@&ld, TTY_FLAGS_DEFAULT)
    if tty_restore_depth() != 1
        return 14
    proc_set_current(rzsh)
    tty_restore_set_attrs(@&ld, 0)
    proc_set_current(nine)
    exit_to(0, rzsh)
    if ld.get_flags() != 0
        return 15

    # A write that changes nothing saves nothing, and its writer's death
    # changes nothing.
    spawn()
    let depth: i32 = tty_restore_depth()
    tty_restore_set_attrs(@&ld, 0)
    if tty_restore_depth() != depth
        return 16
    exit_to(0, rzsh)
    if ld.get_flags() != 0 or not fg_is(2, false)
        return 17
    # The input attachment is saved like the others: after a detach, a
    # session's attach is recorded, and its death hands the terminal back
    # unattached so a later key is dropped.
    ld.set_attached(false)
    if ld.is_attached()
        return 18
    let base: i32 = tty_restore_depth()
    tty_restore_set_attach(@&ld, true)
    if not ld.is_attached() or tty_restore_depth() != base + 1
        return 19
    # A second attach changes nothing and holds no record.
    tty_restore_set_attach(@&ld, true)
    if tty_restore_depth() != base + 1
        return 20
    exit_to(0, init)
    if ld.is_attached()
        return 21
    ld.input(120)
    if ld.readable()
        return 22
    0
"""

RESTORE_CLAIMS = {1: "a write saves the value it replaced",
                  2: "a setter that writes back what it replaced drops its record",
                  3: "tty_restore_set_fg sets the foreground",
                  4: "the editor names itself the foreground",
                  5: "set then exit: the attrs come back",
                  6: "set then exit: the foreground goes back to the parent's",
                  7: "a refused tty_setfg saves nothing",
                  8: "PROC_REAP marks the process", 9: "set then reap: the attrs come back",
                  10: "nested: the inner setter's death restores the outer's attrs",
                  11: "nested: the outer setter's death restores the shell's",
                  12: "out of order: a later writer's attrs stand",
                  13: "out of order: the last death goes back to before both",
                  14: "a setter that restored itself holds no record",
                  15: "no double restore over a later writer",
                  16: "a write that changes nothing saves nothing",
                  17: "... and its writer's death changes nothing",
                  18: "a terminal can start detached",
                  19: "attaching is saved for the owner's death",
                  20: "a second attach holds no record",
                  21: "the owner's death detaches the console",
                  22: "input after the owner died is dropped"}


@pytest.mark.integration
def test_console_restored_when_its_setter_dies(tmp_path):
    files = [(ERRNO, "syscall/errno.ritz"), (RUNCLOCK, "proc/runclock.ritz"),
             (TSC_CALC, "arch/x86_64/tsc_calc.ritz"),
             (PROC_JOB, "proc/job.ritz"), (PROC_TABLE, "proc/table.ritz"),
             (LDISC, "tty/ldisc.ritz"), (FG, "tty/fg.ritz"), (RESTORE, "tty/restore.ritz")]
    tree = tmp_path / "tree"
    for src, rel in files:
        (tree / rel).parent.mkdir(parents=True, exist_ok=True)
        (tree / rel).write_text(src.read_text())
    (tmp_path / "t.ritz").write_text(RESTORE_PROGRAM + CPU_HOOKS)
    env = dict(os.environ, RITZ_PATH=f"{tree}:{RITZ_ROOT}:{tmp_path}")
    objs = []
    units = [(tmp_path / "t.ritz", "t", ())] + [(tree / rel, Path(rel).stem, ("--no-runtime",))
                                               for _, rel in files]
    for src, name, extra in units:
        ll = tmp_path / f"{name}.ll"
        proc = run_ritz0([str(src), "-o", str(ll), *extra], cwd=tmp_path, env=env, timeout=300)
        assert proc.returncode == 0 and ll.exists(), f"ritz0 rejected {name}:\n{proc.stdout}{proc.stderr}"
        objs.append(str(ll))
    exe = tmp_path / "t"
    link = subprocess.run(["clang", "--target=x86_64-unknown-linux-gnu", *objs, "-o", str(exe), "-nostdlib", "-no-pie"],
                          capture_output=True, text=True)
    assert link.returncode == 0, link.stderr[-3000:]
    rc = subprocess.run([str(exe)], capture_output=True, timeout=60).returncode
    assert rc == 0, f"exit {rc}: {RESTORE_CLAIMS.get(rc, 'crash')}"


def test_every_exit_path_restores_the_console():
    """The host program calls tty_restore_exit itself; the kernel's one call
    is the console's tty_console_exit, under its lock, from sys_exit_impl,
    which exit, a Ctrl-C's kill and PROC_REAP all reach, and the tty
    syscalls write through tty/restore.ritz, never past it."""
    process = _code(PROCESS_RT)
    exit_body = _body(process, "sys_exit_impl")
    assert "tty_console_exit(me.pid)" in exit_body
    assert exit_body.index("tty_console_exit(") < exit_body.index("proc_exit_current("), \
        "restored before the parent can run"
    on_exit = _body(_code(CONSOLE), "tty_console_exit")
    assert on_exit.index("rx_hold()") < on_exit.index("tty_restore_exit(pid)") < on_exit.index("held.release()"), \
        "the restore runs under the console's lock"
    assert "exit_on_own_stack(status)" in _body(process, "process_kill_current")
    assert "sys_exit_impl(status)" in _body(process, "process_fault_exit")
    assert "sys_exit_impl(proc_reap_status_current())" in _body(process, "process_reap_exit")
    console = _code(CONSOLE)
    assert "tty_restore_set_attrs(held.ldisc(), flags)" in _body(console, "tty_console_set_flags")
    assert "tty_restore_set_fg(mode, pid)" in _body(console, "tty_console_set_fg")
    rx = _code(RX)
    assert ".set_flags(" not in console + rx and "tty_fg_set" not in console + rx, \
        "every console write is saved for its writer's death"
