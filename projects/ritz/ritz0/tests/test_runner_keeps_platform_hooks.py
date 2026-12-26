"""The runner keeps ritzlib.sys's platform hooks global and weak.

ritzunit's runner imports ritzlib.sys, which defines the core's platform hooks
(`ritz_platform_page_map` and the rest) for a hosted program. The runner
merges its modules with `ld -r` and localizes everything but `main` and weak
definitions, so a test that does not import ritzlib.sys itself used to get
sys's hooks as locals nobody could call: ritzlib.memory bound to the
compiler's weak raw-syscall fallback in the test module instead, and missed
what sys's hooks do (keeping freed page mappings for reuse).

The runner now keeps each hook it defines global but weak. A test module's own
strong hook (a kernel's, a stub) still wins; otherwise the runner's copy,
linked before the test module, wins over the fallback the test module emits.
"""

import subprocess
import sys
from pathlib import Path

import pytest

RITZ0_DIR = Path(__file__).parents[1].resolve()
RITZ_ROOT = RITZ0_DIR.parent
sys.path.insert(0, str(RITZ0_DIR))

import test_runner  # noqa: E402

pytestmark = [pytest.mark.integration]

IR = """
declare i8* @"ritz_platform_page_unmap"(i8*, i64)

define i8* @"ritz_platform_page_map"(i64 %"len")
{
entry:
  ret i8* null
}

define weak void @"ritz_platform_fatal"(i8* %"m", i64 %"n", i32 %"s")
{
entry:
  ret void
}

define i32 @"main"(i32 %"argc", i8** %"argv")
{
entry:
  %"p" = call i8* @"ritz_platform_page_unmap"(i8* null, i64 0)
  ret i32 0
}
"""


def _object(tmp_path):
    ll = tmp_path / "m.ll"
    ll.write_text(IR)
    obj = tmp_path / "m.o"
    result = subprocess.run(["clang", "-c", str(ll), "-o", str(obj)],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return obj


def test_a_strong_hook_definition_is_listed(tmp_path):
    hooks, error = test_runner._platform_hooks_defined(str(_object(tmp_path)))
    assert error is None
    assert hooks == ["ritz_platform_page_map"]


def test_a_hook_only_referenced_or_already_weak_is_not(tmp_path):
    # Weakening an undefined reference would let it resolve to nothing, and a
    # weak definition is kept global already.
    hooks, error = test_runner._platform_hooks_defined(str(_object(tmp_path)))
    assert error is None
    assert "ritz_platform_page_unmap" not in hooks
    assert "ritz_platform_fatal" not in hooks


# A block freed through ritzlib.sys's hooks stays mapped for reuse, so the
# write after the free lands; freed through the raw stand-in, it is unmapped
# and the write kills the test with SIGSEGV.
SYS_HOOK_SOURCE = """\
import ritzlib.gvec

fn freed_block() -> *u8
    let v: Vec<u8> = vec_zeroed<u8>(16384)
    v.as_ptr()

[[test]]
fn test_a_freed_large_block_stays_mapped() -> i32
    let p: *u8 = freed_block()
    *p = 7
    assert *p == 7
    0
"""

# The test's own strong hooks: pages from a static arena, and a count of the
# blocks given back. ritzlib.sys's weak copy in the runner must lose to them.
OWN_HOOK_SOURCE = """\
import ritzlib.gvec

const ARENA_BYTES: i64 = 16777216
const PAGE_BYTES: i64 = 4096

var g_arena: [ARENA_BYTES]u8
var g_arena_used: i64 = 0
var g_own_unmaps: i64 = 0

pub fn ritz_platform_page_map(len: i64) -> *u8
    let base: i64 = @g_arena[0] as i64
    let start: i64 = (base + g_arena_used + PAGE_BYTES - 1) / PAGE_BYTES * PAGE_BYTES
    if start - base + len > ARENA_BYTES
        return null
    g_arena_used = start - base + len
    start as *u8

pub fn ritz_platform_page_unmap(p: *u8, len: i64) -> i32
    g_own_unmaps += 1
    0

fn drop_a_large_block() -> i64
    let v: Vec<u8> = vec_zeroed<u8>(16384)
    v.len()

[[test]]
fn test_the_tests_own_hooks_are_called() -> i32
    let before: i64 = g_own_unmaps
    assert drop_a_large_block() == 16384
    assert g_own_unmaps == before + 1
    0
"""


def _build_and_run(tmp_path, monkeypatch, compiler, source):
    monkeypatch.setenv("RITZ_PATH", str(RITZ_ROOT))
    src = tmp_path / "test_hooks.ritz"
    src.write_text(source)
    build = tmp_path / "build"
    build.mkdir()
    exe, error = test_runner.build_test_binary(str(src), str(build), compiler)
    assert error is None, error
    return exe, subprocess.run([exe, "-q"], capture_output=True, text=True, timeout=120)


def _definitions(exe, name):
    """The `nm` type letter of each definition of `name` in `exe`."""
    result = subprocess.run(["nm", str(exe)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return [parts[1] for parts in (line.split() for line in result.stdout.splitlines())
            if len(parts) == 3 and parts[2] == name]


@pytest.mark.parametrize("compiler", ["ritz0", "ritz1"])
def test_the_runners_sys_hooks_beat_the_test_modules_stand_ins(tmp_path, monkeypatch, compiler):
    exe, run = _build_and_run(tmp_path, monkeypatch, compiler, SYS_HOOK_SOURCE)
    assert run.returncode == 0, f"{compiler}: the raw stand-in unmapped the block\n{run.stdout}{run.stderr}"
    for hook in ("ritz_platform_page_map", "ritz_platform_page_unmap"):
        # One definition, global: not sys's copy localized beside a stand-in.
        assert _definitions(exe, hook) in (["W"], ["T"]), (hook, _definitions(exe, hook))


@pytest.mark.parametrize("compiler", ["ritz0", "ritz1"])
def test_a_tests_own_strong_hooks_beat_the_runners(tmp_path, monkeypatch, compiler):
    exe, run = _build_and_run(tmp_path, monkeypatch, compiler, OWN_HOOK_SOURCE)
    assert run.returncode == 0, f"{compiler}: the test's own unmap was not called\n{run.stdout}{run.stderr}"
