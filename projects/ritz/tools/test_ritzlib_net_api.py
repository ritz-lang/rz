"""ritzlib.net takes views, spans and references, not raw pointers (AGAST #3835).

#1483 gave ritzlib.net a StrView / Span / Result API (socket_bind,
socket_connect, socket_send_all, socket_send_str, socket_recv_into) and
kept the older raw forms for their callers. #3835 ports those callers and,
per Aaron's ruling that raw `*u8` entry points are not kept as wrappers,
deletes the raw forms:

1. socket_send / socket_recv (a `*u8` buffer and a length), socket_bind_any,
   and socket_send_string (a `*String` and a bare i64) are gone.
2. socket_connect_timeout takes `@&Socket` and a StrView address, and
   returns Result<(), i32> with the errno, not -1/-2/-3 categories.
3. No `pub fn` in net.ritz takes a `*u8` parameter, except the sys_*
   syscall shims, whose pointer arguments are the kernel ABI.

#3880 finishes the job for the Socket handle itself:

4. No fn in net.ritz takes a raw `*Socket`.  close, listen, accept,
   accept_nonblock, set_opt_int, set_reuseaddr/reuseport/nodelay and
   set_io_timeout take `@&Socket` and return Result<(), i32> or
   Result<Socket, i32> (SIGNATURES), not 0-or-negative-errno or a Socket
   whose fd < 0 means "failed".

#4298 moves every Err to ritzlib.errno's `Errno` (as #4248 did for fs):

5. No pub fn in net.ritz returns `Result<_, i32>`; socket_tcp /
   socket_tcp_nonblock / socket_udp return Result<Socket, Errno> instead
   of a Socket whose fd < 0 means "failed", and the epoll wrappers return
   Result instead of 0-or-negative-errno.  Outside the sys_* shims no pub
   fn body has a `return -1` / `return null` sentinel.

These are text checks on the source, so they cost no compile. What the fns
do is covered by ritzlib/tests/test_net_api.ritz.
"""

import re
import sys
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parent))
from case_table import assert_rows  # noqa: E402

RITZ_ROOT = Path(__file__).resolve().parent.parent
WORKSPACE = RITZ_ROOT.parent.parent
NET = RITZ_ROOT / "ritzlib" / "net.ritz"

DELETED = [
    "socket_send",
    "socket_recv",
    "socket_bind_any",
    "socket_send_string",
    # The i32-fd epoll fns: an Epoll owns its descriptor.
    "epoll_create",
    "epoll_add",
    "epoll_del",
    "epoll_mod",
    "epoll_wait_events",
]

# Build output, not source.
SKIP_PARTS = {"build", ".git", "node_modules", "__pycache__", "out"}

PUB_FN = re.compile(r"^\s*pub fn (\w+)\((.*)\)\s*(?:->.*)?$", re.MULTILINE)


def _pub_fns():
    """(name, params) for every `pub fn` in net.ritz, impl methods included."""
    return [(m.group(1), m.group(2)) for m in PUB_FN.finditer(NET.read_text())]


def test_pub_fn_scan_sees_the_api():
    """The guard below is only as good as its scan: it must see real fns."""
    names = {name for name, _ in _pub_fns()}
    assert {"bind", "connect_timeout", "send"} <= names


def test_no_raw_u8_parameter_outside_syscall_shims():
    offenders = [
        f"{name}({params})"
        for name, params in _pub_fns()
        if not name.startswith("sys_") and re.search(r":\s*\*u8\b", params)
    ]
    assert offenders == []


ANY_FN = re.compile(r"^\s*(?:pub\s+)?fn (\w+)\((.*)\)\s*(?:->.*)?$", re.MULTILINE)


def test_no_raw_socket_pointer_parameter_outside_syscall_shims():
    """#3880: no fn in net.ritz, impl methods and private fns included, takes
    a raw `*Socket`; a Socket is borrowed as `@Socket` or `@&Socket`."""
    fns = [(m.group(1), m.group(2)) for m in ANY_FN.finditer(NET.read_text())]
    assert {"close", "accept", "bind"} <= {name for name, _ in fns}
    offenders = [
        f"{name}({params})"
        for name, params in fns
        if not name.startswith("sys_") and re.search(r":\s*\*Socket\b", params)
    ]
    assert offenders == []


# Every Socket entry point that can fail: a borrowed Socket in, a Result out
# (connect_timeout and the rest).  No 0-or-negative-errno i32 and no
# Socket with fd < 0 standing for an error.
SIGNATURES = [
    "pub fn connect_timeout(self: @&Socket, addr: StrView, port: i32, "
    "timeout_ms: i32) -> Result<(), Errno>",
    "pub fn close(self: @&Socket) -> Result<(), Errno>",
    "pub fn set_opt_int(self: @&Socket, level: i32, optname: i32, "
    "value: i32) -> Result<(), Errno>",
    "pub fn set_reuseaddr(self: @&Socket) -> Result<(), Errno>",
    "pub fn set_reuseport(self: @&Socket) -> Result<(), Errno>",
    "pub fn set_nodelay(self: @&Socket) -> Result<(), Errno>",
    "pub fn set_io_timeout(self: @&Socket, timeout_ms: i32) -> Result<(), Errno>",
    "pub fn listen(self: @&Socket, backlog: i32) -> Result<(), Errno>",
    "pub fn accept(self: @&Socket) -> Result<Socket, Errno>",
    "pub fn accept_nonblock(self: @&Socket) -> Result<Socket, Errno>",
    "pub fn socket_tcp() -> Result<Socket, Errno>",
    "pub fn socket_tcp_nonblock() -> Result<Socket, Errno>",
    "pub fn socket_udp() -> Result<Socket, Errno>",
    "pub fn bind(self: @&Socket, addr: StrView, port: i32) -> Result<(), Errno>",
    "pub fn connect(self: @&Socket, addr: StrView, port: i32) -> Result<(), Errno>",
    "pub fn send_all(self: @&Socket, data: Span<u8>) -> Result<i64, Errno>",
    "pub fn send_str(self: @&Socket, s: StrView) -> Result<i64, Errno>",
    "pub fn recv_into(self: @&Socket, buf: @&Vec<u8>, max: i64) -> Result<i64, Errno>",
    "pub fn new() -> Result<Epoll, Errno>",
    "pub fn add(self: @Epoll, fd: @Fd, events: u32) -> Result<(), Errno>",
    "pub fn del(self: @Epoll, fd: @Fd) -> Result<(), Errno>",
    "pub fn modify(self: @Epoll, fd: @Fd, events: u32) -> Result<(), Errno>",
    "pub fn wait(self: @Epoll, events: Span<EpollEvent>, timeout_ms: i32) -> Result<i64, Errno>",
]


def test_signature():
    def check(sig):
        head = sig.split("(")[0]
        m = re.search(rf"^\s*{re.escape(head)}\(.*$", NET.read_text(), re.MULTILINE)
        assert m, f"net.ritz has no `{head}(`"
        assert m.group(0).strip() == sig

    assert_rows(check, [(sig.split("(")[0][7:], (sig,)) for sig in SIGNATURES])


def _pub_fn_bodies(path):
    """(name, signature line, body text) for each top-level or impl `pub fn`."""
    lines = path.read_text().splitlines()
    out = []
    for i, line in enumerate(lines):
        m = re.match(r"^(\s*)pub fn (\w+)\(", line)
        if not m:
            continue
        indent = len(m.group(1))
        body = []
        for nxt in lines[i + 1:]:
            if nxt.strip() and len(nxt) - len(nxt.lstrip()) <= indent:
                break
            body.append(nxt)
        out.append((m.group(2), line, "\n".join(body)))
    return out


def test_no_i32_errno_result():
    """#4298: every Err in net.ritz's API is an Errno, not a bare number."""
    offenders = [sig for _, sig, _ in _pub_fn_bodies(NET) if re.search(r"Result<.*,\s*i32>", sig)]
    assert offenders == []


def test_no_sentinel_return_outside_syscall_shims():
    """#4298: no `return -1` / `return null` in a pub fn (sys_* shims aside)."""
    offenders = [
        name
        for name, _, body in _pub_fn_bodies(NET)
        if not name.startswith("sys_") and re.search(r"\breturn\s+(-1\b|null\b)", body)
    ]
    assert offenders == []


def test_raw_forms_are_deleted():
    """One test over the names: tools/tools_budget.toml caps the case count."""
    text = NET.read_text()
    present = [name for name in DELETED
               if re.search(rf"^\s*(pub\s+)?fn {name}\(", text, re.MULTILINE)]
    assert present == []


IMPORTS_NET = re.compile(r"^\s*import\s+ritzlib\.net\b", re.MULTILINE)


def _live_files():
    """net.ritz, the ritzlib reference, and every .ritz that imports ritzlib.net.

    Symlinks are skipped (a link would repeat its target).
    """
    yield NET
    yield RITZ_ROOT / "docs" / "STDLIB_REFERENCE.md"
    for path in WORKSPACE.joinpath("projects").rglob("*.ritz"):
        rel = path.relative_to(WORKSPACE)
        if SKIP_PARTS.intersection(rel.parts) or path.is_symlink():
            continue
        if path == NET or not path.is_file():
            continue
        if IMPORTS_NET.search(path.read_text(errors="replace")):
            yield path


def test_nothing_uses_a_deleted_raw_form():
    """No live source calls or imports, and the reference lists, a deleted fn."""
    alts = "|".join(DELETED)
    pat = re.compile(rf"(?<![\w.])({alts})\s*[(,}}]|`({alts})`")
    offenders = []
    for path in _live_files():
        for i, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
            if pat.search(line):
                offenders.append(f"{path.relative_to(WORKSPACE)}:{i}: {line.strip()}")
    assert offenders == []
