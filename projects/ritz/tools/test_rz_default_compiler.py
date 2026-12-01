"""`rz build` and `rz test` default to the self-hosted compiler (AGAST #5069).

Every package is built and tested by `ritz1`, the compiler that builds
itself, unless the command names another with `--compiler` (then `ritz0` or
`ritz1_bootstrap` runs only for the bootstrap chain, or as an oracle).

The tools/ suite runs in CI's compiler-free `tools-tests` job, so this file
cannot prove the default by compiling a package: it pins the two seams that
decide it. The reference CLI (`rz0`) is imported and its parser inspected,
and the native `rz` source is read for the same defaults, so a revert in
either implementation turns this file red.
"""

from __future__ import annotations

import importlib.util
import importlib.machinery
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
RZ0_PATH = REPO / "rz0"
RZ_SRC = REPO / "projects" / "rz" / "src"


@pytest.fixture(scope="module")
def rz0():
    spec = importlib.util.spec_from_loader(
        "rz_default_compiler", importlib.machinery.SourceFileLoader(
            "rz_default_compiler", str(RZ0_PATH))
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.unit
class TestReferenceCli:
    """The Python reference is what the parity harness compares the native
    rz against, so its default is part of the contract."""

    @pytest.mark.parametrize("command", ["build", "test", "run", "fuzz"])
    def test_command_defaults_to_self_hosted(self, rz0, command):
        args = rz0.build_parser().parse_args([command, "somepkg"])
        assert args.compiler == "ritz1"

    @pytest.mark.parametrize("command", ["build", "test", "run", "fuzz"])
    def test_explicit_compiler_still_wins(self, rz0, command):
        args = rz0.build_parser().parse_args(
            [command, "somepkg", "--compiler", "ritz0"])
        assert args.compiler == "ritz0"


@pytest.mark.unit
class TestNativeRz:
    """The native rz is what `./rz` dispatches to, so its source defaults
    must match the reference's."""

    def test_single_build_defaults_to_self_hosted(self):
        src = (RZ_SRC / "main.ritz").read_text()
        assert "None => Some(Compiler.Ritz1)" in src
        assert "None => Some(Compiler.Ritz0)" not in src

    def test_build_all_defaults_to_self_hosted(self):
        src = (RZ_SRC / "build_all.ritz").read_text()
        assert "None => Compiler.Ritz1" in src
        assert "None => Compiler.Ritz0" not in src

    def test_test_defaults_to_self_hosted(self):
        src = (RZ_SRC / "testrun.ritz").read_text()
        assert src.count('args.compiler.unwrap_or("ritz1")') == 2
        assert 'unwrap_or("ritz0")' not in src
