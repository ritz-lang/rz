"""AGAST #5232: ritzunit snapshot (golden-file) assertions.

`assert_snapshot(name, actual)` compares against
`test/snapshots/<test>/<name>.snap`, fails a mismatch with a unified diff,
and fails a missing file rather than creating it. `--update-snapshots`
writes missing/changed files and the driver reports them, plus any stale
snapshot nothing used.

The in-repo `projects/ritzunit/test/test_snapshot.ritz` covers the format
helpers and the passing path; these drive a real test binary for the paths
that must fail on purpose.
"""

import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

RITZ0_DIR = Path(__file__).parents[1].resolve()
RITZ_DIR = RITZ0_DIR.parent
sys.path.insert(0, str(RITZ0_DIR))

import test_runner  # noqa: E402

RITZUNIT_DIR = RITZ_DIR.parent / "ritzunit"

SOURCE = """\
import ritzlib.strview
import ritzunit.snapshot_assert

[[test]]
fn snap_match() -> i32
    assert_snapshot("match", "same\\n")
    0

[[test]]
fn snap_mismatch() -> i32
    assert_snapshot("mismatch", "new line\\n")
    0

[[test]]
fn snap_missing() -> i32
    assert_snapshot("missing", "made only on update\\n")
    0
"""

HEADER = "# ritzunit snapshot: "


@pytest.fixture
def package(tmp_path, monkeypatch):
    """A package with a test file and one checked-in snapshot."""
    monkeypatch.setenv("RITZ_PATH", str(RITZ_DIR))
    (tmp_path / "ritz.toml").write_text(textwrap.dedent(f"""\
        [package]
        name = "snapshot_case"
        version = "0.1.0"
        sources = ["src"]

        [dependencies]
        ritzlib = {{ path = "{RITZ_DIR / 'ritzlib'}", sources = ["."] }}
        ritzunit = {{ path = "{RITZUNIT_DIR}" }}
        """))
    (tmp_path / "src").mkdir()
    (tmp_path / "test").mkdir()
    test_file = tmp_path / "test" / "test_case.ritz"
    test_file.write_text(SOURCE)
    match_dir = tmp_path / "test" / "snapshots" / "snap_match"
    match_dir.mkdir(parents=True)
    (match_dir / "match.snap").write_text(
        f"{HEADER}snap_match/match\nsame\n")
    mismatch_dir = tmp_path / "test" / "snapshots" / "snap_mismatch"
    mismatch_dir.mkdir(parents=True)
    (mismatch_dir / "mismatch.snap").write_text(
        f"{HEADER}snap_mismatch/mismatch\nold line\n")
    return tmp_path, test_file


def _build(test_file: Path, tmp_path: Path) -> str:
    scratch = tmp_path / "scratch"
    scratch.mkdir(exist_ok=True)
    exe, error = test_runner.build_test_binary(str(test_file), str(scratch))
    assert error is None, error
    return exe


def _run(exe: str, pkg: Path, *args: str) -> dict:
    proc = subprocess.run([exe, "--json", "--no-color", *args],
                          capture_output=True, timeout=120, cwd=pkg)
    return proc


def _statuses(proc) -> dict:
    report = json.loads(proc.stdout)
    return {t["name"]: t["status"] for t in report["tests"]}


def _output(proc, name: str) -> str:
    report = json.loads(proc.stdout)
    for t in report["tests"]:
        if t["name"] == name:
            return t.get("output", "")
    return ""


# --- runtime behaviour --------------------------------------------------------

@pytest.mark.integration
def test_match_passes_mismatch_shows_diff_missing_fails(package, tmp_path):
    pkg, test_file = package
    exe = _build(test_file, tmp_path)

    proc = _run(exe, pkg)

    assert _statuses(proc) == {
        "snap_match": "pass",
        "snap_mismatch": "fail",
        "snap_missing": "fail",
    }
    diff = _output(proc, "snap_mismatch")
    assert "snapshot mismatch:" in diff, diff
    assert "--- test/snapshots/snap_mismatch/mismatch.snap" in diff, diff
    assert "+++ actual" in diff, diff
    assert "-old line" in diff, diff
    assert "+new line" in diff, diff
    assert "snapshot missing:" in _output(proc, "snap_missing")
    # Never written silently.
    assert not (pkg / "test" / "snapshots" / "snap_missing").exists()


@pytest.mark.integration
def test_update_writes_files_with_header_then_passes(package, tmp_path):
    pkg, test_file = package
    exe = _build(test_file, tmp_path)

    proc = _run(exe, pkg, "--update-snapshots")
    assert _statuses(proc) == {
        "snap_match": "pass",
        "snap_mismatch": "pass",
        "snap_missing": "pass",
    }, proc.stdout

    mismatch = pkg / "test" / "snapshots" / "snap_mismatch" / "mismatch.snap"
    missing = pkg / "test" / "snapshots" / "snap_missing" / "missing.snap"
    assert mismatch.read_text() == f"{HEADER}snap_mismatch/mismatch\nnew line\n"
    assert missing.read_text() == f"{HEADER}snap_missing/missing\nmade only on update\n"
    # LF only, whatever the writer's platform.
    assert b"\r\n" not in mismatch.read_bytes()

    # The written files now pass with no flag.
    assert set(_statuses(_run(exe, pkg)).values()) == {"pass"}


# --- the driver's report ------------------------------------------------------

@pytest.mark.unit
def test_report_snapshots_lists_written_and_stale(tmp_path):
    pkg = tmp_path
    used_dir = pkg / "test" / "snapshots" / "snap_match"
    used_dir.mkdir(parents=True)
    (used_dir / "match.snap").write_text("x")
    stale_dir = pkg / "test" / "snapshots" / "snap_mismatch"
    stale_dir.mkdir(parents=True)
    (stale_dir / "old.snap").write_text("x")
    (stale_dir / "current.snap").write_text("x")
    state = tmp_path / "state"
    state.write_text(
        "U\tsnap_match\tmatch\n"
        "W\tsnap_mismatch\tcurrent\n"
        "W\tsnap_mismatch\tcurrent\n")  # a duplicate is listed once

    lines = test_runner.report_snapshots(
        str(state), str(pkg), ["snap_match", "snap_mismatch"])

    assert lines == [
        "snapshot updated: test/snapshots/snap_mismatch/current.snap",
        "stale snapshot: test/snapshots/snap_mismatch/old.snap",
    ]


@pytest.mark.unit
def test_report_snapshots_without_a_state_file_is_silent(tmp_path):
    assert test_runner.report_snapshots(
        str(tmp_path / "absent"), str(tmp_path), ["t"]) == []
