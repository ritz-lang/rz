"""AGAST #2035 — a whole inline array field read into a local array
(`let a: [N]T = x.f`, `a = x.f`) is copied by ritz1 when the length and element
type match; ritz0/test/test_issue_array_field_whole_assign.ritz covers that
through the matrix.

Anything else must fail closed with a diagnostic.  Before #2035 every shape here
compiled with exit 0 and emitted `store i64 <[N x T]>` (or a scalar into an
array slot), which only clang caught.  None of these programs is valid Ritz,
and ritz0 rejects them all.  Until AGAST #2090 ritz0 accepted
`let a: [3]i64 = <a [2]i64>` from any source: a field, a local, `p.f`, `(*p).f`.
It now refuses a whole-array `let`, `var` or assign of another length at the
statement, in ritz1's words.

Every compiler refuses each one in the same words at the same line, and ritz1
refuses it in Sema: a "ritz1 cannot emit:" here is the emitter's fallback
speaking where Sema should have (AGAST #6800).
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

from array_rules import ELEMENT_MISMATCH
from ritz0_inproc import run_ritz0

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BINS = {
    "ritz1_bootstrap": RITZ_ROOT / "ritz1" / "build" / "ritz1_bootstrap",
    "ritz1": RITZ_ROOT / "ritz1" / "build" / "ritz1",
}
COMPILERS = ("ritz0", "ritz1_bootstrap", "ritz1")

PRELUDE = """\
struct Wide
    vals: [2]i64
    small: [2]i32
    tail: i64

"""

LEN = "array length does not match the local array's length"
ELEM = ELEMENT_MISMATCH
LET_NOT_ARRAY = "`a` is declared `[2]i64` but its initialiser has type `i64`"
STORE_NOT_ARRAY = "cannot assign to `a`: cannot store i64 to [2]i64: mismatching types"

# name -> (body of main, diagnostic substring)
CASES = {
    "let_len_mismatch": (
        "    let a: [3]i64 = w.vals\n",
        LEN,
    ),
    "assign_len_mismatch": (
        "    var a: [3]i64 = [0, 0, 0]\n    a = w.vals\n",
        LEN,
    ),
    "let_elem_mismatch": (
        "    let a: [2]i64 = w.small\n",
        ELEM,
    ),
    "assign_elem_mismatch": (
        "    var a: [2]i64 = [0, 0]\n    a = w.small\n",
        ELEM,
    ),
    # The length rule doesn't depend on where the array comes from.
    "let_local_len_mismatch": (
        "    let a: [3]i64 = loc\n",
        LEN,
    ),
    "let_local_shorter": (
        "    let a: [1]i64 = loc\n",
        LEN,
    ),
    "let_ptr_field_len_mismatch": (
        "    let a: [3]i64 = p.vals\n",
        LEN,
    ),
    "let_deref_field_len_mismatch": (
        "    let a: [3]i64 = (*p).vals\n",
        LEN,
    ),
    "var_len_mismatch": (
        "    var a: [3]i64 = w.vals\n",
        LEN,
    ),
    "let_scalar_field": (
        "    let a: [2]i64 = w.tail\n",
        LET_NOT_ARRAY,
    ),
    "assign_scalar_field": (
        "    var a: [2]i64 = [0, 0]\n    a = w.tail\n",
        STORE_NOT_ARRAY,
    ),
}

# ritz0 accepts these without a type error.  Strict xfail: once ritz0 rejects
# one, its entry must be removed here.
KNOWN_RITZ0_GAPS = set()


def _program(body: str) -> str:
    return (
        PRELUDE
        + "pub fn main() -> i32\n"
        + "    var w: Wide = Wide { vals: [1, 2], small: [3, 4], tail: 5 }\n"
        + "    var loc: [2]i64 = [1, 2]\n"
        + "    let p: *Wide = @w\n"
        + body
        + "    0\n"
    )


def _compile(compiler: str, tmp_path: Path, name: str):
    src = tmp_path / f"{name}_{compiler}.ritz"
    src.write_text(_program(CASES[name][0]))
    ll = tmp_path / f"{name}_{compiler}.ll"
    env = dict(os.environ, RITZ_PATH=f"{tmp_path}:{RITZ_ROOT}")
    if compiler == "ritz0":
        proc = run_ritz0([str(src), "-o", str(ll)], cwd=tmp_path, env=env, timeout=300)
    else:
        proc = subprocess.run(
            [str(RITZ1_BINS[compiler]), str(src), "-o", str(ll)],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            timeout=300,
        )
    return proc, ll


@pytest.mark.integration
@pytest.mark.parametrize(
    "name",
    [
        pytest.param(
            n,
            marks=pytest.mark.xfail(
                strict=True, reason="AGAST #2090: ritz0 misses this type error"
            ),
        )
        if n in KNOWN_RITZ0_GAPS
        else n
        for n in sorted(CASES)
    ],
)
def test_ritz0_rejects(tmp_path, name):
    """The oracle: none of these programs is valid Ritz."""
    proc, _ = _compile("ritz0", tmp_path, name)
    assert proc.returncode != 0, f"ritz0 accepted {name}; the oracle moved"


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(CASES))
@pytest.mark.parametrize("compiler", COMPILERS)
def test_refused_in_the_same_words(ritz1_bin, ritz1, tmp_path, compiler, name):
    """Each compiler refuses at the statement's line, in the same words, and
    writes no output; ritz1 says it from Sema, not as an emitter fallback."""
    proc, ll = _compile(compiler, tmp_path, name)
    out = proc.stdout + proc.stderr
    line = _program(CASES[name][0]).count("\n") - 1
    assert proc.returncode != 0, f"{compiler} accepted {name}:\n{out[-2000:]}"
    assert re.search(rf":{line}:\d+: (error: )?{re.escape(CASES[name][1])}", out), out[-2000:]
    assert "ritz1 cannot emit" not in out, out[-2000:]
    assert not ll.exists(), f"{compiler} wrote output as it refused"


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(n for n in CASES if CASES[n][1] == LEN))
@pytest.mark.parametrize("compiler", COMPILERS)
def test_length_is_refused_at_the_statement(ritz1_bin, ritz1, tmp_path, compiler, name):
    """AGAST #2090: a whole-array let / var / assign of another length is
    refused located at the statement (its last line, column 5), not with
    llvmlite's `cannot store [2 x i64] to [3 x i64]*`."""
    proc, _ = _compile(compiler, tmp_path, name)
    out = proc.stdout + proc.stderr
    line = _program(CASES[name][0]).count("\n") - 1
    assert proc.returncode != 0, f"{compiler} accepted {name}"
    assert f":{line}:5: {LEN}" in out or f":{line}:5: error: {LEN}" in out, out[-2000:]
    assert "mismatching types" not in out, out[-2000:]
