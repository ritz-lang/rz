"""The train gate runs the builder-matrix packages a merge must not break
(AGAST #5340).

Train rz-train/bf0424a7b27c passed `make ci-local` (EXIT=0) and would have
turned main red: `./rz test buddhafinger --compiler ritz1` failed
in test_save.ritz (ritzl `store %T`, AGAST #5338). The gate built the editor
and booted it on Harland, but nothing in the bootstrap job ran its ritzunit
suite; main.yml's builder-matrix job does, after the merge. This file holds
the gate's side of that job: the `make builder-matrix-suites` step, and its
package list, to `builder_matrix.gate_packages()`.

The list is the matrix's *gating* packages, not all of MATRIX_PACKAGES. The
skeleton epics (deckard, rythoz, z8) are deliberately non-gating (AGAST
#5194): on bf0424a7 the first two do not even build under ritz1,
and gating them would block every train on another epic's work in progress.
What makes a gating package eligible is its own Makefile pinning
ritz1 (`COMPILER := ...` / `--compiler ...`), which keeps it out
of the `--all` sweeps and is why the builder matrix exists at all; a gating
package that stops pinning it is a real drift and fails
`test_every_gating_package_pins_ritz1`.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest
import yaml

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
import builder_matrix  # noqa: E402

REPO_ROOT = TOOLS_DIR.parents[2]
MAKEFILE = REPO_ROOT / "projects" / "ritz" / "Makefile"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "main.yml"
TARGET = "builder-matrix-suites"
VARIABLE = "SELFHOSTED_MATRIX_PKGS"

#: The step main.yml's bootstrap job adds; ci_local parses it, so the train
#: gate (run-gate.sh's `make ci-local`) runs it with no train.sh change.
STEP = "Build and test builder-matrix packages under each compiler"


def _makefile_packages() -> list[str]:
    m = re.search(rf"^{VARIABLE}\s*:?=\s*(.*)$", MAKEFILE.read_text(), re.MULTILINE)
    assert m, f"projects/ritz/Makefile has no {VARIABLE} := list"
    return m.group(1).split()


def _target_recipe() -> str:
    m = re.search(rf"^{TARGET}:.*\n((?:\t.*\n)+)", MAKEFILE.read_text(), re.MULTILINE)
    assert m, f"projects/ritz/Makefile has no {TARGET} target"
    return m.group(1)


def _pins_selfhosted(package: str) -> bool:
    """Whether the package's own Makefile or ritz.toml pins ritz1,
    reading only live (non-comment) lines."""
    for name in ("Makefile", "ritz.toml"):
        path = REPO_ROOT / "projects" / package / name
        if not path.is_file():
            continue
        for line in path.read_text().splitlines():
            line = line.split("#", 1)[0]
            if (re.search(r"\bCOMPILER\s*[:?]?=\s*ritz1\b", line)
                    or re.search(r"--compiler\s+ritz1\b", line)):
                return True
    return False


# --- the package list: gate == the matrix's gating packages ------------------


@pytest.mark.integration
def test_the_gate_runs_the_matrices_gating_packages():
    """AGAST #5340: the gate's list is the builder matrix's gating packages,
    so a package that joins (or leaves) MATRIX_PACKAGES cannot drift out of
    the gate unnoticed."""
    assert _makefile_packages() == builder_matrix.gate_packages()


@pytest.mark.unit
def test_gate_packages_are_the_matrix_minus_the_non_gating_epics():
    gate = builder_matrix.gate_packages()
    assert gate == [p for p in builder_matrix.MATRIX_PACKAGES
                    if p not in builder_matrix.NON_GATING_PACKAGES]
    assert gate, "no gating package: the merge gate would run nothing"
    assert not set(gate) & set(builder_matrix.NON_GATING_PACKAGES)


@pytest.mark.unit
def test_the_non_gating_epics_are_matrix_packages():
    """NON_GATING_PACKAGES may only excuse packages the matrix runs; a typo
    would silently drop a real one from the gate."""
    assert set(builder_matrix.NON_GATING_PACKAGES) <= set(builder_matrix.MATRIX_PACKAGES)


@pytest.mark.integration
def test_every_gating_package_pins_ritz1():
    """The eligibility reason from AGAST #5340: a gating package's own files
    pin ritz1, keeping it out of the `--all` sweeps. One that
    stops pinning it has moved to a different gate, not vanished."""
    for package in builder_matrix.gate_packages():
        assert _pins_selfhosted(package), package


@pytest.mark.integration
def test_the_non_gating_epics_do_not_pin_the_compiler():
    """A skeleton that starts pinning ritz1 is ready to be gated;
    leaving it non-gating then is a decision to revisit, not an accident."""
    for package in builder_matrix.NON_GATING_PACKAGES:
        assert not _pins_selfhosted(package), package


# --- the wiring: the train gate runs the target -----------------------------


def _bootstrap_steps() -> list[dict]:
    """The bootstrap jobs' steps in run order: the toolchain job, then the
    jobs that need it (AGAST #5901)."""
    spec = yaml.safe_load(WORKFLOW.read_text())
    jobs = ["toolchain"] + [j for j, v in spec["jobs"].items()
                            if v.get("needs") == ["toolchain"]]
    return [s for j in jobs for s in spec["jobs"][j]["steps"]]


@pytest.mark.integration
def test_the_gate_step_is_in_the_bootstrap_jobs():
    """The bootstrap jobs are ci_local's default and in run-gate.sh's
    --job list, so the step needs no train.sh change (AGAST #5285, #5257
    are queued on it)."""
    steps = _bootstrap_steps()
    matches = [s for s in steps if str(s.get("run", "")).strip() == f"make {TARGET}"]
    assert len(matches) == 1, [s.get("name") for s in steps]
    step = matches[0]
    assert step.get("name") == STEP
    assert step.get("working-directory") == "projects/ritz"


@pytest.mark.integration
def test_the_gate_step_runs_after_the_compilers_are_built():
    """The target needs ritz1; the toolchain job builds it once
    (AGAST #1802, #5901), and this step must come after that."""
    names = [s.get("name") for s in _bootstrap_steps()]
    build = names.index("Build ritz1_bootstrap + ritz1")
    me = names.index(STEP)
    assert build < me, names


# --- the recipe: build then test, under the pinned compiler -----------------


@pytest.mark.unit
def test_the_target_builds_and_tests_every_gate_package():
    """A gating package is out of every `--all` sweep, so this target is the
    only gate that builds it, and is its `parity:` check (AGAST #5814):
    built under all three compilers, tested under both self-hosted ones.
    Built under ritz1 alone, buddhafinger stayed red under ritz0 on main
    until a room's `parity:buddhafinger` smoke found it."""
    variables = dict(re.findall(r"^(SELFHOSTED_MATRIX_\w+)\s*:?=\s*(.*)$",
                                MAKEFILE.read_text(), re.MULTILINE))
    assert variables.get("SELFHOSTED_MATRIX_BUILD", "").split() == [
        "ritz0", "ritz1_bootstrap", "ritz1"], variables
    assert variables.get("SELFHOSTED_MATRIX_TEST", "").split() == [
        "ritz1_bootstrap", "ritz1"], variables
    recipe = _target_recipe()
    assert f"for pkg in $({VARIABLE})" in recipe, recipe
    assert "for c in $(SELFHOSTED_MATRIX_BUILD)" in recipe, recipe
    assert "./rz build $$pkg --compiler $$c $(GATE_J)" in recipe, recipe
    assert "for c in $(SELFHOSTED_MATRIX_TEST)" in recipe, recipe
    assert "./rz test $$pkg --compiler $$c $(GATE_J)" in recipe, recipe
    # A failing build or test must stop the loop, not be swallowed.
    assert "set -e" in recipe, recipe


@pytest.mark.unit
def test_the_target_is_phony():
    """Make must not take the target for an up-to-date file (the same trap
    the per-package Makefiles document)."""
    text = MAKEFILE.read_text()
    phony = next(line for line in text.splitlines() if line.startswith(".PHONY:"))
    assert TARGET in phony.split(), phony
