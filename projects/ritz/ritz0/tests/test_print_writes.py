"""One print call is one write (AGAST #7531).

THE RULE (LANGUAGE_SPEC §2.6, "A print's value")

* `print`, `println`, `eprint` and `eprintln`, and ritzlib.io's helpers, make
  one write per call when the text fits the 256-byte line buffer. Longer text
  makes as few as the buffer allows; a plain literal, which needs no buffer,
  is one write at any length.
* A print's values are evaluated before its line is written, as a call's
  arguments are. What a placeholder prints comes first, and one that exits or
  panics leaves the line unwritten. In a line over the buffer size, what is
  already out stays out. A placeholder that changes an earlier one's value
  does not change what that one printed.
* A `show` that fails stops the print; the text before it is still written.
* A short write is retried, and the retry's error is the call's.

ORACLE

The program's stdout and stderr are one SOCK_SEQPACKET socket: each write(2)
arrives as one message, so the list of messages is both the count and the
order across the two fds. The programs call `stdout_raw()` first, so that a
write is a print's own and not the stdout buffer's (test_stdout_buffer).
"""

import resource
import signal
import socket
import subprocess
import threading

import pytest

from test_display_dispatch import POINT, SHAPE, _compile, _link
from test_format_into import _build

pytestmark = [
    pytest.mark.integration,
    pytest.mark.usefixtures("ritz1_bin", "ritz1"),
]

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

LONG = "0123456789" * 30        # over the 256-byte line buffer

PROGRAM = """\
import ritzlib.errno
import ritzlib.fmt
import ritzlib.io
import ritzlib.string
import ritzlib.sys

const LONG: StrView = "@LONG@"

struct Point
    x: i64
    y: i64

impl Display for Point
    fn show(self: @Point, w: @&Writer) -> Result<i64, FmtError>
        let start: i64 = w.len()
        match write(w, "({self.x}, {self.y})")
            Ok(_) => Ok(w.len() - start)
            Err(e) => Err(FmtError.Io(e))

struct Pair
    a: i64
    b: bool

struct Refuses
    n: i64

impl Display for Refuses
    fn show(self: @Refuses, w: @&Writer) -> Result<i64, FmtError>
        Err(FmtError.BadSpec)

fn noisy(n: i64) -> i64
    print("<noisy>")
    n

fn noisy_point(n: i64) -> Point
    eprint("<point>")
    Point { x: n, y: n }

fn noisy_name() -> String
    print("<name>")
    string_from("name")

fn bump(n: @&i64) -> i64
    *n += 1
    *n

fn shift(p: @&Point) -> bool
    p.x += 1
    true

fn grow(s: @&String) -> i64
    for _ in 0..200
        s.push_str("+")
    s.len()

pub fn main() -> i32
    stdout_raw()
    let a: i64 = 7
    let p: Point = Point { x: 3, y: 4 }
    let pair: Pair = Pair { a: 1, b: true }
    let s: String = string_from("str")

    print("a={a} p={p} s={s}\\n")
    eprint("a={a} p={p}\\n")
    println("a={a} p={p}")
    eprintln("a={a} p={p}")
    print("{pair:?}\\n")
    println("plain")
    eprintln("eplain")
    println_string(@s)
    eprintln_string(@s)
    println_i64(-12)
    eprintln_i64(-12)
    println_hex64(255)
    print_size_human(2048)

    print("@LONG@")
    print("{LONG}|{a}\\n")
    println(LONG)

    print("n={noisy(a)} m={noisy(8)}\\n")
    print("{LONG}{noisy(a)}\\n")
    print("p={noisy_point(5)} s={noisy_name()} d={noisy_point(6).x:?}\\n")
    var n: i64 = 1
    print("{n} {bump(@&n)} {n}\\n")
    var q: Point = Point { x: 1, y: 1 }
    print("{q} {shift(@&q)} {q}\\n")
    var held: String = string_from("held")
    print("{held} {grow(@&held)}\\n")

    let bad: Refuses = Refuses { n: 1 }
    match print("bad={bad} tail\\n")
        Ok(_) => print("Ok\\n")
        Err(e) => print("Err {e.code()}\\n")
    0
""".replace("@LONG@", LONG)

EXPECTED = [
    "a=7 p=(3, 4) s=str\n",
    "a=7 p=(3, 4)\n",
    "a=7 p=(3, 4)\n",
    "a=7 p=(3, 4)\n",
    "Pair { a: 1, b: true }\n",
    "plain\n",
    "eplain\n",
    "str\n",
    "str\n",
    "-12\n",
    "-12\n",
    "0xff\n",
    "2K",
    # over the buffer
    LONG,
    LONG[:256], LONG[256:] + "|7\n",
    LONG, "\n",
    # a placeholder that prints
    "<noisy>", "<noisy>", "n=7 m=8\n",
    LONG[:256], "<noisy>", LONG[256:] + "7\n",
    "<point>", "<name>", "<point>", "p=(5, 5) s=name d=6\n",
    # a placeholder that changes an earlier one's value
    "1 2 2\n",
    "(1, 1) true (2, 1)\n",
    "held 204\n",
    # a show that fails
    "bad=",
    "Err 22\n",
]

# A placeholder that ends the program: argv is how, then whether the text
# before it is over the buffer.
ENDS_PROGRAM = """\
import ritzlib.fmt
import ritzlib.io
import ritzlib.strview
import ritzlib.sys

const LONG: StrView = "@LONG@"

fn ends(how: StrView) -> i64
    if how.eq("exit")
        sys_exit(3)
    unreachable("ended")

pub fn main(args: Span<StrView>) -> i32
    stdout_raw()
    let how: StrView = args[1]
    print("before\\n")
    if args.len > 2
        print("{LONG}{ends(how)}\\n")
    print("held {how} {ends(how)}\\n")
    0
""".replace("@LONG@", LONG)

# stdout is a file whose size limit is 100 bytes: the first write is short, and
# only a retry meets the limit's EFBIG (27).
SHORT_PROGRAM = """\
import ritzlib.errno
import ritzlib.fmt
import ritzlib.io
import ritzlib.sys

fn code_of(r: Result<(), Errno>) -> i32
    match r
        Ok(_) => 0
        Err(e) => e.code()

pub fn main(args: Span<StrView>) -> i32
    stdout_raw()
    let text: StrView = "@TEXT@"
    if args.len > 1
        return code_of(print("{text}{text}"))
    code_of(print("@TEXT@@TEXT@"))
""".replace("@TEXT@", "x" * 75)


def _exe(compiler, tmp_path, name, program):
    proc, exe = _build(compiler, tmp_path, name, program)
    assert proc.returncode == 0 and exe.exists(), (
        f"{compiler} failed to build {name}:\n{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}")
    return exe


def _writes(exe, *args):
    """Run `exe args`; its exit code and each write it made, in order."""
    ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    got = []

    def drain():
        while data := ours.recv(65536):
            got.append(data.decode())

    with ours, theirs:
        reader = threading.Thread(target=drain, daemon=True)
        reader.start()
        run = subprocess.run([str(exe), *args], stdout=theirs, stderr=theirs, timeout=60)
        theirs.shutdown(socket.SHUT_WR)
        reader.join(timeout=60)
        assert not reader.is_alive(), "no end of stream from the program"
    return run.returncode, got


def test_a_print_call_is_one_write(tmp_path):
    for compiler in COMPILERS:
        code, got = _writes(_exe(compiler, tmp_path, "writes", PROGRAM))
        assert got == EXPECTED, compiler
        assert code == 0, compiler


def test_a_placeholder_that_ends_the_program_leaves_its_line_unwritten(tmp_path):
    short, long = ["before\n"], ["before\n", LONG[:256]]
    for compiler in COMPILERS:
        exe = _exe(compiler, tmp_path, "ends", ENDS_PROGRAM)
        assert _writes(exe, "exit") == (3, short), compiler
        assert _writes(exe, "exit", "long") == (3, long), compiler
        for args, out in (["panic"], short), (["panic", "long"], long):
            code, got = _writes(exe, *args)
            assert code != 0, compiler
            assert got[:len(out)] == out, compiler
            message = "".join(got[len(out):])
            assert message.endswith("unreachable: ended\n"), f"{compiler}: {message}"
            assert "held" not in message and LONG[256:] not in message, (
                f"{compiler}: {message}")


def test_a_count_show_that_fails_keeps_the_text_before_it(tmp_path):
    # A self-contained program's own Display answers a count or -errno.
    program = SHAPE + POINT.replace('raw_write(w, "POINT")', "-5") + """\
pub fn main() -> i32
    let p: Point = Point { x: 3, y: 4 }
    print("p={p} tail\\n")
    print("next\\n")
    0
"""
    for compiler in COMPILERS:
        comp, ll, work = _compile(compiler, tmp_path, "refuses", program)
        assert comp.returncode == 0, comp.stdout[-2000:] + comp.stderr[-2000:]
        link, exe = _link(compiler, ll, work)
        assert link.returncode == 0, link.stderr[-2000:]
        assert _writes(exe) == (0, ["p=", "next\n"]), compiler


def _limit_file_size():
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (100, 100))


def test_a_short_write_is_retried(tmp_path):
    out = tmp_path / "out"
    for compiler in COMPILERS:
        exe = _exe(compiler, tmp_path, "short", SHORT_PROGRAM)
        for args in ([], ["interpolated"]):
            with out.open("wb") as f:
                run = subprocess.run([str(exe), *args], stdout=f, timeout=60,
                                     preexec_fn=_limit_file_size)
            assert out.read_bytes() == b"x" * 100, (compiler, args)
            assert run.returncode == 27, (
                f"{compiler} {args}: the retry's EFBIG is the print's error")
