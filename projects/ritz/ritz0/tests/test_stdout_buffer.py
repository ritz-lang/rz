"""Printed text is buffered, and none of it is lost, repeated or late.

THE RULE (STDLIB_REFERENCE "io", "When printed text is written")

A linked program that uses ritzlib holds its prints: to a terminal until a
newline, to anything else until 4096 bytes. It writes them out when main
returns, when a check stops it, and before stderr's. A program that links no
ritzlib.sys, or is not entered at the runtime's `_start`, writes each print
at once.

The points inside ritzlib (exits, forks, waits, reads, fd 1 itself) are
ritzlib/tests/test_stdout_flush.ritz's; these are the ones that take a whole
program.

ORACLE

stdout and stderr on one SOCK_SEQPACKET socket, as in test_print_writes: each
write(2) is one message.
"""

import os
import struct
import subprocess

import pytest

from test_display_dispatch import _compile, _link
from test_print_writes import COMPILERS, _exe, _writes

pytestmark = [
    pytest.mark.integration,
    pytest.mark.usefixtures("ritz1_bin", "ritz1"),
]

LINES = 10000
CAP = 4096

PROGRAM = """\
import ritzlib.errno
import ritzlib.io
import ritzlib.strview
import ritzlib.sys

enum Colour: u8
    Red = 1
    Green = 2

fn name(c: Colour) -> StrView
    match c
        Red => "red"
        Green => "green"

fn stopped(how: StrView, n: i64) -> i64
    match how
        "overflow" => 9223372036854775807 + n
        "unreachable" => unreachable("why")
        "match" =>
            var raw: u8 = 9
            let bad: *Colour = @raw as *Colour
            print("{name(*bad)}")
            0
        _ => 0

# An entry of the program's own, which never opens the buffer or finishes it.
[[naked]]
pub fn own_entry()
    asm x86_64:
        movq (%rsp), %rdi
        leaq 8(%rsp), %rsi
        leaq 8(%rsi,%rdi,8), %rdx
        andq $-16, %rsp
        call main
        movl %eax, %edi
        movl $60, %eax
        syscall

pub fn main(args: Span<StrView>) -> i32
    let how: StrView = if args.len > 1 then args[1] else ""
    match how
        "own entry" =>
            print("one\\n")
            stdout_line_buffered()
            print("two, ")
            print("three")
        "never" => own_entry()
        "lines" =>
            for i in 0..10000
                print("line {i}\\n")
        "raw" =>
            stdout_raw()
            for i in 0..10
                print("line {i}\\n")
        "killed" =>
            print("whole\\npart")
            print("ial")
            sys_kill(sys_getpid(), SIGKILL)
        "status" =>
            print("held")
            return 7
        "stderr" =>
            print("1")
            print("2")
            eprint("3")
            print("4")
        _ =>
            print("held\\n")
            stopped(how, args.len)
    0
"""


@pytest.fixture(scope="module")
def exes(tmp_path_factory, ritz1_bin, ritz1):
    """PROGRAM as each compiler builds it: (compiler, executable) pairs."""
    return [(c, _exe(c, tmp_path_factory.mktemp("stdout"), "stdout", PROGRAM))
            for c in COMPILERS]


def test_many_lines_take_few_writes(exes):
    want = "".join(f"line {i}\n" for i in range(LINES))
    for compiler, exe in exes:
        code, got = _writes(exe, "lines")
        assert code == 0, compiler
        assert "".join(got) == want, compiler
        # Each write but the last is as full as whole lines allow.
        assert len(got) <= len(want) // (CAP - len("line 9999\n")) + 1, compiler
        assert all(m.endswith("\n") for m in got), f"{compiler}: a line was cut in two"


def test_raw_mode_the_exit_status_stderr_order_and_a_terminal(exes):
    for compiler, exe in exes:
        assert _writes(exe, "raw") == (0, [f"line {i}\n" for i in range(10)]), compiler
        assert _writes(exe, "status") == (7, ["held"]), compiler
        assert _writes(exe, "stderr") == (0, ["12", "3", "4"]), compiler
        # A terminal gets each line at its newline; the kill loses the rest.
        assert _on_a_terminal(exe, "killed") == (-9, b"whole\r\npart"), compiler


def test_a_failed_check_writes_it_before_its_message(exes):
    for compiler, exe in exes:
        for how in ("overflow", "unreachable", "match"):
            code, got = _writes(exe, how)
            assert code == 1, (compiler, how)
            assert got[0] == "held\n", (compiler, how)
            assert "main.ritz:" in "".join(got[1:]), (compiler, how)


def _on_a_terminal(exe, how):
    """`exe how` with stdout on a terminal: its exit code and what showed."""
    ours, theirs = os.openpty()
    run = subprocess.run([str(exe), how], stdin=subprocess.DEVNULL,
                         stdout=theirs, timeout=60)
    os.close(theirs)
    got = b""
    try:
        while data := os.read(ours, 4096):
            got += data
    except OSError:         # EIO: the last terminal end is closed
        pass
    os.close(ours)
    return run.returncode, got


def test_a_full_disk_is_a_failing_status_and_a_message(exes):
    for compiler, exe in exes:
        with open("/dev/full", "wb") as full:
            run = subprocess.run([str(exe)], stdout=full, stderr=subprocess.PIPE, timeout=60)
        assert run.returncode == 1, compiler
        assert run.stderr == b"stdout: write failed: errno 28\n", compiler


def _entered_at(exe, symbol, tmp_path):
    """A copy of `exe` whose ELF entry point is the function `symbol`."""
    names = subprocess.run(["nm", str(exe)], capture_output=True, text=True, check=True).stdout
    [address] = [int(line.split()[0], 16) for line in names.splitlines()
                 if symbol in line.split()[-1]]
    image = bytearray(exe.read_bytes())
    struct.pack_into("<Q", image, 24, address)      # Elf64_Ehdr.e_entry
    copy = tmp_path / "entered"
    copy.write_bytes(image)
    copy.chmod(0o755)
    return copy


def test_a_program_with_its_own_entry_writes_each_print(exes, tmp_path):
    """Nothing would write held text out when main returns, so none is held,
    whatever mode the program asks for."""
    for compiler, exe in exes:
        ours = _entered_at(exe, "own_entry", tmp_path)
        assert _writes(ours, "own entry") == (0, ["one\n", "two, ", "three"]), compiler


def test_a_program_that_links_no_ritzlib_writes_each_print(tmp_path):
    """Whether or not it imports ritzlib.sys: an import declares the buffer's
    fns, and only linking brings them. The addition is a check that can stop
    the program, whose message goes out after what is held."""
    program = """\
pub fn add(a: i64, b: i64) -> i64
    a + b

pub fn main() -> i32
    print("one\\n")
    print("two\\n")
    add(1, -1) as i32
"""
    for name, imports in ("bare", ""), ("imports_sys", "import ritzlib.sys\n\n"):
        for compiler in COMPILERS:
            comp, ll, work = _compile(compiler, tmp_path, name, imports + program)
            assert comp.returncode == 0, comp.stdout[-2000:] + comp.stderr[-2000:]
            link, bare = _link(compiler, ll, work)
            assert link.returncode == 0, f"{compiler} {name}: {link.stderr[-2000:]}"
            assert _writes(bare) == (0, ["one\n", "two\n"]), (compiler, name)
