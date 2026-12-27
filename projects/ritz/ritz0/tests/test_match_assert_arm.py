"""AGAST #7388: a one-line match arm may be an `assert` (LANGUAGE_SPEC §8.1).

`X => assert cond, "msg"` is a one-statement block arm with no value, as a
`return` arm is.  The arms that hold run in the matrix
(ritz0/test/test_diff_match_ctrl_arms.ritz, all three compilers); this
module checks what a passing run can't: an assert arm that fails fails its
test, with its own message, on every compiler.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

RITZ0_DIR = Path(__file__).parents[1].resolve()
sys.path.insert(0, str(RITZ0_DIR))

import test_runner  # noqa: E402
from test_ref_into_value import COMPILERS  # noqa: E402

# The ticket's repro, with a None arm that is taken.
SOURCE = """\
import ritzlib.option { Option }

fn some(n: i64) -> Option<i64>
    Some(n)

fn none() -> Option<i64>
    None

[[test]]
fn holds() -> i32
    match some(3)
        Some(n) => assert n == 3, "three"
        None => assert false, "some"
    0

[[test]]
fn fails_in_arm() -> i32
    match none()
        Some(n) => assert n == 3, "three"
        None => assert false, "wanted a Some"
    0
"""


@pytest.mark.integration
@pytest.mark.parametrize("compiler", COMPILERS)
def test_assert_arm_fails_its_test(compiler, tmp_path, monkeypatch):
    monkeypatch.setenv("RITZ_PATH", str(RITZ0_DIR.parent))
    src = tmp_path / "test_arm.ritz"
    src.write_text(SOURCE)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    exe, error = test_runner.build_test_binary(str(src), str(scratch), compiler)
    assert error is None, error
    proc = subprocess.run([exe, "--json"], capture_output=True, timeout=120)
    results = {t["name"]: (t["status"], t.get("output", ""))
               for t in json.loads(proc.stdout)["tests"]}
    assert results["holds"] == ("pass", ""), results
    status, output = results["fails_in_arm"]
    assert status == "fail", results
    assert "wanted a Some" in output, output
