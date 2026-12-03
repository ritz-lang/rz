"""Harland's debug stub never drops what the debugger sent (rdb, AGAST #5493).

rdb may send its first request before the program it debugs is traced.
QEMU's 16550 holds those bytes back while the UART's receive side is full,
so nothing is lost unless the kernel resets the receive FIFO (an FCR write
with the clear bit, or one that toggles the FIFO enable). So COM2 is set up
once, as the syscall interface comes up and before its handlers are
registered (no program can be traced before then), and attaching to a
program leaves the UART alone.

The runtime proof is projects/indium/tools/rdb_smoke.sh; these pin the
structure.
"""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

RITZ0_DIR = Path(__file__).resolve().parents[1]
REPO = RITZ0_DIR.parents[2]
KERNEL = REPO / "projects" / "harland" / "kernel"
ENTRY = KERNEL / "src" / "syscall" / "runtime" / "entry.ritz"
RDB = KERNEL / "src" / "debug" / "rdb.ritz"


def _code(path):
    """The file with comments stripped."""
    return "\n".join(line.split("#", 1)[0].rstrip() for line in path.read_text().splitlines())


def _ritz_fn(code, name):
    m = re.search(rf"^(?:pub\s+)?fn {name}\(.*?(?=^\S)", code + "\nEND", re.M | re.S)
    assert m, f"fn {name} not found"
    return m.group(0)


def test_com2_is_set_up_before_any_program_can_be_traced():
    init = _ritz_fn(_code(ENTRY), "syscall_init")
    line = re.search(r"^\s+rdb_line_init\(\)$", init, re.M)
    table = re.search(r"^\s+syscall_table_init\(\)$", init, re.M)
    assert line and table
    assert line.start() < table.start(), "set up before SpawnTraced's handler is registered"


def test_attaching_leaves_the_uart_alone():
    rdb = _code(RDB)
    attach = _ritz_fn(rdb, "rdb_attach")
    assert ".init()" not in attach and "outb" not in attach
    assert "rdb_line_ready" not in rdb, "no lazy set-up on the first attach"
