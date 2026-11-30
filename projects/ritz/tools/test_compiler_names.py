"""The `--compiler` value set (AGAST #5068).

`ritz1` is the self-hosted compiler, and the stage-1 compiler built by ritz0
is `ritz1_bootstrap`.  `ritz1_selfhosted` is the old name of `ritz1`: it is
accepted for one release as a deprecation alias, so a caller that has not
moved yet gets the new compiler and a notice, never a silently different one.
Every other name is rejected loudly.
"""

import importlib
import importlib.util
import sys
from pathlib import Path

import pytest

# rz0 is the Python CLI (root `rz` is the shell dispatcher since #5101),
# an extensionless executable script three levels up from tools/.
RZ_PATH = Path(__file__).resolve().parents[3] / "rz0"
PROJECTS_RITZ = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def rz():
    spec = importlib.util.spec_from_loader(
        "rz_compiler_names", importlib.machinery.SourceFileLoader("rz_compiler_names", str(RZ_PATH))
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def build_cli():
    sys.path.insert(0, str(PROJECTS_RITZ))
    try:
        import build_cli as mod
    finally:
        sys.path.remove(str(PROJECTS_RITZ))
    return mod


@pytest.fixture(scope="module")
def names():
    sys.path.insert(0, str(PROJECTS_RITZ))
    try:
        return importlib.import_module("compiler_names")
    finally:
        sys.path.remove(str(PROJECTS_RITZ))


VALID = ("ritz0", "ritz1_bootstrap", "ritz1")
ALIAS = "ritz1_selfhosted"
INVALID = ("selfhosted", "bootstrap", "ritz2", "")


def _assert_choices(parser_builder, subcommand, label, names, capsys):
    parser = parser_builder()
    for name in VALID:
        args = parser.parse_args([subcommand, "--compiler", name])
        assert args.compiler == name, f"{label}: --compiler {name} rejected"
    for name in INVALID:
        with pytest.raises(SystemExit):
            parser.parse_args([subcommand, "--compiler", name])

    names.reset_alias_warnings()
    args = parser.parse_args([subcommand, "--compiler", ALIAS])
    assert args.compiler == "ritz1", f"{label}: alias did not resolve to ritz1"
    err = capsys.readouterr().err
    assert ALIAS in err and "deprecated" in err and "ritz1" in err, (
        f"{label}: alias accepted without a deprecation notice: {err!r}"
    )


def test_rz_compiler_choices(rz, names, capsys):
    assert tuple(rz.COMPILER_CHOICES) == VALID
    _assert_choices(rz.build_parser, "build", "rz0", names, capsys)


def test_build_cli_compiler_choices(build_cli, names, capsys):
    assert tuple(build_cli.COMPILER_CHOICES) == VALID
    _assert_choices(build_cli.build_parser, "build", "build_cli", names, capsys)


def test_valid_names_are_the_shared_table(rz, build_cli, names):
    assert tuple(names.COMPILERS) == VALID
    assert names.normalize("ritz1") == "ritz1"
    assert names.normalize("ritz0") == "ritz0"
