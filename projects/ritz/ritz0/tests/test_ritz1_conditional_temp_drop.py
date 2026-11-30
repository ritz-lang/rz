"""AGAST #5245: a temporary made in one arm of a `match` must not drop on the
arm that never made it.

    fn fill(second: Option<i32>)
        match second
            Some(_) =>
                make().peek()      # the call's Tracked result is a temporary
            None =>
                pass

The arm value is emitted after the arms branch, but its drop is queued at the
enclosing statement's end — the join block, which the `None` arm also reaches.
The drop flag was set only on the `Some` path, so `None` read an unassigned
i1: a coin flip decided whether the `None` arm dropped a slot it never wrote.
With a `String` (as in ritzgen's `out.push_str(f().as_view())`) that free hit
freed memory.

valgrind reports the unassigned read regardless of the bit's value, so this
test is deterministic where a drop counter alone would not be: the counter is
0 or a spurious 1 depending on stack garbage.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ_START = RITZ_ROOT / "runtime" / "ritz_start.x86_64.o"
RITZ1_SELFHOSTED = RITZ_ROOT / "ritz1" / "build" / "ritz1_selfhosted"
VG_ERR = 97

# A move-only type with no libc: the temporary's drop is a counter.
PROGRAM = """\
trait Drop
    fn drop(self: @&Self)

var DROPS: i32 = 0

struct Tracked
    id: i32

impl Drop for Tracked
    fn drop(self: @&Tracked)
        DROPS = DROPS + 1

impl Tracked
    fn peek(self: @Tracked) -> i32
        return self.id

enum Choice
    Has(i32)
    No

fn make() -> Tracked
    return Tracked { id: 7 }

fn fill(second: Choice)
    match second
        Has(_) =>
            make().peek()
        No => pass

pub fn main() -> i32
    fill(Choice.No)
    if DROPS != 0
        return 1
    fill(Choice.Has(1))
    if DROPS != 1
        return 2
    return 0
"""


@pytest.fixture
def valgrind() -> str:
    path = shutil.which("valgrind")
    if path is None:
        pytest.skip("valgrind not installed")
    return path


def _compile_and_link(ritz1: Path, tmp_path: Path) -> Path:
    """`PROGRAM` to an executable, as `_run` links a row (-nostdlib)."""
    src = tmp_path / "main.ritz"
    src.write_text(PROGRAM)
    ll = tmp_path / "main.ll"
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    comp = subprocess.run([str(ritz1), str(src), "-o", str(ll)], cwd=tmp_path,
                          env=env, capture_output=True, text=True, timeout=300)
    assert comp.returncode == 0 and ll.exists(), (
        f"{ritz1} failed:\n{comp.stdout[-2000:]}\n{comp.stderr[-2000:]}")
    exe = tmp_path / "main"
    link = subprocess.run(["clang", str(RITZ_START), str(ll), "-o", str(exe),
                           "-nostdlib"], cwd=tmp_path,
                          capture_output=True, text=True, timeout=300)
    assert link.returncode == 0, f"would not link:\n{link.stderr[-2000:]}"
    return exe


@pytest.mark.integration
@pytest.mark.parametrize("bin_fixture", ["ritz1_bin", "ritz1_selfhosted"])
def test_a_match_arm_temporary_does_not_drop_on_the_other_arm(
        request, bin_fixture, valgrind, tmp_path):
    ritz1 = request.getfixturevalue(bin_fixture)
    exe = _compile_and_link(ritz1, tmp_path)
    # The program's own status first: an unassigned flag that happens to read
    # 0 hides the bug from the counter, but valgrind still reports the read.
    ran = subprocess.run([str(exe)], capture_output=True, timeout=60)
    assert ran.returncode == 0, f"drop count wrong: exit {ran.returncode}"
    vg = subprocess.run([valgrind, "-q", f"--error-exitcode={VG_ERR}", str(exe)],
                        capture_output=True, text=True, timeout=300)
    assert vg.returncode != VG_ERR, (
        "valgrind saw an unassigned value/free:\n"
        + "\n".join(line for line in vg.stderr.splitlines()
                    if "uninitialised" in line or "Invalid" in line)[-2000:])
    assert vg.returncode == 0, f"valgrind exit {vg.returncode}:\n{vg.stderr[-2000:]}"
