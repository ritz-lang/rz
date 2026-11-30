"""A console line written at once reaches the serial wire whole (AGAST #5053).

Since #4877 netd runs on its own CPU, so two processes print to the console
at the same time. The MSI-X boot's udp-recv check failed on

    from 10.0.2fg=17
    rzsh> .2:47640: 10 bytes: datagram-2

a background udp-recv's line split by the foreground's `fg=17`, because the
line went out in seven writes (an interpolated print writes each piece on
its own, LANGUAGE_SPEC.md "A print's value"). Two halves to the fix, each
pinned here at source level; tools/test_msix_boot.sh is the runtime check:

* a line is built whole in a ritzlib.fmt.line LineBuf and written by one
  flush: indium's net tools (net_tool.ritz print_received,
  print_ping_reply, print_ping_timeout, print_ping_summary, fail) and every
  interpolated line netd prints (netd's own lease line was split the same
  way: `[netd] configured 10.[init] hello_gfx completed`);
* the kernel's console write puts a write the TX ring can hold on in one
  take of klog_lock, once the ring has room for all of it
  (klog.ritz klog_serial_write_all), so another CPU's write can't land
  inside it.
"""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

RITZ0_DIR = Path(__file__).resolve().parents[1]
PROJECTS = RITZ0_DIR.parents[1]
KERNEL_SRC = PROJECTS / "harland" / "kernel" / "src"
USER = PROJECTS / "indium" / "user"


def _fn_body(path: Path, name: str) -> str:
    """The body of `fn name` in `path`: its indented lines after the head."""
    text = path.read_text()
    m = re.search(rf"^(pub )?fn {name}\(.*\n((?:[ \t]+.*\n|\n)*)", text, re.M)
    assert m, f"{path.name} has no fn {name}"
    return m.group(2)


def test_a_console_line_is_one_write_and_one_take():
    # The tools: every stdout line and the error line go out in one write.
    for name in ("print_received", "print_ping_reply", "print_ping_timeout",
                 "print_ping_summary"):
        body = _fn_body(USER / "net_tool.ritz", name)
        assert "var line: LineBuf = stdout_line()" in body and body.count("line.flush()") == 1, body
        assert not re.search(r"\bprint\(", body), f"{name} writes in pieces"
    fail = _fn_body(USER / "net_tool.ritz", "fail")
    assert "var line: LineBuf = stderr_line()" in fail and fail.count("line.flush()") == 1, fail
    assert not re.search(r"\beprint\(", fail), fail
    udp_recv = (USER / "udp_recv.ritz").read_text()
    assert "print_received(" in udp_recv, "udp-recv prints its line in pieces"
    assert not re.search(r'\bprint\("(from|reply from) ', udp_recv), "udp_recv.ritz"
    ping = (USER / "ping.ritz").read_text()
    for name in ("print_ping_reply(", "print_ping_timeout(", "print_ping_summary("):
        assert name in ping, f"ping.ritz prints its line in pieces (no {name})"
    assert not re.search(r'\bprint\("(from|reply from) ', ping), "ping.ritz"

    # netd: no interpolated print (one with a `{`), which writes in pieces.
    netd = (PROJECTS / "harland" / "system" / "src" / "netd.ritz").read_text()
    pieces = re.findall(r'\be?print(?:ln)?\("[^"\n]*\{[^"\n]*"\)', netd)
    assert not pieces, f"netd prints lines in pieces: {pieces}"

    # The kernel: sys_write's console path hands the whole write over once,
    # and klog_serial_write_all puts a write that fits on in one take,
    # draining a take at a time while it waits for room.
    handler = _fn_body(KERNEL_SRC / "syscall" / "runtime" / "file.ritz", "sys_write_handler")
    assert handler.count("klog_serial_write_all(") == 1, handler
    assert "klog_serial_drain" not in handler, handler
    put = _fn_body(KERNEL_SRC / "klog.ritz", "klog_serial_write_all")
    lines = [ln.strip() for ln in put.splitlines() if ln.strip()]
    take = lines.index("let h: LogHold = klog_take()")
    give = lines.index("klog_give(h)")
    inside = lines[take + 1:give]
    assert any("console_piece(bytes.len - at, serial_out_room(), serial_out_capacity())" in ln for ln in inside), put
    assert sum("serial_buffer_write(" in ln for ln in inside) == 1, put
    assert "serial_drain_output()" in inside, put
