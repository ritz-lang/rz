#!/usr/bin/env python3
"""`?` on a call through a fn-typed parameter or local.

    fn apply(f: fn(i32) -> Result<i32, i32>, x: i32) -> Result<i32, i32>
        let y = f(x)?

`_infer_ritz_type` typed a call only by a fn of the callee's name, so a call
through a parameter or local holding a fn had no type and `?` raised "Try
operator requires a Result or an Option". The fn type's own return type
says what the call gives.

The fixture avoids ritzlib so it compiles with --no-runtime.
"""

import pytest

from ritz0_inproc import run_ritz0

pytestmark = pytest.mark.integration


def _compile(tmp_path, source):
    src = tmp_path / "unit.ritz"
    src.write_text(source)
    return run_ritz0([str(src), "-o", str(tmp_path / "unit.ll"), "--no-runtime"])


TRY_ON_FN_PARAM_CALL = """\
fn halve(x: i32) -> Result<i32, i32>
    if x % 2 != 0
        return Err(x)
    Ok(x / 2)

fn apply(f: fn(i32) -> Result<i32, i32>, x: i32) -> Result<i32, i32>
    let once: i32 = f(x)?
    let twice: i32 = f(once)?
    Ok(twice)

fn main() -> i32
    match apply(halve, 12)
        Ok(v) => v
        Err(e) => 100 + e
"""


def test_try_on_call_through_fn_param(tmp_path):
    result = _compile(tmp_path, TRY_ON_FN_PARAM_CALL)
    assert result.returncode == 0, result.stderr


TRY_ON_FN_LOCAL_CALL = """\
fn halve(x: i32) -> Option<i32>
    if x % 2 != 0
        return None
    Some(x / 2)

fn twice(x: i32) -> Option<i32>
    let f: fn(i32) -> Option<i32> = halve
    let once: i32 = f(x)?
    f(once)

fn main() -> i32
    match twice(12)
        Some(v) => v
        None => 99
"""


def test_try_on_call_through_fn_local(tmp_path):
    result = _compile(tmp_path, TRY_ON_FN_LOCAL_CALL)
    assert result.returncode == 0, result.stderr
