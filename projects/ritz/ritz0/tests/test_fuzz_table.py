"""AGAST #5230: `[[fuzz]]` functions and the fuzz table (`--fuzz-table`).

A fuzz target is declared the way a test is, with an attribute, and the
compiler, in fuzz mode, emits the table the ritzunit fuzz driver iterates:

    @__ritz_fuzzes        = constant [N x { StrView, i32 ([u8])* }]
    @__ritz_fuzzes_count  = constant i64 N
    define { StrView, i32 ([u8])* }* @__ritz_fuzz_table(i64* %count)

The file's `main`, if any, is dropped as in test mode; the driver supplies
it, and `_start` is emitted without a local definition.
"""

import os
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
