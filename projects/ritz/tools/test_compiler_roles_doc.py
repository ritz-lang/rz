"""CONTRIBUTING.md states each compiler's role, and the CLI agrees with it.

ritz1 is the compiler `rz` builds and tests with when none is named; ritz0
builds the stage-1 compiler and is the gate's differential oracle, so a
language feature lands in ritz1 first and a ritz0 change is a bootstrap fix.
These tests hold the written rule to the code that enforces it, so neither
drifts from the other unseen.
"""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

RITZ = Path(__file__).resolve().parent.parent
CONTRIBUTING = RITZ / "CONTRIBUTING.md"
RZ_MAIN = RITZ.parent / "rz" / "src" / "main.ritz"
RZ_BUILD_ALL = RITZ.parent / "rz" / "src" / "build_all.ritz"
RZ_TESTRUN = RITZ.parent / "rz" / "src" / "testrun.ritz"


def section(text, title):
    """The body of the `## <title>` section, up to the next `## ` heading."""
    match = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    assert match, f"CONTRIBUTING.md has no `## {title}` section"
    return match.group(1)


def test_the_cli_defaults_to_ritz1():
    """Every native-CLI default the doc describes really is ritz1."""
    assert "None => Some(Compiler.Ritz1)" in RZ_MAIN.read_text()
    assert "None => Compiler.Ritz1" in RZ_BUILD_ALL.read_text()
    assert 'args.compiler.unwrap_or("ritz1")' in RZ_TESTRUN.read_text()


def test_contributing_states_the_compiler_roles():
    roles = section(CONTRIBUTING.read_text(), "Compiler Roles")
    assert "default compiler" in roles
    assert "differential oracle" in roles
    assert "bootstrap fix" in roles
    assert "lands in ritz1 first" in roles
    # The excuse for a ritz1-first feature's matrix tests under ritz0 is a
    # known-failures entry scoped to ritz0, never a skip.
    assert 'compiler = "ritz0"' in roles


def test_the_table_of_contents_links_the_roles():
    assert "[Compiler Roles](#compiler-roles)" in CONTRIBUTING.read_text()


def test_no_commit_example_lands_a_feature_in_ritz0():
    assert not re.search(r"^ritz0: feat\b", CONTRIBUTING.read_text(), re.M)
