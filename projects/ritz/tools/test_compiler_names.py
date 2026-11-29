"""The `--compiler` value set (AGAST #5068).

The stage-1 compiler built by ritz0 is `ritz1_bootstrap`, not `ritz1` (the
bare name is being freed for the self-hosted compiler, step 2 of #5068).  A
compiler name outside the three accepted values must be rejected loudly, so
step 2's rename of `ritz1_selfhosted` -> `ritz1` cannot silently leave a
stale `ritz1` meaning the bootstrap stage.
"""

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


# Step 1 of #5068: ritz0, the renamed bootstrap stage, and the (as yet
# unrenamed) self-hosted stage.  Step 2 adds `ritz1` and keeps
# `ritz1_selfhosted` as a one-release alias.
VALID = ("ritz0", "ritz1_bootstrap", "ritz1_selfhosted")
INVALID = ("ritz1", "selfhosted", "bootstrap", "ritz2", "")


def _assert_choices(parser_builder, subcommand, label):
    parser = parser_builder()
    for name in VALID:
        args = parser.parse_args([subcommand, "--compiler", name])
        assert args.compiler == name, f"{label}: --compiler {name} rejected"
    for name in INVALID:
        with pytest.raises(SystemExit):
            parser.parse_args([subcommand, "--compiler", name])


def test_rz_compiler_choices(rz):
    assert tuple(rz.COMPILER_CHOICES) == VALID
    _assert_choices(rz.build_parser, "build", "rz0")


def test_build_cli_compiler_choices(build_cli):
    assert tuple(build_cli.COMPILER_CHOICES) == VALID
    _assert_choices(build_cli.build_parser, "build", "build_cli")
