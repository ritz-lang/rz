"""deckard, rythoz and z8 as non-blocking builder-matrix packages (AGAST #5194).

Each lives in the monorepo but outside the workspace sweep (rz.toml
[workspace.exclude]) until its epic fills it in. Their gate is the builder
matrix after merge: a failure does not gate a merge or turn main red, and it
prints a ready-to-file AGAST summary tagged with the package's epic.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import yaml

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
import builder_matrix  # noqa: E402

REPO_ROOT = TOOLS_DIR.parents[2]
RZ_TOML = REPO_ROOT / "rz.toml"
MAIN_YML = REPO_ROOT / ".github" / "workflows" / "main.yml"
REPORT_SCRIPT = REPO_ROOT / ".github" / "scripts" / "report_builder_failure.py"

#: The three packages and the epic each one's failures are tagged with.
PACKAGE_EPICS = {"deckard": 5181, "rythoz": 5182, "z8": 5183}

#: Packages still on the K0/Y0/Z0 skeleton: an ArgSpec wiring -h/--help and
#: -V/--version. deckard outgrew it at DM1 (AGAST #5202): its entry point
#: parses git subcommands itself, with no ArgSpec.
SKELETON_PACKAGES = ("rythoz", "z8")


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.unit
@pytest.mark.parametrize("name,epic", sorted(PACKAGE_EPICS.items()))
def test_each_package_is_a_bin_with_a_library_and_a_test(name, epic):
    pkg = REPO_ROOT / "projects" / name
    manifest = tomllib.loads((pkg / "ritz.toml").read_text())

    assert manifest["package"]["name"] == name
    bins = manifest.get("bin", [])
    assert len(bins) == 1, bins
    assert bins[0]["name"] == name
    assert bins[0]["entry"] == "main::main"
    libs = manifest.get("lib", [])
    assert len(libs) == 1 and libs[0]["name"] == name, libs

    assert list((pkg / "lib").glob("*.ritz")), "no library module under lib/"
    main = (pkg / "src" / "main.ritz").read_text()
    assert "pub fn main(args: Span<StrView>) -> i32" in main

    tests = list((pkg / "test").glob("*.ritz"))
    assert tests, "no test file under test/"
    assert any("[[test]]" in t.read_text() for t in tests), tests

    makefile = (pkg / "Makefile").read_text()
    assert ".PHONY: build test" in makefile, (
        "the room smoke plan runs `make -C projects/<pkg> test`")
    assert f"../../rz test {name}" in makefile, makefile

    readme = (pkg / "README.md").read_text()
    assert f"AGAST #{epic}" in readme, "the README names the package's epic"
    assert (pkg / "docs" / "DESIGN.md").is_file(), (
        "the package's K0/Y0/Z0 design doc is docs/DESIGN.md")


@pytest.mark.unit
@pytest.mark.parametrize("name", SKELETON_PACKAGES)
def test_each_skeleton_package_wires_the_help_and_version_switches(name):
    pkg = REPO_ROOT / "projects" / name
    main = (pkg / "src" / "main.ritz").read_text()
    if 'switch(\'h\', "help"' in main:
        assert 'switch(\'V\', "version"' in main
        return
    # A package that has grown its own CLI module (z8 #5312, rythoz #5319)
    # keeps the switches there and delegates from main; check that module.
    cli = pkg / "lib" / "cli.ritz"
    assert cli.is_file(), (
        f"{name}: src/main.ritz has no -h/-V switches and no lib/cli.ritz")
    text = cli.read_text()
    for flag in ('"-h"', '"--help"', '"-V"', '"--version"'):
        assert flag in text, f"{name}: lib/cli.ritz does not handle {flag}"


@pytest.mark.unit
@pytest.mark.parametrize("name,epic", sorted(PACKAGE_EPICS.items()))
def test_the_workspace_excludes_it_with_its_gate_and_epic(name, epic):
    exclude = tomllib.loads(RZ_TOML.read_text())["workspace"]["exclude"]
    reason = exclude.get(f"projects/{name}")
    assert reason, f"rz.toml has no [workspace.exclude] entry for projects/{name}"
    assert builder_matrix.OPT_IN_MARKER in reason, (
        "the reason must opt the package into the builder matrix")
    assert f"AGAST #{epic}" in reason, reason
    assert "builder-matrix" in reason, reason
    assert name not in builder_matrix.load_rz().discover_projects()


@pytest.mark.unit
def test_the_matrix_runs_buddhafinger_and_the_three_new_packages():
    assert builder_matrix.MATRIX_PACKAGES == (
        "buddhafinger", "deckard", "rythoz", "z8")
    entries = builder_matrix.matrix_entries()
    assert [e["package"] for e in entries] == list(builder_matrix.MATRIX_PACKAGES)
    for entry in entries:
        assert entry["build_only"] is False, entry


@pytest.mark.unit
def test_the_woodpecker_pipeline_is_regenerated_with_the_new_steps():
    wanted = builder_matrix.woodpecker_pipeline(builder_matrix.matrix_entries())
    pipeline = (REPO_ROOT / ".woodpecker" / "builder.yml").read_text()
    assert pipeline == wanted
    names = [s["name"] for s in yaml.safe_load(pipeline)["steps"]]
    assert names == ["wait-for-image", "buddhafinger", "deckard", "rythoz", "z8"]


@pytest.mark.unit
def test_a_matrix_failure_cannot_gate_a_merge_or_turn_main_red():
    """The job runs after the merge and nothing needs it, so it is not a
    merge gate; a failure prints the AGAST task instead. It is not
    continue-on-error: the repo has no green-looking non-gates
    (tools/test_ci_workflows.py, AGAST #1838)."""
    jobs = yaml.safe_load(MAIN_YML.read_text())["jobs"]
    assert "continue-on-error" not in jobs["builder-matrix"]
    for job_name, job in jobs.items():
        needs = job.get("needs") or []
        if isinstance(needs, str):
            needs = [needs]
        assert "builder-matrix" not in needs, (
            f"{job_name} gates on builder-matrix")


@pytest.mark.unit
def test_the_failure_report_names_the_package_epic_and_dedup_key(tmp_path):
    reporter = _load(REPORT_SCRIPT, "report_builder_failure_5194")
    build_failed = {
        "package": "deckard", "ok": False,
        "build": {"exit": 1},
        "test": {"skipped": True, "reason": "build failed"},
    }
    text = reporter.report_text(build_failed, "projects/deckard")
    assert "builder matrix: deckard: build" in text
    assert "AGAST #5181" in text
    assert "builder-matrix:deckard:build" in text

    log = tmp_path / "run.log"
    log.write_text("Σ ✗ 1 of 3 files FAILED: test/test_deckard_pack.ritz (2 failed), "
                   "test/test_deckard_objects.ritz (1 failed) | 2 file(s) passed, "
                   "7 tests passed\n")
    test_failed = {
        "package": "z8", "ok": False, "build": {"exit": 0},
        "test": {"passed": 3, "failed": 1},
    }
    text = reporter.report_text(test_failed, "projects/z8", log)
    assert "builder matrix: z8: test/test_deckard_pack.ritz" in text
    assert "builder-matrix:z8:test/test_deckard_pack.ritz" in text
    assert "AGAST #5183" in text


@pytest.mark.integration
def test_a_missing_summary_still_prints_a_ready_to_file_report(tmp_path):
    r = subprocess.run(
        [sys.executable, str(REPORT_SCRIPT), str(tmp_path / "missing.json"),
         "projects/rythoz"],
        capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "builder matrix: rythoz:" in r.stdout, r.stdout
    assert "AGAST #5182" in r.stdout, r.stdout
    assert "not filed" in r.stdout, "a run with no token says so"


@pytest.mark.unit
def test_the_first_failing_test_comes_from_the_captured_run_log():
    reporter = _load(REPORT_SCRIPT, "report_builder_failure_5194_log")
    log = ("Σ ✗ 2 of 4 files FAILED: test/test_z8_lexer.ritz (3 failed), "
           "test/test_z8_parser.ritz (1 failed) | 2 file(s) passed, 9 tests passed\n")
    assert reporter.first_failed_in_log(log) == "test/test_z8_lexer.ritz"
    assert reporter.first_failed_in_log("no summary line here") is None
