"""ritz1 judges the arguments of a static call `T.m(..)` against its params.

THE DEFECT

ref_value's method walk (ritz1/src/ref_value.ritz) took any method whose
first param is not `self` for a looser-name method (`v.push(x)` for
`vec_push(v, x)`), whose receiver is its first argument, and left every
slot unjudged. `Q.from(@p)` with `p: @P` and `fn from(p: @P)` is a static
call: each argument has its own param, so `@p` (an `@@P`) must be refused as
ritz0 refuses it. ritz1 compiled it and read through the wrong pointer.
The test for a static call is the one enum_as_int already made, now shared
as bool_check's sbk_static_call.
"""

import os
import subprocess

import pytest

from test_ritz1_builtin_struct_shadow import RITZ_ROOT, RITZ1_BIN, _run
from ritz0_inproc import run_ritz0

REFUSAL = "a reference to one type doesn't fit a reference to another"

PRELUDE = """
struct P
    x: i64

struct Q
    y: i64

impl Q
    pub fn from(p: @P) -> Q
        Q { y: p.x }
"""

DOUBLE_BORROW = PRELUDE + """
fn pass_on(p: @P) -> i64
    Q.from(@p).y

pub fn main(args: Span<StrView>) -> i32
    let p: P = P { x: 7 }
    pass_on(@p) as i32
"""

PASSED_ON = PRELUDE + """
fn pass_on(p: @P) -> i64
    Q.from(p).y

pub fn main(args: Span<StrView>) -> i32
    let p: P = P { x: 7 }
    pass_on(@p) as i32
"""


def _compile(compiler: str, tmp_path, program: str):
    src = tmp_path / f"double_borrow_{compiler}.ritz"
    src.write_text(program)
    ll = tmp_path / f"double_borrow_{compiler}.ll"
    env = dict(os.environ, RITZ_PATH=str(RITZ_ROOT))
    if compiler == "ritz0":
        return run_ritz0([str(src), "-o", str(ll)], cwd=tmp_path, env=env, timeout=300)
    return subprocess.run([str(RITZ1_BIN), str(src), "-o", str(ll)], cwd=tmp_path,
                          env=env, capture_output=True, text=True, timeout=300)


@pytest.mark.integration
def test_ritz0_refuses_a_double_borrow_into_a_static_call(tmp_path):
    """The reference answer. If this changes, the oracle moved, not ritz1."""
    comp = _compile("ritz0", tmp_path, DOUBLE_BORROW)
    assert REFUSAL in comp.stdout + comp.stderr


@pytest.mark.integration
def test_ritz1_refuses_a_double_borrow_into_a_static_call(ritz1_bin, tmp_path):
    """ritz1 left a static call's slots unjudged and compiled `@p` of an `@P`."""
    comp = _compile("ritz1_bootstrap", tmp_path, DOUBLE_BORROW)
    assert comp.returncode != 0
    assert REFUSAL in comp.stdout + comp.stderr


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ["ritz0", "ritz1_bootstrap"])
def test_a_reference_passed_on_to_a_static_call_runs(ritz1_bin, tmp_path, compiler):
    """The same call with the reference passed on as it is."""
    assert _run(compiler, tmp_path, f"passed_on_{compiler}", PASSED_ON) == 7
