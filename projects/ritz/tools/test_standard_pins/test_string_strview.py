"""Pin String/StrView APIs to their impls (AGAST #4533)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from standard_report import scan_tree, summarise

pytestmark = pytest.mark.unit

RITZ_ROOT = Path(__file__).resolve().parent.parent.parent


def test_string_and_strview_modules_have_no_free_fn_methods():
    """AGAST #4533: String/StrView APIs live on their impls, not free fns."""
    summary = summarise(scan_tree([RITZ_ROOT / "ritzlib" / "string.ritz",
                                   RITZ_ROOT / "ritzlib" / "strview.ritz"]))
    assert summary["free-fn-method"] == {"violations": 0, "exempt": 0}


C_STRING_WORDS = ("C string ABI", "C-string ABI", "NUL-terminated")


def test_string_strview_gvec_io_str_name_no_c_string_exemption():
    """AGAST #4688: every NUL-terminated *u8 API lives in ritzlib.cstr.

    No exemption reason in str/io/string/strview/gvec says "C string ABI" or
    "NUL-terminated", and the raw-pointer shapes that remain are the counts
    below (ritzlib raw-ptr-param 140 -> 130 after the migration; #5122 and
    #5300 bring the exempt total to 138; null-return 11 -> 9, sentinel-return
    5 -> 4). #5121's sys_getrandom is the raw-ptr pair for getrandom(2),
    #5199's sys_openat/sys_mkdirat the pair for the confined walk, #5208's
    hashmap_with_seed_in and ritz_platform_random_key two more platform-boundary
    pairs, #5247's rc_new_in the Allocator of a shared block, #5122's
    sys_sendto/sys_recvfrom the five raw pointer registers of the UDP pair, and
    #5300's sys_pty_open, sys_tty_getwinsize and sys_tty_setwinsize the pty
    syscall boundary (the first of two i32s, and two Winsize records).
    #5522's sys_statx and sys_statfs are two more syscall boundaries, each a
    path and a kernel-filled buffer. #5703's sys_unlinkat (a path) and
    sys_symlinkat (a target and a path) are the confined unlink and symlink.
    #5890's sys_input_axis is the input_axis(2) range record: 146. #6400's
    print sinks take a view (Vec.push_bytes a Span<T>, Writer.write_str a
    StrView), retiring the two compiler-ABI pairs: 144. #6794 makes net's
    eleven socket/epoll sys_* shims private (Socket and Epoll are the API),
    so their 18 raw-ptr and 2 ptr-len rows leave the count: 126 and 30.
    #6826 reads an Allocator and its capacity as a receiver and its
    argument, not a run: ptr-len-param exempt 30 -> 26. #6827's
    string_new_in and string_with_cap_in take an @Allocator, as
    Allocator.malloc's receiver is: string.ritz has no raw pointer left: 124.
    #6985 deletes sys's callerless wrappers: 114 raw-ptr and 25 ptr-len.
    sys's ritz_platform_stdout_write is what a compiled print calls with the
    bytes it gathered: 115 and 26. The Windows target defines sys_open,
    sys_getcwd, sys_chdir and sys_munmap as Linux and Harland do, for the
    callers that name them on every target: 119 and 28.
    """
    for name in ("str", "io", "string", "strview", "gvec"):
        for line in (RITZ_ROOT / "ritzlib" / f"{name}.ritz").read_text().splitlines():
            if "standard-exempt" in line:
                assert not any(w in line for w in C_STRING_WORDS), f"{name}.ritz: {line}"
    summary = summarise(scan_tree([RITZ_ROOT / "ritzlib" / f"{n}.ritz"
                                   for n in ("string", "strview", "gvec")]))
    assert summary["raw-ptr-param"] == {"violations": 0, "exempt": 3}
    assert summary["null-return"] == {"violations": 0, "exempt": 1}
    assert summary["sentinel-return"] == {"violations": 0, "exempt": 0}
    tree = summarise(scan_tree([RITZ_ROOT / "ritzlib"]))
    assert tree["raw-ptr-param"] == {"violations": 0, "exempt": 119}
    assert tree["ptr-len-param"] == {"violations": 0, "exempt": 28}
    assert tree["null-return"] == {"violations": 0, "exempt": 9}  # + Allocator.calloc
    assert tree["sentinel-return"] == {"violations": 0, "exempt": 2}
