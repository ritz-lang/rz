"""AGAST #4636: ritzlib (all modules)'s C-shaped API fns, pinned down-only.

The whole tree, so a new C-shaped fn in a module with no file here fails
too.  The per-module files say where the counts are.

The pin is a ceiling of (violations, violations + exempt) per counting rule
(standard_report.ratchet_breaches): a migration that lowers a count passes,
and a new C-shaped fn, exempt or not, fails.  Lower the pin when you lower
the count.  A rule not listed is pinned at zero.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from standard_report import ratchet_breaches, scan_tree, summarise

pytestmark = pytest.mark.unit

RITZ_ROOT = Path(__file__).resolve().parent.parent.parent

# status-return went to (19, 101) when #4929 taught the rule new shapes;
# AGAST #4930 ported those 19 to Result / Option / (), leaving 86 exempt
# protocol boundaries (Writer.push_bytes, the Display bodies, sys_*).
# #5121's sys_getrandom is one more sys_* raw pair: the count-or-errno the
# kernel returns, with ritzlib.random.getrandom the Result wrapper.
# #5199's sys_openat and sys_mkdirat are the same shape for the walk that
# ritzlib.confined turns into a Result.
# #5208's ritz_platform_random_key is the random-key platform hook: a raw byte
# range and getrandom's count-or-errno, which hashmap draws its seed from.
# #5221's sys_setrlimit is the same raw 0-or--errno from the kernel.
# #5122 adds sys_sendto and sys_recvfrom, the same count-or--errno pair.
# #5300 adds sys_pty_open (one out-param i32) and the pty/winsize syscall
# wrappers, which are three raw status returns.
# #5522 adds sys_statx, sys_statfs and sys_umask, three more raw kernel
# results.
# tty_attach (sys_tty_attach, 110) is the same raw 0-or--errno from the kernel.
# #5703 adds sys_unlinkat and sys_symlinkat, the raw 0-or--errno under
# ritzlib.confined's remove, remove_dir and symlink.
# #5890 adds sys_input_axis, the raw 0-or--errno under
# ritzlib.input.input_axis_range.
PINS = {"out-param": (0, 14), "status-return": (0, 103)}


def test_ritzlib_c_shapes_only_go_down():
    summary = summarise(scan_tree([RITZ_ROOT / "ritzlib"]))
    assert ratchet_breaches(summary, PINS) == []


def test_ritzlib_has_no_raw_alloc_violation():
    """AGAST #4689: mapping.munmap, the last one, is exempt (ritzlib.mapping IS the mmap owner)."""
    summary = summarise(scan_tree([RITZ_ROOT / "ritzlib"]))
    assert summary["raw-alloc"]["violations"] == 0
