"""`rz fuzz` and `rz bench` see the package's dependency RITZ_PATH (AGAST #6546).

`build` and `test` run build.py as a child under `child_env`, whose
RITZ_PATH lists the package, its dependencies and projects/ritz. `fuzz` and
`bench` run their runner in rz0's own process instead, so they must put the
same RITZ_PATH in rz0's environment before the runner starts its compilers:
without it, `./rz fuzz goliath --compiler ritz0` could not find
`ritzlib.option` for any target.

Compiler-free: the runner modules are replaced by stubs that record the
environment they are called under.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
RZ0_PATH = REPO / "rz0"


@pytest.fixture(scope="module")
def rz0():
    spec = importlib.util.spec_from_loader(
        "rz_in_process_env", importlib.machinery.SourceFileLoader(
            "rz_in_process_env", str(RZ0_PATH)))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _stub_runner(monkeypatch, module_name, entry):
    """Install `module_name` with an `entry` that records RITZ_PATH."""
    seen = {}

    def record(*_args, **_kwargs):
        seen["RITZ_PATH"] = os.environ.get("RITZ_PATH")
        return 0

    monkeypatch.setitem(sys.modules, module_name,
                        types.SimpleNamespace(**{entry: record}))
    return seen


@pytest.mark.unit
@pytest.mark.parametrize("command,module_name,entry", [
    ("fuzz", "fuzz_runner", "fuzz_project"),
    ("bench", "bench_runner", "bench_project"),
])
def test_in_process_runner_sees_the_dependency_ritz_path(
        rz0, monkeypatch, command, module_name, entry):
    monkeypatch.delenv("RITZ_PATH", raising=False)
    seen = _stub_runner(monkeypatch, module_name, entry)
    args = rz0.build_parser().parse_args([command, "goliath"])

    assert args.func(args) == 0
    assert seen["RITZ_PATH"] == rz0.child_env("goliath")["RITZ_PATH"]
    roots = seen["RITZ_PATH"].split(":")
    assert str((REPO / "projects" / "goliath").resolve()) in roots
    assert str((REPO / "projects" / "cryptosec").resolve()) in roots
    assert str((REPO / "projects" / "ritz").resolve()) in roots
