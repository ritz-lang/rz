"""deckard and z8 as non-blocking builder-matrix packages (AGAST #5194).

Each lives in the monorepo but outside the workspace sweep (rz.toml
[workspace.exclude]) until its epic fills it in. Their gate is the builder
matrix after merge: a failure does not gate a merge or turn main red, and it
prints a ready-to-file AGAST summary tagged with the package's epic.

rythoz (epic #5182) was the third such package. It is on hold (Aaron,
2026-12-08): no gate, smoke or builder-matrix run builds or tests it.
"""

from __future__ import annotations

import importlib.util
import json
import os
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

#: The packages and the epic each one's failures are tagged with.
PACKAGE_EPICS = {"deckard": 5181, "z8": 5183}

#: Packages still on the K0/Y0/Z0 skeleton: an ArgSpec wiring -h/--help and
#: -V/--version. deckard outgrew it at DM1 (AGAST #5202): its entry point
#: parses git subcommands itself, with no ArgSpec.
SKELETON_PACKAGES = ("z8",)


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
    # One host bin; a package may also ship a Harland build of it
    # (`<name>.harland`, target_os = "harland") for the Indium image.
    bins = [b for b in manifest.get("bin", []) if "target_os" not in b]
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
    assert (f"../../rz test {name}" in makefile
            or ("RZ := ../../rz" in makefile and f"$(RZ) test {name}" in makefile)), makefile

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
    # A package that has grown its own CLI module (z8 #5312)
    # keeps the switches there and delegates from main; check that module.
    cli = pkg / "lib" / "cli.ritz"
    assert cli.is_file(), (
        f"{name}: src/main.ritz has no -h/-V switches and no lib/cli.ritz")
    text = cli.read_text()
    for flag in ("-h", "--help", "-V", "--version"):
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
def test_the_matrix_runs_buddhafinger_and_the_skeleton_packages():
    assert builder_matrix.MATRIX_PACKAGES == ("buddhafinger", "deckard", "z8")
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
    assert names == ["wait-for-image", "buddhafinger", "deckard", "z8"]


@pytest.mark.unit
def test_rythoz_is_on_hold_and_nothing_builds_or_tests_it():
    """Aaron, 2026-12-08: rythoz is suspended. It stays in the tree, out of
    the workspace sweep, and out of every run: the builder matrix (whose
    opt-in marker its exclusion reason no longer carries) and rz's parity
    run alike."""
    exclude = tomllib.loads(RZ_TOML.read_text())["workspace"]["exclude"]
    reason = exclude["projects/rythoz"]
    assert reason.startswith("on hold (Aaron, 2026-12-08)"), reason
    assert builder_matrix.OPT_IN_MARKER not in reason, reason
    assert "rythoz" not in builder_matrix.load_rz().discover_projects()
    assert "rythoz" not in builder_matrix.MATRIX_PACKAGES
    assert "rythoz" not in builder_matrix.MATRIX_EPICS
    assert "rythoz" not in builder_matrix.eligible_packages()
    test_sh = (REPO_ROOT / "projects" / "rz" / "test.sh").read_text()
    # The real-package parity part runs one package, named on its own line.
    assert "\np=deckard\n" in test_sh
    assert "p=rythoz" not in test_sh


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
         "projects/z8"],
        capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "builder matrix: z8:" in r.stdout, r.stdout
    assert "AGAST #5183" in r.stdout, r.stdout
    assert "not filed" in r.stdout, "a run with no token says so"


@pytest.mark.unit
def test_the_first_failing_test_comes_from_the_captured_run_log():
    reporter = _load(REPORT_SCRIPT, "report_builder_failure_5194_log")
    log = ("Σ ✗ 2 of 4 files FAILED: test/test_z8_lexer.ritz (3 failed), "
           "test/test_z8_parser.ritz (1 failed) | 2 file(s) passed, 9 tests passed\n")
    assert reporter.first_failed_in_log(log) == "test/test_z8_lexer.ritz"
    assert reporter.first_failed_in_log("no summary line here") is None


# --- AGAST #5235: filing the report -----------------------------------------
#
# Filing is one HTTP exchange against the AGAST REST API: search by dedup key,
# PATCH the task that carries it or POST a new one under project 1 and the
# package's epic. These stub the client; nothing here touches the live API.

def _file_summary(package="z8", first="test/test_z8_lexer.ritz"):
    return {"package": package, "ok": False, "build": {"exit": 0},
            "test": {"passed": 3, "failed": 1, "first_failed": first}}


def _stub_http(*responses):
    """A stub HTTP client: records each call and returns these
    (status, body) pairs in order."""
    calls = []
    queue = list(responses)

    def http(method, url, token, payload=None):
        calls.append({"method": method, "url": url, "token": token,
                      "payload": payload})
        return queue.pop(0)

    return http, calls


@pytest.mark.unit
def test_file_creates_a_task_under_project_1_and_the_package_epic():
    reporter = _load(REPORT_SCRIPT, "report_builder_failure_5235_create")
    http, calls = _stub_http((200, {"count": 0, "results": []}),
                             (201, {"id": 99}))
    task = reporter.report(_file_summary(), "projects/z8")
    result = reporter.file_task(task, token="tok",
                                base_url="https://agast.example", http=http)

    assert result == {"action": "created", "id": 99}
    assert [c["method"] for c in calls] == ["GET", "POST"]
    search = calls[0]["url"]
    assert search.startswith("https://agast.example/api/tasks/?query="), search
    assert "builder-matrix%3Az8%3Atest%2Ftest_z8_lexer.ritz" in search, search
    assert calls[0]["token"] == "tok"
    post = calls[1]["payload"]
    assert post["project"] == 1
    assert post["parent_task"] == 5183
    assert post["title"] == "builder matrix: z8: test/test_z8_lexer.ritz"
    assert "Dedup: builder-matrix:z8:test/test_z8_lexer.ritz" in post["description"]


@pytest.mark.unit
def test_file_updates_the_existing_task_found_by_dedup_key():
    reporter = _load(REPORT_SCRIPT, "report_builder_failure_5235_update")
    existing = {"id": 77, "completed": False,
                "description": "Fix it.\n\nDedup: builder-matrix:deckard:build"}
    http, calls = _stub_http((200, {"results": [existing]}), (200, {"id": 77}))
    task = reporter.report({"package": "deckard", "build": {"exit": 1},
                            "test": {"skipped": True, "reason": "build failed"}},
                           "projects/deckard")
    result = reporter.file_task(task, token="tok",
                                base_url="https://agast.example", http=http)

    assert result == {"action": "updated", "id": 77}
    assert [c["method"] for c in calls] == ["GET", "PATCH"]
    assert calls[1]["url"] == "https://agast.example/api/tasks/77/", calls[1]
    assert calls[1]["payload"]["parent_task"] == 5181


@pytest.mark.unit
def test_file_reopens_a_completed_task_whose_failure_came_back():
    reporter = _load(REPORT_SCRIPT, "report_builder_failure_5235_reopen")
    existing = {"id": 12, "completed": True,
                "description": "Dedup: builder-matrix:z8:build"}
    http, calls = _stub_http((200, {"results": [existing]}), (200, {"id": 12}))
    task = reporter.report({"package": "z8", "build": {"exit": 1},
                            "test": {"skipped": True}}, "projects/z8")
    reporter.file_task(task, token="tok", base_url="https://agast.example",
                       http=http)

    assert calls[1]["payload"]["completed"] is False


@pytest.mark.unit
def test_file_without_a_token_prints_and_calls_no_api():
    reporter = _load(REPORT_SCRIPT, "report_builder_failure_5235_notoken")
    http, calls = _stub_http()
    task = reporter.report(_file_summary(), "projects/z8")
    result = reporter.file_task(task, token=None, http=http)

    assert result["action"] == "printed"
    assert calls == []


@pytest.mark.unit
def test_file_swallows_an_api_error_so_the_run_verdict_stands():
    reporter = _load(REPORT_SCRIPT, "report_builder_failure_5235_error")

    def http(method, url, token, payload=None):
        raise RuntimeError("connection refused")

    task = reporter.report(_file_summary(), "projects/z8")
    result = reporter.file_task(task, token="tok", http=http)

    assert result["action"] == "error"
    assert "connection refused" in result["reason"]


@pytest.mark.unit
def test_file_mode_files_through_the_api(tmp_path, monkeypatch):
    reporter = _load(REPORT_SCRIPT, "report_builder_failure_5235_main")
    summary = tmp_path / "summary.json"
    summary.write_text(json.dumps(_file_summary()))
    seen = []

    def fake(task, *, token=None, base_url=None, http=None):
        seen.append((task["dedup"], token))
        return {"action": "created", "id": 5}

    monkeypatch.setattr(reporter, "file_task", fake)
    monkeypatch.setenv("AGAST_TOKEN", "tok")
    rc = reporter.main(["report_builder_failure.py", str(summary),
                        "projects/z8", "--file"])

    assert rc == 0
    assert seen == [("builder-matrix:z8:test/test_z8_lexer.ritz", "tok")]


@pytest.mark.integration
def test_file_mode_without_a_token_exits_0_and_says_not_filed(tmp_path):
    env = dict(os.environ)
    env.pop("AGAST_TOKEN", None)
    r = subprocess.run(
        [sys.executable, str(REPORT_SCRIPT), str(tmp_path / "missing.json"),
         "projects/z8", "--file"],
        capture_output=True, text=True, timeout=30, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "AGAST #5183" in r.stdout, r.stdout
    assert "not filed" in r.stdout, r.stdout
