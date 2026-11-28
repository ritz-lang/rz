"""Tests for warnings_gate: pytest's collection warnings fail the run (AGAST #5011).

A full `make -C projects/ritz unit` on main printed 12 warnings, all from
collection: `TestBuildError` in test_runner.py (a `Test*` class pytest tried
to collect) and two `@pytest.mark.parametrize(..., _cases())` calls handed a
generator.  Each was harmless and each was ignored, which is how a warnings
summary grows until nobody reads it (the Ghost Doctrine: a warning is a bug).

So the warnings_gate plugin makes both warning classes errors, and ritz0's and
tools/' conftests load it.  One row here plants each bad shape in a nested
session and checks it fails; a clean control file must still pass, so a
failure means the planted shape, not a broken nested session.
"""

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from test_table_rows import assert_checks

RITZ0_DIR = Path(__file__).resolve().parent.parent
TOOLS_DIR = RITZ0_DIR.parent / "tools"

# Each planted module, and the warning class the nested session must fail it
# with (None: it must pass).
PLANTED = {
    "control": ("""
        import pytest

        @pytest.mark.parametrize("n", [1, 2])
        def test_listed(n):
            assert n
    """, None),
    "test_class_with_init": ("""
        class TestThing(Exception):
            def __init__(self, why):
                super().__init__(why)

        def test_plain():
            assert TestThing("x")
    """, "PytestCollectionWarning"),
    "generator_parametrize": ("""
        import pytest

        def _cases():
            yield from (1, 2)

        @pytest.mark.parametrize("n", _cases())
        def test_generated(n):
            assert n
    """, "PytestRemovedIn10Warning"),
}


def _nested(tmp_path, name, body):
    """The nested pytest's (returncode, output) for one planted module."""
    case = tmp_path / name
    case.mkdir()
    (case / f"test_{name}.py").write_text(textwrap.dedent(body))
    # Not this session's PYTEST_* (the gate's PYTEST_ADDOPTS names files to
    # run): the nested session runs only the planted module.
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env["PYTHONPATH"] = str(RITZ0_DIR / "harness")
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "warnings_gate",
         "-p", "no:cacheprovider", str(case)],
        cwd=case, env=env, capture_output=True, text=True, timeout=300,
    )
    return r.returncode, r.stdout + r.stderr


def _rejects(tmp_path, name, body, warning):
    def check():
        rc, out = _nested(tmp_path, name, body)
        if warning:
            assert rc != 0 and warning in out, (
                f"warnings_gate let {name} through (rc={rc}):\n{out[-1500:]}")
        else:
            assert rc == 0, f"clean control failed (rc={rc}):\n{out[-1500:]}"
    return check


def _loaded_by(conftest):
    def check():
        src = conftest.read_text()
        assert '"warnings_gate"' in src, f"{conftest} does not load warnings_gate"
    return check


@pytest.mark.integration
def test_collection_warnings_fail_the_run(tmp_path, request):
    checks = {name: _rejects(tmp_path, name, body, warning)
              for name, (body, warning) in PLANTED.items()}
    def ritz0_session_loads_it():
        assert request.config.pluginmanager.has_plugin("warnings_gate"), (
            "this session (ritz0/conftest.py) did not load warnings_gate")

    checks["ritz0_session_loads_it"] = ritz0_session_loads_it
    checks["tools_conftest_loads_it"] = _loaded_by(TOOLS_DIR / "conftest.py")
    assert_checks("warnings_gate", checks)
