"""Tests for tools/standard_report.py (AGAST #1344).

docs/STANDARD.md's idiom rules (bool, Result, Option, raw pointers, impl,
ownership, aborting) are ADVISORY: no compiler refuses a violation yet. What
makes them more than opinion is that each one names a counting rule here, so
"how many violations does ritzlib have" is a command, not an argument
(#1344 acceptance; #1347 converts ritzlib against these counts).

One row per counting rule, each with the shape it must catch and the nearest
shape it must not; then the exemption syntax and the tree walk.

The per-module pins (the counts each converted module must hold) live in
test_standard_pins/, one file per module.  Add a new module pin as its own
new file there — never append it here (AGAST #4551).
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from case_table import assert_rows
from standard_report import (
    RULES,
    c_literal_breaches,
    c_literals_by_project,
    callers_by_project,
    count_c_literals,
    count_hand_built_spans,
    hand_built_spans_by_project,
    count_callers,
    exempt_apis,
    ratchet_breaches,
    scan_source,
    scan_tree,
    summarise,
)

pytestmark = pytest.mark.unit

TOOL = Path(__file__).with_name("standard_report.py")
STANDARD = Path(__file__).resolve().parent.parent / "docs" / "STANDARD.md"


def keys(text, path="lib/m.ritz"):
    """The (key, fn) of every non-exempt site in `text`."""
    return sorted((s.key, s.fn) for s in scan_source(text, path) if s.exempt is None)


# ---------------------------------------------------------------------------
# One row per counting rule: (source, expected non-exempt sites).
# Each rule has a hit and its nearest miss.
# ---------------------------------------------------------------------------

CASES = {
    # S-BOOL-2: a predicate's name, an integer return.
    "bool-return hit": (
        "pub fn str_is_empty(s: StrView) -> i32\n    1\n",
        [("bool-return", "str_is_empty")],
    ),
    "bool-return streq hit": (
        "pub fn streq(a: StrView, b: StrView) -> i32\n    1\n",
        [("bool-return", "streq")],
    ),
    "bool-return miss: returns bool": (
        "pub fn str_is_empty(s: StrView) -> bool\n    false\n",
        [],
    ),
    "bool-return miss: not a predicate name": (
        "pub fn str_len(s: StrView) -> i64\n    1\n",
        [],
    ),
    # A message's sequence number is a noun, not a C-style `streq`-like compare.
    "bool-return miss: seq is a sequence number": (
        "pub fn seq(self: @Message) -> u32\n    self.header.seq\n",
        [],
    ),
    # the C ctype names have no `_` to split on.
    "bool-return hit: isdigit": (
        "pub fn isdigit(c: u8) -> i32\n    1\n",
        [("bool-return", "isdigit")],
    ),
    "bool-return miss: isdigit returns bool": (
        "pub fn isdigit(c: u8) -> bool\n    false\n",
        [],
    ),
    "bool-return miss: an is-prefixed name with a digit or _": (
        "pub fn is2(c: u8) -> i32\n    1\npub fn isolate_x(c: u8) -> i32\n    1\n",
        [],
    ),
    # S-RESULT-1: an integer return with a negative literal returned.
    "sentinel-return hit": (
        "pub fn find(s: StrView, c: u8) -> i64\n    if s.len == 0\n        return -1\n    0\n",
        [("sentinel-return", "find")],
    ),
    "sentinel-return miss: no negative return": (
        "pub fn find(s: StrView, c: u8) -> i64\n    let d = 0 - 1\n    return 1\n",
        [],
    ),
    # S-RESULT-2: a bare integer status: a named negative code, or a
    # syscall's raw result passed straight through.
    "status-return hit: return -EINVAL": (
        "pub fn open_it(h: i32) -> i32\n    if h < 0\n        return -EINVAL\n    0\n",
        [("status-return", "open_it")],
    ),
    "status-return hit: syscallN passthrough": (
        "pub fn close_it(h: i32) -> i32\n    return syscall1(3, h as i64) as i32\n",
        [("status-return", "close_it")],
    ),
    "status-return hit: sys_* passthrough in a method": (
        (
            "struct R\n    fd: i32\n\nimpl R\n    pub fn submit(self: @R) -> i32\n"
            "        return sys_io_uring_enter(self.fd, 1, 0, 0)\n"
        ),
        [("status-return", "submit")],
    ),
    "status-return miss: -<digit> is sentinel-return's": (
        "pub fn find(s: StrView) -> i64\n    return -1\n",
        [("sentinel-return", "find")],
    ),
    # the same passthrough as the fn's trailing expression, no `return`.
    "status-return hit: a trailing sys_* passthrough": (
        "pub fn a(h: i32) -> i32\n    sys_close(h)\n",
        [("status-return", "a")],
    ),
    "status-return hit: a trailing syscallN passthrough after other lines": (
        "pub fn w(h: i32, n: i64) -> i64\n    let m: i64 = n + 1\n    syscall3(1, h as i64, 0, m)\n",
        [("status-return", "w")],
    ),
    "status-return miss: an infallible syscall's id, tail or return": (
        (
            "pub fn pid() -> i32\n    sys_getpid()\n"
            "pub fn uid() -> u32\n    return sys_getuid() as u32\n"
        ),
        [],
    ),
    "status-return miss: umask's old mask, which is no status": (
        "pub fn set_mask(mask: i32) -> i32\n    sys_umask(mask)\n",
        [],
    ),
    "status-return miss: a syscall inside a branch, not the tail": (
        "pub fn pick(h: i32) -> i32\n    if h > 3\n        sys_close(h)\n    h\n",
        [],
    ),
    "status-return miss: a trailing sys_ call with a Result return": (
        "pub fn a(h: i32) -> Result<(), Errno>\n    fd_unit(sys_close(h))\n",
        [],
    ),
    "status-return miss: Result return": (
        "pub fn close_it(h: i32) -> Result<i32, Errno>\n    return sys_close(h)\n",
        [],
    ),
    "status-return miss: a sys_ prefix in a longer name, or no call": (
        (
            "pub fn a(h: i32) -> i32\n    return my_sys_close(h)\n"
            "pub fn b(h: i32) -> i32\n    return sys_count\n"
        ),
        [],
    ),
    "status-return miss: private fn": (
        "fn close_it(h: i32) -> i32\n    return syscall1(3, h as i64) as i32\n",
        [],
    ),
    # the status shapes the rule could not see.  A negative a callee
    # returned, passed back up.
    "status-return hit: a callee's negative passed back up": (
        (
            "struct S\n    n: i32\n\nimpl S\n    pub fn init(self: @&S) -> i32\n"
            "        let ret = self.ring.init(256)\n        if ret < 0\n            return ret\n"
            "        self.n = 1\n        return 0\n"
        ),
        [("status-return", "init")],
    ),
    "status-return hit: `Err(e) => return -e.code()`": (
        (
            "pub fn wait(h: i32) -> i32\n    match enter(h)\n        Ok(_) => pass\n"
            "        Err(e) => return -e.code()\n    return 3\n"
        ),
        [("status-return", "wait")],
    ),
    "status-return hit: a trailing -1 arm": (
        "pub fn ready(h: i32) -> i32\n    match enter(h)\n        Ok(n) => n\n        Err(_) => -1\n",
        [("status-return", "ready")],
    ),
    "status-return hit: only ever returns 0": (
        "pub fn tick(h: i32) -> i32\n    if h > 3\n        return 0\n    flush(h)\n    0\n",
        [("status-return", "tick")],
    ),
    "status-return miss: a negative tested but a count returned": (
        "pub fn count(h: i32) -> i32\n    let n = probe(h)\n    if n < 0\n        return 0\n    n\n",
        [],
    ),
    "status-return miss: returns a value besides 0": (
        "pub fn closed(h: i32) -> i32\n    var c: i32 = 0\n    if h > 3\n        return 0\n    c\n",
        [],
    ),
    "status-return miss: a 0 tail inside a branch": (
        "pub fn pick(h: i32) -> i32\n    if h > 3\n        0\n    else\n        h\n",
        [],
    ),
    "status-return miss: an unrelated `x - 1` tail": (
        "pub fn prev(n: i32) -> i32\n    n - 1\n",
        [],
    ),
    # a raw `*T` inside a public callback type forces every callback
    # to take a raw pointer.
    "raw-ptr-param hit: a *T inside a fn-type parameter": (
        "pub fn spawn(h: i32, handler: fn(*Task) -> i32) -> bool\n    true\n",
        [("raw-ptr-param", "spawn")],
    ),
    "raw-ptr-param miss: a reference inside a fn-type parameter": (
        "pub fn spawn(h: i32, handler: fn(@&Task) -> TaskStep, hook: fn() -> bool) -> bool\n    true\n",
        [],
    ),
    # S-RESULT-3: a result written through a parameter.
    "out-param hit: :& StrView assigned": (
        (
            "struct S\n    n: i64\n\nimpl S\n"
            "    pub fn split_once(self: StrView, d: u8, before:& StrView, after:& StrView) -> i32\n"
            "        before.len = 0\n        after = self\n        1\n"
        ),
        [("out-param", "split_once"), ("out-param", "split_once")],
    ),
    "out-param hit: @&i32 written through *": (
        (
            "pub fn getname(h: i32, ip: @&i32, port: @&i32) -> i32\n"
            "    *ip = 1\n    *port += 2\n    1\n"
        ),
        [("out-param", "getname"), ("out-param", "getname")],
    ),
    "out-param hit: *i32 handed to a syscall": (
        "pub fn pipe_it(pipefd: *i32) -> i32\n    return syscall1(22, pipefd as i64) as i32\n",
        [("out-param", "pipe_it"), ("raw-ptr-param", "pipe_it"), ("status-return", "pipe_it")],
    ),
    "out-param hit: *(p + k) = x and p[i] = x": (
        "pub fn fill(p: **u8, q: *i64)\n    *(p + 1) = null\n    q[0] = 3\n",
        [("out-param", "fill"), ("out-param", "fill"),
         ("raw-ptr-param", "fill"), ("raw-ptr-param", "fill")],
    ),
    "out-param miss: only read, or compared": (
        "pub fn peek(n:& i64, m: @&i32) -> i64\n    if *m == 3\n        return n\n    n + 1\n",
        [],
    ),
    "out-param miss: a struct written through @&": (
        "pub fn grow(v: @&Vec<u8>)\n    v.len = 0\n",
        [],
    ),
    "out-param miss: a byte buffer handed to a syscall": (
        "pub fn rd(h: i32, buf: *u8) -> i64\n    let r = syscall3(0, h as i64, buf as i64, 4)\n    r\n",
        [("raw-ptr-param", "rd")],
    ),
    "out-param miss: an argv array handed to a syscall": (
        (
            "pub fn exec(path: StrView, argv: **u8) -> i32\n"
            "    return syscall3(59, path.ptr as i64, argv as i64, 0) as i32\n"
        ),
        [("raw-ptr-param", "exec"), ("status-return", "exec")],
    ),
    "out-param miss: only another variable assigned": (
        "pub fn f(out: @&i32) -> i32\n    let x = out\n    var y = 0\n    y = 1\n    1\n",
        [],
    ),
    # S-OPTION-1: a pointer or reference return with `return null`.
    "null-return hit": (
        "pub fn lookup(k: i64) -> *u8\n    return null\n",
        [("null-return", "lookup"), ("ptr-return", "lookup")],
    ),
    # An Option turned back into null on the way out is the same absence.
    "null-return hit: unwrap_or(null) returned": (
        "pub fn lookup(m: @Map, k: i64) -> *u8\n    if k < 0\n        return find(m, 0).unwrap_or(null)\n    m.base\n",
        [("null-return", "lookup"), ("ptr-return", "lookup")],
    ),
    "null-return hit: unwrap_or(null) tail": (
        "pub fn lookup(m: @Map, k: i64) -> *u8\n    find(m, k).unwrap_or(null)\n",
        [("null-return", "lookup"), ("ptr-return", "lookup")],
    ),
    "null-return hit: an arm returns null": (
        "pub fn lookup(m: @Map, k: i64) -> *u8\n    match find(m, k)\n        Some(p) => return p\n        None => return null\n",
        [("null-return", "lookup"), ("ptr-return", "lookup")],
    ),
    "null-return hit: null tail": (
        "pub fn lookup(m: @Map, k: i64) -> *u8\n    match find(m, k)\n        Some(p) => return p\n        None => pass\n    null\n",
        [("null-return", "lookup"), ("ptr-return", "lookup")],
    ),
    "null-return hit: a method's Option as the tail": (
        "pub fn lookup(m: @Map) -> *u8\n    m.slot.unwrap_or(null)\n",
        [("null-return", "lookup"), ("ptr-return", "lookup")],
    ),
    "null-return hit: a match arm's value is null": (
        "pub fn lookup(m: @Map, k: i64) -> *u8\n    match find(m, k)\n        None => null as *u8\n        Some(p) => p\n",
        [("null-return", "lookup"), ("ptr-return", "lookup")],
    ),
    "null-return miss: unwrap_or(null) stored": (
        "pub fn lookup(m: @Map, k: i64) -> *u8\n    m.slot = find(m, k).unwrap_or(null)\n    m.base\n",
        [("ptr-return", "lookup")],
    ),
    "null-return miss: Option": (
        "pub fn lookup(k: i64) -> Option<i64>\n    return None\n",
        [],
    ),
    # S-PTR-1: a raw pointer parameter on a public fn.
    "raw-ptr-param hit": (
        "pub fn put(p: *Point, v: i32)\n    pass\n",
        [("raw-ptr-param", "put")],
    ),
    "raw-ptr-param miss: reference": (
        "pub fn put(p: @&Point, v: i32)\n    pass\n",
        [],
    ),
    "raw-ptr-param miss: private fn": (
        "fn put(p: *Point, v: i32)\n    pass\n",
        [],
    ),
    # S-PTR-2: (*T, length) where a Span<T> or StrView belongs. Also a raw
    # pointer, so it counts under S-PTR-1 as well.
    "ptr-len-param hit": (
        "pub fn sum(xs: *i32, len: i64) -> i64\n    1\n",
        [("ptr-len-param", "sum"), ("raw-ptr-param", "sum")],
    ),
    "ptr-len-param hit, multi-line signature": (
        "pub fn write_all(\n    h: i32,\n    buf: *u8,\n    n: i64\n) -> i64\n    1\n",
        [("ptr-len-param", "write_all"), ("raw-ptr-param", "write_all")],
    ),
    "ptr-len-param miss: Span": (
        "pub fn sum(xs: Span<i32>) -> i64\n    1\n",
        [],
    ),
    # A struct pointer is a run only when nothing says it is one object.
    "ptr-len-param hit: struct run, stored": (
        "pub fn init(p: *P, toks: *Token, count: i32)\n    p.toks = toks\n",
        [("ptr-len-param", "init"), ("raw-ptr-param", "init"), ("raw-ptr-param", "init")],
    ),
    "ptr-len-param hit: struct run, receiver indexed": (
        "pub fn dump(toks: *Token, n: i64)\n    show(toks[0].kind)\n",
        [("ptr-len-param", "dump"), ("raw-ptr-param", "dump")],
    ),
    "ptr-len-param hit: struct run, receiver offset": (
        "pub fn dump(toks: *Token, n: i64)\n    show(toks + 1)\n",
        [("ptr-len-param", "dump"), ("raw-ptr-param", "dump")],
    ),
    "ptr-len-param hit: array of pointers first": (
        "pub fn verify(chain: **Cert, chain_len: i32) -> i32\n    walk(chain, chain_len)\n",
        [("ptr-len-param", "verify"), ("raw-ptr-param", "verify")],
    ),
    "ptr-len-param hit: generic run first": (
        "pub fn wrap<T>(ptr: *T, len: i64) -> Span<T>\n    mk(ptr, len)\n",
        [("ptr-len-param", "wrap"), ("raw-ptr-param", "wrap")],
    ),
    "ptr-len-param miss: receiver and its argument": (
        "pub fn set_size(v: *Local, n: i32)\n    v_own(v, n)\n",
        [("raw-ptr-param", "set_size")],
    ),
    "ptr-len-param miss: one object, read by field": (
        "pub fn mk(k: i32, shape: *Shape, n: i32) -> i32\n    shape.dims\n",
        [("raw-ptr-param", "mk")],
    ),
    # S-IMPL-1: a public free fn whose first parameter is a type this file
    # declares. Constructors (no such parameter) and methods are fine.
    "free-fn-method hit": (
        "struct Counter\n    n: i64\n\npub fn counter_bump(c: @&Counter)\n    c.n += 1\n",
        [("free-fn-method", "counter_bump")],
    ),
    "free-fn-method hit through generics": (
        "struct Box<T>\n    p: *T\n\npub fn box_get<T>(b: @Box<T>) -> T\n    *b.p\n",
        [("free-fn-method", "box_get")],
    ),
    "free-fn-method miss: a type parameter a method could not have": (
        "struct Arena\n    n: i64\n\npub fn arena_make<T>(a: @&Arena, v: T) -> bool\n    true\n",
        [],
    ),
    "free-fn-method miss: constructor": (
        "struct Counter\n    n: i64\n\npub fn counter_new() -> Counter\n    Counter { n: 0 }\n",
        [],
    ),
    "free-fn-method miss: method": (
        "struct Counter\n    n: i64\n\nimpl Counter\n    pub fn bump(self:&)\n        self.n += 1\n",
        [],
    ),
    "free-fn-method miss: type from another module": (
        "pub fn string_bump(s: @&String)\n    pass\n",
        [],
    ),
    # S-PTR-1: a descriptor an API fn uses is an @Fd, not its i32 number.
    "raw-fd-param hit: fd, in_fd and newfd on a pub fn and a method": (
        "pub fn wait(fd: i32, ms: i32) -> bool\n    true\n\n"
        "pub fn splice(in_fd: i32, newfd: i32)\n    pass\n\n"
        "struct Out\n    n: i64\n\nimpl Out\n    pub fn flush(self: @&Out, fd: i32)\n        pass\n",
        [("raw-fd-param", "flush"), ("raw-fd-param", "splice"), ("raw-fd-param", "splice"),
         ("raw-fd-param", "wait")],
    ),
    "raw-fd-param miss: @Fd, a private fn, an i64 and a name that only contains fd": (
        "pub fn wait(fd: @Fd, ms: i32) -> bool\n    true\n\n"
        "fn wait_raw(fd: i32) -> bool\n    true\n\n"
        "pub fn seek(fd_offset: i32, wide_fd: i64)\n    pass\n",
        [],
    ),
    "raw-fd-param miss: exempt at the kernel ABI": (
        "# standard-exempt: raw-fd-param: poll(2) takes the descriptor number\n"
        "pub fn sys_ready(fd: i32) -> bool\n    true\n",
        [],
    ),
    # S-IMPL-3: a pub method whose receiver is a raw pointer.
    "raw-receiver hit: self: *T": (
        "struct Foo\n    n: i64\n\nimpl Foo\n    pub fn m(self: *Foo) -> i64\n        self.n\n",
        [("raw-receiver", "m")],
    ),
    "raw-receiver hit: self: **T, generic impl, multi-line signature": (
        (
            "struct W<T>\n    p: *T\n\nimpl<T> W<T>\n    pub fn aim(\n        self: **W<T>,\n"
            "        to: @W<T>\n    )\n        pass\n"
        ),
        [("raw-receiver", "aim")],
    ),
    "raw-receiver miss: @T, @&T, self:& and bare self": (
        (
            "struct Foo\n    n: i64\n\nimpl Foo\n"
            "    pub fn a(self: @Foo) -> i64\n        self.n\n"
            "    pub fn b(self: @&Foo)\n        self.n = 1\n"
            "    pub fn c(self:&)\n        self.n = 1\n"
            "    pub fn d(self) -> i64\n        self.n\n"
        ),
        [],
    ),
    "raw-receiver miss: private method": (
        "struct Foo\n    n: i64\n\nimpl Foo\n    fn m(self: *Foo) -> i64\n        self.n\n",
        [],
    ),
    "raw-receiver miss: trait impl": (
        "struct Foo\n    n: i64\n\nimpl Drop for Foo\n    pub fn drop(self: *Foo)\n        pass\n",
        [],
    ),
    "raw-receiver miss: a raw non-self parameter is raw-ptr-param's": (
        "struct Foo\n    n: i64\n\nimpl Foo\n    pub fn m(self: @Foo, p: *Foo)\n        pass\n",
        [("raw-ptr-param", "m")],
    ),
    # S-OWN-2: raw allocation outside the functions of the owning type.
    "raw-alloc hit": (
        "fn scratch(n: i64) -> i64\n    let p = malloc(n)\n    free(p)\n    n\n",
        [("raw-alloc", "scratch"), ("raw-alloc", "scratch")],
    ),
    "raw-alloc miss: owning type's constructor": (
        "struct Buf\n    p: *u8\n\nfn buf_new(n: i64) -> Buf\n    Buf { p: malloc(n) }\n",
        [],
    ),
    "raw-alloc miss: Drop": (
        "struct Buf\n    p: *u8\n\nimpl Drop for Buf\n    fn drop(self: @&Buf)\n        free(self.p)\n",
        [],
    ),
    "raw-alloc miss: a longer name, heap_free": (
        "fn scratch(p: *u8) -> i64\n    my_free(p)\n    0\n",
        [],
    ),
    # S-PTR-7: a pub fn's return type is or wraps a raw *T.
    "ptr-return hit: Option<*T>": (
        "struct Foo\n    n: i64\n\nimpl Foo\n    pub fn get(self: @Foo) -> Option<*i64>\n        None\n",
        [("ptr-return", "get")],
    ),
    "ptr-return hit: *T, Result<*T, E>, free fn": (
        "pub fn a() -> *u8\n    0 as *u8\n\npub fn b() -> Result<*u8, i32>\n    Err(1)\n",
        [("ptr-return", "a"), ("ptr-return", "b")],
    ),
    "ptr-return miss: borrows, views, a private free fn, and *T in a parameter": (
        "struct Foo\n    n: i64\n\nimpl Foo\n    pub fn a(self: @&Foo) -> Option<@&i64>\n        None\n"
        "    pub fn c(self: @Foo, p: *i64) -> i64\n        1\n\n"
        "fn b() -> *i64\n    0 as *i64\n",
        [("raw-ptr-param", "c")],
    ),
    # S-ERR-3: a library ends the program.
    "lib-exit hit": (
        "fn bail()\n    sys_exit(1)\n",
        [("lib-exit", "bail")],
    ),
    "lib-exit miss: main": (
        "fn main() -> i32\n    sys_exit(1)\n    0\n",
        [],
    ),
    # Never: comments, strings, tests, extern declarations.
    "miss: in a comment or string": (
        'fn f() -> i32\n    # malloc(4) and sys_exit(1)\n    let s = "free(p)"\n    0\n',
        [],
    ),
    "miss: a [[test]] fn": (
        "[[test]]\nfn test_x() -> i32\n    sys_exit(1)\n    0\n",
        [],
    ),
    "miss: trait impl signature": (
        "struct M\n    n: i64\n\nimpl Index for M\n    pub fn index(self: @M, k: i64) -> @i64\n        return null\n",
        [],
    ),
}


def test_counting_rule():
    def check(text, want):
        assert keys(text) == sorted(want)

    assert_rows(check, [(name, (text, want)) for name, (text, want) in CASES.items()])


def test_site_carries_line_and_path():
    text = "\n\npub fn lookup(k: i64) -> *u8\n    return null\n"
    site = next(s for s in scan_source(text, "lib/x.ritz") if s.key == "null-return")
    assert (site.path, site.line, site.fn, site.key) == ("lib/x.ritz", 3, "lookup", "null-return")


# ---------------------------------------------------------------------------
# Exemptions: documented in the module, with a reason.
# ---------------------------------------------------------------------------


def test_fn_exemption_needs_key_and_reason():
    text = (
        "# Write to fd.\n"
        "# standard-exempt: raw-ptr-param, ptr-len-param: the write(2) ABI\n"
        "pub fn sys_write(h: i32, buf: *u8, n: i64) -> i64\n    1\n"
    )
    sites = scan_source(text, "lib/sys.ritz")
    assert {s.key for s in sites} == {"raw-ptr-param", "ptr-len-param"}
    assert all(s.exempt == "the write(2) ABI" for s in sites)


def test_exemption_covers_only_its_keys():
    text = (
        "# standard-exempt: raw-ptr-param: the write(2) ABI\n"
        "pub fn sys_write(h: i32, buf: *u8, n: i64) -> i64\n    1\n"
    )
    assert keys(text) == [("ptr-len-param", "sys_write")]


def test_exemption_must_touch_the_fn():
    text = (
        "# standard-exempt: raw-ptr-param: the write(2) ABI\n"
        "\n"
        "pub fn put(p: *u8)\n    pass\n"
    )
    assert keys(text) == [("raw-ptr-param", "put")]


# A malformed exemption excuses nothing and is itself a violation.
MALFORMED = {
    "no reason": (
        "# standard-exempt: raw-ptr-param: abi\npub fn put(p: *u8)\n    pass\n",
        {("exempt-malformed", "put"), ("raw-ptr-param", "put")},
    ),
    "unknown key": (
        "# standard-exempt: raw-pointer: the write(2) ABI\npub fn put(p: *u8)\n    pass\n",
        {("exempt-malformed", "put"), ("raw-ptr-param", "put")},
    ),
    "scoped file exemption, no reason": (
        "# standard-exempt-file(sys_*): status-return: abi\n\npub fn sys_x() -> i32\n    0\n",
        {("exempt-malformed", "sys_x")},
    ),
}


def test_malformed_exemption_is_itself_a_violation():
    def check(text, want):
        assert want <= set(keys(text))

    assert_rows(check, list(MALFORMED.items()))


def test_file_exemption():
    text = (
        "# memory.ritz - the allocator\n"
        "# standard-exempt-file: raw-alloc: this module is the allocator\n"
        "\n"
        "fn grab(n: i64) -> *u8\n    malloc(n)\n"
    )
    (site,) = scan_source(text, "lib/memory.ritz")
    assert site.key == "raw-alloc" and site.exempt == "this module is the allocator"


def test_file_exemption_scoped_to_a_name_pattern():
    """#4636: `standard-exempt-file(sys_*)` covers the kernel-ABI fns only."""
    text = (
        "# sys.ritz\n"
        "# standard-exempt-file(sys_*): status-return: the kernel ABI returns raw -errno\n"
        "\n"
        "pub fn sys_close(h: i32) -> i32\n    return syscall1(3, h as i64) as i32\n"
        "pub fn close_fd(h: i32) -> i32\n    return syscall1(3, h as i64) as i32\n"
    )
    sites = {s.fn: s.exempt for s in scan_source(text, "lib/sys.ritz")}
    assert sites == {"sys_close": "the kernel ABI returns raw -errno", "close_fd": None}



# ---------------------------------------------------------------------------
# The tree walk, the summary and the CLI.
# ---------------------------------------------------------------------------


def test_tree_skips_test_directories(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.ritz").write_text("pub fn f(p: *u8)\n    pass\n")
    (tmp_path / "a.ritz").write_text("pub fn g(p: *u8)\n    pass\n")
    assert [s.fn for s in scan_tree([tmp_path])] == ["g"]


def _summary(**counts):
    out = summarise([])
    for key, (v, e) in counts.items():
        out[key.replace("_", "-")] = {"violations": v, "exempt": e}
    return out


def test_ratchet_passes_at_or_below_the_pin_and_on_a_new_exemption():
    pins = {"status-return": (3, 5)}
    assert ratchet_breaches(_summary(status_return=(3, 2)), pins) == []
    assert ratchet_breaches(_summary(status_return=(1, 2)), pins) == []  # migrated
    assert ratchet_breaches(_summary(status_return=(2, 3)), pins) == []  # exempted


def test_ratchet_fails_on_a_new_site_exempt_or_not():
    pins = {"status-return": (3, 5)}
    assert ratchet_breaches(_summary(status_return=(4, 2)), pins) == [
        "status-return: 4 violations > pin 3", "status-return: 6 sites (violations + exempt) > pin 5"]
    assert ratchet_breaches(_summary(status_return=(3, 3)), pins) == [
        "status-return: 6 sites (violations + exempt) > pin 5"]


def test_ratchet_pins_an_unnamed_key_at_zero():
    assert ratchet_breaches(_summary(out_param=(1, 0)), {}) == [
        "out-param: 1 violations > pin 0", "out-param: 1 sites (violations + exempt) > pin 0"]


def test_ratchet_pins_raw_receivers_too():
    """#4682: a new `pub fn m(self: *Foo)` breaks every module pin."""
    assert ratchet_breaches(_summary(raw_receiver=(1, 0)), {}) == [
        "raw-receiver: 1 violations > pin 0", "raw-receiver: 1 sites (violations + exempt) > pin 0"]


def test_summary_counts_violations_and_exemptions():
    text = (
        "# standard-exempt: raw-ptr-param: the write(2) ABI\n"
        "pub fn a(p: *u8)\n    pass\n"
        "pub fn b(p: *u8)\n    pass\n"
    )
    summary = summarise(scan_source(text, "m.ritz"))
    assert summary["raw-ptr-param"] == {"violations": 1, "exempt": 1}
    assert summary["null-return"] == {"violations": 0, "exempt": 0}


@pytest.mark.integration
def test_cli_json_and_list(tmp_path):
    (tmp_path / "a.ritz").write_text("pub fn lookup(k: i64) -> *u8\n    return null\n")
    out = subprocess.run(
        [sys.executable, str(TOOL), "--json", str(tmp_path)],
        capture_output=True, text=True, check=True,
    ).stdout
    assert json.loads(out)["null-return"] == {"violations": 1, "exempt": 0}
    listing = subprocess.run(
        [sys.executable, str(TOOL), "--list", "null-return", str(tmp_path)],
        capture_output=True, text=True, check=True,
    ).stdout
    assert "a.ritz:1" in listing and "lookup" in listing


# ---------------------------------------------------------------------------
# --callers: the exempt raw APIs, called from outside the library.
# ---------------------------------------------------------------------------

LIB_SYS = (
    "# standard-exempt: raw-ptr-param: close(2) kernel ABI for the test\n"
    "pub fn sys_pipe(p: *i32) -> i32\n    0\n"
    "pub fn sys_getpid() -> i32\n    0\n"
)
LIB_MEM = (
    "# standard-exempt-file: raw-alloc: this module is the allocator\n\n"
    "pub fn malloc(n: i64) -> *u8\n    sys_mmap(n)\n"
    "impl Pool\n    pub fn grab(self: @&Pool) -> *u8\n        malloc(1)\n"
)


def _tree(tmp_path, files):
    for rel, text in files.items():
        f = tmp_path / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)


def test_exempt_apis_are_the_public_free_fns_with_an_exempt_site(tmp_path):
    _tree(tmp_path, {"lib/sys.ritz": LIB_SYS, "lib/memory.ritz": LIB_MEM})
    apis = exempt_apis(tmp_path / "lib")
    assert apis == {"sys_pipe": {"sys"}, "malloc": {"memory"}}


def test_callers_count_import_filtered_calls_outside_the_library(tmp_path):
    _tree(tmp_path, {
        "lib/sys.ritz": LIB_SYS,
        "lib/memory.ritz": LIB_MEM,
        # The library's own calls don't count.
        "lib/io.ritz": "import ritzlib.sys\nfn f()\n    sys_pipe(null)\n",
        "proj/a/main.ritz": (
            "import ritzlib.sys\nimport ritzlib.memory { malloc }\n"
            "fn main() -> i32\n"
            "    sys_pipe(null)\n"
            "    let p = malloc(4)  # malloc(5) in a comment\n"
            "    s.sys_pipe(null)\n"          # a method call, not the API
            "    sys_getpid()\n"             # not exempt
            "    0\n"
        ),
        # No import of ritzlib.sys: a local fn of the same name.
        "proj/b/x.ritz": "fn sys_pipe(p: *i32) -> i32\n    0\nfn g()\n    sys_pipe(null)\n",
        # Imports the module but not the name.
        "proj/b/y.ritz": "import ritzlib.memory { free }\nfn g()\n    malloc(1)\n",
        # Build output and caches are not the tree.
        "proj/b/build/gen.ritz": "import ritzlib.sys\nfn g()\n    sys_pipe(null)\n",
        "proj/b/.cache/gen.ritz": "import ritzlib.sys\nfn g()\n    sys_pipe(null)\n",
    })
    sites = count_callers(tmp_path / "lib", [tmp_path / "proj"])
    got = sorted((s.api, Path(s.path).relative_to(tmp_path).as_posix(), s.line) for s in sites)
    assert got == [("malloc", "proj/a/main.ritz", 5), ("sys_pipe", "proj/a/main.ritz", 4)]


def test_callers_count_the_librarys_own_tests(tmp_path):
    """AGAST #4928: the library's sources are skipped, its tests/ is not: a
    test of a Ritz-level API that goes around it through the raw layer is a
    caller like any other."""
    call = "import ritzlib.sys\nfn f()\n    sys_pipe(null)\n"
    _tree(tmp_path, {
        "proj/lib/sys.ritz": LIB_SYS,
        "proj/lib/io.ritz": call,
        "proj/lib/os/env.ritz": call,
        "proj/lib/tests/test_io.ritz": call,
        "proj/a/m.ritz": call,
    })
    sites = count_callers(tmp_path / "proj" / "lib", [tmp_path / "proj"])
    got = sorted(Path(s.path).relative_to(tmp_path).as_posix() for s in sites)
    assert got == ["proj/a/m.ritz", "proj/lib/tests/test_io.ritz"]


def test_callers_totals_per_project(tmp_path):
    _tree(tmp_path, {
        "lib/sys.ritz": LIB_SYS,
        "proj/a/m.ritz": "import ritzlib.sys\nfn f()\n    sys_pipe(null)\n    sys_pipe(null)\n",
        "proj/b/src/m.ritz": "import ritzlib.sys\nfn f()\n    sys_pipe(null)\n",
    })
    sites = count_callers(tmp_path / "lib", [tmp_path / "proj"])
    assert callers_by_project(sites, tmp_path / "proj") == {"a": 2, "b": 1}


@pytest.mark.integration
def test_cli_callers(tmp_path):
    _tree(tmp_path, {
        "lib/sys.ritz": LIB_SYS,
        "proj/a/m.ritz": "import ritzlib.sys\nfn f()\n    sys_pipe(null)\n",
    })
    out = subprocess.run(
        [sys.executable, str(TOOL), "--callers", "--lib", str(tmp_path / "lib"),
         "--json", str(tmp_path / "proj")],
        capture_output=True, text=True, check=True,
    ).stdout
    data = json.loads(out)
    assert data["by_api"] == {"sys_pipe": 1} and data["by_project"] == {"a": 1}


# ---------------------------------------------------------------------------
# --c-literals: `c"..."` literals per project, pinned down-only
# (test_standard_callers.py).  S-TEXT-1: c"" is for C interop only.
# ---------------------------------------------------------------------------


C_LITERAL_ROWS = [
    # (id, line, expected count)
    ("call", '    sys_open(c"/tmp/x", 0)', 1),
    ("two", '    let a = c"one" ; let b = c"two"', 2),
    ("plain", '    print("plain")', 0),
    ("c-inside", '    print("c")', 0),           # a plain literal holding c
    ("escaped", '    print("\\"c")', 0),         # an escaped quote, then c, inside a plain one
    ("char-quote", "    let q = '\"'  ; f(c\"x\")", 1),  # a char literal holding a quote
    ("comment", '    let abc = 1  # c"in a comment"', 0),
    ("hash-in-string", '    print("#") ; f(c"after a hash in a string")', 1),
    ("other-prefix", '    magic"x"', 0),         # some other identifier, not the c prefix
]


def test_c_literals_counts_only_the_c_prefix():
    def check(line, want):
        assert count_c_literals(line) == want

    assert_rows(check, [(name, (line, want)) for name, line, want in C_LITERAL_ROWS])


def test_c_literals_totals_per_project(tmp_path):
    _tree(tmp_path, {
        "proj/a/m.ritz": 'fn f()\n    g(c"x")\n    g(c"y")\n',
        "proj/a/tests/t.ritz": 'fn t()\n    g(c"z")\n',     # tests count too
        "proj/b/src/m.ritz": 'fn f()\n    g("x")\n',
        "proj/b/build/gen.ritz": 'fn f()\n    g(c"gen")\n',  # build output isn't the tree
        "proj/a/notes.md": 'c"not ritz"\n',
    })
    assert c_literals_by_project([tmp_path / "proj"]) == {"a": 3, "b": 0}


def test_c_literal_pin_fails_on_an_added_literal_and_passes_on_a_removed_one():
    pins = {"a": 3, "b": 0}
    assert c_literal_breaches({"a": 3, "b": 0}, pins) == []
    assert c_literal_breaches({"a": 2, "b": 0}, pins) == []          # removed one: passes
    assert c_literal_breaches({"a": 4, "b": 0}, pins) == ["a: 4 c\"\" literals > pin 3"]
    assert c_literal_breaches({"new": 1}, pins) == ["new: 1 c\"\" literals > pin 0"]


@pytest.mark.integration
def test_cli_c_literals(tmp_path):
    _tree(tmp_path, {"proj/a/m.ritz": 'fn f()\n    g(c"x")\n'})
    out = subprocess.run(
        [sys.executable, str(TOOL), "--c-literals", "--json", str(tmp_path / "proj")],
        capture_output=True, text=True, check=True,
    ).stdout
    assert json.loads(out) == {"total": 1, "by_project": {"a": 1}}


# ---------------------------------------------------------------------------
# The report itself is held to docs/STANDARD.md.  Per-module pins live in
# tools/test_standard_pins/, one file per module.
# ---------------------------------------------------------------------------


def test_every_counting_rule_names_a_rule_in_the_standard():
    """A key here points at a rule ID in docs/STANDARD.md, and the doc names the key."""
    doc = STANDARD.read_text()
    for key, (rule_id, _) in RULES.items():
        assert f"#### {rule_id} " in doc, f"{key}: {rule_id} is not a rule in STANDARD.md"
        assert f"`{key}`" in doc, f"{key} is not named in STANDARD.md"



LIB_STR = (
    "impl String\n"
    "    # standard-exempt: raw-ptr-param: C-string ABI for the test\n"
    "    pub fn push_cstr(self: @&String, p: *u8) -> bool\n        true\n"
    "    pub fn push_str(self: @&String, s: StrView) -> bool\n        true\n"
)


def test_callers_count_method_calls_of_exempt_methods(tmp_path):
    # `.push_cstr(` was invisible to --callers, so no pin counted it.
    _tree(tmp_path, {
        "lib/string.ritz": LIB_STR,
        "proj/a/m.ritz": (
            "import ritzlib.string\n"
            "fn f(s: @&String)\n"
            "    s.push_cstr(p)\n"
            "    s.push_str(\"ok\")\n"      # not exempt
            "    s.push_cstr(q)\n"
        ),
        # No import of the defining module: not this API.
        "proj/b/x.ritz": "import ritzlib.sys\nfn g(s: @&String)\n    s.push_cstr(p)\n",
    })
    assert exempt_apis(tmp_path / "lib") == {".push_cstr": {"string"}}
    sites = count_callers(tmp_path / "lib", [tmp_path / "proj"])
    got = sorted((s.api, Path(s.path).relative_to(tmp_path).as_posix(), s.line) for s in sites)
    assert got == [(".push_cstr", "proj/a/m.ritz", 3), (".push_cstr", "proj/a/m.ritz", 5)]


def test_hand_built_spans_counts_a_view_of_a_local_array_only(tmp_path):
    text = (
        "fn f(v: Vec<u8>)\n"
        "    var argv: [4]StrView = [\"\"; 4]\n"
        "    let buf: [16]u8 = [0; 16]\n"
        "    run(span_from_ptr<StrView>(@argv[0], 2))\n"     # counted
        "    read(span_from_ptr(@&buf[0], 16))\n"            # counted: @&, no type args
        "    read(span_from_ptr<u8>(v.data, v.len))\n"       # no local array
        "    read(span_from_ptr<u8>(@other[0], 3))\n"        # not declared here
        "    # span_from_ptr<u8>(@buf[0], 1)\n"              # a comment
        "    let words: []StrView = [\"a\", \"b\"]\n"
        "    run(span_from_ptr<StrView>(@words[0], 1))\n"    # counted: a `[]T` local
    )
    assert count_hand_built_spans(text) == [(4, "argv"), (5, "buf"), (10, "words")]
    # Totalled per project; a `[]T` local lent with `@b` is not counted.
    _tree(tmp_path, {
        "proj/a/m.ritz": "fn f()\n    var b: [2]u8 = [0; 2]\n    g(span_from_ptr<u8>(@b[0], 2))\n",
        "proj/b/m.ritz": "fn f()\n    let b: []u8 = [1, 2]\n    g(@b)\n",
    })
    assert hand_built_spans_by_project([tmp_path / "proj"]) == {"a": 1, "b": 0}
