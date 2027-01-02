"""Harland pipes and spawn with stdio redirection (AGAST #4955, Buddhafinger M7).

ritz-lsp talks to its client over stdin/stdout and runs ritz1 per compile,
so Harland needs pipe(2) and a spawn that maps a child's fds 0-2.

* fs/pipe.ritz is the pipe: a PIPE_CAPACITY-byte ring with reader and writer
  counts. It never blocks: an empty read with a writer left, or a full
  write, is Err(Again); an empty read with no writer is Ok(0) (EOF); a write
  with no reader is Err(Pipe); a write with room for some is short.
* fs/syscall.ritz binds ends to fds (FD_KIND_PIPE): fs_pipe_open makes the
  two, close and exit release them (fds 0-2 included), fstat says S_IFIFO,
  and fs_process_give_stdio hands a spawned child its 0-2 from the parent's
  fds, sharing pipe ends and open files, refusing unopened fds.
* the syscall layer: pipe is number 29, spawn_io (SpawnIo) takes the
  child's stdio map, read/write/close/poll route pipe fds before the
  console, a read or write that would block parks on BLOCK_PIPE, and every
  change wakes those and poll's pipe watchers.

The behaviour tests compile the real modules into host programs (the fd
layer with test_harland_fd_tables.py's stand-ins); exit codes name the
failed claim. The boot-level proof is indium's pipe_test, a Tier-1 program
that pipes a child's stdout back (projects/harland/tools/test_tier1_boot.sh).
"""

import re
import subprocess

import pytest

import test_harland_fd_tables as fdt

KERNEL_SRC = fdt.KERNEL_SRC
INDIUM = fdt.INDIUM
RITZLIB = fdt.RITZ_ROOT / "ritzlib"
COMPILERS = fdt.COMPILERS

# fs/pipe.ritz copies with Span.copy_from, whose memmove is ritzlib/str.ritz's
# (the kernel links it the same way): an absolute path, compiled as it is.
STR = str(RITZLIB / "str.ritz")
# The tests' helpers take StrView text (S-TEXT-1): link the span/strview
# bridges they call, the same way.
TEXT = [str(RITZLIB / "span.ritz"), str(RITZLIB / "ascii.ritz"), str(RITZLIB / "strview.ritz")]
PIPE_MODULES = ["fs/pipe.ritz", "sync/spin.ritz", "io.ritz", "arch/x86_64/cpu_map.ritz", "mm/heap.ritz", "mm/user.ritz", "syscall/errno.ritz", STR, *TEXT]
FS_MODULES = [*fdt.FS_MODULES, *(m for m in TEXT if m not in fdt.FS_MODULES)]


def _fn(path, name):
    return fdt._fn(path, name)


# --- the ring (fs/pipe.ritz) ------------------------------------------------------

RING = """\
import ritzlib.option
import ritzlib.result
import ritzlib.span { Span, Bytes, span_from_strview }
import ritzlib.strview { StrView }
import syscall.errno { Errno }
import fs.pipe

var g_buf: [8192]u8

# A result as one number: the count, or the Errno's (negative) value.
fn n_of(r: Result<i64, Errno>) -> i64
    match r
        Ok(n) => n
        Err(e) => e as i64

fn bytes(s: StrView) -> Span<u8>
    span_from_strview(s)

# g_buf[a..b] as a span.
fn region(a: i64, b: i64) -> Span<u8>
    let all: Span<u8> = @g_buf
    all.slice(a, b)

fn out(n: i64) -> Span<u8>
    region(0, n)

# The first want.len() bytes of g_buf are exactly `want`.
fn got(want: StrView) -> bool
    let head: Span<u8> = out(want.len())
    head.as_strview().eq(want)

fn main() -> i32
    if pipe_count() != 0 or PIPE_CAPACITY != 4096
        return 1
    var p: i32 = -1
    match pipe_create()
        Ok(n) => p = n
        Err(_) => return 2
    # empty with a writer: would block
    if n_of(pipe_read(p, out(16))) != Errno.Again as i64 or pipe_readable(p)
        return 3
    if not pipe_writable(p)
        return 4
    # bytes come out in order, a partial read leaves the rest
    if n_of(pipe_write(p, bytes("hello"))) != 5 or not pipe_readable(p)
        return 5
    if n_of(pipe_read(p, out(3))) != 3 or not got("hel")
        return 6
    if n_of(pipe_read(p, out(16))) != 2 or not got("lo")
        return 7
    # a full pipe: a short write, then Again; reading makes room again
    var i: i64 = 0
    while i < 8192
        g_buf[i] = (i % 251) as u8
        i = i + 1
    if n_of(pipe_write(p, region(0, 4000))) != 4000
        return 8
    if n_of(pipe_write(p, region(4000, 4200))) != 96 or pipe_writable(p)
        return 9
    if n_of(pipe_write(p, region(0, 1))) != Errno.Again as i64
        return 10
    # wrap around the ring's end: drain 1000, write 1000 more, read it all back
    if n_of(pipe_read(p, out(1000))) != 1000 or g_buf[999] != (999 % 251) as u8
        return 11
    var src: [1000]u8
    i = 0
    while i < 1000
        src[i] = ((4096 + i) % 251) as u8
        i = i + 1
    if n_of(pipe_write(p, @src)) != 1000
        return 12
    if n_of(pipe_read(p, out(8192))) != 4096
        return 13
    i = 0
    while i < 4096
        if g_buf[i] != ((1000 + i) % 251) as u8
            return 14
        i = i + 1
    # the last writer gone: drain what is left, then end of file
    if n_of(pipe_write(p, bytes("tail"))) != 4
        return 15
    pipe_release(pipe_writer(p))
    if not pipe_readable(p) or n_of(pipe_read(p, out(16))) != 4 or not got("tail")
        return 16
    if n_of(pipe_read(p, out(16))) != 0 or n_of(pipe_read(p, out(16))) != 0
        return 17
    # both ends gone: the pipe is free and its number reads as closed
    pipe_release(pipe_reader(p))
    if pipe_count() != 0 or n_of(pipe_read(p, out(1))) != Errno.BadF as i64
        return 18
    # the last reader gone: a write is Pipe; a held end needs two releases
    var q: i32 = -1
    match pipe_create()
        Ok(n) => q = n
        Err(_) => return 19
    pipe_hold(pipe_reader(q))
    pipe_release(pipe_reader(q))
    if n_of(pipe_write(q, bytes("x"))) != 1
        return 20
    pipe_release(pipe_reader(q))
    if n_of(pipe_write(q, bytes("x"))) != Errno.Pipe as i64 or not pipe_writable(q)
        return 21
    pipe_release(pipe_writer(q))
    # PIPE_MAX at once, then NFile; zero-length calls touch nothing
    var k: i32 = 0
    while k < PIPE_MAX
        match pipe_create()
            Ok(_) => pass
            Err(_) => return 22
        k = k + 1
    match pipe_create()
        Ok(_) => return 23
        Err(e) =>
            if e != Errno.NFile
                return 23
    if n_of(pipe_read(0, out(0))) != 0 or n_of(pipe_write(0, bytes(""))) != 0
        return 24
    # a write that wraps: 3000 buffered from offset 1000, then 1000 more
    # (96 to the ring's end, 904 from its start)
    k = 0
    while k < PIPE_MAX
        pipe_release(pipe_reader(k))
        pipe_release(pipe_writer(k))
        k = k + 1
    var w: i32 = -1
    match pipe_create()
        Ok(n) => w = n
        Err(_) => return 25
    i = 0
    while i < 8192
        g_buf[i] = (i % 251) as u8
        i = i + 1
    if n_of(pipe_write(w, region(0, 4000))) != 4000 or n_of(pipe_read(w, out(1000))) != 1000
        return 25
    i = 0
    while i < 1000
        src[i] = ((4000 + i) % 251) as u8
        i = i + 1
    if n_of(pipe_write(w, @src)) != 1000 or n_of(pipe_read(w, out(8192))) != 4000
        return 26
    i = 0
    while i < 4000
        if g_buf[i] != ((1000 + i) % 251) as u8
            return 26
        i = i + 1
    0
"""

RING_CLAIMS = {1: "no pipes at boot; capacity 4096", 2: "create", 3: "empty read with a writer -> Again",
               4: "an empty pipe is writable", 5: "write", 6: "partial read, in order",
               7: "the rest", 8: "fill most of it", 9: "a short write fills it",
               10: "full -> Again", 11: "drain some", 12: "write across the ring's end",
               13: "read a full ring", 14: "the bytes across the wrap are in order",
               15: "write before the writer goes", 16: "drain after the last writer",
               17: "then EOF, repeatedly", 18: "both ends released frees the pipe",
               19: "create again", 20: "a held reader keeps the pipe readable",
               21: "no reader -> Pipe (and poll says writable)", 22: "PIPE_MAX pipes",
               23: "then NFile", 24: "zero-length read and write",
               25: "a pipe with its head past the start", 26: "a write that wraps keeps the bytes in order"}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_pipe_ring_state_machine(compiler, tmp_path):
    rc = fdt._run(compiler, tmp_path, RING, PIPE_MODULES)
    assert rc == 0, f"{compiler}: {RING_CLAIMS.get(rc, f'exit {rc}')}"


# --- pipe fds (fs/syscall.ritz) ---------------------------------------------------

PIPE_FD_PRELUDE = fdt.FS_PRELUDE + """\
import ritzlib.result
import ritzlib.span { Span, Bytes, span_from_strview }
import ritzlib.strview { StrView }

# The child's proc slot for fs_process_give_stdio: only a served file uses
# it (its service gives the child its own handle), and none is served here.
const CHILD_SLOT: i32 = 1
import fs.pipe { pipe_count }
import fs.stat { FileKind }

var g_out: [64]u8

fn n_of(r: Result<i64, Errno>) -> i64
    match r
        Ok(n) => n
        Err(e) => e as i64

# g_out[0..n] as a span.
fn inbox(n: i64) -> Span<u8>
    let all: Span<u8> = @g_out
    all.slice(0, n)

fn put(fd: i32, s: StrView) -> i64
    n_of(fs_pipe_write(fd, span_from_strview(s)))

# One read of fd yields exactly `want`.
fn take(fd: i32, want: StrView) -> bool
    let n = n_of(fs_pipe_read(fd, inbox(64)))
    if n != want.len()
        return false
    let head: Span<u8> = inbox(n)
    head.as_strview().eq(want)

fn open_pipe() -> PipeFds
    match fs_pipe_open()
        Ok(f) => f
        Err(_) => PipeFds { read: -1, write: -1 }

fn is_fifo(fd: i32) -> bool
    match sys_fstat(fd)
        Ok(st) => st.kind == FileKind.Pipe
        Err(_) => false

"""

# pipe(2) in one process: the lowest free fds, read end and write end, not
# files, S_IFIFO; each end refuses the other's direction; close releases
# them (the reader then sees EOF); exit releases what is left open. Nothing
# stays allocated.
PIPE_FDS = PIPE_FD_PRELUDE + """\
fn main() -> i32
    let base: i64 = heap_live()
    if fs_process_start(1) != 0
        return 1
    let f: PipeFds = open_pipe()
    if f.read != 3 or f.write != 4 or pipe_count() != 1
        return 2
    if not is_pipe_fd(3) or not is_pipe_fd(4) or is_fs_fd(3) or is_fs_fd(4) or is_pipe_fd(0)
        return 3
    if not is_fifo(3) or not is_fifo(4)
        return 4
    if put(4, "ping") != 4 or not take(3, "ping")
        return 5
    if put(3, "x") != Errno.BadF as i64 or n_of(fs_pipe_read(4, inbox(1))) != Errno.BadF as i64
        return 6
    # sys_fs_read is the read(2) entry under test, *u8 by the syscall ABI
    if put(1, "x") != Errno.BadF as i64 or sys_fs_read(3, @g_out[0], 1) != Errno.BadF as i64
        return 7
    # an open file is not a pipe
    if open_path("/a", O_RDONLY, 420) != 5 or is_pipe_fd(5) or put(5, "x") != Errno.BadF as i64
        return 8
    # every call on a pipe end runs where its caller is; the console's do not
    if not fs_read_is_local(3) or not fs_write_is_local(4, 1) or not fs_close_is_local(3) or not is_queue_fd(4)
        return 15
    if is_queue_fd(5) or is_queue_fd(0) or fs_read_is_local(0) or fs_write_is_local(1, 1)
        return 15
    if put(4, "bye") != 3 or sys_close(4) != 0 or is_pipe_fd(4)
        return 9
    if not take(3, "bye") or not take(3, "")
        return 10
    # a second pipe takes the freed fd 4 and the next free one
    let g: PipeFds = open_pipe()
    if g.read != 4 or g.write != 6 or pipe_count() != 2
        return 11
    if sys_close(3) != 0 or pipe_count() != 1
        return 12
    if put(6, "left") != 4
        return 13
    if fs_process_end() != 3 or pipe_count() != 0 or heap_live() != base
        return 14
    0
"""

PIPE_FDS_CLAIMS = {1: "init gets a table", 2: "pipe() is fds 3 (read) and 4 (write)",
                   3: "pipe fds are not files", 4: "fstat says S_IFIFO",
                   5: "bytes written to 4 are read from 3", 6: "each end refuses the other's direction",
                   7: "the console and file reads don't take pipe fds", 8: "a file fd is not a pipe",
                   9: "closing the write end", 10: "the reader drains, then EOF",
                   11: "the next pipe takes the lowest free fds", 12: "closing the first pipe's reader frees it",
                   13: "write to the second", 14: "exit releases every pipe fd; nothing leaked",
                   15: "a pipe end's calls are local, the console's are not"}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_pipe_fds_open_close_and_exit(compiler, tmp_path):
    rc = fdt._run(compiler, tmp_path, PIPE_FDS, FS_MODULES)
    assert rc == 0, f"{compiler}: {PIPE_FDS_CLAIMS.get(rc, f'exit {rc}')}"


# A spawn's stdio: init makes a pipe and starts a child whose stdout is the
# write end (stdin and stderr inherited: the console). init closes its copy;
# the child writes to its fd 1 and exits, and init reads the bytes, then EOF.
# A grandchild started with the inherit map gets its parent's piped fd 1. A
# map naming an unopened fd is BadF and gives nothing; a file is given. A child
# whose stdin is the read end sees EOF once every writer (the parent's and
# its own inherited copies) is gone.
INHERIT = PIPE_FD_PRELUDE + """\
fn spawn_with(pid: u64, map: SpawnStdio) -> bool
    # spawn_child_begin's order: the child's table, the parent current again,
    # then the handover.
    if fs_process_start(pid) != 0 or fs_process_select(fs_parent_pid(pid)) != 0
        return false
    match fs_process_give_stdio(pid, CHILD_SLOT, map)
        Ok(_) => true
        Err(_) => false

var g_parent: [8]u64

fn fs_parent_pid(pid: u64) -> u64
    g_parent[pid as i32]

fn main() -> i32
    let base: i64 = heap_live()
    if fs_process_start(1) != 0
        return 1
    let f: PipeFds = open_pipe()
    g_parent[2] = 1
    if not spawn_with(2, SpawnStdio { stdin: 0, stdout: f.write, stderr: 2 })
        return 2
    if sys_close(f.write) != 0
        return 3
    # the child: fd 1 is the pipe, 0 and 2 are the console
    if fs_process_select(2) != 0 or not is_pipe_fd(1) or is_pipe_fd(0) or is_pipe_fd(2) or is_pipe_fd(f.write)
        return 4
    if not is_fifo(1) or put(1, "out") != 3
        return 5
    # a grandchild inherits the child's piped fd 1
    g_parent[3] = 2
    if not spawn_with(3, spawn_stdio_inherit())
        return 6
    if fs_process_select(3) != 0 or not is_pipe_fd(1) or put(1, "!") != 1
        return 7
    if fs_process_end() != 1
        return 8
    if fs_process_select(2) != 0 or fs_process_end() != 1
        return 9
    # init: the bytes, then EOF: every writer is gone
    if fs_process_select(1) != 0 or not take(f.read, "out!") or not take(f.read, "")
        return 10
    # BadF for an unopened fd and for a file, and the child gets nothing
    g_parent[2] = 1
    if spawn_with(2, SpawnStdio { stdin: 9, stdout: 1, stderr: 2 })
        return 11
    if fs_process_select(2) != 0 or fs_process_end() != 0 or fs_process_select(1) != 0
        return 12
    if open_path("/a", O_RDONLY, 420) != 4
        return 13
    let g: PipeFds = open_pipe()
    if not spawn_with(2, SpawnStdio { stdin: g.read, stdout: 4, stderr: 2 })
        return 14
    if fs_process_select(2) != 0 or not is_pipe_fd(0) or not is_fs_fd(1) or fs_process_end() != 2 or fs_process_select(1) != 0
        return 15
    # stdin from the read end: EOF only once init's write end is closed too
    if not spawn_with(2, SpawnStdio { stdin: g.read, stdout: 1, stderr: g.read })
        return 16
    if sys_close(g.read) != 0 or put(g.write, "in") != 2
        return 17
    if fs_process_select(2) != 0 or not take(0, "in") or n_of(fs_pipe_read(0, inbox(1))) != Errno.Again as i64
        return 18
    # closing a redirected fd 2 makes it the console again; 0 still reads
    if sys_close(2) != 0 or is_pipe_fd(2) or not is_pipe_fd(0)
        return 19
    if fs_process_select(1) != 0 or sys_close(g.write) != 0
        return 20
    if fs_process_select(2) != 0 or not take(0, "") or fs_process_end() != 1
        return 21
    if fs_process_select(1) != 0 or fs_process_end() != 2 or pipe_count() != 0 or heap_live() != base
        return 22
    0
"""

INHERIT_CLAIMS = {1: "init gets a table", 2: "spawn with stdout = the pipe's write end",
                  3: "the parent closes its write end", 4: "the child's fd 1 is the pipe, 0 and 2 the console",
                  5: "the child writes its stdout", 6: "a grandchild with the inherit map",
                  7: "inherits the piped fd 1", 8: "the grandchild exits", 9: "the child exits",
                  10: "the parent reads both writes, then EOF", 11: "an unopened fd is refused",
                  12: "and the child got no pipe", 13: "open a file", 14: "a file fd is given too",
                  15: "the child's stdin is the pipe, its stdout the file", 16: "stdin and stderr from the read end",
                  17: "the parent writes", 18: "the child reads its stdin; empty is Again",
                  19: "closing a redirected stdio fd", 20: "the parent closes its writer",
                  21: "then the child reads EOF", 22: "exit releases everything"}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_spawn_hands_the_child_its_stdio(compiler, tmp_path):
    rc = fdt._run(compiler, tmp_path, INHERIT, FS_MODULES)
    assert rc == 0, f"{compiler}: {INHERIT_CLAIMS.get(rc, f'exit {rc}')}"


# A file as a child's stdio is the parent's open file, shared as dup shares
# it: one offset, one set of bytes. stdout and stderr to one appending log
# lose nothing and overwrite nothing, and the parent sees the running
# child's log grow. Without O_APPEND the parent writes after the child,
# stdin from a file goes on from where the parent's reads left it, and an
# O_TRUNC save is committed by its last close, whichever process makes it.
FILE_STDIO = PIPE_FD_PRELUDE + """\
import fs.vfs { O_APPEND, O_TRUNC }

fn spawn_from(parent: u64, pid: u64, map: SpawnStdio) -> bool
    if fs_process_start(pid) != 0 or fs_process_select(parent) != 0
        return false
    match fs_process_give_stdio(pid, CHILD_SLOT, map)
        Ok(_) => true
        Err(_) => false

fn write_text(fd: i32, s: StrView) -> bool
    sys_fs_write(fd, s.ptr, s.len() as u64) == s.len()

# One read of up to `n` bytes of fd yields exactly `want`.
fn takes(fd: i32, n: u64, want: StrView) -> bool
    let got: i64 = sys_fs_read(fd, @g_out[0], n)
    if got != want.len()
        return false
    inbox(got).as_strview().eq(want)

# A fresh read-only fd on `path` reads exactly `want`.
fn file_is(path: StrView, want: StrView) -> bool
    let fd: i64 = open_path(path, O_RDONLY, 420)
    if fd < 0
        return false
    let same: bool = takes(fd as i32, 64, want) and takes(fd as i32, 64, "")
    sys_close(fd as i32) == 0 and same

fn main() -> i32
    let base: i64 = heap_live()
    if fs_process_start(1) != 0
        return 1
    if open_path("/log", O_WRONLY | O_CREAT | O_APPEND, 420) != 3 or not write_text(3, "p0;")
        return 2
    if not spawn_from(1, 2, SpawnStdio { stdin: 0, stdout: 3, stderr: 3 })
        return 3
    if fs_process_select(2) != 0 or not is_fs_fd(1) or not is_fs_fd(2) or is_fs_fd(0) or is_fs_fd(3)
        return 4
    if not write_text(1, "out;") or not write_text(2, "err;")
        return 5
    if fs_process_select(1) != 0 or not file_is("/log", "p0;out;err;")
        return 6
    if not write_text(3, "p1;")
        return 7
    if fs_process_select(2) != 0 or not write_text(1, "c1;")
        return 8
    if fs_process_end() != 2 or fs_process_select(1) != 0
        return 9
    if not write_text(3, "p2;") or sys_close(3) != 0
        return 10
    if not file_is("/log", "p0;out;err;p1;c1;p2;")
        return 11
    # one offset
    if open_path("/o", O_WRONLY | O_CREAT, 420) != 3
        return 12
    if not spawn_from(1, 2, SpawnStdio { stdin: 0, stdout: 3, stderr: 2 })
        return 13
    if fs_process_select(2) != 0 or not write_text(1, "ab") or fs_process_end() != 1
        return 14
    if fs_process_select(1) != 0 or not write_text(3, "cd") or sys_close(3) != 0
        return 15
    if not file_is("/o", "abcd")
        return 16
    # stdin from a file, after the parent's reads
    if open_path("/a", O_RDONLY, 420) != 3 or not takes(3, 2, "al")
        return 17
    if not spawn_from(1, 2, SpawnStdio { stdin: 3, stdout: 1, stderr: 2 })
        return 18
    if fs_process_select(2) != 0 or not takes(0, 64, "pha")
        return 19
    if sys_close(0) != 0 or is_fs_fd(0) or fs_process_end() != 0
        return 20
    if fs_process_select(1) != 0 or not takes(3, 64, "") or sys_close(3) != 0
        return 21
    # an O_TRUNC save: its last close commits, in whichever process
    if open_path("/b", O_WRONLY | O_TRUNC, 420) != 3
        return 22
    if not spawn_from(1, 2, SpawnStdio { stdin: 0, stdout: 3, stderr: 2 })
        return 23
    if sys_close(3) != 0 or not file_is("/b", "bravo")
        return 24
    if fs_process_select(2) != 0 or not write_text(1, "new") or fs_process_end() != 1
        return 25
    if fs_process_select(1) != 0 or not file_is("/b", "new")
        return 26
    if open_path("/b", O_WRONLY | O_TRUNC, 420) != 3
        return 27
    if not spawn_from(1, 2, SpawnStdio { stdin: 0, stdout: 3, stderr: 2 }) or sys_close(3) != 0
        return 28
    if fs_process_select(2) != 0 or fs_process_end() != 1
        return 29
    if fs_process_select(1) != 0 or not file_is("/b", "")
        return 30
    if fs_process_end() != 0 or heap_live() != base or stub_open_holds() != 0
        return 31
    0
"""

FILE_STDIO_CLAIMS = {1: "init gets a table", 2: "open an appending log and write it",
                     3: "spawn with stdout and stderr = the log", 4: "the child's fds 1 and 2 are the file",
                     5: "the child writes both", 6: "the parent sees the running child's log grow",
                     7: "the parent appends", 8: "the child appends after it",
                     9: "the child's exit closes its two fds", 10: "the parent writes and closes",
                     11: "the log has every write, in order", 12: "open a file without O_APPEND",
                     13: "spawn with stdout = it", 14: "the child writes and exits",
                     15: "the parent writes at the shared offset", 16: "the child's bytes, then the parent's",
                     17: "the parent reads part of /a", 18: "spawn with stdin = it",
                     19: "the child reads on from the parent's offset",
                     20: "closing the child's fd 0 makes it the console again",
                     21: "the parent's fd is at the end", 22: "an O_TRUNC save of /b",
                     23: "spawn with stdout = it", 24: "the parent's close is not the last: /b as it was",
                     25: "the child writes and exits", 26: "the child's exit committed the save",
                     27: "another O_TRUNC save", 28: "handed to a child, closed by the parent",
                     29: "the child writes nothing and exits", 30: "the save committed: /b is empty",
                     31: "nothing leaked"}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_spawn_hands_the_child_an_open_file(compiler, tmp_path):
    rc = fdt._run(compiler, tmp_path, FILE_STDIO, FS_MODULES)
    assert rc == 0, f"{compiler}: {FILE_STDIO_CLAIMS.get(rc, f'exit {rc}')}"


# A pool file handed to a child while the pool's thread makes a call on it.
# The thread works on a copy (fs/file_op.ritz) and never reaches the fd: the
# open file takes the copy back, through whichever holder settles it first,
# and the op id names a row of the one kernel-wide table, which the parent's
# op fd and the open file each hold once. So the child may get the file with
# the call in flight. Two holders can wait on that call at once; the one that
# wakes second finds it taken back and its row maybe reused, so a holder's
# wait must follow the file, not the id it started waiting on.
POOL_STUBS = {
    "fs/kfs.ritz": fdt.KFS_STUB.replace(
        "pub fn kfs_is_durable(path: StrView) -> bool\n    false",
        "pub fn kfs_is_durable(path: StrView) -> bool\n"
        "    path.len > 5 and *path.ptr == 47 and *(path.ptr + 1) == 118 and *(path.ptr + 4) == 47"),
    "fs/pool_fd.ritz": fdt.POOL_FD_STUB
        .replace("pub fn pool_fd_open(path: StrView, flags: i32, mode: u32) -> Result<PoolFd, Errno>\n"
                 "    Err(Errno.NoDev)",
                 "pub fn pool_fd_open(path: StrView, flags: i32, mode: u32) -> Result<PoolFd, Errno>\n"
                 "    Ok(PoolFd.File(PoolOpen { deferred: false, wrote: false }))")
        .replace("    pub fn write(self: @&PoolOpen, off: u64, data: [u8], flags: i32, mark: @&SyncMark) -> Result<PoolWrite, Errno>\n"
                 "        Err(Errno.Io)",
                 "    pub fn write(self: @&PoolOpen, off: u64, data: [u8], flags: i32, mark: @&SyncMark) -> Result<PoolWrite, Errno>\n"
                 "        if off + data.len as u64 > 64\n"
                 "            return Err(Errno.NoSpc)\n"
                 "        var i: i64 = 0\n"
                 "        while i < data.len\n"
                 "            g_pool[off as i64 + i] = data[i]\n"
                 "            i += 1\n"
                 "        if off + data.len as u64 > g_pool_size\n"
                 "            g_pool_size = off + data.len as u64\n"
                 "        self.wrote = true\n"
                 "        Ok(PoolWrite { at: off, count: data.len as u64 })")
        .replace("    pub fn close(self: PoolOpen, path: StrView, flags: i32, commits: bool) -> Result<(), Errno>\n"
                 "        Err(Errno.Io)",
                 "    pub fn close(self: PoolOpen, path: StrView, flags: i32, commits: bool) -> Result<(), Errno>\n"
                 "        Ok(())")
        + "\n# The one pool file's bytes: every /var path is it.\n"
          "var g_pool: [64]u8\n"
          "var g_pool_size: u64 = 0\n\n"
          "pub fn pool_reset()\n"
          "    g_pool_size = 0\n\n"
          "pub fn pool_is(want: StrView) -> bool\n"
          "    if g_pool_size != want.len as u64\n"
          "        return false\n"
          "    var i: i64 = 0\n"
          "    while i < want.len\n"
          "        if g_pool[i] != *(want.ptr + i)\n"
          "            return false\n"
          "        i += 1\n"
          "    true\n",
    "fs/pool_glue.ritz": "# A wait for the pool's thread is the test's (test_park).\n"
                         "extern fn test_park() -> bool\n\n"
                         "pub fn kfs_call_park() -> bool\n"
                         "    test_park()\n",
}

POOL_OP_STDIO = PIPE_FD_PRELUDE + """\
import fs.file_op { FileOpKind, file_ops_serve, file_op_run_next, file_op_queued }
import fs.pool_fd { pool_reset, pool_is }

var g_parks: i32 = 0

fn write_text(fd: i32, s: StrView) -> bool
    sys_fs_write(fd, s.ptr, s.len() as u64) == s.len()

fn spawn_from(parent: u64, pid: u64, map: SpawnStdio) -> bool
    if fs_process_start(pid) != 0 or fs_process_select(parent) != 0
        return false
    match fs_process_give_stdio(pid, CHILD_SLOT, map)
        Ok(_) => true
        Err(_) => false

# The current process's write of `s` to `fd`, handed to the pool's thread.
fn start_write(fd: i32, s: StrView, owner: u32) -> Option<i32>
    fs_op_start(fd, OpAsk { kind: FileOpKind.Write, data: span_from_strview(s), len: s.len(), at: None, owner: owner })

# The scheduler, while a process waits for the pool's thread. The first wait
# is the parent's: the child runs and waits on the same call. The second is
# the child's: the thread makes the call and the child wakes first. A third
# is a wait on a call already taken back, which would never end: false.
pub fn test_park() -> bool
    g_parks += 1
    if g_parks == 1
        if fs_process_select(2) != 0 or not write_text(1, "de")
            return false
        return fs_process_select(1) == 0
    if g_parks == 2
        return file_op_run_next()
    false

fn main() -> i32
    let base: i64 = heap_live()
    if fs_process_start(1) != 0
        return 15
    file_ops_serve()
    # the call done but not taken back when the file is handed over
    if open_path("/var/a", O_WRONLY | O_CREAT, 420) != 3
        return 2
    let op: i32 = start_write(3, "abc", 1).unwrap_or(-1)
    if op != 4 or not file_op_run_next()
        return 3
    if not spawn_from(1, 2, SpawnStdio { stdin: 0, stdout: 3, stderr: 2 })
        return 4
    if fs_process_select(2) != 0 or not write_text(1, "de") or fs_process_end() != 1
        return 5
    if fs_process_select(1) != 0 or n_of(fs_op_result(op, inbox(64))) != 3 or sys_close(op) != 0
        return 6
    if not write_text(3, "XY") or sys_close(3) != 0 or not pool_is("abcdeXY")
        return 7
    # the call still running, its op fd closed, both holders waiting on it
    pool_reset()
    if open_path("/var/b", O_WRONLY | O_CREAT, 420) != 3
        return 8
    if start_write(3, "abc", 1).unwrap_or(-1) != 4 or sys_close(4) != 0
        return 9
    if not spawn_from(1, 2, SpawnStdio { stdin: 0, stdout: 3, stderr: 2 })
        return 10
    if not write_text(3, "XY") or g_parks != 2
        return 11
    if not pool_is("abcdeXY") or file_op_queued()
        return 12
    if fs_process_select(2) != 0 or fs_process_end() != 1 or fs_process_select(1) != 0
        return 13
    if sys_close(3) != 0 or fs_process_end() != 0 or heap_live() != base
        return 14
    0
"""

POOL_OP_STDIO_CLAIMS = {15: "init gets a table", 2: "open a pool file",
                        3: "a write to it goes to the pool's thread, which makes it",
                        4: "the file is handed to a child before it takes the call back",
                        5: "the child takes it back and writes after it",
                        6: "the parent's op fd still has the call's result",
                        7: "the parent writes after the child: every byte in order",
                        8: "open another", 9: "a write starts and its op fd is closed",
                        10: "the file is handed to a child with the call running",
                        11: "parent and child both wait on the call, and both wake",
                        12: "the call's bytes, the child's, the parent's; nothing queued",
                        13: "the child exits", 14: "nothing leaked",
                        1: "a holder waited on a call another holder had taken back (unreachable)"}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_file_handed_over_with_a_pool_call_in_flight(compiler, tmp_path):
    rc = fdt._run(compiler, tmp_path, POOL_OP_STDIO, FS_MODULES, POOL_STUBS)
    assert rc == 0, (f"{compiler}: " + POOL_OP_STDIO_CLAIMS.get(
        rc, f"exit {rc}"))


# A rename by a process that holds a shared file only at its stdio: the
# file follows it, as an fd at 3 or above does, and the child's two fds on
# it (stdout and stderr from one parent fd) are one file, renamed once.
RENAME_STUBS = {
    "fs/kfs.ritz": fdt.KFS_STUB.replace(
        "pub fn kfs_rename(from: StrView, to: StrView) -> Result<(), Errno>\n    Err(Errno.NoEnt)",
        "pub fn kfs_rename(from: StrView, to: StrView) -> Result<(), Errno>\n    Ok(())"),
}

RENAME_STDIO = PIPE_FD_PRELUDE + """\
import fs.vfs { O_TRUNC }

fn write_text(fd: i32, s: StrView) -> bool
    sys_fs_write(fd, s.ptr, s.len() as u64) == s.len()

fn spawn_from(parent: u64, pid: u64, map: SpawnStdio) -> bool
    if fs_process_start(pid) != 0 or fs_process_select(parent) != 0
        return false
    match fs_process_give_stdio(pid, CHILD_SLOT, map)
        Ok(_) => true
        Err(_) => false

fn file_is(path: StrView, want: StrView) -> bool
    let fd: i64 = open_path(path, O_RDONLY, 420)
    if fd < 0
        return false
    let got: i64 = sys_fs_read(fd as i32, @g_out[0], 64)
    sys_close(fd as i32) == 0 and got == want.len() and inbox(got).as_strview().eq(want)

fn main() -> i32
    let base: i64 = heap_live()
    if fs_process_start(1) != 0
        return 15
    if open_path("/o", O_WRONLY | O_CREAT | O_TRUNC, 420) != 3
        return 2
    if not spawn_from(1, 2, SpawnStdio { stdin: 0, stdout: 3, stderr: 3 }) or sys_close(3) != 0
        return 3
    if fs_process_select(2) != 0 or not write_text(1, "hi") or not write_text(2, "!")
        return 4
    match sys_rename("/o", "/n")
        Ok(_) => pass
        Err(_) => return 5
    if fs_process_end() != 2 or fs_process_select(1) != 0
        return 6
    if not file_is("/n", "hi!")
        return 7
    if fs_process_end() != 0 or heap_live() != base
        return 8
    0
"""

RENAME_STDIO_CLAIMS = {15: "init gets a table", 2: "open an O_TRUNC save of /o",
                       3: "hand it to a child's stdout and stderr; the parent closes its fd",
                       4: "the child writes both", 5: "the child renames /o to /n",
                       6: "the child exits", 7: "its exit committed the save at /n",
                       8: "nothing leaked"}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_rename_moves_a_file_held_at_stdio(compiler, tmp_path):
    rc = fdt._run(compiler, tmp_path, RENAME_STDIO, FS_MODULES, RENAME_STUBS)
    assert rc == 0, f"{compiler}: " + RENAME_STDIO_CLAIMS.get(rc, f"exit {rc}")


def test_every_walk_of_open_files_reaches_fds_0_to_2():
    # A spawn can hand a file to a child's 0-2, so a walk that changes every
    # open file starts at 0; one held at two of a process's fds is changed
    # at the first.
    fs = KERNEL_SRC / "fs" / "syscall.ritz"
    assert "in 3..p.fds.cap()" not in fs.read_text()
    assert "fs_first_holder(p, fd)" in _fn(fs, "collect_moves")


# --- O_NONBLOCK (fcntl) --------------------------------------------------------------

# A pipe end's flag is the open file's: a child the end was handed to sees
# it, and the pipe's other end does not. F_SETFL changes nothing else, and
# refuses a file whose reads would wait whatever the flag said.
NONBLOCK = PIPE_FD_PRELUDE + """\
import fs.vfs { O_RDWR, O_NONBLOCK, O_APPEND }

# fd's flags, or the Errno's (negative) value.
fn flags_of(fd: i32) -> i32
    match fs_fd_flags(fd)
        Ok(flags) => flags
        Err(e) => e as i32

# 0, or the Errno's (negative) value.
fn set_flags(fd: i32, flags: i32) -> i32
    match fs_set_fd_flags(fd, flags)
        Ok(_) => 0
        Err(e) => e as i32

fn main() -> i32
    if fs_process_start(1) != 0
        return 1
    let f: PipeFds = open_pipe()
    if flags_of(f.read) != O_RDONLY or flags_of(f.write) != O_WRONLY
        return 2
    if fs_pipe_nonblocking(f.read) or fs_pipe_nonblocking(f.write)
        return 3
    if set_flags(f.read, O_NONBLOCK) != 0 or flags_of(f.read) != O_NONBLOCK
        return 4
    if not fs_pipe_nonblocking(f.read) or fs_pipe_nonblocking(f.write)
        return 5
    if set_flags(f.write, O_WRONLY | O_NONBLOCK) != 0 or flags_of(f.write) != (O_WRONLY | O_NONBLOCK)
        return 6
    if set_flags(f.write, O_WRONLY) != 0 or flags_of(f.write) != O_WRONLY or not fs_pipe_nonblocking(f.read)
        return 7
    # the child's fd 0 is the same open file
    if fs_process_start(2) != 0 or fs_process_select(1) != 0
        return 8
    match fs_process_give_stdio(2, CHILD_SLOT, SpawnStdio { stdin: f.read, stdout: 1, stderr: 2 })
        Ok(_) => pass
        Err(_) => return 8
    if fs_process_select(2) != 0 or not fs_pipe_nonblocking(0) or set_flags(0, 0) != 0
        return 9
    if fs_process_end() != 1 or fs_process_select(1) != 0 or fs_pipe_nonblocking(f.read)
        return 10
    # a new pipe in a freed slot starts blocking
    if set_flags(f.read, O_NONBLOCK) != 0 or sys_close(f.read) != 0 or sys_close(f.write) != 0
        return 11
    let g: PipeFds = open_pipe()
    if fs_pipe_nonblocking(g.read) or fs_pipe_nonblocking(g.write)
        return 12
    # a file keeps the flag, and its open flags less the creation ones
    let w: i32 = open_path("/w", O_WRONLY | O_CREAT | O_APPEND, 420) as i32
    if flags_of(w) != (O_WRONLY | O_APPEND)
        return 13
    if set_flags(w, O_WRONLY | O_APPEND | O_NONBLOCK) != 0 or flags_of(w) != (O_WRONLY | O_APPEND | O_NONBLOCK)
        return 14
    if set_flags(w, O_WRONLY) != Errno.Inval as i32 or flags_of(w) != (O_WRONLY | O_APPEND | O_NONBLOCK)
        return 15
    # the console cannot honour it; clearing what is clear is fine
    if flags_of(0) != O_RDWR or set_flags(0, O_RDWR | O_NONBLOCK) != Errno.Inval as i32 or set_flags(0, O_RDWR) != 0
        return 16
    if flags_of(40) != Errno.BadF as i32 or set_flags(40, 0) != Errno.BadF as i32 or flags_of(-1) != Errno.BadF as i32
        return 17
    0
"""

NONBLOCK_CLAIMS = {1: "init gets a table", 2: "a pipe end's flags are its direction",
                   3: "a new pipe blocks", 4: "F_SETFL sets the read end's O_NONBLOCK",
                   5: "and not the write end's", 6: "F_SETFL on the write end",
                   7: "clearing one end leaves the other", 8: "hand the read end to a child",
                   9: "the child's fd is the same open file", 10: "and what it clears is clear in the parent",
                   11: "set it again and close the pipe", 12: "a new pipe does not inherit it",
                   13: "a file's flags, O_CREAT left out", 14: "a file keeps O_NONBLOCK",
                   15: "a changed O_APPEND is Inval and changes nothing",
                   16: "the console refuses O_NONBLOCK", 17: "an fd that is not open is BadF"}


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_nonblock_belongs_to_the_open_file(compiler, tmp_path):
    rc = fdt._run(compiler, tmp_path, NONBLOCK, FS_MODULES)
    assert rc == 0, f"{compiler}: {NONBLOCK_CLAIMS.get(rc, f'exit {rc}')}"


# --- the syscall layer (source pins) ------------------------------------------------

RUNTIME = KERNEL_SRC / "syscall" / "runtime"
FILE = RUNTIME / "file.ritz"
POLL = RUNTIME / "poll.ritz"
PIPE_RT = RUNTIME / "pipe.ritz"
PROCESS = RUNTIME / "process.ritz"
ENTRY = RUNTIME / "entry.ritz"
NUMBERS = RITZLIB / "harland" / "abi.ritz"


def test_pipe_and_spawn_io_match_the_native_numbers():
    nums = NUMBERS.read_text()
    assert re.search(r"^\s*Pipe = 0x116\b", nums, re.M)
    m = re.search(r"^\s*SpawnIo = (0x[0-9A-Fa-f]+)\b", nums, re.M)
    assert m, "no SpawnIo in enum Syscall"
    entry = ENTRY.read_text()
    assert re.search(r"Syscall\.Pipe\b.*sys_pipe_handler", entry)
    assert re.search(r"Syscall\.SpawnIo\b.*sys_spawn_io_handler", entry)
    # ritzlib's copy of the numbers (test_harland_syscall_dispatch diffs all of them)
    sys = (RITZLIB / "sys.ritz").read_text()
    assert re.search(r"const SYS_PIPE: i64 = 0x116\b", sys)
    assert re.search(rf"const SYS_SPAWN_IO: i64 = {m.group(1)}\b", sys)


def test_spawn_io_record_is_mirrored_field_for_field():
    # The kernel copies the caller's SpawnIo by value (sizeof in
    # uptr_check_read) and the userland ritzlib mirror builds it, so the two
    # definitions must have the same shape: stdio, the cap count and thirty-two
    # packed handles, the job, the environment's count, the flags, then the
    # environment's pointer.

    kernel = (KERNEL_SRC / "fs" / "syscall.ritz").read_text()
    lib = (RITZLIB / "command.ritz").read_text()
    for name, text in (("kernel", kernel), ("ritzlib", lib)):
        assert re.search(
            r"struct SpawnIo\s*\n\s+stdio: SpawnStdio\s*\n\s+caps: SpawnCaps\s*\n\s+job: u64\s*\n\s+envc: i32\s*\n\s+flags: u32\s*\n\s+envp: u64\s*\n", text), name
        assert re.search(
            r"struct SpawnCaps\s*\n\s+count: u32\s*\n\s+handles: \[32\]u64\s*\n", text), name
    assert "SPAWN_CAP_MAX: i32 = 32" in kernel
    # ritzlib's limit lives in ritzlib.cap, beside seeded_handle, and
    # command.ritz checks the seed list against it.
    assert "SPAWN_SEEDS_MAX: u32 = 32" in (RITZLIB / "cap.ritz").read_text()
    assert "self.caps.count >= SPAWN_SEEDS_MAX" in lib


def test_a_shared_open_file_stays_on_the_bsp():
    # A file a spawn handed to a child is one FsFile two processes reach: an
    # AP may read or write it only while one process holds it, and never
    # closes it (the last close frees its record from the kernel heap).
    fs = KERNEL_SRC / "fs" / "syscall.ritz"
    assert "fs_file_is_shared(p, fd)" in _fn(fs, "fs_read_is_local")
    assert "fs_file_is_shared(p, fd)" in _fn(fs, "fs_write_is_local")
    assert "fs_shared_of(p, fd).is_some()" in _fn(fs, "fs_close_is_local")


def test_pipe_syscalls_run_on_the_callers_cpu():
    # Pipe is local while the table has room for its two fds, and the calls
    # that take an fd are local when it is a pipe end, so all are decided per
    # call and never marked (docs/SMP_USER.md §2). An exit and a spawn are
    # marked, and move themselves to the BSP when a pipe end is in it.
    local = set(re.findall(r"syscall_mark_local\(Syscall\.(\w+)\)", ENTRY.read_text()))
    assert "fs_pair_is_local()" in _fn(KERNEL_SRC / "syscall" / "callsite.ritz", "call_runs_local")
    fs = KERNEL_SRC / "fs" / "syscall.ritz"
    for rule in ("fs_read_is_local", "fs_write_is_local", "fs_close_is_local"):
        assert "is_queue_fd(fd)" in _fn(fs, rule), rule
    reach = {"Pipe", "Read", "Write", "Close", "Fstat", "Fcntl", "ReadNow", "WriteNow"}
    assert not (local & reach), local & reach
    assert "Poll" in local
    # Only an fd that is closed, the console or the null device ends anywhere.
    ends = _fn(fs, "fs_ends_here")
    assert "p.fds.kind(fd).is_none() or fs_kind_is(p, fd, FdKind.Stdio)" in ends
    assert "if not own and not fs_is_null(p, fd)\n            return false" in ends
    assert "fs_ends_here()" in _fn(PROCESS, "exits_alone")
    leave = _fn(PROCESS, "exit_process")
    alone = leave.index("cpu_index() == PROC_BSP_CPU or ends_tied or not exits_alone(me)")
    assert alone < leave.index("to_bsp(Syscall.Exit)") < leave.index("exit_bsp_rows(")
    assert re.search(r"if fs_is_pipe\(p, src\) or [^\n]*\n            return false", _fn(fs, "fs_gives_stdio_here"))
    plan = _fn(PROCESS, "plan_builds_anywhere")
    assert "Some(map) => fs_gives_stdio_here(map)" in plan and "if not stdio_here or" in plan
    spawn = _fn(PROCESS, "spawn_where_it_can")
    assert spawn.index("if anywhere") < spawn.index("to_bsp(plan.call)") < spawn.rindex("spawn_built(")
    assert "sched_forward()" in _fn(PROCESS, "to_bsp")


def test_read_write_close_route_pipe_fds_before_the_console():
    for name, call in (("sys_read_handler", "pipe_read_wait("), ("sys_write_handler", "pipe_write_wait(")):
        body = _fn(FILE, name)
        assert call in body, f"{name} never reaches the pipe"
        # before the console path, so a redirected 0-2 reaches the pipe
        console = "tty_console_read(" if name == "sys_read_handler" else "console_write("
        assert body.index(call) < body.index(console), name
    assert "fs_pipe_end(fd)" in _fn(FILE, "sys_close_handler")
    # a redirected stdio fd is no terminal
    assert "is_pipe_fd(" in _fn(FILE, "tty_fd_ok")


def test_blocking_pipe_io_parks_and_every_change_wakes():
    text = PIPE_RT.read_text()
    for name in ("pipe_read_wait", "pipe_write_wait"):
        body = _fn(PIPE_RT, name)
        assert "pipe_park(@end)" in body, name
        assert "disable_interrupts()" in body, f"{name}: check and park must be atomic"
        assert "not pipe_may_wait(@end)" in body, f"{name}: told to exit, or O_NONBLOCK, must not wait"
        assert "pipe_changed_on(end.pipe)" in body, name
    # Announce, look again, then sleep: the other end may be on another CPU
    park = _fn(PIPE_RT, "pipe_park")
    steps = [park.index(s) for s in ("proc_block(BLOCK_PIPE", "end.ready()", "proc_unblock_current()", "sched_block()")]
    assert steps == sorted(steps), "a wake between the check and the park is lost"
    may_wait = _fn(PIPE_RT, "pipe_may_wait")
    assert "proc_reap_pending(" in may_wait and "not end.nonblocking()" in may_wait
    changed = _fn(PIPE_RT, "wake_waiters")
    assert changed.index("fence()") < changed.index("proc_wake_tagged(BLOCK_PIPE")
    assert "proc_wake(BLOCK_PIPE)" in changed and "waitset_pipes_changed()" in changed
    assert "BLOCK_PIPE" in (KERNEL_SRC / "proc" / "table.ritz").read_text()
    # close and exit release ends: both wake
    assert "pipe_changed_on(end.pipe)" in _fn(FILE, "sys_close_handler")
    rows = _fn(PROCESS, "exit_bsp_rows")
    assert rows.index("fs_process_end()") < rows.index("pipe_changed()")
    assert "sys_pipe_handler" in text


def test_pipe_changed_keeps_the_callers_interrupt_state():
    # A Ctrl-C (tty/console.ritz) or a ring-3 fault kills the running process
    # from its IRQ or exception handler: sys_exit_impl runs on that stack
    # (CPU 0's IST2 for the USB keyboard's MSI-X vector) with IF clear, and
    # must keep it clear. An `sti` in pipe_changed, which exit calls, let the
    # next IST2 interrupt start again at that stack's top, over the exit
    # path's frames: a ret to garbage (CS 8, RSP in IST2) once in a few USB
    # keyboard boots, at the `spin` Ctrl-C.
    changed = _fn(PIPE_RT, "wake_waiters")
    assert "interrupts_enabled()" in changed, "pipe_changed must save IF before its cli"
    # the only sti is the conditional one restoring what the caller had
    lines = [ln.strip() for ln in changed.splitlines()]
    sti = [i for i, ln in enumerate(lines) if ln == "enable_interrupts()"]
    assert sti, "pipe_changed never restores IF"
    for i in sti:
        assert lines[i - 1].startswith("if "), f"unconditional enable_interrupts() in pipe_changed: {lines[i - 1]!r}"


def test_poll_reports_and_waits_for_pipe_fds():
    revents = _fn(POLL, "poll_revents")
    assert "pipe_revents(" in revents
    ends = _fn(POLL, "pipe_revents")
    assert "pipe_readable(" in ends and "pipe_writable(" in ends
    # a pipe check first: fd 0 may be a pipe
    assert revents.index("fs_pipe_end(") < revents.index("fd == 0")
    check = _fn(POLL, "poll_check")
    assert check.index("waitset_watch_pipes(") < check.index("poll_fill(")


def test_every_user_spawn_hands_over_stdio():
    begin = _fn(PROCESS, "spawn_child_begin")
    assert begin.index("fs_process_start(") < begin.index("fs_process_give_stdio(")
    # a process's spawns carry a map; a kernel spawn (netd, its respawn in
    # the dying netd's exit) carries none and the child keeps the console
    assert "spawn_stdio_inherit())" not in begin
    assert "stdio: Some(spawn_stdio_inherit())" in _fn(PROCESS, "spawn_and_block")
    assert "stdio: Some(spawn_stdio_inherit())" in _fn(PROCESS, "sys_spawn_bg_handler")
    assert "stdio: Some(rec.stdio)" in _fn(PROCESS, "sys_spawn_io_handler")
    assert "plan.stdio" in _fn(PROCESS, "spawn_built")
    assert "stdio: None, caps: spawn_caps_empty()" in _fn(PROCESS, "kernel_plan")
    assert "kernel_plan(" in _fn(PROCESS, "process_spawn_program")
    io = _fn(PROCESS, "sys_spawn_io_handler")
    # the record (stdio and seed capabilities) is copied out of user memory
    # before any page-table switch
    assert "uptr_check_read(" in io and "SpawnIo" in io


def test_init_runs_the_pipe_test():
    init = (INDIUM / "src" / "init.ritz").read_text()
    assert re.search(r'run_test\("/test/pipe_test",\s*"pipe_test",\s*0\)', init)
    toml = (INDIUM.parent / "harland" / "tier1" / "ritz.toml").read_text()
    assert 'name = "pipe_test"' in toml
