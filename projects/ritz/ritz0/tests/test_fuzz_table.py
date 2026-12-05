"""AGAST #5230: `[[fuzz]]` functions and the fuzz table (`--fuzz-table`).

A fuzz target is declared the way a test is, with an attribute, and the
compiler, in fuzz mode, emits the table the ritzunit fuzz driver iterates:

    @__ritz_fuzzes        = constant [N x { StrView, i32 ([u8])* }]
    @__ritz_fuzzes_count  = constant i64 N
    define { StrView, i32 ([u8])* }* @__ritz_fuzz_table(i64* %count)

The file's `main`, if any, is dropped as in test mode; the driver supplies
it, and `_start` is emitted without a local definition.
"""

import importlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from ritz0_inproc import run_ritz0

pytestmark = pytest.mark.integration

RITZ_ROOT = Path(__file__).resolve().parents[2]

FUZZ_SOURCE = """\
[[fuzz]]
fn fuzz_parse(input: [u8]) -> i32
    if input.len == 0
        return 1
    0

fn main() -> i32
    99
"""


def _compile(tmp_path: Path, src: str, name: str = "t", *args: str):
    path = tmp_path / f"{name}.ritz"
    path.write_text(src)
    ll = tmp_path / f"{name}.ll"
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    proc = run_ritz0([str(path), "-o", str(ll), *args], cwd=tmp_path, env=env,
                     timeout=300)
    return proc, ll


def test_fuzz_mode_emits_the_fuzz_table(tmp_path):
    proc, ll = _compile(tmp_path, FUZZ_SOURCE, "t", "--fuzz-table")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    ir = ll.read_text()
    assert "__ritz_fuzz_table" in ir, "the accessor the driver calls"
    assert "__ritz_fuzzes_count" in ir
    assert "fuzz_parse" in ir, "the target's name is in the table"
    assert "__ritz_test_table" not in ir, "a fuzz compile is not a test compile"


def test_fuzz_mode_drops_the_file_main_and_emits_start(tmp_path):
    proc, ll = _compile(tmp_path, FUZZ_SOURCE, "t", "--fuzz-table")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    ir = ll.read_text()
    # The driver (fuzz_main.ritz) is `main`; the file's own must not be defined.
    assert '"__ritz_fuzz_table"' in ir
    assert "define i32 @main(" not in ir
    assert "define " in ir and "@_start" in ir


def test_fuzz_function_takes_exactly_one_slice(tmp_path):
    proc, ll = _compile(tmp_path, """\
[[fuzz]]
fn fuzz_no_params() -> i32
    0
""", "t", "--fuzz-table")
    out = proc.stdout + proc.stderr
    assert proc.returncode != 0, out
    assert "[[fuzz]] function 'fuzz_no_params' must take exactly one parameter" in out


def test_fuzz_function_parameter_is_bytes(tmp_path):
    proc, ll = _compile(tmp_path, """\
[[fuzz]]
fn fuzz_text(input: StrView) -> i32
    0
""", "t", "--fuzz-table")
    out = proc.stdout + proc.stderr
    assert proc.returncode != 0, out
    assert "must take its input as `[u8]`" in out


def test_fuzz_function_returns_an_integer_or_nothing(tmp_path):
    proc, ll = _compile(tmp_path, """\
struct Odd
    n: i32

[[fuzz]]
fn fuzz_odd(input: [u8]) -> Odd
    Odd { n: input.len as i32 }
""", "t", "--fuzz-table")
    out = proc.stdout + proc.stderr
    assert proc.returncode != 0, out
    assert "must return an integer or nothing" in out


def test_a_fuzz_compile_without_the_flag_emits_no_table(tmp_path):
    proc, ll = _compile(tmp_path, FUZZ_SOURCE, "t")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "__ritz_fuzz_table" not in ll.read_text()


BRANCH_SOURCE = """\
[[fuzz]]
fn fuzz_branch(input: [u8]) -> i32
    if input.len > 3
        return 1
    if input.len == 0
        return 2
    0
"""

DEPENDENCY_SOURCE = """\
fn classify(n: i32) -> i32
    if n > 0
        return 1
    0

fn main() -> i32
    classify(0)
"""


def test_fuzz_mode_instruments_every_block_with_an_edge_counter(tmp_path):
    proc, ll = _compile(tmp_path, BRANCH_SOURCE, "t", "--fuzz-table")
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, out
    ir = ll.read_text()
    assert "__ritz_edges_cells" in ir, "the shared counter slots"
    assert "__ritz_edges_prev" in ir, "the previous block, for edge hashing"
    assert "__ritz_edges_install" in ir, "the driver installs the mapping"
    assert "__ritz_edges_enabled" in ir, "only the forked child counts"
    assert "__ritz_edges_child_begin" in ir
    assert "__ritz_edge_base" in ir and "__ritz_edges_scratch" in ir, "a disabled probe counts into private scratch"
    # One increment at each basic block: the entry, both if arms and the
    # fall-through, at least.
    assert ir.count("add i64") >= 4, ir
    assert "__ritz_edge_slot" in ir, "each edge names its counter"


def test_edge_counters_are_off_outside_fuzz_mode(tmp_path):
    proc, ll = _compile(tmp_path, BRANCH_SOURCE, "t")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "__ritz_edges" not in ll.read_text()


def test_fuzz_counters_instrument_a_dependency_without_a_table(tmp_path):
    proc, ll = _compile(tmp_path, DEPENDENCY_SOURCE, "t",
                        "--fuzz-counters", "--no-runtime")
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0, out
    ir = ll.read_text()
    assert "__ritz_edges_cells" in ir, "a dependency joins the counter table"
    assert "__ritz_fuzz_table" not in ir, "only the root emits a table"
    assert "@_start" not in ir, "a dependency has no entry point"
    # The global slots belong to the fuzz-mode root.
    assert "__ritz_edges_install" not in ir


NAMES_THE_SLOT = """\
pub fn slot_decl() -> StrView
    "@__ritz_edges_cells = external global ptr"
"""


def _object(tmp_path: Path, src: str, name: str, *args: str) -> bytes:
    proc, ll = _compile(tmp_path, src, name, "--no-runtime", *args)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    obj = tmp_path / f"{name}.o"
    r = subprocess.run(["clang", "-c", "-O2", str(ll), "-o", str(obj)],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    return obj.read_bytes()


@pytest.mark.skipif(shutil.which("clang") is None, reason="needs clang")
def test_the_build_cache_tells_a_fuzz_counters_object_from_a_plain_one(tmp_path):
    """cas.instrumentation_marker, which keeps edge-counted objects out of
    the build cache, marks a `--fuzz-counters` object; not the same module
    plain, nor a plain one holding the slot's name as text (ritz1's
    emitter does)."""
    if str(RITZ_ROOT) not in sys.path:
        sys.path.insert(0, str(RITZ_ROOT))
    cas = importlib.import_module("cas")
    fuzzed = _object(tmp_path, DEPENDENCY_SOURCE, "fuzzed", "--fuzz-counters")
    plain = _object(tmp_path, DEPENDENCY_SOURCE, "plain")
    text = _object(tmp_path, NAMES_THE_SLOT, "text")
    assert b"__ritz_edges_cells" in text, "precondition: the name is in the object's bytes"
    assert cas.instrumentation_marker(fuzzed) == "__ritz_edges_cells"
    assert cas.instrumentation_marker(plain) == ""
    assert cas.instrumentation_marker(text) == ""
