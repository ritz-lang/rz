"""A console line written at once reaches the serial wire whole (AGAST #5053, #5054).

Since #4877 netd runs on its own CPU, so two processes print to the console
at the same time. The MSI-X boot's udp-recv check failed on

    from 10.0.2fg=17
    rzsh> .2:47640: 10 bytes: datagram-2

a background udp-recv's line split by the foreground's `fg=17`, because the
line went out in seven writes (an interpolated print wrote each piece on
its own). #5053 built each line whole in a ritzlib.fmt.line LineBuf; #5054
made the print builtins themselves buffer their pieces and write once, so
those call sites went back to plain print. The two halves are pinned here:
the source below, and the builtin's lowering (one write in its IR) and
hosted pipe behaviour (a line is whole or absent) at the end of the test.
tools/test_msix_boot.sh is the kernel's runtime check:

* an interpolated print is one write: harland/nettools' tools
  (net_tool.ritz print_received, print_ping_reply, print_ping_timeout,
  print_ping_summary, fail) and every line netd prints are plain `print` /
  `eprint`, no LineBuf (#5054 supersedes #5053's LineBuf hand-assembly,
  which #5087's ping code had picked up);
* the kernel's console write puts a write the TX ring can hold on in one
  take of klog_lock, once the ring has room for all of it
  (klog.ritz klog_serial_write_all), so another CPU's write can't land
  inside it.
"""

import os
import re
import select
import subprocess
import time
from pathlib import Path

import pytest

from ritz0_inproc import run_ritz0
from test_ritz1_builtin_struct_shadow import RITZ1_BIN, RITZ_ROOT, RITZ_START

# It compiles and runs programs under all three compilers below,
# so the module is integration.
pytestmark = [
    pytest.mark.integration,
    pytest.mark.usefixtures("ritz1_bin", "ritz1"),
]

RITZ0_DIR = Path(__file__).resolve().parents[1]
PROJECTS = RITZ0_DIR.parents[1]
KERNEL_SRC = PROJECTS / "harland" / "kernel" / "src"
NETTOOLS = PROJECTS / "harland" / "nettools" / "src"

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]
RITZ1_SELFHOSTED = RITZ_ROOT / "ritz1" / "build" / "ritz1"

# No arithmetic and no ritzlib import: a self-contained program whose only
# write is the interpolated print's (no overflow trap, no platform hook write
# in the path under test, no Display impl in scope).
PROGRAM = """\
pub fn main() -> i32
    let a: i64 = 21
    let b: i32 = -7
    let t: bool = true
    let s: *u8 = c"cs"
    print("a={a} b={b} t={t} s={s}\\n")
    return 0
"""

# Many lines through a pipe too small to hold them all, with a short spin so
# the reader interleaves. No imports and no arithmetic on the printed values,
# so the print is the only syscall in the program's write path.
RUNTIME_PROGRAM = """\
pub fn main() -> i32
    var i: i64 = 0
    while i < 8000
        print("chunk={i} tail\\n")
        var spin: i64 = 0
        while spin < 2000
            spin = spin + 1
        i = i + 1
    return 0
"""
RUNTIME_LINES = 8000


def _fn_body(path: Path, name: str) -> str:
    """The body of `fn name` in `path`: its indented lines after the head."""
    text = path.read_text()
    m = re.search(rf"^(pub )?fn {name}\(.*\n((?:[ \t]+.*\n|\n)*)", text, re.M)
    assert m, f"{path.name} has no fn {name}"
    return m.group(2)


def _ir_fn_body(ir: str, name: str) -> str:
    """The body of `define ... @name(...)` in `ir` (brace-counted)."""
    m = re.search(rf'^define [^\n]*@"?{name}"?\(.*$', ir, re.M)
    assert m, f"no definition of @{name}"
    line = m.group(0)
    # The signature's closing paren is the last ')' on the define line; the
    # body brace is the first '{' after it (ritz0 puts it on the next line,
    # ritz1 at the line's end; the signature's own `{i64, ...}` type braces
    # come before the paren).
    after_sig = m.start() + line.rfind(")")
    start = ir.find("{", after_sig)
    assert start != -1, f"@{name} has no body brace"
    depth = 0
    for i in range(start, len(ir)):
        if ir[i] == "{":
            depth += 1
        elif ir[i] == "}":
            depth -= 1
            if depth == 0:
                return ir[start:i + 1]
    raise AssertionError(f"@{name} body never closes")


def _compile_ll(compiler: str, tmp_path: Path, program: str, name: str) -> str:
    """Compile `program` with `compiler`; return its LLVM IR text."""
    src = tmp_path / f"{name}_{compiler}.ritz"
    src.write_text(program)
    ll = tmp_path / f"{name}_{compiler}.ll"
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    if compiler == "ritz0":
        proc = run_ritz0([str(src), "-o", str(ll)], cwd=tmp_path, env=env, timeout=300)
    else:
        binary = RITZ1_BIN if compiler == "ritz1_bootstrap" else RITZ1_SELFHOSTED
        proc = subprocess.run(
            [str(binary), str(src), "-o", str(ll)],
            cwd=tmp_path, env=env, capture_output=True, text=True, timeout=300,
        )
    assert proc.returncode == 0 and ll.exists(), (
        f"{compiler} failed to compile {name}:\n"
        f"{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}"
    )
    return ll.read_text()


def _compile_exe(compiler: str, tmp_path: Path) -> Path:
    """Compile RUNTIME_PROGRAM with `compiler` and link it executable."""
    src = tmp_path / f"runtime_{compiler}.ritz"
    src.write_text(RUNTIME_PROGRAM)
    ll = tmp_path / f"runtime_{compiler}.ll"
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    if compiler == "ritz0":
        proc = run_ritz0([str(src), "-o", str(ll)], cwd=tmp_path, env=env, timeout=300)
    else:
        binary = RITZ1_BIN if compiler == "ritz1_bootstrap" else RITZ1_SELFHOSTED
        proc = subprocess.run(
            [str(binary), str(src), "-o", str(ll)],
            cwd=tmp_path, env=env, capture_output=True, text=True, timeout=300,
        )
    assert proc.returncode == 0 and ll.exists(), (
        f"{compiler} failed to compile the runtime program:\n"
        f"{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}"
    )
    exe = tmp_path / f"runtime_{compiler}"
    cmd = ["clang", str(ll), "-o", str(exe), "-nostdlib"]
    if compiler != "ritz0":
        cmd.insert(2, str(RITZ_START))
    link = subprocess.run(cmd, cwd=tmp_path, capture_output=True, text=True, timeout=300)
    assert link.returncode == 0, (
        f"{compiler} emitted IR that would not link:\n{link.stderr[-2000:]}"
    )
    return exe


def _read_whole_lines(exe: Path) -> bytes:
    """Run `exe` with stdout on a non-blocking pipe; the bytes it printed.

    Fails on a read that ends mid-line: a line is <= PIPE_BUF, so one write()
    is atomic and a whole-line writer can never leave a partial line in the
    pipe. A partial read means the line went out in more than one write.
    """
    r, w = os.pipe()
    try:
        # A pipe this small fills quickly, so the child blocks and the reader
        # runs while it prints.
        try:
            import fcntl
            fcntl.fcntl(w, fcntl.F_SETPIPE_SZ, 4096)
        except OSError:
            pass
        proc = subprocess.Popen([str(exe)], stdout=w, stderr=subprocess.PIPE)
        os.close(w)
        w = -1
        os.set_blocking(r, False)
        out = bytearray()
        deadline = time.monotonic() + 120
        while True:
            if time.monotonic() > deadline:
                proc.kill()
                raise AssertionError(f"no EOF from {exe} within 120s")
            ready, _, _ = select.select([r], [], [], 1.0)
            if not ready:
                continue
            try:
                data = os.read(r, 65536)
            except BlockingIOError:
                continue
            if not data:
                break
            if not data.endswith(b"\n"):
                proc.kill()
                raise AssertionError(
                    f"{exe.name}: a read ended mid-line, so the print wrote "
                    f"in pieces: {data[-80:]!r}")
            out.extend(data)
        proc.wait(timeout=60)
        assert proc.returncode == 0, (
            f"{exe.name} exited {proc.returncode}: {proc.stderr.read()[-2000:]}")
        return bytes(out)
    finally:
        if w != -1:
            os.close(w)
        os.close(r)


def test_a_console_line_is_one_write_and_one_take(tmp_path):
    # The tools: the received line and the error line are one interpolated
    # print each, which the print builtin buffers and writes once.
    received = _fn_body(NETTOOLS / "net_tool.ritz", "print_received")
    assert received.count("print(") == 2, received
    assert "LineBuf" not in received and "line.flush()" not in received, received
    fail = _fn_body(NETTOOLS / "net_tool.ritz", "fail")
    assert fail.count("eprint(") == 1, fail
    assert "LineBuf" not in fail and "line.flush()" not in fail, fail
    udp_recv = (NETTOOLS / "udp_recv.ritz").read_text()
    assert "print_received(" in udp_recv, "udp-recv prints its line in pieces"
    assert not re.search(r'\bprint\("(from|reply from) ', udp_recv), "udp_recv.ritz"
    ping = (NETTOOLS / "ping.ritz").read_text()
    for name in ("print_ping_reply(", "print_ping_timeout(", "print_ping_summary("):
        assert name in ping, f"ping prints its line in pieces (no {name})"
    assert not re.search(r'\bprint\("(from|reply from) ', ping), "ping.ritz"
    # ping's lines are one plain print each too, with no LineBuf
    # hand-assembly.
    for name in ("print_ping_reply", "print_ping_timeout", "print_ping_summary"):
        body = _fn_body(NETTOOLS / "net_tool.ritz", name)
        assert body.count("print(") == 1, body
        assert "LineBuf" not in body and "line.flush()" not in body, body

    # netd: every line it prints is a plain print (buffered once);
    # no LineBuf hand-assembly remains.
    netd = (PROJECTS / "harland" / "system" / "src" / "netd.ritz").read_text()
    assert "LineBuf" not in netd and "format_into" not in netd, \
        "netd still builds lines by hand instead of one buffered print"

    # The kernel: sys_write's console path hands the write over in pieces as
    # long as COM1's ring, so one that fits goes over once,
    # and klog_serial_write_all puts a write that fits on in one take,
    # draining one UART burst a take while it waits for room.
    file = KERNEL_SRC / "syscall" / "runtime" / "file.ritz"
    assert _fn_body(file, "sys_write_handler").count("console_write(") == 1
    console = _fn_body(file, "console_write")
    assert console.count("klog_serial_write_all(") == 1, console
    assert "serial_out_capacity()" in console, console
    assert "klog_serial_drain" not in console, console
    put = _fn_body(KERNEL_SRC / "klog.ritz", "klog_serial_write_all")
    lines = [ln.strip() for ln in put.splitlines() if ln.strip()]
    take = lines.index("let h: LogHold = klog_take()")
    give = lines.index("klog_give(h)")
    inside = lines[take + 1:give]
    assert any("console_piece(bytes.len - at, serial_out_room(), serial_out_capacity())" in ln for ln in inside), put
    assert sum("serial_buffer_write(" in ln for ln in inside) == 1, put
    assert "let _ = serial_drain_burst()" in inside, put
    assert not any("serial_drain_output(" in ln for ln in inside), put

    # The builtin's lowering, under every compiler: the pieces append
    # through a helper that holds no syscall, the flush hands them to the one
    # write, and main itself writes nothing.
    for compiler in COMPILERS:
        ir = _compile_ll(compiler, tmp_path, PROGRAM, "one_write")
        push = _ir_fn_body(ir, "__ritz_fmt_line_push")
        assert "(i64 1, " not in push, \
            f"{compiler}: the append helper writes per piece:\n{push}"
        flush = _ir_fn_body(ir, "__ritz_fmt_line_flush")
        assert flush.count("__ritz_print_write") == 1 and "(i64 1, " not in flush, \
            f"{compiler}: want one __ritz_print_write in the flush:\n{flush}"
        write = _ir_fn_body(ir, "__ritz_print_write")
        assert write.count("(i64 1, ") == 1, \
            f"{compiler}: want one write syscall:\n{write}"
        main = _ir_fn_body(ir, "main")
        assert "(i64 1, " not in main, f"{compiler}: main writes directly:\n{main}"

    # And at runtime: thousands of lines through a 4 KiB pipe interleave the
    # reader and the writer, so a per-piece lowering splits one; every read
    # must hold a whole number of lines.
    expected = b"".join(f"chunk={i} tail\n".encode() for i in range(RUNTIME_LINES))
    for compiler in COMPILERS:
        out = _read_whole_lines(_compile_exe(compiler, tmp_path))
        assert out == expected, f"{compiler}: print did not reach the pipe whole"
