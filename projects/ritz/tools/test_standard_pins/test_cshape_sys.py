"""AGAST #4636: sys.ritz's C-shaped API fns, pinned down-only.

The sys_* kernel ABI is exempt by `standard-exempt-file(sys_*)`; the last
non-exempt fns (signal_ignore, tcgetattr, get_winsize, ...) moved to
ritzlib.process and ritzlib.term as Results (AGAST #4686).

The pin is a ceiling of (violations, violations + exempt) per counting rule
(standard_report.ratchet_breaches): a migration that lowers a count passes,
and a new C-shaped fn, exempt or not, fails.  Lower the pin when you lower
the count.  A rule not listed is pinned at zero.
"""

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from standard_report import DEF_RE, _ritz_files, ratchet_breaches, scan_tree, strip_comment, summarise

pytestmark = pytest.mark.unit

RITZ_ROOT = Path(__file__).resolve().parent.parent.parent
SYS = RITZ_ROOT / "ritzlib" / "sys.ritz"

# sys_getrandom is one more sys_* raw pair: bytes-or--errno from the
# kernel ABI, wrapped as Result by ritzlib.random.getrandom.
# sys_openat and sys_mkdirat are the same: the parent-relative raw ABI
# that ritzlib.confined wraps as Result<_, ConfineError>.
# ritz_platform_random_key is the same pair as the hosted hook
# hashmap's seeded constructors call; it fills a raw range or returns -errno.
# sys_setrlimit is the kernel's raw 0-or--errno result; a harness
# applies it to a forked child before exec, through ritzlib.process.
# sys_statx, sys_statfs and sys_umask are coreutils' stat, df and
# chmod/touch: the kernel's raw result, wrapped as Results by ritzlib.fs.
# tty_attach (sys_tty_attach, 110) is one more raw 0-or--errno wrapper: the
# session's input attachment, which ritzlib.termsession sets on entering raw
# mode.
# sys_unlinkat and sys_symlinkat are the parent-relative unlink and
# symlink ritzlib.confined wraps as Result<(), ConfineError> for checkout.
# sys_input_axis is the raw 0-or--errno input_axis(2), wrapped as
# Result<AxisRange, Errno> by ritzlib.input.input_axis_range.
# The Windows target defines sys_open, sys_getcwd and sys_chdir as Linux and
# Harland do, for the callers that name them on every target (ritzlib.os.env,
# ritzlib.path, ritzlib.fs): three more raw results.
PINS = {"out-param": (0, 10), "status-return": (0, 77)}  # pty/winsize syscall wrappers


def test_sys_c_shapes_only_go_down():
    summary = summarise(scan_tree([RITZ_ROOT / "ritzlib" / "sys.ritz"]))
    assert ratchet_breaches(summary, PINS) == []


# sentinel-return isn't a C_SHAPE_KEYS rule, so it's pinned here:
# signalfd_read's "0 = none pending, negative = errno" went to ritzlib.process
# as Result<Option<i32>, Errno>.  What's left is at_fdcwd (AT_FDCWD, -100, not
# an error) in sys.ritz, and 4 in all of ritzlib.  Down only.
def test_sentinel_returns_only_go_down():
    sys_ritz = summarise(scan_tree([RITZ_ROOT / "ritzlib" / "sys.ritz"]))["sentinel-return"]
    ritzlib = summarise(scan_tree([RITZ_ROOT / "ritzlib"]))["sentinel-return"]
    assert sys_ritz["violations"] == 0 and sys_ritz["exempt"] <= 1
    assert ritzlib["violations"] == 0 and ritzlib["exempt"] <= 4


# Not ritz_platform_*: core modules bind those hooks by link name (`extern fn`),
# never by importing ritzlib.sys.
PUB_FN_RE = re.compile(r"^pub fn (?!ritz_platform_)(\w+)", re.M)
IMPORTS_SYS_RE = re.compile(r"^(?:pub )?import\s+ritzlib\.sys\b", re.M)
# An import statement, its `{...}` name list included when it spans lines.
IMPORT_STMT_RE = re.compile(r"^(?:pub )?import\b[^\n{]*(?:\{[^}]*\})?", re.M)
WORD_RE = re.compile(r"\w+")

# Public with no caller, each for a reason.
CALLERLESS_OK = {
    "sys_spawn_bg",  # the documented wrapper of KERNEL_CONTRACT.md's SYS_SPAWN_BG,
                     # pinned by ritz0/tests/test_harland_preempt.py
}


def _callerless(sys_ritz: Path, root: Path) -> set[str]:
    """The `pub fn`s of `sys_ritz` that no .ritz file under `root` uses.

    A use is the name in code of a file that imports ritzlib.sys: not in a
    comment, an import list or a definition, and not another module's fn of
    the same name (the harland kernel has its own sys_fstat).
    """
    left = set(PUB_FN_RE.findall(sys_ritz.read_text()))
    for path in _ritz_files(root, Path("/nonexistent")):
        text = path.read_text(errors="replace")
        if path == sys_ritz or not IMPORTS_SYS_RE.search(text):
            continue
        for line in IMPORT_STMT_RE.sub("", text).split("\n"):
            if not DEF_RE.match(line):
                left.difference_update(WORD_RE.findall(strip_comment(line)))
    return left


def test_every_pub_fn_of_sys_has_a_caller():
    # Equality, so an allow-list entry that gains a caller or goes is dropped.
    assert _callerless(SYS, RITZ_ROOT.parent) == CALLERLESS_OK


def test_callerless_counts_only_real_uses(tmp_path):
    sys_ritz = tmp_path / "sys.ritz"
    names = ("called", "by_name", "in_comment", "only_imported", "homonym", "defined")
    sys_ritz.write_text("".join(f"pub fn sys_{n}()\n    pass\n" for n in names))
    (tmp_path / "user.ritz").write_text(
        "import ritzlib.sys {\n    sys_called, sys_by_name,\n    sys_only_imported\n}\n"
        "fn sys_defined()\n"
        "    sys_called()  # not sys_in_comment()\n"
        "    run(sys_by_name)\n")
    (tmp_path / "kernel.ritz").write_text(
        "import kernel.fs { sys_homonym }\nfn f()\n    sys_homonym()\n")
    assert _callerless(sys_ritz, tmp_path) == {
        "sys_in_comment", "sys_only_imported", "sys_homonym", "sys_defined"}
