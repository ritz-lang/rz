"""AGAST #4636: calls of ritzlib's exempt raw APIs from outside ritzlib, pinned down-only.

An exemption says a function is a raw boundary (the kernel ABI, the
allocator, C strings); it doesn't make the raw layer the right thing for
the rest of the tree to call.  This counts how far it escapes:
`standard_report.py --callers` finds each call of an exempt public ritzlib
fn in projects/**, outside ritzlib, in a file that imports its module.

Each project's count is a ceiling: porting callers to the idiomatic API
lowers it and passes (lower the pin when you do).  A new raw call fails.

A commit that newly exempts a ritzlib fn makes its existing callers count
for the first time: that commit raises the pins it moves, naming the API
in its message.  One other case raises a pin: a new kernel's single
function that turns an address into a slice, from 0 to 1, named beside the
pin.  Nothing else does.

The second pin (#4673) is the count of `c"..."` literals per project
(`standard_report.py --c-literals`).  STANDARD.md S-TEXT-1: a NUL-terminated
literal belongs only at a C-interop boundary, so a project's count only goes
down.  Porting a call site to a StrView API lowers it (lower the pin); a new
`c""` anywhere in the project fails, tests included.  There is no reason to
raise it: a boundary that needs a new NUL-terminated string belongs in a
ritzlib wrapper that takes a StrView.

The third (#6808) is that no project has a `span_from_ptr(@x[0], n)` over a
local array (`standard_report.py --hand-built-spans`).  STANDARD.md
S-PTR-8: a run of values is an array literal, a `[]T` local or a Vec, lent as
`@x` or passed straight to a `[T]` slot, not elements stored by hand beside a
count kept in step.

This lives in tools/, not tools/test_standard_pins/: it names every package,
and tools/ritz0_scope.py reads the pins directory as a ritz0-step source, so
there it would make every package an input of the ritz0 step (#4032).
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from standard_report import (
    c_literal_breaches,
    c_literals_by_project,
    callers_by_project,
    count_c_literals,
    count_callers,
    hand_built_spans_by_project,
)

# One worker walks the tree once (`sites`) for every test that reads it.
pytestmark = [pytest.mark.unit, pytest.mark.xdist_group("standard_callers")]

RITZ_ROOT = Path(__file__).resolve().parent.parent
PROJECTS = RITZ_ROOT.parent

PINS = {
    "angelo": 0,
    "deckard": 0,
    "cryptosec": 0,
    # coreutils: ritzlib.time's sleep x1, src/sleep.ritz: the sleep tool's own
    # wait. sleep(Duration) is time's API, exempt only for being a free fn.
    "coreutils": 1,
    # dash: ritzlib.process.exec x1, test/test_tty.ritz: the TUI test forks a
    # child and execs the built binary on a pty slave, as mausoleum's tests do;
    # ritzlib.process.exec is that process boundary.
    "dash": 1,
    # dns: ritzlib.process.spawn_fn x4 in the UDP fixture tests.  The test's
    # server must answer while the parent's transport waits, and spawn_fn is
    # how ritzlib.testlib's capture runs a body; there is no higher-level
    # "run this concurrently" helper.
    "dns": 4,
    "goliath": 0,
    # harland: 9 in the kernel, strview_from_ptr reads of boot, initramfs and
    # process bytes; 3 in networking, netstack's tcp_interop sys_ioctl,
    # libnet.attach's sys_yield (ritzlib has no portable yield) and
    # libnet.session's span_from_ptr; and 57 in tier1/src, the Tier-1 fixtures
    # that test the raw syscall boundary itself.
    "harland": 69,
    # http: IoUring SQE prep_read x2, prep_write, prep_accept_from, prep_close
    # and prep_connect take the descriptor's number (raw-fd-param exempt).
    "http": 5,
    # indium: Harland user programs call the raw boundary where no portable
    # API exists. A process start does not: ritzlib.command's StrView API
    # (command + Child.wait) is the Harland spawn, so init's Prism mode
    # (src/init_modes.ritz) starts Prism through it and adds no sys_spawn /
    # sys_wait.
    "indium": 43,
    "larb": 0,
    "lexis": 0,
    # exec (2): test_integration / test_multi_collection fork+exec the built
    # server binary; ritzlib.process.exec is that process boundary. And
    # net.socket_from_raw x4 (raw-fd-param exempt): a listener the io_uring
    # runtime opened, adopted as a Socket, and a client's closed one.
    "mausoleum": 6,
    "nexus": 0,
    "prism": 0,
    # ritz/examples keeps 3, typed wrappers at a syscall boundary: time.sleep
    # (nanosleep; exempt only for its free-fn name) in 10_sleep and 40_watch,
    # process.exec (execve; owns the argv block) in 35_nohup.
    "ritz": 223,
    # rythoz: ritzlib.process.spawn_env_files x1, lib/exec.ritz. The function
    # is exempt for the argv/envp block it owns, so its first caller counts here;
    # named per the policy above.
    "rythoz": 1,
    "ritz-lsp": 0,
    "ritzunit": 0,
    # rz: build_proc's two child spawns (spawn_env_merged, spawn_env_stdin)
    # take a custom environment so every compiler/list_deps child sees the
    # RITZ_PATH rz0's child_env would give it. These are the only env-taking
    # spawns; their signature is safe (StrView/Span in, Result out) and the
    # exemption is the envp block they own. Named per the policy above.
    "rz": 2,
    # rzsh: src/rawio.ritz's sys_getpid x1: src/ also builds the
    # freestanding Harland bin, where ritzlib.process doesn't build (its
    # fork/exec/wait/signalfd syscalls are Linux-only), so the pid stays raw
    # in that one shim (RAW_OK). Its stdio is ritzlib.fd's.
    "rzsh": 1,
    "sage": 0,
    "spire": 0,
    "squeeze": 0,
    "tempest": 0,
    # tome: net.socket_from_raw x1 (raw-fd-param exempt), the listener a
    # worker process inherits, adopted as a Socket.
    "tome": 1,
    "valet": 0,
    # zeus: ritzlib.time's sleep x1, lib/worker.ritz: the 50us back-off while
    # the response ring is full; sleep(Duration) is time's API, exempt only
    # for being a free fn.
    "zeus": 1,
    # wx: span_from_bytes x1, ntk/ntk.ritz's view_of. ntk is a guest kernel,
    # and view_of is its one place where an address becomes a [u8]: the mail's
    # page and the direct map. Everything else slices those.
    "wx": 1,
}


# ritzlib's own tests count (standard_report skips the library's
# sources, not its tests/), per file. A test of a Ritz-level API reaches it
# through that API (testlib.capture for what a printer writes, sandbox_path +
# fs.* for files, "..." literals for views), so a file not named here is 0.
# The files named here test the raw boundary itself: the calls are their
# subject.
RITZLIB_TESTS = RITZ_ROOT / "ritzlib" / "tests"
RITZLIB_TEST_PINS = {
    # The raw-fd-param exempt kernel-ABI fns, each tested directly: net's
    # socket_from_raw, and the IoUring SQE prep_* methods.
    "test_net_api.ritz": 2,
    "test_uring_api.ritz": 12,
    "test_uring.ritz": 2,
    "test_async_server.ritz": 1,
    # spawn_env_files x3 and sys_setrlimit x1 test the new raw
    # boundary itself: caller-supplied stdio and RLIMIT_AS/RLIMIT_CPU.
    "test_process_files.ritz": 4,
    # ritzlib.memory: malloc/free/realloc/calloc, memcpy/memmove/memset/
    # memcmp, the allocator's own API, each tested directly.
    "test_memory.ritz": 116,
    # ritzlib.allocator: allocator_of / heap_alloc / heap_free and the raw
    # blocks they hand out, and Allocator.calloc.
    "test_allocator.ritz": 41,
    # ritzlib.memory's global allocator: where malloc, free, realloc and
    # calloc send a block once one is installed, and allocator_of to say
    # which, each tested directly.
    "test_global_allocator.ritz": 26,
    # ritzlib.cstr: strlen, streq, strview_from_cstr, cstr_of ... on
    # NUL-terminated input, the C-string boundary.
    "test_cstr.ritz": 19,
    # String.into_view hands its buffer to the caller, who frees it with
    # free(result.ptr): each test frees the view it took.
    "test_string_into_view.ritz": 6,
    # MappedMemory.of_file (raw-fd-param exempt: it takes the descriptor's
    # number), tested directly.
    "test_mapping.ritz": 4,
    # spawn_env / spawn_env_merged (exempt: they own the argv/envp blocks),
    # plus spawn_env_inherit (newly exempt) tested three times: the
    # environment, inherited stderr and exit, and a missing command.
    "test_process_env.ritz": 6,
    # spawn_env_merged plus spawn_env_stdin (also exempt: it owns the envp
    # block) one call each.
    "test_process_pipes.ritz": 2,
    # process.exec (exempt for the same reason) x2: the exec tests; and
    # process.spawn_fn x2 (exempt: its child exits with the body's value):
    # the spawn_fn tests.
    "test_process_fork.ritz": 4,
    # strview_from_cstr / strview_from_ptr, each tested once.
    "test_strview.ritz": 2,
    # time.sleep (exempt only as a free fn): its own tests.
    "test_time.ritz": 2,
    # The syscall wrappers that write printed text out before they act: each
    # is called with text held, so the call is the test.
    "test_stdout_flush.ritz": 17,
    # toml_write (exempt only as a free fn, the document-level pair of
    # TomlValue.write_into): the writer's own tests call it.
    "test_toml.ritz": 3,
}


def _is_ritzlib_test(site) -> bool:
    return Path(site.path).resolve().is_relative_to(RITZLIB_TESTS.resolve())


@pytest.fixture(scope="module")
def sites():
    return count_callers(RITZ_ROOT / "ritzlib", [PROJECTS])


@pytest.fixture(scope="module")
def by_project(sites):
    return callers_by_project([s for s in sites if not _is_ritzlib_test(s)], PROJECTS)


def test_raw_api_callers_only_go_down(by_project):
    over = {p: (n, PINS.get(p, 0)) for p, n in by_project.items() if n > PINS.get(p, 0)}
    assert over == {}, f"project: (calls, pin) over the pin: {over}"


def test_ritzlib_tests_raw_callers_only_go_down(sites):
    by_file: dict[str, list[str]] = {}
    for s in sites:
        if _is_ritzlib_test(s):
            by_file.setdefault(Path(s.path).name, []).append(f"{s.line} {s.api}")
    over = {f: (len(v), RITZLIB_TEST_PINS.get(f, 0), v[:8]) for f, v in by_file.items()
            if len(v) > RITZLIB_TEST_PINS.get(f, 0)}
    assert over == {}, f"ritzlib/tests file: (calls, pin, first sites) over the pin: {over}"


def test_ritzlib_tests_are_counted(sites):
    """The pin above sees ritzlib/tests at all: the boundary tests have calls."""
    assert any(_is_ritzlib_test(s) and Path(s.path).name == "test_memory.ritz" for s in sites)


# the syscalls ritzlib now wraps (ritzlib.process ids, SigSet,
# signalfd; ritzlib.fd poll and Fd.sendfile; ritzlib.fs unlink / rename) have
# no raw callers left in hosted code.  ritz0 and the freestanding indium /
# harland are out of scope, and so is rzsh's
# src/rawio.ritz: rzsh's src/ also builds a freestanding Harland bin, where
# ritzlib.fd and ritzlib.process don't build, so its pid and stdio stay raw
# in that one shim.
WRAPPED_SYSCALLS = {
    "sys_getpid", "sys_getppid", "sys_getuid", "sys_poll", "sys_rt_sigprocmask",
    "sys_signalfd4", "sys_sendfile", "sys_unlink", "sys_rename",
}
RAW_OK = ("ritz/ritz0/", "indium/", "harland/", "rzsh/src/rawio.ritz")


def test_wrapped_syscalls_have_no_hosted_callers(sites):
    raw = [f"{Path(s.path).relative_to(PROJECTS)}:{s.line} {s.api}" for s in sites
           if s.api in WRAPPED_SYSCALLS
           and not str(Path(s.path).relative_to(PROJECTS)).startswith(RAW_OK)]
    assert raw == [], f"raw calls with a typed ritzlib wrapper: {raw}"


# `c"..."` literals per project, measured on af511e6fba25.
# Down only.
C_LITERAL_PINS = {
    "cryptosec": 295,
    "goliath": 0,
    "harland": 76,
    "http": 74,
    "indium": 63,
    "iris": 0,
    "larb": 0,
    "mausoleum": 33,
    "nexus": 0,
    "prism": 1,
    "ritz": 377,
    "ritz-lsp": 0,
    "ritzunit": 63,
    "rz": 0,
    "rzsh": 0,
    "sage": 0,
    "spire": 0,
    "tome": 0,
    "valet": 0,
    "zeus": 1,
}


def test_c_literals_only_go_down():
    over = c_literal_breaches(c_literals_by_project([PROJECTS]), C_LITERAL_PINS)
    assert over == [], f"new c\"\" literals (S-TEXT-1: C interop only): {over}"
    # Hand-built spans (S-PTR-8): none, in any project.
    spans = hand_built_spans_by_project([PROJECTS])
    over = [f"{p}: {n}" for p, n in spans.items() if n]
    assert over == [], ("new span_from_ptr(@x[0], n) over a local array (S-PTR-8: write an "
                        f"array literal, a `[]T` local or a Vec): {over}")


# ritzlib/tests' `c"..."` literals per file, down only (they are
# also in the `ritz` total above). A "..." literal is a StrView; a c"" stays
# only where NUL termination is the subject: the C-string tests, and the
# compilers' lexer tests of the c"" literal itself. Any other file is 0.
RITZLIB_TEST_C_LITERAL_PINS = {
    # ritzlib.cstr's strlen / streq / strview_from_cstr need NUL-terminated input.
    "test_cstr.ritz": 22,
    # strview_from_cstr's own test needs one NUL-terminated input.
    "test_strview.ritz": 1,
    # The `*u8` Display / Debug impls: a NUL-terminated pointer is the input.
    "test_fmt_impls.ritz": 1,
}


def test_ritzlib_tests_c_literals_only_go_down():
    over = {}
    for f in sorted(RITZLIB_TESTS.glob("*.ritz")):
        n = sum(count_c_literals(ln) for ln in f.read_text().split("\n"))
        if n > RITZLIB_TEST_C_LITERAL_PINS.get(f.name, 0):
            over[f.name] = (n, RITZLIB_TEST_C_LITERAL_PINS.get(f.name, 0))
    assert over == {}, f'ritzlib/tests file: (c"" literals, pin) over the pin: {over}'
