"""The gate guard against the retired name `ritz1_selfhosted` (AGAST #5068)."""

import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import check_compiler_names as C


def test_workspace_has_no_stale_compiler_name():
    violations = C.find_violations(C.ROOT)
    assert not violations, "\n".join(f"{p}:{n}: {line}" for p, n, line in violations)


def test_flags_a_live_reference(tmp_path):
    path = tmp_path / "build.py"
    path.write_text("COMPILER = 'ritz1_selfhosted'\n")
    assert C.find_violations(tmp_path, [path]) == [
        (path, 1, "COMPILER = 'ritz1_selfhosted'")
    ]


def test_allows_the_alias_table():
    assert C.is_allowed("projects/ritz/compiler_names.py")


def test_allows_history_docs():
    assert C.is_allowed("projects/ritz/docs/archive/TODO-phase10-bootstrap.md")
    assert C.is_allowed("projects/larb/review/4/fast-iteration.md")


def test_flags_a_doc_that_is_not_history(tmp_path):
    path = tmp_path / "docs" / "STACK_MATRIX.md"
    path.parent.mkdir()
    path.write_text("`--compiler ritz1_selfhosted`\n")
    violations = C.find_violations(tmp_path, [path])
    assert [p for p, _, _ in violations] == [path]


def test_other_compiler_names_are_not_flagged(tmp_path):
    path = tmp_path / "ok.py"
    path.write_text("names = ('ritz0', 'ritz1_bootstrap', 'ritz1')\n")
    assert C.find_violations(tmp_path, [path]) == []
