#!/usr/bin/env python3
"""Self-tests for ci_local.py — AGAST #1363.

The point of ci_local.py is that it cannot drift from CI, because it parses
main.yml rather than restating it. These tests hold it to that:

  * every `run:` step in the workflow is enumerated — a runner that silently
    drops a step is a green tick asserting less than you think, which is the
    exact failure this tool exists to prevent
  * `working-directory` is honoured even when declared AFTER the `run:` block,
    which is the layout that made a `grep -A 6` produce a confident wrong
    claim about what CI executes (#1363's own retraction)
  * setup steps are reported when skipped, never silently omitted
  * the real main.yml parses and yields the jobs we expect

Run with:
    python3 -m pytest projects/ritz/tools/test_ci_local.py -q
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import warnings
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import check_test_budget  # noqa: E402
import ci_local  # noqa: E402
import exec_tmpdir  # noqa: E402
from case_table import assert_rows  # noqa: E402

# main.yml's build-all step: the gate's -j when run-gate.sh sets RZ_GATE_JOBS,
# else rz.toml's [build] max_jobs; and the job's share of the host to follow
# when ci_local --parallel writes one.
BUILD_ALL = ('./rz build --all ${RZ_GATE_JOBS:+-j "$RZ_GATE_JOBS"} '
             '${RZ_GATE_JOBS_FILE:+--jobs-file "$RZ_GATE_JOBS_FILE"}')


# --------------------------------------------------------------------------
# A real (non --dry-run) main() ends by trimming the artifact store and sets
# RITZ_CAS_STATS_LOG in os.environ for its steps (right for a gate process).
# In a test that meant gc() on the machine's shared ~/.cache/ritz/cas, run
# concurrently by every xdist worker while other workers' builds read from it,
# and a stats log leaked into the rest of the session.
# --------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def private_cas(tmp_path, monkeypatch):
    store = tmp_path / "cas"
    monkeypatch.setenv("RITZ_CACHE_DIR", str(store))
    # "" reads as unset to main(); setenv's undo restores the session's value
    # over whatever main() writes to os.environ.
    monkeypatch.setenv("RITZ_CAS_STATS_LOG", "")
    return store


# --------------------------------------------------------------------------
# Against the real workflow
# --------------------------------------------------------------------------

def test_real_workflow_exists():
    assert ci_local.WORKFLOW.is_file(), (
        f"workflow not found at {ci_local.WORKFLOW}; REPO_ROOT resolution is wrong"
    )


def test_every_run_step_is_enumerated():
    """No step may be dropped between the YAML and the runner, save the
    boot shards' hand-off, which only GitHub's runners need."""
    spec = yaml.safe_load(ci_local.WORKFLOW.read_text())
    expected = sum(
        int((s.get("env") or {}).get(ci_local.SHARDS_ENV, 1))
        for jobspec in spec["jobs"].values()
        for s in (jobspec.get("steps") or [])
        if "run" in s and s.get("name") not in ci_local.BOOT_SHARD_PLUMBING
    )
    assert len(ci_local.load_steps()) == expected


def test_no_uses_only_step_is_enumerated():
    """Checkout/setup-python have no shell command and must not be run."""
    for s in ci_local.load_steps():
        assert s.run, f"{s} has an empty command"


def test_pytest_step_carries_its_working_directory():
    """The specific fact a grep got wrong: this step is NOT run from the root."""
    steps = [s for s in ci_local.load_steps() if "unit tests" in s.name.lower()
             and "ritz0" in s.name.lower()]
    assert steps, "could not find the ritz0 unit tests step"
    assert steps[0].workdir == "projects/ritz/ritz0", (
        f"expected projects/ritz/ritz0, got {steps[0].workdir!r}"
    )


def test_default_jobs_are_declared_by_the_workflow():
    assert set(ci_local.DEFAULT_JOBS) <= set(ci_local.jobs_in(ci_local.load_steps()))


# --------------------------------------------------------------------------
# Against a synthetic workflow, so these can actually go red
# --------------------------------------------------------------------------

WORKDIR_AFTER_RUN = """\
jobs:
  alpha:
    steps:
      - uses: actions/checkout@v4
      - name: Install toolchain
        run: echo installing
      - name: Real gate
        run: echo gating
        working-directory: projects/ritz/ritz0
  beta:
    steps:
      - name: Beta step
        run: echo beta
"""


@pytest.fixture
def synthetic(tmp_path, monkeypatch):
    wf = tmp_path / "main.yml"
    wf.write_text(WORKDIR_AFTER_RUN)
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    return wf


def test_working_directory_declared_after_run_is_picked_up(synthetic):
    steps = ci_local.load_steps(synthetic)
    gate = next(s for s in steps if s.name == "Real gate")
    assert gate.workdir == "projects/ritz/ritz0"


def test_uses_step_is_excluded(synthetic):
    names = [s.name for s in ci_local.load_steps(synthetic)]
    assert names == ["Install toolchain", "Real gate", "Beta step"]


def test_setup_steps_are_identified(synthetic):
    steps = ci_local.load_steps(synthetic)
    assert [s.is_setup for s in steps] == [True, False, False]


def test_jobs_are_reported_in_declaration_order(synthetic):
    assert ci_local.jobs_in(ci_local.load_steps(synthetic)) == ["alpha", "beta"]


def test_skipped_setup_steps_are_printed_not_silent(synthetic, capsys, monkeypatch):
    monkeypatch.setattr(ci_local, "REPO_ROOT", Path("/"))
    ci_local.main(["--job", "alpha", "--dry-run"])
    out = capsys.readouterr().out
    assert "Install toolchain" in out, "a skipped step was omitted silently"
    assert "skipped" in out.lower()


def test_unknown_job_is_an_error(synthetic, capsys):
    assert ci_local.main(["--job", "nope"]) == 2
    assert "unknown job" in capsys.readouterr().err


def test_list_prints_every_step(synthetic, capsys):
    assert ci_local.main(["--list"]) == 0
    out = capsys.readouterr().out
    for name in ("Install toolchain", "Real gate", "Beta step", "alpha", "beta"):
        assert name in out


def test_missing_working_directory_is_named_not_left_to_the_shell(tmp_path, monkeypatch, capsys):
    """The 127/2 class of failure, reported as itself.

    A bad path used to surface as `exit 127` from bash, which reads like a test
    suite complaining about something pre-existing rather than a command that
    never ran.
    """
    wf = tmp_path / "main.yml"
    wf.write_text("""\
jobs:
  alpha:
    steps:
      - name: Bad dir
        run: echo hi
        working-directory: does/not/exist
""")
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    monkeypatch.setattr(ci_local, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(ci_local, "DEFAULT_JOBS", ("alpha",))
    assert ci_local.main([]) == 1
    err = capsys.readouterr().err
    assert "working-directory does not exist" in err


# --------------------------------------------------------------------------
# fail-fast, per-step timing, ritz1 built before pytest
# --------------------------------------------------------------------------

THREE_STEPS = """\
jobs:
  alpha:
    steps:
      - name: First ok
        run: echo first
      - name: Second fails
        run: exit 4
      - name: Third leaves a marker
        run: touch {marker}
"""


@pytest.fixture
def three_steps(tmp_path, monkeypatch):
    marker = tmp_path / "third-ran"
    wf = tmp_path / "main.yml"
    wf.write_text(THREE_STEPS.format(marker=marker))
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    monkeypatch.setattr(ci_local, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(ci_local, "DEFAULT_JOBS", ("alpha",))
    return marker


@pytest.mark.integration
def test_fail_fast_stops_at_the_first_failing_step(three_steps, capsys):
    """A broken compiler must not cost the whole gate (design §5)."""
    assert ci_local.main(["--fail-fast"]) == 1
    assert not three_steps.exists(), "--fail-fast ran a step after a failure"
    out = capsys.readouterr().out
    # Steps that never ran are named, never silently dropped.
    assert "not run" in out and "Third leaves a marker" in out


@pytest.mark.integration
def test_without_fail_fast_every_step_runs(three_steps):
    """Default keeps per-step semantics: a failure is recorded, later steps run."""
    assert ci_local.main([]) == 1
    assert three_steps.exists()


@pytest.mark.integration
def test_a_real_run_trims_this_tests_store_not_the_shared_one(
        three_steps, private_cas, capsys):
    """AGAST #2792. Fails without `private_cas`: alone, the gc line names
    ~/.cache/ritz/cas; after another real main() on the same worker, the
    leaked RITZ_CAS_STATS_LOG suppresses the trim and there is no gc line."""
    ci_local.main([])
    gc = [ln for ln in capsys.readouterr().out.splitlines()
          if ln.startswith("[ritz-cas] gc:")]
    assert gc == [f"[ritz-cas] gc: removed 0 files, freed 0 bytes from {private_cas}"]


@pytest.mark.integration
def test_each_step_prints_start_and_end_with_duration(three_steps, capsys):
    ci_local.main([])
    out = capsys.readouterr().out
    iso = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d"
    for name, rc in (("First ok", 0), ("Second fails", 4),
                     ("Third leaves a marker", 0)):
        assert re.search(rf"\[{re.escape(name)}\] START {iso}", out), out
        assert re.search(
            rf"\[{re.escape(name)}\] END {iso}\S* \d+(\.\d+)?s rc={rc}\b", out), out


@pytest.mark.integration
def test_final_timing_table_lists_every_step_run(three_steps, capsys):
    ci_local.main(["--fail-fast"])
    out = capsys.readouterr().out
    table = out[out.index("step timings"):]
    assert re.search(r"First ok\s+\d+(\.\d+)?s\s+rc=0", table), table
    assert re.search(r"Second fails\s+\d+(\.\d+)?s\s+rc=4", table), table
    assert re.search(r"total\s+\d+(\.\d+)?s", table), table


# --------------------------------------------------------------------------
# --skip <step>, so run-gate's up-front smoke is not repeated.
# --------------------------------------------------------------------------


@pytest.mark.integration
def test_skip_does_not_run_the_named_step(three_steps, capsys):
    assert ci_local.main(["--skip", "Second fails"]) == 0
    assert three_steps.exists(), "--skip stopped later steps from running"
    out = capsys.readouterr().out
    assert "[Second fails] START" not in out
    # Named in the summary, never silently dropped.
    summary = out[out.index("skipped (--skip)"):]
    assert "Second fails" in summary


@pytest.mark.integration
def test_skip_is_repeatable(three_steps, capsys):
    assert ci_local.main(["--skip", "Second fails",
                          "--skip", "Third leaves a marker"]) == 0
    assert not three_steps.exists()
    out = capsys.readouterr().out
    assert "[First ok] START" in out


def test_skip_of_an_unknown_step_fails_before_running_anything(three_steps, capsys):
    """A renamed step must not turn the skip into a silent no-op."""
    assert ci_local.main(["--skip", "Second fail"]) == 2
    assert not three_steps.exists()
    captured = capsys.readouterr()
    assert "[First ok] START" not in captured.out
    assert "'Second fail'" in captured.err
    assert "Second fails" in captured.err, "valid step names should be listed"


def test_skip_must_name_a_step_in_the_selected_job(tmp_path, monkeypatch, capsys):
    wf = tmp_path / "main.yml"
    wf.write_text("jobs:\n  alpha:\n    steps:\n      - name: A\n        run: 'true'\n"
                  "  beta:\n    steps:\n      - name: B\n        run: 'true'\n")
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    monkeypatch.setattr(ci_local, "REPO_ROOT", tmp_path)
    assert ci_local.main(["--job", "alpha", "--skip", "B"]) == 2


def test_real_bootstrap_job_has_the_step_the_gate_skips():
    names = [s.name for s in ci_local.load_steps() if s.job == "toolchain"]
    assert "Smoke" in names, names


def test_ritz1_is_built_before_pytest_in_the_bootstrap_jobs():
    """pytest's ~80 module fixtures must find ritz1 already built, not each
    race a cold serial build (design §2): the toolchain job builds it, and
    the pytest step's job needs that job and seeds its build first (#5901)."""
    steps = ci_local.load_steps()
    assert any(s.job == "toolchain" and s.name.lower().startswith("build ritz1")
               for s in steps)
    pytest_step = next(s for s in steps if s.name == ci_local.PYTEST_STEP)
    assert ci_local.load_needs()[pytest_step.job] == ["toolchain"]
    names = [s.name for s in steps if s.job == pytest_step.job]
    assert names.index(ci_local.HANDOFF_SEED_STEP) < names.index(
        ci_local.PYTEST_STEP), names


def test_ritz1_build_step_is_parallel():
    step = next(s for s in ci_local.load_steps()
                if s.job == "toolchain" and "build ritz1" in s.name.lower())
    assert ("ritz1-bootstrap" in step.run or "-j" in step.run
            or "toolchain-build" in step.run), step.run


def test_toolchain_build_script_still_builds_in_parallel():
    """The step delegates to scripts/toolchain-build.sh (AGAST #5072); when
    nothing is published its fallback is the same parallel bootstrap."""
    script = HERE.parent / "scripts" / "toolchain-build.sh"
    text = script.read_text()
    assert "make -C projects/ritz ritz1-bootstrap" in text
    assert "toolchain_gate.py plan" in text
    assert "toolchain_gate.py seed" in text


def test_cas_stats_log_path_names_a_gate_artifact(tmp_path, monkeypatch):
    """AGAST #5066: under run-gate.sh (RZ_LOG set) the stats sit beside the
    gate log and are kept; elsewhere a temp file, deleted after the summary."""
    monkeypatch.setenv("RZ_LOG", str(tmp_path / "myroom-abc123-1.log"))
    path, is_artifact = ci_local._cas_stats_log_path()
    assert is_artifact
    assert path == tmp_path / "myroom-abc123-1.cas.jsonl"

    monkeypatch.delenv("RZ_LOG")
    path2, is_artifact2 = ci_local._cas_stats_log_path()
    assert not is_artifact2
    path2.unlink(missing_ok=True)  # the temp file this test owns


def _gate_ci_args(text: str) -> str:
    """run-gate.sh's ci-local args (its CI_ARGS= line), checked to be what
    its default command runs: on one host through `make ci-local`, or as
    tools/shard_gate.py's shards with the same args."""
    lines = text.splitlines()
    cmd = next(ln for ln in lines if ln.startswith("CMD="))
    assert "$RUN_CI" in cmd, cmd
    runs = [ln.strip() for ln in lines if ln.strip().startswith("RUN_CI=")]
    assert any('ci-local ARGS=\\"$CI_ARGS\\"' in ln for ln in runs), runs
    assert any("tools/shard_gate.py run" in ln and ln.endswith('-- $CI_ARGS"')
               for ln in runs), runs
    return next(ln for ln in lines if ln.startswith("CI_ARGS="))


def test_gate_runner_runs_every_job_to_the_end():
    """A gate names every failure in one pass, so a red train is fixed in
    one round; RZ_GATE_FAIL_FAST=1 opts back into stopping at the first."""
    gate = ci_local.REPO_ROOT / ".claude/skills/rz-iterate/run-gate.sh"
    if not gate.is_file():
        pytest.skip("run-gate.sh is not part of this checkout")
    cmd_line = _gate_ci_args(gate.read_text())
    assert "--fail-fast" not in cmd_line, cmd_line
    assert 'CI_ARGS="--tier $TIER ${FAIL_FAST:+$FAIL_FAST }' in cmd_line, cmd_line


def test_gate_runner_runs_build_all_test_all_and_bootstrap():
    """AGAST #2141: #2124 broke angelo, passed a bootstrap-only gate, and
    turned main's build-all red. The gate runs both jobs. AGAST #3969
    (Aaron 2026-11-18): it runs main.yml's test-all job too, so a package
    test break fails the gate instead of CI after the push to main.
    AGAST #5409: the tools/ suite runs as its own job beside them, so its
    ~266 s leaves the bootstrap chain and the wall is the slowest job.

    AGAST #5072: with a published toolchain-<key> the bootstrap is redundant,
    so the fetch path runs the rest.  AGAST #5476: a userland-only diff
    cannot change the compiler, so it runs the same three jobs against the
    seed compiler; every other diff, and any doubt, runs all four."""
    gate = ci_local.REPO_ROOT / ".claude/skills/rz-iterate/run-gate.sh"
    if not gate.is_file():
        pytest.skip("run-gate.sh is not part of this checkout")
    text = gate.read_text()
    cmd_line = _gate_ci_args(text)
    assert "${TOOLCHAIN_JOBS}" in cmd_line, cmd_line
    # The jobs that need a compiler but not this commit's compiler suites,
    # with the toolchain job that builds it.
    compiler_line = next(line for line in text.splitlines()
                         if line.startswith("COMPILER_JOBS="))
    compiler_jobs = set(re.findall(r"--job ([A-Za-z0-9-]+)", compiler_line))
    assert compiler_jobs == {"build-all", "test-all", "tools-tests",
                             "toolchain", "rz-parity"}, compiler_line
    # The default job list: all four, concurrently.
    jobs_line = next(line for line in text.splitlines()
                     if line.startswith("TOOLCHAIN_JOBS="))
    jobs = set(re.findall(r"--job ([A-Za-z0-9-]+)", jobs_line))
    # The release-only jobs join only a release-tier gate.
    release_line = next(line for line in text.splitlines()
                        if 'TOOLCHAIN_JOBS+=' in line)
    assert '"$TIER" == release' in release_line, release_line
    release_jobs = set(re.findall(r"--job ([A-Za-z0-9-]+)", release_line))
    assert release_jobs == set(ci_local.RELEASE_JOBS), release_line
    assert not jobs & release_jobs, jobs_line
    assert compiler_jobs | jobs | release_jobs == set(ci_local.GATE_JOBS), jobs_line
    fetch_line = next(line for line in text.splitlines()
                      if line.strip().startswith('TOOLCHAIN_JOBS="$COMPILER_JOBS"'))
    assert fetch_line, "the publish/scope paths must drop the bootstrap"
    # The userland-only decision is the classifier's, and it is opt-out-able.
    assert 'compiler_scope.py" "$BASE"' in text, text
    assert "RZ_GATE_ALWAYS_BOOTSTRAP" in text, text
    # A shared gate host may raise the suite's 10 s per-test bound.
    assert "RZ_GATE_CASE_TIMEOUT_MS" in text, text
    assert "RITZ_TEST_CASE_TIMEOUT_MS" in text, text
    assert "--parallel" in cmd_line, cmd_line
    # The gate runs the job CI runs, not a copy of its command.
    assert "test-all" in ci_local.jobs_in(ci_local.load_steps())
    # --wait's summary must surface the verdicts: which project broke, and a
    # setup error as itself.
    wait_grep = next(line for line in text.splitlines()
                     if "grep -E" in line and "EXIT" in line)
    for needle in ("Failed build", "SETUP ERROR", "^PKG "):
        assert needle in wait_grep, wait_grep


# --------------------------------------------------------------------------
# the gate must see CI's environment, not just CI's commands.
#
# An earlier gate passed and CI went red on the same commit: CI's
# setup action puts /usr/lib/llvm-21/bin on PATH (so `opt` and
# `llvm-as` exist), ci_local dropped that `uses:` step without a trace, and
# TestIRVerification skipped locally instead of tripping the spawn guard.
# Step `env:` (RITZ_VERIFY_IR=1) was dropped the same way.
# --------------------------------------------------------------------------

TOOLCHAIN_WF = """\
env:
  CLANG_VERSION: '77'
  FOO: workflow
jobs:
  alpha:
    env:
      BAR: job
    steps:
      - name: Before toolchain
        run: test "$(command -v opt || true)" != "{bindir}/opt"
      - name: Python (not the toolchain, though its path contains actions/setup)
        uses: actions/setup-python@v5
      - name: Still unpinned
        run: test "$(command -v opt || true)" != "{bindir}/opt"
      - name: Set up Python, toolchain and ritz0 dependencies
        uses: ./.github/actions/setup
        with:
          clang-version: ${{{{ env.CLANG_VERSION }}}}
      - name: Sees pinned opt
        run: test "$(command -v opt)" = "{bindir}/opt"
      - name: Sees merged env
        run: test "$FOO" = step && test "$BAR" = job && test "$CLANG_VERSION" = 77
        env:
          FOO: step
"""


@pytest.fixture
def toolchain_wf(tmp_path, monkeypatch):
    bindir = tmp_path / "llvm-77" / "bin"
    bindir.mkdir(parents=True)
    opt = bindir / "opt"
    opt.write_text("#!/bin/sh\nexit 0\n")
    opt.chmod(0o755)
    wf = tmp_path / "main.yml"
    wf.write_text(TOOLCHAIN_WF.format(bindir=bindir))
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    monkeypatch.setattr(ci_local, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(ci_local, "DEFAULT_JOBS", ("alpha",))
    monkeypatch.setattr(ci_local, "LLVM_BINDIR", str(tmp_path / "llvm-{version}" / "bin"))
    return bindir


def test_steps_after_the_setup_action_get_the_pinned_bindir(toolchain_wf):
    steps = {s.name: s for s in ci_local.load_steps()}
    assert steps["Before toolchain"].llvm_bindir is None
    assert steps["Still unpinned"].llvm_bindir is None
    assert steps["Sees pinned opt"].llvm_bindir == str(toolchain_wf)


@pytest.mark.integration
def test_pinned_toolchain_is_on_path_when_steps_run(toolchain_wf, capsys):
    """The #1907 miss: TestIRVerification needs `opt` on PATH, as in CI."""
    assert ci_local.main([]) == 0, capsys.readouterr().out


@pytest.mark.integration
def test_missing_pinned_bindir_fails_loudly(toolchain_wf, capsys):
    """A gate without the pinned toolchain asserts less than CI: say so."""
    for f in toolchain_wf.iterdir():
        f.unlink()
    toolchain_wf.rmdir()
    assert ci_local.main(["--job", "alpha"]) == 1
    assert str(toolchain_wf) in capsys.readouterr().err


def test_workflow_job_and_step_env_are_merged_like_ci(toolchain_wf):
    step = next(s for s in ci_local.load_steps() if s.name == "Sees merged env")
    assert step.env == {"CLANG_VERSION": "77", "FOO": "step", "BAR": "job"}


def test_real_bootstrap_job_pins_the_workflow_clang():
    wf = yaml.safe_load(ci_local.WORKFLOW.read_text())
    version = str(wf["env"]["CLANG_VERSION"])
    pytest_step = next(s for s in ci_local.load_steps()
                       if s.job == "compiler-suites" and s.name == "ritz0 unit tests")
    assert pytest_step.llvm_bindir == ci_local.LLVM_BINDIR.format(version=version)


@pytest.mark.integration
def test_step_does_not_inherit_makefile_ritz_path(monkeypatch, tmp_path):
    """AGAST #4150: `make ci-local` exports RITZ_PATH; CI's steps never see it.

    Leaking it made the gate pass a test that resolves ritzlib only through
    RITZ_PATH, while CI failed it.  A step's own `env:` may still set it.
    """
    monkeypatch.setenv("RITZ_PATH", "/leaked/from/make")
    out = tmp_path / "seen"
    run = f'printf "%s" "${{RITZ_PATH-unset}}" > {out}'
    assert ci_local.run_step(ci_local.Step("j", "n", run, ".")) == 0
    assert out.read_text() == "unset"
    step = ci_local.Step("j", "n", run, ".", env={"RITZ_PATH": "/declared"})
    assert ci_local.run_step(step) == 0
    assert out.read_text() == "/declared"


def test_real_verify_ir_steps_carry_their_env():
    verified = [s.name for s in ci_local.load_steps()
                if s.job in ci_local.BOOTSTRAP_JOBS and s.env.get("RITZ_VERIFY_IR") == "1"]
    assert len(verified) >= 2, verified


# --------------------------------------------------------------------------
# the gate runs build-all AND bootstrap; a setup error is its
# own verdict, never folded into "failed" (1) or "passed" (0).
# --------------------------------------------------------------------------

TWO_JOBS = """\
jobs:
  alpha:
    steps:
      - name: A
        run: {a}
  beta:
    steps:
      - name: B
        run: {b}
"""


def _two_jobs(tmp_path, monkeypatch, a="'true'", b="'true'"):
    wf = tmp_path / "main.yml"
    wf.write_text(TWO_JOBS.format(a=a, b=b))
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    monkeypatch.setattr(ci_local, "REPO_ROOT", tmp_path)


@pytest.mark.integration
def test_job_is_repeatable(tmp_path, monkeypatch, capsys):
    _two_jobs(tmp_path, monkeypatch)
    assert ci_local.main(["--job", "alpha", "--job", "beta"]) == 0
    out = capsys.readouterr().out
    assert "[A] START" in out and "[B] START" in out
    assert "all steps passed for: alpha, beta" in out


@pytest.mark.integration
def test_repeated_job_runs_in_workflow_order(tmp_path, monkeypatch, capsys):
    _two_jobs(tmp_path, monkeypatch)
    ci_local.main(["--job", "beta", "--job", "alpha"])
    out = capsys.readouterr().out
    assert out.index("[A] START") < out.index("[B] START")


def test_unknown_job_among_several_is_an_error(tmp_path, monkeypatch):
    _two_jobs(tmp_path, monkeypatch)
    assert ci_local.main(["--job", "alpha", "--job", "nope"]) == 2


@pytest.mark.integration
def test_setup_only_failure_exits_with_the_setup_code(tmp_path, monkeypatch, capsys):
    _two_jobs(tmp_path, monkeypatch, a="exit 3")
    assert ci_local.main(["--job", "alpha", "--job", "beta"]) == ci_local.EXIT_SETUP == 3
    out = capsys.readouterr().out
    assert "SETUP ERROR" in out


@pytest.mark.integration
def test_real_failure_beats_a_setup_error(tmp_path, monkeypatch):
    _two_jobs(tmp_path, monkeypatch, a="exit 3", b="exit 1")
    assert ci_local.main(["--job", "alpha", "--job", "beta"]) == 1


@pytest.mark.integration
def test_setup_error_does_not_stop_fail_fast(tmp_path, monkeypatch, capsys):
    # A missing tool says nothing about the compiler: the bootstrap job
    # still runs, so the gate's verdict on the code is complete.
    _two_jobs(tmp_path, monkeypatch, a="exit 3", b="exit 1")
    assert ci_local.main(["--fail-fast", "--job", "alpha", "--job", "beta"]) == 1
    assert "[B] START" in capsys.readouterr().out


# --------------------------------------------------------------------------
# --parallel runs the selected jobs in their own process groups,
# concurrently (wall time = max, not sum), with --fail-fast across groups. A
# fake two-job plan pins both halves: overlap, and a failure cancelling the
# other group.
# --------------------------------------------------------------------------

def _parallel_barrier_jobs(tmp_path, monkeypatch, barrier_s=30):
    """Two jobs that only finish if both are alive at once.

    Each job announces itself with a `.ready` file, then blocks until the
    peer's file appears (bounded, so a sequential runner fails instead of
    hanging). That handshake is the overlap proof: it cannot be crossed
    unless both steps were running at the same time, and CPU load only
    delays a start -- it cannot make the handshake fail (AGAST #5390).
    """
    def job(me, other):
        mine = tmp_path / f"{me}.ready"
        peer = tmp_path / f"{other}.ready"
        return (f"touch {mine}; timeout {barrier_s} bash -c "
                f"'until [ -e {peer} ]; do sleep 0.02; done'")
    _two_jobs(tmp_path, monkeypatch, a=job("alpha", "beta"),
              b=job("beta", "alpha"))
    return tmp_path / "alpha.ready", tmp_path / "beta.ready"


def _assert_two_jobs_overlap(tmp_path, monkeypatch):
    a_ready, b_ready = _parallel_barrier_jobs(tmp_path, monkeypatch)
    assert ci_local.main(["--parallel", "--job", "alpha", "--job", "beta"]) == 0
    assert a_ready.exists() and b_ready.exists(), \
        "a job never announced itself: the two steps did not overlap"


@pytest.mark.integration
def test_parallel_runs_two_jobs_concurrently(tmp_path, monkeypatch, capsys):
    # Overlap, not wall time. The old `wall < 3.2` bound reddened on a loaded
    # coordinator: a starved start pushed two genuinely
    # concurrent jobs past it. Recorded timestamps have the same blind spot,
    # since enough skew makes a late start look sequential. The barrier has
    # no timing budget at all.
    _assert_two_jobs_overlap(tmp_path, monkeypatch)
    out = capsys.readouterr().out
    assert "[ci-local] job section: alpha" in out
    assert "[ci-local] job section: beta" in out
    assert "concurrent jobs wall time:" in out
    assert "all steps passed for: alpha, beta" in out


@pytest.mark.integration
def test_a_byte_that_is_not_utf8_in_a_jobs_log_costs_no_verdict(tmp_path, monkeypatch, capsys):
    """AGAST #7433: one 0x8f in build-all's log raised UnicodeDecodeError
    after every job had ended, and the gate reported none of them."""
    _two_jobs(tmp_path, monkeypatch, a=r"printf 'fine\nbad \217 byte\n'", b="exit 1")
    assert ci_local.main(["--parallel", "--job", "alpha", "--job", "beta"]) == 1
    out = capsys.readouterr().out
    assert "bad \ufffd byte" in out
    assert "job wall: alpha" in out and "job wall: beta" in out
    assert "failed:\n  - [beta] B (exit 1)" in out
    warned = [ln for ln in out.splitlines() if ln.startswith("WARNING: [alpha] log line ")]
    assert len(warned) == 1 and r"b'bad \x8f byte'" in warned[0], out
    assert "WARNING: [beta]" not in out


@pytest.mark.unit
def test_not_utf8_lines_names_each_line_up_to_the_limit():
    assert ci_local.not_utf8_lines("j", "caf\u00e9\n".encode()) == []
    assert ci_local.not_utf8_lines("j", b"ok\n\x8f\nok\nx\xff\n") == [
        r"WARNING: [j] log line 2 is not UTF-8: b'\x8f'",
        r"WARNING: [j] log line 4 is not UTF-8: b'x\xff'"]
    many = ci_local.not_utf8_lines("j", b"\x8f\n" * (ci_local.NOT_UTF8_SHOWN + 3))
    assert len(many) == ci_local.NOT_UTF8_SHOWN + 1
    assert many[-1] == "WARNING: [j] 3 more log line(s) not UTF-8"
    # A long line is cut around its first bad byte, which is what names the writer.
    [long] = ci_local.not_utf8_lines("j", b"a" * 5000 + b"\x8f" + b"b" * 5000)
    assert r"a\x8fb" in long and len(long) < 300


@pytest.mark.integration
def test_parallel_overlap_holds_under_cpu_load(tmp_path, monkeypatch):
    # Saturating the CPUs must not change the verdict. A
    # busy box can delay a start, but it cannot break a handshake between two
    # live processes.
    burners = [subprocess.Popen([sys.executable, "-c", "while True: pass"])
               for _ in range(4)]
    try:
        _assert_two_jobs_overlap(tmp_path, monkeypatch)
    finally:
        for p in burners:
            p.terminate()
        for p in burners:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()


def _wait_until_dead(pid: int, timeout: float) -> tuple[bool, float]:
    """Poll until `pid` is no longer running; return (gone, seconds_waited)."""
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True, time.monotonic() - start
        except PermissionError:  # exists, but not ours to signal
            pass
        time.sleep(0.01)
    return False, time.monotonic() - start


@pytest.mark.integration
def test_parallel_fail_fast_kills_the_other_job(tmp_path, monkeypatch, capsys):
    """AGAST #5632: observe beta's process, never race a fixed sleep.

    alpha fails at once, so the kill can land before beta's step has started
    -- the window where a signal inherited from pytest is swallowed.  beta
    records its pid and then blocks far longer than the kill path's grace, so
    a survivor is observed as a still-live pid (or, if the kill landed before
    the first command, as the recorded cancellation) rather than by a race
    against a fixed sleep.
    """
    pidfile = tmp_path / "beta.pid"
    marker = tmp_path / "beta-ran"
    # Renamed into place so a reader never sees a partial pid.
    b = (f"echo $$ > {pidfile}.tmp; mv {pidfile}.tmp {pidfile}; "
         f"sleep 30; touch {marker}")
    _two_jobs(tmp_path, monkeypatch, a="exit 1", b=b)
    monkeypatch.setenv("RZ_CI_LOCAL_KILL_GRACE_S", "2")

    t0 = time.monotonic()
    assert ci_local.main(
        ["--parallel", "--fail-fast", "--job", "alpha", "--job", "beta"]) == 1
    wall = time.monotonic() - t0

    assert not marker.exists(), (
        f"beta ran to completion after the failure: {marker} exists")
    if pidfile.is_file():
        # beta's shell had started; its process must be gone now.
        beta_pid = int(pidfile.read_text())
        gone, waited = _wait_until_dead(beta_pid, timeout=10)
        assert gone, (
            f"--fail-fast did not kill beta's process group: pid {beta_pid} "
            f"was still alive {waited:.1f}s after ci_local returned "
            f"(wall {wall:.1f}s)")
    # Either way, the run must record beta as cancelled -- a killed step is
    # never silently dropped from the summary.
    assert wall < 30, f"fail-fast wall time was {wall:.1f}s, not a quick cancel"
    out = capsys.readouterr().out
    assert "failed:\n  - [alpha] A (exit 1)" in out
    assert "cancelled" in out and "[beta]" in out


@pytest.mark.integration
def test_parallel_does_not_fork_a_threaded_process(tmp_path, monkeypatch):
    """The gate runs ci_local from a threaded process (an xdist worker, the
    tools tests themselves), where fork() can deadlock the child and Python
    says so with a DeprecationWarning.  CPython swallows that warning when a
    filter makes it an error, so `filterwarnings = error` cannot guard it:
    the run records its warnings and none may be one."""
    _two_jobs(tmp_path, monkeypatch)
    release = threading.Event()
    other = threading.Thread(target=release.wait)
    other.start()
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            assert ci_local.main(
                ["--parallel", "--job", "alpha", "--job", "beta"]) == 0
    finally:
        release.set()
        other.join()
    forks = [str(w.message) for w in caught
             if issubclass(w.category, DeprecationWarning)
             and "fork" in str(w.message)]
    assert not forks, forks


@pytest.mark.integration
def test_parallel_with_one_job_stays_sequential(tmp_path, monkeypatch, capsys):
    # A single selected job has nothing to overlap: no sections, no fork.
    _two_jobs(tmp_path, monkeypatch)
    assert ci_local.main(["--parallel", "--job", "alpha"]) == 0
    out = capsys.readouterr().out
    assert "[ci-local] job section:" not in out
    assert "[A] START" in out


# --------------------------------------------------------------------------
# a test-budget breach is not a correctness failure.  The budget
# checker exits EXIT_BUDGET, so --fail-fast records it, keeps running the
# other steps, and names it apart from a failed step in the summary.  Before
# this, one breach cancelled build-all and every bootstrap correctness step,
# so a budget-only train verdict left ritz1 unverified.
# --------------------------------------------------------------------------

BUDGET_THEN_FAIL = """\
jobs:
  alpha:
    steps:
      - name: Budget breached
        run: {budget}
      - name: Real fails
        run: exit 1
  beta:
    steps:
      - name: B
        run: sleep 2; touch {marker}
"""


def _budget_breach_command(tmp_path: Path) -> str:
    """A step (`run:`) whose last command really breaches the test budget.

    It runs tools/check_test_budget.py itself, so the test pins the contract
    between the two tools: a breach exits EXIT_BUDGET, not 1, and the command
    names the checker so ci_local can tell it from a failed test.
    """
    rep = tmp_path / "cost.json"
    rep.write_text(json.dumps({"wall_s": 1.0, "files": {
        "test_x.py": {"tests": 1, "cpu_s": 100.0, "wall_s": 100.0}}}))
    cap = tmp_path / "budget.toml"
    cap.write_text("[suite]\ncpu_s = 10.0\ntests = 1000\n\n"
                   "[file]\ndefault_cpu_s = 1000.0\n")
    return (f"'RITZ_TEST_BUDGET_SCALE=1 RITZ_TEST_BUDGET_PARTIAL=0 "
            f"{sys.executable} {HERE / 'check_test_budget.py'} {rep} "
            f"--budget {cap}'")


def _budget_then_fail(tmp_path, monkeypatch, marker: Path) -> None:
    wf = tmp_path / "main.yml"
    wf.write_text(BUDGET_THEN_FAIL.format(
        budget=_budget_breach_command(tmp_path), marker=marker))
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    monkeypatch.setattr(ci_local, "REPO_ROOT", tmp_path)


@pytest.mark.integration
def test_a_budget_breach_does_not_stop_fail_fast(tmp_path, monkeypatch, capsys):
    marker = tmp_path / "beta-ran"
    _two_jobs(tmp_path, monkeypatch, a=_budget_breach_command(tmp_path),
              b=f"touch {marker}")
    assert ci_local.main(["--fail-fast", "--job", "alpha", "--job", "beta"]) \
        == ci_local.EXIT_BUDGET
    assert marker.exists(), "--fail-fast stopped after a budget-only result"
    out = capsys.readouterr().out
    assert "BUDGET" in out and "(correctness passed)" in out
    assert "step(s) failed" not in out


@pytest.mark.integration
def test_a_real_failure_after_a_breach_still_stops_fail_fast(
        tmp_path, monkeypatch, capsys):
    marker = tmp_path / "beta-ran"
    _budget_then_fail(tmp_path, monkeypatch, marker)
    assert ci_local.main(["--fail-fast", "--job", "alpha", "--job", "beta"]) == 1
    assert not marker.exists(), "a real failure must still stop --fail-fast"
    out = capsys.readouterr().out
    # Both verdicts are named: a budget breach is not swallowed by the failure.
    assert "BUDGET" in out and "(correctness passed)" in out
    assert "Real fails (exit 1)" in out


@pytest.mark.integration
def test_parallel_budget_breach_does_not_kill_the_other_job(
        tmp_path, monkeypatch, capsys):
    marker = tmp_path / "beta-ran"
    _two_jobs(tmp_path, monkeypatch, a=_budget_breach_command(tmp_path),
              b=f"sleep 2; touch {marker}")
    assert ci_local.main(["--parallel", "--fail-fast",
                          "--job", "alpha", "--job", "beta"]) == ci_local.EXIT_BUDGET
    assert marker.exists(), "--fail-fast killed a job after a budget-only result"
    out = capsys.readouterr().out
    assert "cancelled" not in out
    assert "BUDGET" in out and "(correctness passed)" in out


@pytest.mark.integration
def test_parallel_summary_names_a_breach_and_a_failure(tmp_path, monkeypatch, capsys):
    _two_jobs(tmp_path, monkeypatch, a=_budget_breach_command(tmp_path), b="exit 1")
    assert ci_local.main(["--parallel", "--job", "alpha", "--job", "beta"]) == 1
    out = capsys.readouterr().out
    # The breach is reported (alpha's quick) even though beta's failure wins.
    assert "BUDGET" in out and "[alpha] A (exit 6)" in out
    assert "[beta] B (exit 1)" in out


@pytest.mark.integration
def test_parallel_gate_checks_its_wall_budget(tmp_path, monkeypatch, capsys):
    """A gate prints each job's wall and, after its timing table, the
    wall budget; a breach alone exits EXIT_WALL_BUDGET with every step
    passed, and a real failure still wins."""
    table = tmp_path / "boot_costs.toml"
    table.write_text("[jobs]\nalpha = { ceiling = 0 }\n\n[boots]\n")
    monkeypatch.setattr(ci_local.boot_costs, "COSTS", table)
    monkeypatch.delenv("RZ_CPU_FACTOR", raising=False)
    monkeypatch.delenv("RZ_TEST_BUDGET_SCALE", raising=False)
    _two_jobs(tmp_path, monkeypatch)
    assert ci_local.main(["--parallel", "--job", "alpha", "--job", "beta"]) \
        == ci_local.EXIT_WALL_BUDGET
    out = capsys.readouterr().out
    assert re.search(r"^job wall: alpha \d+\.\ds$", out, re.M), out
    assert out.index("step timings:") < out.index("wall budget: 1 breach(es)")
    assert "  [job] alpha: " in out and "> ceiling 0s" in out
    assert "step(s) failed" not in out
    _two_jobs(tmp_path, monkeypatch, b="exit 1")
    assert ci_local.main(["--parallel", "--job", "alpha", "--job", "beta"]) == 1


def test_only_a_budget_check_step_can_report_a_budget_breach():
    def step(run):
        return ci_local.Step(job="j", name="n", run=run, workdir=".")
    assert ci_local.is_budget_exit(
        step("python tools/check_test_budget.py r --calibration c"),
        ci_local.EXIT_BUDGET)
    assert not ci_local.is_budget_exit(
        step("python tools/check_test_budget.py r"), 1)
    assert not ci_local.is_budget_exit(step("exit 6"), ci_local.EXIT_BUDGET)
    assert not ci_local.is_budget_exit(step("python -m pytest -q"),
                                       ci_local.EXIT_BUDGET)


INCONCLUSIVE = ("blackout INCONCLUSIVE: no swap ran at speed: 46870 us, steal 2000 us, "
                "reference 4100 and 9000 ticks, fastest 4000")


BESIDE = ("lx/disk4: INCONCLUSIVE the calling loop beside fsync: late 40% with I/O and 30% "
          "without, over 25% both ways, so the host was too slow to judge it")


ECHO = ("echo INCONCLUSIVE: over 259 ms with a CPU over 2.5 times the fastest, 18795 ticks: "
        "an echo waited 285 ms from 30.104 s, after the last swap, at 12.410 s: slow beside it, "
        "9291 us, steal 170 us, reference 41748 and 69540 ticks")


CALL = ("call under load INCONCLUSIVE: a call took 35733 ns, over 2 x 8459 ns bare, and an "
        "unmarked call over batch loops took 34000 ns: the kick to a busy CPU costs this host "
        "that much")


SCALING = ("scaling INCONCLUSIVE: every boot lost over 3% of its CPU time to the host for "
           "speedup at 16 CPUs: 5.41")


STRETCH = ("stretch INCONCLUSIVE: the boot lost 9.97% of its CPU time to the host, over 3%: "
           "calls: 1.62 per 1,000 (limit 1.5)")


FLICK = ("pointer flick INCONCLUSIVE: the host held QEMU off its CPUs for 62% of the flicks, more "
         "than 40%: 14 of 100 arrow placements were over the 16667us budget")


def test_unjudged_checks_are_listed_in_the_summary_and_fail_nothing(capsys):
    """A live-swap boot whose CPUs all ran too slow (harland
    tools/blackout_judge.py, its blackouts or its late echoes), a boot test
    whose check could not judge it (boot_suite.py, under the test's key), a
    loaded call its control kept pace with (tools/service_sched_rows.py) and
    scaling figures or kernel stretches a busy host spoiled
    (tools/scaling_ratchet.py, tools/stretch_budget.py) pass their
    other checks and say so in one line each: the summary names them apart
    from the failures, each once, the last line counts them, and the exit
    stays 0."""
    output = (f"[build-all] {INCONCLUSIVE}\n{INCONCLUSIVE}\n[test-all] {BESIDE}\n{BESIDE}\n"
              f"[build-all] {ECHO}\n[boots] {CALL}\n{CALL}\n[boots] {SCALING}\n{SCALING}\n"
              f"[boots] {FLICK}\n{FLICK}\n[boots] {STRETCH}\n{STRETCH}\n")
    rc = ci_local._report([], [], [], [], [], [], [], [], [], None, False, ["build-all"],
                          "train", output=output)
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "⚠ INCONCLUSIVE: 7 check(s)" in out, out
    assert all(out.count(f"  - {line}") == 1
               for line in (INCONCLUSIVE, BESIDE, ECHO, CALL, SCALING, FLICK, STRETCH)), out
    last = out.strip().splitlines()[-1]
    assert last.startswith("✓ all steps passed") and "7 INCONCLUSIVE" in last, last
    # A judged blackout adds no heading.
    rc = ci_local._report([], [], [], [], [], [], [], [], [], None, False, ["build-all"],
                          "train", output="  a blackout of 4000 us: judged\n")
    assert rc == 0
    assert "INCONCLUSIVE" not in capsys.readouterr().out


GAP_INCONCLUSIVE = ("ssh gap INCONCLUSIVE: the gap around a swap at speed was 227 ms against "
                    "its 216.8 ms; the repeat ran slow, its gap 882 ms")
GAP_REPEATED = ("ssh gap REPEATED: the gap around a swap at speed was 227 ms against its "
                "216.8 ms; the repeat's was 117 ms")


def test_ssh_gap_lines_are_listed_inconclusive_and_repeated_apart(capsys):
    """netd_edit_session.py's slow repeat is listed with the unjudged
    blackouts; a gap that passed only on a repeat gets its own heading, so an
    intermittent one stays in sight; each once, and the exit stays 0."""
    output = (f"[build-all] {GAP_INCONCLUSIVE}\n{INCONCLUSIVE}\n"
              f"[build-all] {GAP_REPEATED}\n{GAP_REPEATED}\n[build-all] PASS: netd swapped\n")
    rc = ci_local._report([], [], [], [], [], [], [], [], [], None, False, ["build-all"],
                          "train", output=output)
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "⚠ INCONCLUSIVE: 2 check(s)" in out, out
    assert out.count(f"  - {GAP_INCONCLUSIVE}") == 1, out
    assert "⚠ REPEATED: 1 live-swap boot(s)" in out, out
    assert out.count(f"  - {GAP_REPEATED}") == 1, out
    last = out.strip().splitlines()[-1]
    assert last.startswith("✓ all steps passed") and "1 ssh gap REPEATED" in last, last


@pytest.mark.integration
def test_the_real_ritz0_step_and_its_pre_pass_are_budget_checks():
    """The gate's step that can breach the budget must be recognised, or a
    breach would read as a failed test and cancel the other steps again."""
    assert ci_local.EXIT_BUDGET == check_test_budget.EXIT_BUDGET
    steps = ci_local.load_steps()
    ritz0 = next(s for s in steps if s.name == ci_local.PYTEST_STEP)
    assert ci_local.is_budget_exit(ritz0, ci_local.EXIT_BUDGET)
    _, rest = ci_local.plan_likely_first([ritz0], [])
    if rest is not None:
        assert ci_local.is_budget_exit(rest, ci_local.EXIT_BUDGET)


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.mark.integration
def test_parallel_runs_each_job_in_its_own_checkout(tmp_path, monkeypatch, capsys):
    # GitHub runs build-all, test-all, tools-tests and bootstrap on separate
    # runners. In
    # one shared tree they race on build/: the b80146cd gate had build-all
    # rebuild harland.elf with ritz0 while bootstrap's boot asserted its
    # manifest named ritz1, a red step neither job produces alone.
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "tracked.txt").write_text("present\n")
    _git(repo, "add", "tracked.txt")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base")
    sha = _git(repo, "rev-parse", "--short", "HEAD")
    _two_jobs(
        tmp_path, monkeypatch,
        a='"test -f tracked.txt && echo ALPHA=$PWD $(git rev-parse --short HEAD)'
          ' && touch alpha-only.txt"',
        b='"test -f tracked.txt && echo BETA=$PWD $(git rev-parse --short HEAD)'
          ' && touch beta-only.txt"')
    monkeypatch.setattr(ci_local, "REPO_ROOT", repo)
    assert ci_local.main(["--parallel", "--job", "alpha", "--job", "beta"]) == 0
    out = capsys.readouterr().out
    m_alpha = re.search(r"ALPHA=(\S+) ([0-9a-f]+)", out)
    m_beta = re.search(r"BETA=(\S+) ([0-9a-f]+)", out)
    assert m_alpha and m_beta, out
    alpha, beta = m_alpha.group(1), m_beta.group(1)
    # Each job got its own checkout of the same commit ...
    assert alpha != beta, "--parallel ran both jobs in one checkout"
    assert Path(alpha).resolve() != repo.resolve()
    assert m_alpha.group(2) == m_beta.group(2) == sha
    # ... which is scratch: gone when the run ends, with none of either job's
    # writes in the tree the developer ran in.
    assert not Path(alpha).exists() and not Path(beta).exists()
    assert not (repo / "alpha-only.txt").exists()
    assert not (repo / "beta-only.txt").exists()


@pytest.mark.integration
def test_parallel_outside_git_names_the_shared_tree(tmp_path, monkeypatch, capsys):
    # No git checkout, no isolation: say so rather than imply GitHub parity.
    _two_jobs(tmp_path, monkeypatch)
    assert ci_local.main(["--parallel", "--job", "alpha", "--job", "beta"]) == 0
    assert "share the tree" in capsys.readouterr().out


# pytest exits 3 too -- INTERNALERROR, a conftest or plugin
# crash. The ritz0 step passes it straight through (`pytest | tee` under
# pipefail), so a crashed session read as "a missing tool", skipped
# --fail-fast and ran the gate on for ~10 minutes.
CRASHING_CONFTEST = "def pytest_collection_modifyitems(items):\n    raise RuntimeError('boom')\n"


@pytest.mark.integration
def test_pytest_internalerror_is_a_failure_not_a_setup_error(tmp_path, monkeypatch, capsys):
    # A real pytest crash, not a stub: pins that pytest's code for it is
    # the one build.py uses for a missing tool.
    (tmp_path / "conftest.py").write_text(CRASHING_CONFTEST)
    (tmp_path / "test_x.py").write_text("def test_x():\n    pass\n")
    _two_jobs(tmp_path, monkeypatch,
              a=f"'{sys.executable} -m pytest -q -p no:cacheprovider --disable-plugin-autoload'",
              b="'true'")
    assert ci_local.main(["--fail-fast", "--job", "alpha", "--job", "beta"]) == 1
    out = capsys.readouterr().out
    assert "failed:\n  - [alpha] A (exit 3)" in out and "SETUP ERROR" not in out
    assert "[B] START" not in out  # --fail-fast stopped the gate


def test_only_non_pytest_steps_can_report_a_setup_error():
    def step(run):
        return ci_local.Step(job="j", name="n", run=run, workdir=".")
    assert ci_local.is_setup_exit(step("./rz build --all"), 3)
    assert ci_local.is_setup_exit(step("bash projects/harland/tools/test_tier1_boot.sh"), 3)
    assert not ci_local.is_setup_exit(step("python -m pytest -q | tee r.txt"), 3)
    assert not ci_local.is_setup_exit(step("set -e\npytest tools/"), 3)
    assert not ci_local.is_setup_exit(step("./rz build --all"), 1)


@pytest.mark.integration
def test_real_ritz0_pytest_step_cannot_report_a_setup_error():
    """The gate's pytest step and its likely-first pre-pass must read exit 3
    as a crash; build-all's `rz build --all` keeps build.py's meaning."""
    steps = ci_local.load_steps()
    ritz0 = next(s for s in steps if s.name == ci_local.PYTEST_STEP)
    assert not ci_local.is_setup_exit(ritz0, 3)
    _, rest = ci_local.plan_likely_first([ritz0], [])
    if rest is not None:
        assert not ci_local.is_setup_exit(rest, 3)
    build = next(s for s in steps if s.job == "build-all" and s.run.strip() == BUILD_ALL)
    assert ci_local.is_setup_exit(build, 3)


def test_real_build_all_wrk_install_is_a_setup_step():
    """AGAST #2464: CI apt-installs wrk for smoke_stack's stack.wrk_index.
    That is runner setup: ci-local must skip it, not run sudo apt-get."""
    steps = [s for s in ci_local.load_steps() if s.job == "build-all" and "wrk" in s.run]
    assert steps and all(s.is_setup for s in steps)


def test_real_build_all_job_is_rz_build_all_then_the_e2e():
    """run-gate.sh relies on build-all's SETUP ERROR (exit 3) coming only
    from `rz build --all`. The other steps are the valet/zeus/nexus e2e
    (AGAST #2107), the valet HTTPS socket test (#2190), the plain-HTTP
    split-request (#2201), short-send (#3678), framing (#1865), large-echo
    (#3900), static-connection (#3899) and command-line (#1495) tests, and the stack smoke
    gate (#2456), which exit 0 or 1 and never 3 -- test_ci_e2e.py holds them
    to that. The harland boot (#1845) exits 3 too, and only for the same
    reason: a missing tool (QEMU, OVMF, GRUB-EFI, or rz build's own exit 3)
    -- test_ci_harland_boot.py holds it to that. So does the inventory
    stick's inventory/test.sh (#3406; test_ci_inventory_boot.py), the MSI-X
    boot (#1852; test_ci_msix_boot.py), the NVMe boot (#1850;
    test_ci_nvme_boot.py), the AP-issued NVMe boot (#4220;
    test_ci_nvme_ap_boot.py), the ESP-initramfs boot (#4253;
    test_ci_esp_initramfs_boot.py), the rzsh serial session (#4252;
    test_ci_shell_boot.py), the no-serial framebuffer boot (#4868;
    test_ci_fbcon_boot.py), the laptop stick's boot (#6950;
    tools/test_laptop_klog_boot.sh likewise), the AHCI persist boot (#4884;
    test_ci_ahci_boot.py), the xHCI keyboard boot (#4887;
    test_ci_usb_boot.py), typing into rzsh on that keyboard (#4888;
    test_ci_usb_boot.py) and on its plain-MSI and polled fallbacks (#4891;
    test_ci_usb_boot.py), Prism's first frame with no shell and no serial
    console (#5115; projects/indium/tools/test_prism_boot.sh, held to it by
    test_ci_indium_prism.py), and Buddhafinger on harland's serial console
    (#4833, a step of its own since #4920; tools/test_harland_console.sh
    exits 3 only for a missing tool), and the session suites
    (tools/session_suite.sh likewise), and ritz1 built on the guest
    and copied out (#5688; tools/test_selfbuild_boot.sh likewise), and
    netd rebuilt on the guest and restarted signed under svcd (#6210;
    tools/test_netd_restart_boot.sh likewise), and netd edited on the guest
    and swapped live under an ssh session (#6211;
    tools/test_netd_edit_swap_boot.sh likewise). So does
    seeding the toolchain job's build (#6103: the ritz1_bootstrap the boots
    stage Buddhafinger with, #4834, #5039; toolchain-handoff.sh exits 1 or
    2), and ritz1's Harland ELF (#4959: `./rz build ritz/ritz1`). A new step
    here must make the same promise."""
    steps = [s for s in ci_local.load_steps() if s.job == "build-all" and not s.is_setup]
    assert [s.run.strip().splitlines()[-1] for s in steps] == [
        "bash projects/ritz/scripts/toolchain-handoff.sh seed",
        BUILD_ALL,
        "bash projects/nexus/test/e2e_large_page.sh",
        "bash projects/valet/test/test_tls_socket.sh",
        "bash projects/valet/test/test_split_request.sh",
        "bash projects/valet/test/test_short_send.sh",
        "bash projects/valet/test/test_framing.sh",
        "bash projects/valet/test/test_large_echo.sh",
        "bash projects/valet/test/test_static_conn.sh",
        "bash projects/valet/test/test_cli.sh",
        "python3 projects/ritz/tools/smoke_stack",
        # ritz1's Harland ELF, the initramfs's /bin/ritz1.
        "./rz build ritz/ritz1",
        # The OS image, built once per compiler; every boot below
        # consumes it read-only (SKIP_BUILD=1).
        "bash projects/indium/tools/build_os.sh",
        # netstack's timing test, which rz fails with 1 or 2.
        './rz test "$pkg" "${GATE_QUIET_TEST#"$pkg/"}" --compiler ritz1',
        # The Tier-1 boot, one step per ESP. The native
        # step ends with its KVM boot (SKIP, exit 0, without /dev/kvm;
        # exit 3 only for the same missing tools).
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/tier1-native" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_tier1_boot.sh kvm",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/tier1-grub" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_tier1_boot.sh grub",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/inventory" SKIP_BUILD=1 '
        "bash projects/harland/inventory/test.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_msix_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_nvme_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_nvme_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_ahci_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" '
        "AHCI_EMPTY=1 SKIP_BUILD=1 bash projects/harland/tools/test_ahci_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_nvme_ap_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/lx" SKIP_BUILD=1 '
        "bash projects/harland/tools/boot_suite.sh lx",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_vm_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 LX_BACKEND=svm-kvm '
        "bash projects/harland/tools/test_vm_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_wx_boot.sh vmx",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_esp_initramfs_boot.sh",
        # Its two shards.
        *2 * ['KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 EXPECT_FAIL=smoke/fail '
              "EXPECT_CRASH=crash/panic KERNEL_WORDS=panic-on-request "
              "bash projects/harland/tools/boot_suite.sh smoke,core,crash"],
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_g2_powercut_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/scrub" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_scrub_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/console" SKIP_BUILD=1 '
        "bash projects/harland/tools/session_suite.sh console",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/net" SKIP_BUILD=1 '
        "bash projects/harland/tools/session_suite.sh net",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/net-e1000e" SKIP_BUILD=1 '
        "bash projects/harland/tools/session_suite.sh net-e1000e",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/lan" SKIP_BUILD=1 '
        "bash projects/harland/tools/session_suite.sh lan",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/lan-e1000e" SKIP_BUILD=1 '
        "bash projects/harland/tools/session_suite.sh lan-e1000e",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "ADELE_SCENARIO=live bash projects/indium/tools/test_adele_boot.sh",
        'STAGES=install,reboot,storm,serve KEEP_WORK="$PWD/projects/harland/build/boot-logs/lx-vmx-install" '
        "SKIP_BUILD=1 bash projects/harland/tools/test_lx_linux_boot.sh vmx",
        'STAGES=install,net,prism KEEP_WORK="$PWD/projects/harland/build/boot-logs/lx-vmx-net" '
        "SKIP_BUILD=1 bash projects/harland/tools/test_lx_linux_boot.sh vmx",
        'STAGES=install,storm KEEP_WORK="$PWD/projects/harland/build/boot-logs/lx-svm" '
        "SKIP_BUILD=1 bash projects/harland/tools/test_lx_linux_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/lx-svm-all" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_lx_linux_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/indium/tools/test_linux_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/indium/tools/test_shell_lx_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/indium/tools/test_desktop_storage_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/indium/tools/test_fde_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/indium/tools/test_tpm_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_root_pool_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/indium/tools/test_setup_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/indium/tools/test_indium_run_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_svcd_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/root-critical" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_svcd_critical_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/job-limits" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_job_limits_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_service_sched_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_service_names_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/service-demand" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_service_demand_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_netd_svcd_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_wifi_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/netd-capture" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_netd_capture_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/tcp-virtio" SKIP_BUILD=1 NIC=virtio '
        "bash projects/harland/tools/test_tcp_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/tcp-e1000e" SKIP_BUILD=1 NIC=e1000e '
        "bash projects/harland/tools/test_tcp_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/dev-services" SKIP_BUILD=1 '
        "bash projects/indium/tools/test_dev_services_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/igb" SKIP_BUILD=1 NIC=igb '
        "bash projects/harland/tools/test_netd_svcd_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/rperf/tools/test_queue_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/vf" SKIP_BUILD=1 '
        "bash projects/rperf/tools/test_vf_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/indium/tools/test_desktop_bridge_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_nic_handover_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_blk_assign_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/disk-nvme" SKIP_BUILD=1 DISK=nvme '
        "bash projects/harland/tools/test_blk_assign_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/disk-ahci" SKIP_BUILD=1 DISK=ahci '
        "bash projects/harland/tools/test_blk_assign_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_blockdrv_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/disk-nvme" SKIP_BUILD=1 DISK=nvme '
        "bash projects/harland/tools/test_blockdrv_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/disk-ahci" SKIP_BUILD=1 DISK=ahci '
        "bash projects/harland/tools/test_blockdrv_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_goliathd_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_exchange_handover_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/netd-swap" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_netd_swap_live_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/netd-crash" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_netd_crash_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_login_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_user_services_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/ssh/tools/test_ssh_shell_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_fbcon_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/laptop-stick" SKIP_BUILD=1 '
        "SKIP_IMAGE_BUILD=1 bash projects/harland/tools/test_laptop_klog_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_splash_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        'PRISM_STAGES=session bash projects/indium/tools/test_prism_boot.sh',
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        'PRISM_STAGES=serial bash projects/indium/tools/test_prism_boot.sh',
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        'PRISM_STAGES="ps2 split resize apps" bash projects/indium/tools/test_prism_boot.sh',
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        'PRISM_STAGES="vga elevate update rzinstall a11y doom prismd" bash projects/indium/tools/test_prism_boot.sh',
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/prismd" SKIP_BUILD=1 '
        "bash projects/harland/tools/boot_suite.sh prismd",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        'PRISM_STAGES="home vkcube panda trust channel" bash projects/indium/tools/test_prism_boot.sh',
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        'PRISM_STAGES="home-rebuild home-move dash idle" bash projects/indium/tools/test_prism_boot.sh',
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        'PRISM_STAGES="steven build" bash projects/indium/tools/test_prism_boot.sh',
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        'PRISM_STAGES=develop bash projects/indium/tools/test_prism_boot.sh',
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/indium/tools/test_prism_ping_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_irq_dest_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_usb_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_pointer_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_usb_boot.sh keyboard",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_usb_boot.sh keyboard-msi",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs" SKIP_BUILD=1 '
        "bash projects/harland/tools/test_usb_boot.sh keyboard-poll",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/buddhafinger" SKIP_BUILD=1 '
        "bash projects/buddhafinger/tools/test_harland_console.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/selfbuild" REQUIRE_KVM=1 SKIP_BUILD=1 '
        "bash projects/harland/tools/test_selfbuild_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/selfbuild-netd-release" REQUIRE_KVM=1 '
        'SKIP_BUILD=1 bash projects/harland/tools/test_selfbuild_boot.sh netd-release',
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/scaling" REQUIRE_KVM=1 SKIP_BUILD=1 '
        "bash projects/harland/tools/test_scaling_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/rz-test-native" REQUIRE_KVM=1 '
        'SKIP_BUILD=1 bash projects/harland/tools/test_rz_test_boot.sh --set',
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/package-bytes" REQUIRE_KVM=1 '
        "SKIP_BUILD=1 bash projects/harland/tools/test_package_bytes_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/netd-restart" REQUIRE_KVM=1 SKIP_BUILD=1 '
        "bash projects/harland/tools/test_netd_restart_boot.sh",
        'KEEP_WORK="$PWD/projects/harland/build/boot-logs/netd-edit-swap" REQUIRE_KVM=1 SKIP_BUILD=1 '
        "bash projects/harland/tools/test_netd_edit_swap_boot.sh",
    ]


def test_the_ritz0_suite_loads_no_stray_plugins():
    """AGAST #2793: ci-local runs main.yml in the caller's venv.  Its plugins
    (django, anyio, ddtrace, ...) cost each of ~31k ritz0 tests ~2 ms and
    capped the xdist controller near 300 tests/s, so the step names the one
    plugin it uses and loads no other."""
    [step] = [s for s in ci_local.load_steps() if s.name == "ritz0 unit tests"]
    words = step.run.split()
    assert "--disable-plugin-autoload" in words
    assert words[words.index("--disable-plugin-autoload") + 1:][:2] == ["-p", "xdist"]


# --------------------------------------------------------------------------
# Likely failures first: the ritz0 unit tests step starts ~6 minutes into
# the gate, so a failure there would show late.  ci_local runs the files
# tools/likely_tests.py picks (with the ritz1 build they need) before the
# first step, --maxfail=1, and the full step --ignore's them: a likely
# failure shows in minutes, and a green gate runs every test once.
# --------------------------------------------------------------------------

LIKELY_WF = """\
jobs:
  build-all:
    steps:
      - name: Early
        run: echo early >> {log}
  bootstrap:
    steps:
      - name: Build ritz1_bootstrap + ritz1
        run: echo build >> {log}
      - name: ritz0 unit tests
        if: github.ref_type == 'tag'
        run: |
          set -o pipefail
          echo "pytest ADDOPTS=[$PYTEST_ADDOPTS] PARTIAL=[${{RITZ_TEST_BUDGET_PARTIAL:-}}] INCLUDE=[${{RITZ_COST_REPORT_INCLUDE:-}}]" >> {log}
          echo "{{\\"run\\": \\"$RITZ_TEST_BUDGET_PARTIAL\\"}}" > pytest-cost.json
          : stands in for pytest --cost-report=pytest-cost.json
          if [ -z "${{RITZ_TEST_BUDGET_PARTIAL:-}}" ] && [ -e {full} ]; then cp {full} pytest-cost.json; fi
          if [ -n "${{RITZ_TEST_BUDGET_PARTIAL:-}}" ] && [ -e {fail} ]; then exit 1; fi
        working-directory: r0
      - name: Late
        run: echo late >> {log}
"""


@pytest.fixture
def likely(tmp_path, monkeypatch):
    """A gate-shaped workflow; every step appends a line to `log`."""
    log, fail = tmp_path / "log", tmp_path / "fail-prepass"
    full = tmp_path / "full-step-cost.json"  # the full step's report, if any
    (tmp_path / "r0").mkdir()
    wf = tmp_path / "main.yml"
    wf.write_text(LIKELY_WF.format(log=log, fail=fail, full=full))
    history = tmp_path / "cost-history.json"
    monkeypatch.setenv("RITZ_TEST_COST_HISTORY", str(history))
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    monkeypatch.setattr(ci_local, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(ci_local.likely_tests, "select",
                        lambda root: ["test_a.py", "emitter/test_b.py"])
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)

    class Run:
        def __init__(self):
            self.fail = fail
            self.full = full
            self.history = history

        def lines(self):
            return log.read_text().splitlines() if log.exists() else []

    return Run()


GATE = ["--fail-fast", "--tier", "release", "--job", "build-all", "--job", "bootstrap"]
# the train gate (the default tier) skips the release-only full
# ritz0 step and runs its likely-first pre-pass alone.
TRAIN_GATE = ["--fail-fast", "--job", "build-all", "--job", "bootstrap"]


@pytest.mark.integration
def test_likely_files_run_first_with_their_build_then_the_rest(likely, capsys):
    assert ci_local.main(GATE) == 0
    first_pytest, rest = [ln for ln in likely.lines() if ln.startswith("pytest")]
    assert [ln.split()[0] for ln in likely.lines()] == [
        "build", "pytest", "early", "pytest", "late"], likely.lines()
    # The pre-pass: only the likely files, stopping at the first failure; its
    # budget check judges files, not the suite.
    # the files go in as --only-file, never as file arguments:
    # pytest re-walks the whole directory once per file argument.
    assert ("ADDOPTS=[--maxfail=1 --only-file=test_a.py "
            "--only-file=emitter/test_b.py]") in first_pytest
    assert "PARTIAL=[1]" in first_pytest and "INCLUDE=[]" in first_pytest
    # The full step: everything else, with the pre-pass's cost folded in.
    assert "ADDOPTS=[--ignore=test_a.py --ignore=emitter/test_b.py]" in rest
    assert "PARTIAL=[]" in rest and "INCLUDE=[/" in rest
    out = capsys.readouterr().out
    assert "[ritz0 unit tests (likely failures first)] START" in out
    assert "likely failures first: 2 file(s)" in out


@pytest.mark.integration
def test_the_full_step_folds_in_the_pre_pass_cost_report(likely, monkeypatch):
    seen = {}
    real = ci_local.run_step

    def spy(step, dry_run=False):
        inc = step.env.get("RITZ_COST_REPORT_INCLUDE")
        if inc:
            seen["include"] = Path(inc).read_text()
        return real(step, dry_run=dry_run)

    monkeypatch.setattr(ci_local, "run_step", spy)
    assert ci_local.main(GATE) == 0
    # The pre-pass wrote {"run": "1"}; the full step reads that, not its own.
    assert '"run": "1"' in seen["include"]


@pytest.mark.integration
def test_a_pre_pass_failure_stops_a_fail_fast_gate(likely, capsys):
    likely.fail.touch()
    assert ci_local.main(GATE) == 1
    assert [ln.split()[0] for ln in likely.lines()] == ["build", "pytest"]
    out = capsys.readouterr().out
    assert "ritz0 unit tests (likely failures first) (exit 1)" in out
    not_run = out[out.index("not run"):]
    for name in ("Early", "] ritz0 unit tests\n", "Late"):
        assert name in not_run, not_run


@pytest.mark.integration
def test_without_fail_fast_the_rest_still_runs_without_the_likely_files(likely):
    likely.fail.touch()
    assert ci_local.main(GATE[1:]) == 1
    assert [ln.split()[0] for ln in likely.lines()] == [
        "build", "pytest", "early", "pytest", "late"]
    assert "--ignore=test_a.py" in likely.lines()[3]


@pytest.mark.integration
def test_callers_pytest_addopts_are_kept(likely, monkeypatch):
    monkeypatch.setenv("PYTEST_ADDOPTS", "-x")
    assert ci_local.main(GATE) == 0
    first, rest = [ln for ln in likely.lines() if ln.startswith("pytest")]
    assert "ADDOPTS=[-x --maxfail=1 --only-file=test_a.py" in first
    assert "ADDOPTS=[-x --ignore=test_a.py" in rest


@pytest.mark.integration
def test_no_pre_pass(likely, monkeypatch, capsys, tmp_path):
    # Table rows, not a matrix (the tools/ suite's test cap).
    for why, argv, select in [
            ("nothing selected", GATE, []),
            ("opted out", GATE + ["--no-likely-first"], ["test_a.py"]),
            ("pytest step skipped", GATE + ["--skip", "ritz0 unit tests"], ["test_a.py"]),
            ("pytest job not selected", ["--fail-fast", "--job", "build-all"],
             ["test_a.py"])]:
        (tmp_path / "log").unlink(missing_ok=True)
        monkeypatch.setattr(ci_local.likely_tests, "select", lambda root: select)
        assert ci_local.main(argv) == 0, why
        out = capsys.readouterr().out
        assert "likely failures first)] START" not in out, why
        for ln in likely.lines():
            assert "--ignore" not in ln and "--maxfail" not in ln, why
        assert len([ln for ln in likely.lines() if ln == "build"]) <= 1, why


@pytest.mark.integration
def test_a_failed_build_stops_a_fail_fast_gate_before_the_pre_pass(likely, tmp_path):
    wf = tmp_path / "main.yml"
    wf.write_text(wf.read_text().replace("run: echo build >> ", "run: exit 5; echo "))
    assert ci_local.main(GATE) == 1
    assert likely.lines() == []


def test_real_workflow_has_the_steps_the_pre_pass_runs():
    names = {s.name for s in ci_local.load_steps() if s.job in ci_local.BOOTSTRAP_JOBS}
    assert ci_local.PYTEST_STEP in names
    assert ci_local.PYTEST_PREREQ in names
    step = next(s for s in ci_local.load_steps() if s.name == ci_local.PYTEST_STEP)
    # The cost report the full step folds the pre-pass's into.
    assert ci_local.cost_report_path(step) == "pytest-cost.json"
    # And the pre-pass's report must reach check_test_budget as partial: the
    # step runs the check itself, so it inherits the env ci_local sets.
    assert "check_test_budget.py" in step.run


@pytest.mark.integration
def test_a_stale_cost_report_is_not_folded_in(likely, tmp_path, monkeypatch):
    """A pre-pass that dies before writing its report must not hand the full
    step an earlier run's report left in the tree."""
    (tmp_path / "r0" / "pytest-cost.json").write_text('{"stale": 1}')
    seen = []
    real = ci_local.run_step

    def spy(step, dry_run=False):
        if step.name.endswith(ci_local.PREPASS_SUFFIX):
            return 0  # ran nothing, wrote nothing
        seen.append(step.env.get("RITZ_COST_REPORT_INCLUDE"))
        return real(step, dry_run=dry_run)

    monkeypatch.setattr(ci_local, "run_step", spy)
    assert ci_local.main(GATE) == 0
    assert set(seen) == {None}


# a pre-pass whose costly files come last ends on a tail of
# their slow tests while the other workers idle.  The gate keeps the full
# step's cost report on the host, and the next gate's pre-pass hands out its
# files costliest first.

def _report(files: dict[str, float]) -> str:
    return json.dumps({"wall_s": 1.0, "cpu_s": sum(files.values()), "files": {
        f: {"tests": 1, "cpu_s": c, "wall_s": c} for f, c in files.items()}})


def _prepass_addopts(likely) -> str:
    return next(ln for ln in likely.lines() if ln.startswith("pytest"))


@pytest.mark.integration
def test_the_pre_pass_hands_out_the_costliest_files_first(likely, capsys):
    likely.history.write_text(_report({"test_a.py": 1.0, "emitter/test_b.py": 9.0}))
    assert ci_local.main(GATE) == 0
    assert ("ADDOPTS=[--maxfail=1 --only-file=emitter/test_b.py "
            "--only-file=test_a.py]") in _prepass_addopts(likely)
    assert "costliest first (2 of 2 file(s) costed by" in capsys.readouterr().out


@pytest.mark.integration
def test_without_a_usable_cost_history_the_order_is_the_selections(likely):
    log = likely.history.parent / "log"
    for history in (None, "{not json", '{"files": []}'):
        likely.history.unlink(missing_ok=True)
        log.unlink(missing_ok=True)
        if history is not None:
            likely.history.write_text(history)
        assert ci_local.main(GATE) == 0
        assert ("ADDOPTS=[--maxfail=1 --only-file=test_a.py "
                "--only-file=emitter/test_b.py]") in _prepass_addopts(likely), history


@pytest.mark.integration
def test_a_gate_keeps_the_full_steps_cost_report_for_the_next(likely):
    likely.full.write_text(_report({"test_a.py": 2.0, "test_c.py": 5.0}))
    assert ci_local.main(GATE) == 0
    assert json.loads(likely.history.read_text()) == json.loads(likely.full.read_text())


@pytest.mark.integration
def test_a_full_step_without_a_fresh_report_keeps_the_last_history(
        likely, tmp_path, monkeypatch):
    """A report not in cost_meter's shape, and one left in the tree by an
    earlier run, both leave the host's last good history alone."""
    likely.history.write_text(_report({"test_a.py": 3.0}))
    before = likely.history.read_text()
    assert ci_local.main(GATE) == 0  # the fake's {"run": ""}: not a report
    assert likely.history.read_text() == before

    stale = tmp_path / "r0" / "pytest-cost.json"
    real = ci_local.run_step

    def full_step_writes_nothing(step, dry_run=False):
        if step.name == ci_local.PYTEST_STEP:
            return 0
        rc = real(step, dry_run=dry_run)
        stale.write_text(_report({"stale.py": 1.0}))  # left before the full step
        return rc

    monkeypatch.setattr(ci_local, "run_step", full_step_writes_nothing)
    assert ci_local.main(GATE) == 0
    assert likely.history.read_text() == before


# --------------------------------------------------------------------------
# tiers.  The train gate (default) skips the release-only steps
# -- the full ritz0 unit suite and the seed checks -- and runs the ritz0
# unit suite's likely-first pre-pass alone.  `--tier release` runs every step.
# --------------------------------------------------------------------------

RELEASE_SEED_STEP = "Bootstrap from the tree's release seed (no ritz0)"


def test_release_only_steps_are_the_seed_checks_and_unit_suite():
    """The release tier is the train gate plus the ritz0-os job and exactly four steps: every lx
    stage on SVM under TCG (AGAST #6643; the train gate boots them on VMX and
    SVM's runners in a smaller step), ritz0's full suite (AGAST #5061), the
    ritz0/key seed cross-check (AGAST #5073) and the release-seeded bootstrap
    (AGAST #5074).  The Tier-1 boot of the gate's one image runs in every
    tier (AGAST #6107)."""
    release_only = [s for s in ci_local.load_steps() if ci_local.is_release_only(s)]
    assert [s.name for s in release_only] == [
        "Boot harland and run Alpine's apk, curl, wget, git and nc -l under lx on SVM (every stage)",
        "Cross-check the ritz0-seeded and key-seeded bootstraps",
        RELEASE_SEED_STEP,
        ci_local.PYTEST_STEP,
        # The ritz0-os job, the OS built a second time.
        "Install test tools (QEMU, OVMF, GRUB-EFI for the ritz0-built boot)",
        *ci_local.RITZ0_OS_STEPS,
    ]


def test_release_only_steps_declare_the_marker_in_their_if_condition():
    """ci_local reads the tier from main.yml's `if:`, never a restated name."""
    for s in ci_local.load_steps():
        if ci_local.is_release_only(s):
            assert ci_local.RELEASE_MARKER in s.if_, (s.name, s.if_)
    # And no step carries the marker without being flagged release-only.
    flagged = [s.name for s in ci_local.load_steps()
               if ci_local.RELEASE_MARKER in s.if_]
    assert sorted(flagged) == sorted(
        s.name for s in ci_local.load_steps() if ci_local.is_release_only(s))


def test_list_marks_release_only_steps(capsys):
    assert ci_local.main(["--list"]) == 0
    out = capsys.readouterr().out
    boot = "Boot harland under OVMF (native ESP + KVM, init Tier-1 suite)"
    cross = "Cross-check the ritz0-seeded and key-seeded bootstraps"
    assert f"{boot}  (release)" not in out
    assert f"{cross}  (release)" in out
    assert f"{ci_local.PYTEST_STEP}  (release)" in out
    assert f"{RELEASE_SEED_STEP}  (release)" in out
    # The four release-only steps above (the lx boot's tag names its cost
    # too) and the ritz0-os job's four are the only steps
    # tagged release.
    tagged = [line for line in out.splitlines()
              if re.search(r"  \((?:.*, )?release(?:, .*)?\)$", line)]
    for name in ci_local.RITZ0_OS_STEPS:
        assert any(name in line for line in tagged), name
    assert len(tagged) == 4 + 4, tagged


@pytest.mark.integration
def test_train_tier_runs_only_the_pre_pass_not_the_full_suite(likely, capsys):
    assert ci_local.main(TRAIN_GATE) == 0
    assert [ln.split()[0] for ln in likely.lines()] == [
        "build", "pytest", "early", "late"], likely.lines()
    pytest_lines = [ln for ln in likely.lines() if ln.startswith("pytest")]
    assert len(pytest_lines) == 1, likely.lines()
    assert "--only-file=test_a.py" in pytest_lines[0]
    assert "--ignore=" not in pytest_lines[0]
    out = capsys.readouterr().out
    assert "skipped (train tier; --tier release to include):" in out
    assert "[bootstrap] ritz0 unit tests" in out


@pytest.mark.integration
def test_train_tier_with_no_likely_files_runs_no_ritz0_suite(likely, monkeypatch, capsys):
    monkeypatch.setattr(ci_local.likely_tests, "select", lambda root: [])
    assert ci_local.main(TRAIN_GATE) == 0
    assert [ln.split()[0] for ln in likely.lines()] == [
        "early", "build", "late"], likely.lines()
    assert "skipped (train tier; --tier release to include):" in capsys.readouterr().out


@pytest.mark.integration
def test_release_tier_runs_the_full_suite_after_the_pre_pass(likely):
    assert ci_local.main(GATE) == 0
    pytest_lines = [ln for ln in likely.lines() if ln.startswith("pytest")]
    assert len(pytest_lines) == 2, likely.lines()
    assert "--ignore=test_a.py" in pytest_lines[1]


@pytest.mark.integration
def test_a_release_only_step_is_skipped_in_train_and_run_in_release(tmp_path, monkeypatch, capsys):
    """A synthetic workflow with one release-only step: the tier switch is the
    whole difference between the two runs."""
    wf = tmp_path / "main.yml"
    wf.write_text("""\
jobs:
  alpha:
    steps:
      - name: Train step
        run: echo train >> log
      - name: Release step
        if: github.ref_type == 'tag'
        run: echo release >> log
""")
    log = tmp_path / "log"
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    monkeypatch.setattr(ci_local, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(ci_local, "DEFAULT_JOBS", ("alpha",))
    assert ci_local.main(["--job", "alpha"]) == 0
    assert log.read_text().split() == ["train"]
    out = capsys.readouterr().out
    assert "[alpha] Release step" in out
    assert ci_local.main(["--job", "alpha", "--tier", "release"]) == 0
    assert log.read_text().split() == ["train", "train", "release"]


# --------------------------------------------------------------------------
# The spec tier.  A room's fast gate: the train tier minus the
# regression-only steps, which main.yml marks in their `if:` with
# SPEC_MARKER, and `rz test --all --tier spec` for the package sweep.
# --------------------------------------------------------------------------

# Every step a spec-tier gate runs, setup steps aside: the specs' happy-day
# cases (smoke, ritz1's bootstrap and fixed point, doc examples, example
# suites, the bootstrap matrix, ritz1's unit suites, ritzlib, each package's
# spec-listed tests, one OS image and its Tier-1 boot, the smoke stack and
# the tools/ suite with its ratchets).  A new step joins the spec tier unless
# it is marked, so this list is the review point for that choice.
SPEC_TIER_STEPS = [
    ("build-all", "Seed the toolchain job's build"),
    ("build-all", "Build workspace"),
    ("build-all", "Smoke stack (start every server and CLI, real requests)"),
    ("build-all", "Build ritz1 for Harland (the initramfs's /bin/ritz1)"),
    ("build-all", "Build the OS image"),
    ("build-all", "TCP snapshot budget, with nothing beside it"),
    ("build-all", "Boot harland under OVMF (native ESP + KVM, init Tier-1 suite)"),
    ("build-all", "Boot harland under OVMF (GRUB-EFI, its reboot + Goliath 1 conversion, init Tier-1 suite)"),
    ("test-all", "Seed the toolchain job's build"),
    ("test-all", "Test workspace"),
    ("rz-parity", "Seed the toolchain job's build"),
    ("tools-tests", "tools/ unit tests"),
    ("toolchain", "Smoke"),
    ("toolchain", "Python dependencies match requirements.lock"),
    ("toolchain", "The compiler gate (does this push move the compiler closure?)"),
    ("toolchain", "The toolchain key"),
    ("toolchain", "Build ritz1_bootstrap + ritz1"),
    ("toolchain", "Fixed point (ritz1 rebuilds itself byte for byte)"),
    ("toolchain", "Build the native rz (rz, rz.harland)"),
    ("toolchain", "Hand the toolchain build to the jobs that need it"),
    ("compiler-suites", "Seed the toolchain job's build"),
    ("compiler-suites", "Documentation examples compile"),
    ("compiler-suites", "Manifest spec matches schema"),
    ("compiler-suites", "Example [[test]] suites"),
    ("compiler-suites", "ritz1 unit suites"),
    ("compiler-suites", "Documentation examples compile (ritz1_bootstrap + ritz1)"),
    ("compiler-suites", "Bootstrap chain + regression matrix"),
    ("selfhosted-build", "Seed the toolchain job's build"),
    ("selfhosted-build", "ritzlib tests (ritz1_bootstrap + ritz1)"),
    ("ritz0-os", "Seed the toolchain job's build"),
]


def _assert_main_yml_declares_the_spec_tier(capsys) -> None:
    """The spec tier is read from main.yml's `if:`, as the release tier is,
    and the marker is a GitHub expression too: a `tier: spec` dispatch skips
    the same steps.  Each tier runs every step of the one below it."""
    steps = ci_local.load_steps()
    gate = [(s.job, s.name) for s in steps
            if s.job in ci_local.GATE_JOBS and not s.is_setup
            and not ci_local.tier_skips(s, "spec")]
    assert gate == SPEC_TIER_STEPS
    marked = [s for s in steps if ci_local.SPEC_MARKER in s.if_]
    assert [s.name for s in marked] == [
        s.name for s in steps if ci_local.is_regression_only(s)]
    # A release-only step is out of the spec tier already; marking it too
    # would make its `if:` say two things.
    assert not any(ci_local.is_release_only(s) for s in marked)
    wf = yaml.safe_load(ci_local.WORKFLOW.read_text())
    on = wf.get("on", wf.get(True))
    assert on["workflow_dispatch"]["inputs"]["tier"]["options"] == list(ci_local.TIERS)
    spec, release = ci_local.SPEC_MARKER, ci_local.RELEASE_MARKER

    def row(cond: str, tier: str, skipped: bool) -> None:
        assert ci_local.tier_skips(step_if(cond), tier) is skipped

    assert_rows(row, [
        ("unmarked in spec", ("", "spec", False)),
        ("regression in spec", (spec, "spec", True)),
        ("regression in train", (spec, "train", False)),
        ("regression in release", (spec, "release", False)),
        ("release in spec", (release, "spec", True)),
        ("release in train", (release, "train", True)),
        ("release in release", (release, "release", False)),
    ])
    assert ci_local.main(["--list"]) == 0
    out = capsys.readouterr().out
    assert "E2E valet command line  (regression)" in out
    assert "Build workspace  (regression)" not in out


def step_if(cond: str) -> ci_local.Step:
    return ci_local.Step(job="j", name="n", run="true", workdir=".", if_=cond)


def spec_workflow() -> str:
    return f"""\
jobs:
  alpha:
    steps:
      - name: Spec step
        env:
          {ci_local.TIER_ENV}: ${{{{ github.event.inputs.tier || 'train' }}}}
        run: echo "spec:${ci_local.TIER_ENV}" >> log
      - name: Regression step
        if: ${{{{ {ci_local.SPEC_MARKER} }}}}
        run: echo regression >> log
"""


@pytest.mark.integration
def test_spec_tier_skips_the_regression_steps_and_tests_the_spec_lists(
        tmp_path, monkeypatch, capsys):
    _assert_main_yml_declares_the_spec_tier(capsys)
    wf = tmp_path / "main.yml"
    wf.write_text(spec_workflow())
    log = tmp_path / "log"
    # Test workspace's own command, with a stub `./rz` that records its argv:
    # the spec tier asks rz for each package's spec-listed tests.
    sweep = next(s for s in ci_local.load_steps()
                 if s.job == "test-all" and s.name == "Test workspace")
    rz = tmp_path / "rz"
    rz.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > argv\n')
    rz.chmod(0o755)
    # The packages the diff touched run in full: the spec tier passes them as
    # --full.  With no list (no --diff-base, or a bare CI dispatch) the sweep
    # cannot tell what changed, so every package runs in full.
    full = ci_local.SPEC_FULL_ENV
    for tier, touched, expect in (
            ("spec", "rz,harland/netstack", ["--tier", "spec", "--full", "rz,harland/netstack"]),
            ("spec", "", ["--tier", "spec", "--full", ""]),
            ("spec", None, []),
            ("train", "rz", []),
            ("release", None, [])):
        env = {**os.environ, **sweep.env, ci_local.TIER_ENV: tier, "RZ_GATE_JOBS": "3"}
        env.pop(full, None)
        env.pop(ci_local.JOBS_FILE_ENV, None)
        # A narrowed gate sets RZ_GATE_PACKAGES for every step it runs, this
        # pytest included; inherited, it adds `--only` to the sweep's argv.
        env.pop(ci_local.PACKAGES_ENV, None)
        if touched is not None:
            env[full] = touched
        subprocess.run(["bash", "-e", "-o", "pipefail", "-c", sweep.run],
                       cwd=tmp_path, env=env, check=True)
        argv = (tmp_path / "argv").read_text().split("\n")[:-1]
        assert argv == ["test", "--all", "--compiler", "ritz1", *expect, "-j", "3"], (tier, touched)
    # Under --parallel the sweep follows its job's share as it changes.
    env[ci_local.JOBS_FILE_ENV] = str(tmp_path / "share")
    subprocess.run(["bash", "-e", "-o", "pipefail", "-c", sweep.run],
                   cwd=tmp_path, env=env, check=True)
    argv = (tmp_path / "argv").read_text().split("\n")[:-1]
    assert argv[-4:] == ["-j", "3", "--jobs-file", str(tmp_path / "share")], argv
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    monkeypatch.setattr(ci_local, "REPO_ROOT", tmp_path)
    assert ci_local.main(["--job", "alpha", "--tier", "spec"]) == 0
    # Each step sees the tier it runs in, not the workflow's expression.
    assert log.read_text().split() == ["spec:spec"]
    out = capsys.readouterr().out
    assert "skipped (spec tier; --tier train to include):" in out
    assert "[alpha] Regression step" in out
    assert ci_local.main(["--job", "alpha"]) == 0
    assert log.read_text().split() == ["spec:spec", "spec:train", "regression"]


def _package_repo(tmp_path: Path) -> tuple[Path, str]:
    """A repo with packages a, a/sub (nested) and b, committed as the base."""
    repo = tmp_path / "repo"
    for d in ("projects/a/src", "projects/a/sub/src", "projects/b", "projects/loose", "tools"):
        (repo / d).mkdir(parents=True)
    for pkg in ("a", "a/sub", "b"):
        (repo / "projects" / pkg / "ritz.toml").write_text("[package]\n")
    for f in ("projects/a/src/x.ritz", "projects/a/sub/src/y.ritz",
              "projects/b/README.md", "projects/loose/z.ritz", "tools/t.py"):
        (repo / f).write_text("base\n")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base")
    return repo, _git(repo, "rev-parse", "HEAD")


@pytest.mark.integration
def test_spec_tier_hands_every_package_holding_a_change_to_every_step(
        tmp_path, monkeypatch, capsys):
    repo, base = _package_repo(tmp_path)
    (repo / "projects/a/src/x.ritz").write_text("changed\n")
    wf = tmp_path / "main.yml"
    wf.write_text(f"""\
jobs:
  alpha:
    steps:
      - name: Spec step
        run: echo "full:${{{ci_local.SPEC_FULL_ENV}-unset}}" >> {tmp_path}/log
""")
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    monkeypatch.setattr(ci_local, "REPO_ROOT", repo)
    monkeypatch.delenv(ci_local.SPEC_FULL_ENV, raising=False)
    assert ci_local.main(["--job", "alpha", "--tier", "spec", "--diff-base", base]) == 0
    assert "SPEC FULL: a" in capsys.readouterr().out.splitlines()
    # No base, no list: the sweep runs every package in full.  The train
    # tier runs everything in full whatever the base.
    assert ci_local.main(["--job", "alpha", "--tier", "spec"]) == 0
    assert "SPEC FULL: (no --diff-base: every package in full)" in capsys.readouterr().out
    assert ci_local.main(["--job", "alpha", "--diff-base", base]) == 0
    assert "SPEC FULL" not in capsys.readouterr().out
    assert (tmp_path / "log").read_text().split() == ["full:a", "full:unset", "full:unset"]
    # touched_packages, case by case: no change names nothing.
    (repo / "projects/a/src/x.ritz").write_text("base\n")
    assert ci_local.touched_packages(repo, base) == []
    (repo / "projects/a/sub/src/y.ritz").write_text("changed\n")
    (repo / "projects/b/README.md").unlink()
    (repo / "projects/loose/z.ritz").write_text("changed\n")
    (repo / "tools/t.py").write_text("changed\n")
    # a/sub and the package around it; b for a deletion; no package for a
    # file outside every package.
    assert ci_local.touched_packages(repo, base) == ["a", "a/sub", "b"]
    (repo / "projects/a/sub/src/y.ritz").write_text("base\n")
    assert ci_local.touched_packages(repo, base) == ["b"]
    # An untracked file is a change too; it names a alone, not the package
    # nested in it.
    (repo / "projects/a/src/new.ritz").write_text("untracked\n")
    assert ci_local.touched_packages(repo, base) == ["a", "b"]
    # A package deleted whole is still named: its ritz.toml is in the base.
    for f in ("ritz.toml", "README.md"):
        (repo / "projects/b" / f).unlink(missing_ok=True)
    (repo / "projects/b").rmdir()
    assert ci_local.touched_packages(repo, base) == ["a", "b"]


# --------------------------------------------------------------------------
# A gate that knows its base skips "ritz0 unit
# tests" when tools/ritz0_scope.py finds no change that can reach it.  Never
# silently: the SKIPPED line names the inputs and the base.  No --diff-base
# (CI on main) runs everything, and the decision itself is ritz0_scope's
# (tools/test_ritz0_scope.py); these pin how ci_local acts on it.
# --------------------------------------------------------------------------


@pytest.fixture
def scope(likely, monkeypatch):
    """The likely-first gate workflow, with ritz0_scope's verdict stubbed."""
    calls = []

    def set_verdict(skip: bool):
        def fake(repo, base, step=ci_local.ritz0_scope.RITZ0):
            calls.append(base)
            name = step.name
            head = (f"SKIPPED {name}: no change under X (base {base[:7]})"
                    if skip else f"running {name}: Y may reach it (base {base[:7]})")
            return ci_local.ritz0_scope.Decision(skip, [head, "  detail"])
        monkeypatch.setattr(ci_local.ritz0_scope, "decide", fake)

    likely.set_verdict = set_verdict
    likely.calls = calls
    return likely


BASE = "abcdef1234567890abcdef1234567890abcdef12"


@pytest.mark.integration
def test_a_scoped_skip_runs_neither_the_step_nor_its_pre_pass(scope, capsys):
    scope.set_verdict(True)
    assert ci_local.main(GATE + ["--diff-base", BASE]) == 0
    assert scope.calls == [BASE]
    # The ritz1 build still runs: later steps need it.
    assert [ln.split()[0] for ln in scope.lines()] == ["early", "build", "late"]
    out = capsys.readouterr().out
    assert "SKIPPED ritz0 unit tests: no change under X (base abcdef1)" in out
    assert "  detail" in out
    assert "likely failures first)] START" not in out
    summary = out[out.index("step timings:"):]
    assert "skipped (no change since --diff-base can reach it" in summary
    assert "[bootstrap] ritz0 unit tests" in summary


@pytest.mark.integration
def test_a_scoped_run_runs_the_step_and_says_why(scope, capsys):
    scope.set_verdict(False)
    assert ci_local.main(GATE + ["--diff-base", BASE]) == 0
    assert [ln.split()[0] for ln in scope.lines()] == [
        "build", "pytest", "early", "pytest", "late"]
    out = capsys.readouterr().out
    assert "running ritz0 unit tests: Y may reach it (base abcdef1)" in out


@pytest.mark.integration
def test_without_a_diff_base_nothing_is_scoped(scope, capsys):
    scope.set_verdict(True)
    assert ci_local.main(GATE) == 0
    assert scope.calls == []
    assert [ln.split()[0] for ln in scope.lines()] == [
        "build", "pytest", "early", "pytest", "late"]
    assert "SKIPPED ritz0 unit tests" not in capsys.readouterr().out


@pytest.mark.integration
def test_no_scope_check_when_the_step_would_not_run(scope):
    scope.set_verdict(True)
    for argv in (GATE + ["--skip", "ritz0 unit tests"],
                 ["--fail-fast", "--job", "build-all"]):
        assert ci_local.main(argv + ["--diff-base", BASE]) == 0
        assert scope.calls == [], argv


@pytest.mark.integration
def test_a_real_scope_decision_on_a_real_repo(likely, tmp_path, capsys):
    """End to end through git: a docs-only change skips; a ritz0 change runs."""
    import subprocess

    def git(*a):
        return subprocess.run(["git", "-C", str(tmp_path), *a], check=True,
                              capture_output=True, text=True).stdout.strip()

    git("init", "-q")
    git("config", "user.email", "t@t")
    git("config", "user.name", "t")
    (tmp_path / "projects/ritz/ritz0").mkdir(parents=True)
    (tmp_path / "projects/ritz/ritz0/parser.py").write_text("x = 1\n")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/guide.md").write_text("# a\n")
    (tmp_path / ".gitignore").write_text("log\nfail-prepass\nmain.yml\nr0/\n")
    git("add", "-A")
    git("commit", "-qm", "base")
    base = git("rev-parse", "HEAD")
    (tmp_path / "docs/guide.md").write_text("# b\n")
    git("commit", "-qam", "docs")
    assert ci_local.main(GATE + ["--diff-base", base]) == 0
    assert "pytest" not in [ln.split()[0] for ln in likely.lines()]
    assert "SKIPPED ritz0 unit tests: no change under " in capsys.readouterr().out
    (tmp_path / "log").unlink()
    (tmp_path / "projects/ritz/ritz0/parser.py").write_text("x = 2\n")
    git("commit", "-qam", "ritz0")
    assert ci_local.main(GATE + ["--diff-base", base]) == 0
    assert "pytest" in [ln.split()[0] for ln in likely.lines()]
    assert "projects/ritz/ritz0/parser.py (M) may reach it" in capsys.readouterr().out


def test_gate_runner_passes_its_base():
    """run-gate.sh hands ci_local the base: RZ_GATE_BASE (a train's BASE),
    else the room's merge-base with origin/main.  train.sh passes its BASE on
    each of its gates: train 1's, and a speculative train's on a remote host
    or on this one (AGAST #4031)."""
    root = ci_local.REPO_ROOT / ".claude/skills/rz-iterate"
    gate, train = root / "run-gate.sh", root / "train.sh"
    if not gate.is_file() or not train.is_file():
        pytest.skip("run-gate.sh is not part of this checkout")
    text = gate.read_text()
    cmd_line = _gate_ci_args(text)
    assert "--diff-base $BASE" in cmd_line, cmd_line
    assert "merge-base origin/main" in text
    assert "RZ_GATE_BASE" in text
    calls = [ln for ln in train.read_text().splitlines()
             if "RZ_GATE_TRAIN=1" in ln and not ln.lstrip().startswith("#")]
    assert len(calls) == 3, calls
    for ln in calls:
        assert "RZ_GATE_BASE=" in ln, ln


# --------------------------------------------------------------------------
# the two regression steps are scoped the same way, each by its
# own measured read set (tools/ritz0_scope.py HARNESS, REGRESSION).
# --------------------------------------------------------------------------

SCOPED_WF = """\
jobs:
  bootstrap:
    steps:
      - name: Regression harness self-tests
        run: echo harness >> {log}
      - name: Build ritz1_bootstrap + ritz1
        run: echo build >> {log}
      - name: Differential corpus regression (ritz0 vs ritz1_bootstrap vs self-hosted)
        run: echo regression >> {log}
"""


@pytest.fixture
def scoped(tmp_path, monkeypatch):
    log = tmp_path / "log"
    wf = tmp_path / "main.yml"
    wf.write_text(SCOPED_WF.format(log=log))
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    verdicts: dict[str, bool] = {}
    asked: list[str] = []

    def fake(repo, base, step=ci_local.ritz0_scope.RITZ0):
        asked.append(step.name)
        skip = verdicts.get(step.name, False)
        head = (f"SKIPPED {step.name}: no change under X (base {base[:7]})" if skip
                else f"running {step.name}: Y may reach it (base {base[:7]})")
        return ci_local.ritz0_scope.Decision(skip, [head])

    monkeypatch.setattr(ci_local.ritz0_scope, "decide", fake)
    return verdicts, asked, (lambda: log.read_text().split() if log.exists() else [])


@pytest.mark.integration
def test_each_regression_step_is_scoped_by_its_own_verdict(scoped, capsys):
    verdicts, asked, ran = scoped
    verdicts["Regression harness self-tests"] = True
    assert ci_local.main(["--job", "bootstrap", "--diff-base", BASE]) == 0
    assert sorted(asked) == sorted([ci_local.ritz0_scope.HARNESS.name,
                                    ci_local.ritz0_scope.REGRESSION.name])
    assert ran() == ["build", "regression"]
    out = capsys.readouterr().out
    assert "SKIPPED Regression harness self-tests: no change under X" in out
    summary = out[out.index("step timings:"):]
    assert "[bootstrap] Regression harness self-tests" in summary


@pytest.mark.integration
def test_both_regression_steps_skip_and_the_build_still_runs(scoped, capsys):
    verdicts, _, ran = scoped
    verdicts[ci_local.ritz0_scope.HARNESS.name] = True
    verdicts[ci_local.ritz0_scope.REGRESSION.name] = True
    assert ci_local.main(["--job", "bootstrap", "--diff-base", BASE]) == 0
    assert ran() == ["build"]


@pytest.mark.integration
def test_regression_steps_without_a_diff_base_all_run(scoped):
    verdicts, asked, ran = scoped
    verdicts[ci_local.ritz0_scope.HARNESS.name] = True
    assert ci_local.main(["--job", "bootstrap"]) == 0
    assert asked == [] and ran() == ["harness", "build", "regression"]


@pytest.mark.integration
def test_a_skipped_by_request_step_is_not_scoped(scoped):
    _, asked, _ = scoped
    assert ci_local.main(["--job", "bootstrap", "--diff-base", BASE,
                          "--skip", "Regression harness self-tests"]) == 0
    assert asked == [ci_local.ritz0_scope.REGRESSION.name]


@pytest.mark.unit
def test_the_gate_builds_every_package_under_ritz1():
    """AGAST #4272: goal 2 of the self-hosting loop is "ritz1 builds every
    package ritz0 builds".  The gate's selfhosted-build job sweeps `rz build
    --all --compiler ritz1_bootstrap` once it has seeded the toolchain job's
    ritz1 -- --all, not a list, so a new package
    is covered the day it lands; a package ritz1 cannot build is a
    known-failures/ `build` entry naming ritz1 and its ticket."""
    steps = [s for s in ci_local.load_steps() if s.job == "selfhosted-build"]
    names = [s.name for s in steps]
    sweep = [i for i, s in enumerate(steps)
             if re.search(r"\bmake build-all-ritz1\b", s.run)]
    assert len(sweep) == 1, names
    assert names.index(ci_local.HANDOFF_SEED_STEP) < sweep[0]
    assert steps[sweep[0]].workdir == "projects/ritz"
    makefile = (ci_local.REPO_ROOT / "projects/ritz/Makefile").read_text()
    m = re.search(r"^build-all-ritz1:.*\n((?:\t.*\n)+)", makefile, re.M)
    assert m, "projects/ritz/Makefile has no build-all-ritz1 target"
    for compiler in ("ritz1_bootstrap", "ritz1"):
        # --all and nothing after it but the gate's -j and jobs file.
        assert re.search(rf"\./rz build --all --compiler {compiler}( \$\(SWEEP_J\))?$",
                         m.group(1), re.M), (compiler, m.group(1))


@pytest.mark.integration
def test_the_build_sweeps_follow_their_jobs_share(tmp_path):
    """Every `rz build --all` of the gate gets its job's -j, and the file its
    share is rewritten in; with neither set, rz's own default."""
    build = next(s for s in ci_local.load_steps()
                 if s.job == "build-all" and s.name == "Build workspace")
    rz = tmp_path / "rz"
    rz.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > argv\n')
    rz.chmod(0o755)
    share = str(tmp_path / "share")
    for knobs, flags in (
            ({"RZ_GATE_JOBS": "3", ci_local.JOBS_FILE_ENV: share},
             ["-j", "3", "--jobs-file", share]),
            ({"RZ_GATE_JOBS": "3"}, ["-j", "3"]),
            ({}, [])):
        env = {k: v for k, v in os.environ.items()
               if k not in ("RZ_GATE_JOBS", ci_local.JOBS_FILE_ENV, "MAKEFLAGS")} | knobs
        subprocess.run(["bash", "-e", "-c", build.run], cwd=tmp_path, env=env, check=True)
        assert (tmp_path / "argv").read_text().split("\n")[:-1] == ["build", "--all", *flags]
        plan = subprocess.run(["make", "-n", "build-all-ritz1"], env=env, text=True, check=True,
                              cwd=ci_local.REPO_ROOT / "projects/ritz", capture_output=True)
        sweeps = [line.split("./rz ")[1].split() for line in plan.stdout.splitlines()
                  if "./rz build --all" in line]
        assert sweeps == [["build", "--all", "--compiler", c, *flags]
                          for c in ("ritz1_bootstrap", "ritz1")]


@pytest.mark.integration
def test_the_ritz1_sweep_is_never_scoped_out(tmp_path, monkeypatch):
    """AGAST #4272 x #4206: the ritz1 sweep reads every package, so no per-step
    read set may drop it -- even when every scoped step says skip, it runs."""
    real = next(s for s in ci_local.load_steps()
                if re.search(r"\bmake build-all-ritz1\b", s.run))
    assert real.name not in {s.name for s in ci_local.ritz0_scope.STEPS}
    log = tmp_path / "log"
    wf = tmp_path / "main.yml"
    wf.write_text(SCOPED_WF.format(log=log)
                  + f"      - name: {real.name}\n        run: echo sweep >> {log}\n")
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    monkeypatch.setattr(ci_local.ritz0_scope, "decide",
                        lambda repo, base, step=None: ci_local.ritz0_scope.Decision(
                            True, [f"SKIPPED {step.name}"]))
    assert ci_local.main(["--job", "bootstrap", "--diff-base", BASE]) == 0
    assert log.read_text().split() == ["build", "sweep"]


@pytest.mark.unit
def test_the_gate_tests_every_package_under_ritz1():
    """AGAST #4591, #5899: M1.1's criterion is that every package's tests
    pass under ritz1, the compiler that ships, as under ritz0.  The
    test-all job sweeps `rz test --all --compiler ritz1` once it has
    seeded the toolchain job's build (#5901, #6104), from the workspace root, and no
    per-step read set may scope it out.  A ritz1-only test failure is a
    known-failures/ `parity` entry naming ritz1 and its ticket.  No job
    sweeps the workspace under ritz1_bootstrap: the intermediate's failures
    are ritz0 miscompiles of ritz1's source, which building ritz1 and the
    fixed-point check catch."""
    steps = [s for s in ci_local.load_steps() if s.job == "test-all"]
    names = [s.name for s in steps]
    sweep = [i for i, s in enumerate(steps)
             if re.search(r"(^|\s)\./rz test --all --compiler ritz1(\s|$)", s.run)]
    assert len(sweep) == 1, names
    step = steps[sweep[0]]
    assert step.workdir == ".", step
    assert names.index(ci_local.HANDOFF_SEED_STEP) < sweep[0]
    assert step.name not in {s.name for s in ci_local.ritz0_scope.STEPS}
    assert not [s.name for s in ci_local.load_steps()
                if re.search(r"\./rz test --all\b.*--compiler ritz1_bootstrap\b", s.run)]


# --------------------------------------------------------------------------
# the harland boots are one scoped group.  One --diff-base
# verdict governs every "Boot ..." step; without a base they all run.
# --------------------------------------------------------------------------

BOOT_WF = """\
jobs:
  build-all:
    steps:
      - name: Boot harland under OVMF (native + GRUB-EFI, init Tier-1 suite)
        run: echo boot1 >> {log}
      - name: Build every package with ritz1_bootstrap + ritz1
        run: echo build >> {log}
  bootstrap:
    steps:
      - name: Boot harland built by ritz0 (native + GRUB-EFI, init Tier-1 suite)
        run: echo boot2 >> {log}
      - name: Bootstrap chain + regression matrix
        run: echo chain >> {log}
"""


@pytest.fixture
def boots(tmp_path, monkeypatch):
    log = tmp_path / "log"
    wf = tmp_path / "main.yml"
    wf.write_text(BOOT_WF.format(log=log))
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    asked: list[str] = []
    state = {"skip": True}

    def fake(repo, base, step=ci_local.ritz0_scope.RITZ0):
        asked.append(step.name)
        if step is ci_local.ritz0_scope.BOOTS:
            head = (f"SKIPPED {step.name}: no change under X (base {base[:7]})"
                    if state["skip"]
                    else f"running {step.name}: Y may reach it (base {base[:7]})")
            return ci_local.ritz0_scope.Decision(state["skip"], [head])
        return ci_local.ritz0_scope.Decision(False, [f"running {step.name}"])

    monkeypatch.setattr(ci_local.ritz0_scope, "decide", fake)
    return asked, state, (lambda: log.read_text().split() if log.exists() else [])


@pytest.mark.integration
def test_a_boot_group_skip_drops_every_boot_step(boots, capsys):
    asked, state, ran = boots
    state["skip"] = True
    assert ci_local.main(["--job", "build-all", "--job", "bootstrap",
                          "--diff-base", BASE]) == 0
    assert asked == [ci_local.ritz0_scope.BOOTS.name]
    assert ran() == ["build", "chain"]  # both boots skipped, the rest run
    out = capsys.readouterr().out
    assert "SKIPPED the harland boots: no change under X" in out
    summary = out[out.index("step timings:"):]
    assert "[build-all] Boot harland under OVMF" in summary
    assert "[bootstrap] Boot harland built by ritz0" in summary


@pytest.mark.integration
def test_a_boot_group_run_keeps_every_boot_step(boots, capsys):
    asked, state, ran = boots
    state["skip"] = False
    assert ci_local.main(["--job", "build-all", "--job", "bootstrap",
                          "--diff-base", BASE]) == 0
    assert asked == [ci_local.ritz0_scope.BOOTS.name]
    assert ran() == ["boot1", "build", "boot2", "chain"]
    assert "running the harland boots: Y may reach it" in capsys.readouterr().out


@pytest.mark.integration
def test_boot_steps_without_a_diff_base_all_run(boots, capsys):
    asked, _, ran = boots
    assert ci_local.main(["--job", "build-all", "--job", "bootstrap"]) == 0
    assert asked == []
    assert ran() == ["boot1", "build", "boot2", "chain"]
    assert "SKIPPED the harland boots" not in capsys.readouterr().out


def test_is_boot_step_matches_the_workflows_boot_steps():
    """Every `Boot ...` step is a boot step, "Bootstrap ..." is not. The count
    is pinned: a test that shares a machine joins its suite
    (projects/harland/tools/boot_suites.md), and a new step is a test that
    needs a boot of its own, listed there with why."""
    names = [s.name for s in ci_local.load_steps() if s.name.startswith("Boot ")]
    assert len(names) == 94, names
    for s in ci_local.load_steps():
        assert ci_local.is_boot_step(s.name) == s.name.startswith("Boot "), s.name
    assert not ci_local.is_boot_step("Bootstrap chain + regression matrix")


# --------------------------------------------------------------------------
# The boot pool, its logs, and the
# likely-first pre-pass.  A synthetic workflow keeps the host's shape out of
# the verdict; RZ_BOOT_POOL pins the width the spies assert.
# --------------------------------------------------------------------------

def test_load_steps_reads_timeout_minutes(tmp_path, monkeypatch):
    """A boot's `timeout-minutes` is the pool's per-job timeout (G7)."""
    wf = tmp_path / "main.yml"
    wf.write_text("""\
jobs:
  alpha:
    steps:
      - name: Boot a stalled guest
        run: echo hi
        timeout-minutes: 7
      - name: Plain step
        run: echo x
""")
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    steps = ci_local.load_steps(wf)
    assert next(s for s in steps if s.name == "Boot a stalled guest").timeout_s == 420
    assert next(s for s in steps if s.name == "Plain step").timeout_s is None


@pytest.mark.integration
def test_run_step_enforces_a_timeout_not_a_hang(tmp_path, monkeypatch, capfd):
    """A stalled OVMF/QEMU boot ends at its timeout (rc 124), not forever:
    SIGTERM to the step's group first, so a boot driver can print what it
    was running, then SIGKILL for whatever of the group is left after the
    grace. run_step returns only once the whole group is gone, so its last
    words are out and nothing outlives the step, even when the step's bash
    died at the SIGTERM before its child."""
    monkeypatch.setattr(ci_local, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(ci_local, "STOP_GRACE_S", 3.0)
    import select
    pid_file = tmp_path / "child.pid"
    # The step writes a byte to `ready` once its TERM handling is in place,
    # and the 0.5 s timeout starts only then: a loaded host can take longer
    # than that to start Python, and a TERM before the handler kills it
    # silently.
    ready_r, ready = os.pipe()
    readied = []

    class ReadyPopen(subprocess.Popen):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, pass_fds=(ready,), **kwargs)

        def wait(self, timeout=None):
            if timeout is not None and not readied:
                assert select.select([ready_r], [], [], 60)[0], "the step never got ready"
                os.read(ready_r, 1)
                readied.append(time.monotonic())
            return super().wait(timeout)

    monkeypatch.setattr(ci_local.subprocess, "Popen", ReadyPopen)

    def child(on_term: str) -> str:
        prog = tmp_path / f"child{len(list(tmp_path.glob('child*.py')))}.py"
        prog.write_text("import os, signal, sys, time\n"
                        f"open({str(pid_file)!r}, 'w').write(str(os.getpid()))\n"
                        f"{on_term}\n"
                        f"os.write({ready}, b'.')\n"
                        "print('started', flush=True)\n"
                        "time.sleep(30)\n")
        return f"echo start; {sys.executable} {prog}; echo after"

    def alive(pid: int) -> bool:
        try:
            return Path(f"/proc/{pid}/stat").read_text().split(")")[-1].split()[0] != "Z"
        except FileNotFoundError:
            return False

    def stops(run, said, slowest):
        pid_file.unlink(missing_ok=True)
        readied.clear()
        rc = ci_local.run_step(ci_local.Step("j", "Stalled boot", run, "."), timeout_s=0.5)
        took = time.monotonic() - readied[0]
        out, err = capfd.readouterr()
        assert rc == 124 and "TIMEOUT" in err and took < slowest, (rc, took, err)
        assert ("said its last words" in out) == said, out
        if pid_file.exists():
            assert not alive(int(pid_file.read_text())), "a child outlived the step"

    try:
        assert_rows(stops, [
            ("bash traps TERM and waits",
             (f"trap 'echo said its last words; exit 0' TERM; echo >&{ready}; sleep 30 & wait",
              True, 3)),
            ("bash ignores TERM: SIGKILL after the grace",
             (f"trap '' TERM; echo >&{ready}; sleep 30", False, 6)),
            ("a child takes 1 s over its last words: they are out when run_step returns",
             (child("signal.signal(signal.SIGTERM, lambda *a: (time.sleep(1), "
                    "print('said its last words', flush=True), sys.exit(0)))"), True, 3)),
            ("a child ignores TERM under a bash that died: SIGKILL reaches it",
             (child("signal.signal(signal.SIGTERM, signal.SIG_IGN)"), False, 6)),
        ])
    finally:
        os.close(ready_r)
        os.close(ready)


def test_private_keep_work_gives_each_boot_its_own_directory(tmp_path, monkeypatch):
    """The five USB boots all write usb.log; the pool must not clobber.

    A step that clears its log root before booting must clear only its own
    directory, or it deletes a sibling boot's evidence mid-run.
    """
    monkeypatch.setattr(ci_local, "REPO_ROOT", tmp_path)
    run = ('rm -rf projects/harland/build/boot-logs\n'
           'mkdir -p projects/harland/build/boot-logs\n'
           'KEEP_WORK="$PWD/projects/harland/build/boot-logs" bash x.sh')
    a = ci_local.Step("j", "Boot usb one", run, ".")
    b = ci_local.Step("j", "Boot usb two", run, ".")
    sa, da = ci_local.private_keep_work(a, 0)
    sb, db = ci_local.private_keep_work(b, 1)
    assert da != db
    assert da.is_dir() and db.is_dir()
    assert f'KEEP_WORK="$PWD/boot-logs/{da.name}"' not in sa.run  # path is boot-logs/
    assert f'KEEP_WORK="$PWD/projects/harland/build/boot-logs/{da.name}"' in sa.run
    assert f"rm -rf projects/harland/build/boot-logs/{da.name}" in sa.run
    assert f"mkdir -p projects/harland/build/boot-logs/{da.name}" in sa.run
    assert "projects/harland/build/boot-logs\n" not in sa.run, (
        "the shared log root is still cleared")
    assert sa.run.endswith("bash x.sh")


def _step(job, name, run="echo x"):
    return ci_local.Step(job, name, run, ".")


def test_plan_boot_order_hoists_boots_after_their_prerequisites():
    """G8: a build step, then the boots, then the unrelated rest."""
    steps = [_step("j", "Build the OS image (ritz0)"),
             _step("j", "E2E unrelated"),
             _step("j", "Boot a"),
             _step("j", "Boot b")]
    order = ci_local.plan_boot_order(steps, {"Boot a", "Boot b"}, likely=True)
    assert [s.name for s in order] == [
        "Build the OS image (ritz0)", "Boot a", "Boot b", "E2E unrelated"]


def test_plan_boot_order_keeps_declared_order_when_not_likely():
    steps = [_step("j", "Build the OS image (ritz0)"),
             _step("j", "E2E unrelated"),
             _step("j", "Boot a")]
    order = ci_local.plan_boot_order(steps, {"Boot a"}, likely=False)
    assert [s.name for s in order] == [
        "Build the OS image (ritz0)", "E2E unrelated", "Boot a"]


def test_every_main_yml_boot_has_a_cost():
    """#6642: a new boot cannot land without a cost (it would sort as the
    longest, unmeasured), and a removed one leaves no stale entry."""
    boots = {s.name for s in ci_local.load_steps() if ci_local.is_boot_step(s.name)}
    costs = ci_local.boot_costs.load()
    assert sorted(boots - costs.keys()) == [], "boots with no boot_costs.toml entry"
    assert sorted(costs.keys() - boots) == [], "boot_costs.toml entries main.yml lacks"
    assert all(secs > 0 for secs in costs.values())
    # Every gate job has a wall ceiling, and no ceiling sits under
    # its boot's own p50.
    jobs, ceilings = ci_local.boot_costs.load_ceilings()
    assert sorted(set(ci_local.GATE_JOBS) - jobs.keys()) == [], "gate jobs with no ceiling"
    assert sorted(ceilings.keys() - boots) == [], "ceilings main.yml lacks"
    low = [n for n, c in ceilings.items() if c < costs[n]]
    assert low == [], "ceilings under their cost"


def test_every_suite_test_has_a_cost():
    """#6724: a test the suites gain gets a [tests] cost (unmeasured it
    deals as the longest), and a removed one leaves no stale entry."""
    keys = ci_local.boot_costs.suite_tests()
    costs = ci_local.boot_costs.load_tests()
    assert keys, "no boot-suite manifests found"
    assert sorted(keys - costs.keys()) == [], "suite tests with no [tests] entry"
    assert sorted(costs.keys() - keys) == [], "[tests] entries no suite lists"
    assert all(secs > 0 for secs in costs.values())


SHARDED_WF = """\
jobs:
  build-all:
    steps:
      - name: Boot suites
        run: echo "$BOOT_SUITE_SHARD" >> {log}
        env:
          BOOT_SUITE_SHARDS: '{n}'
      - name: Boot other
        run: echo other >> {log}
"""


@pytest.mark.integration
def test_a_sharded_boot_suite_runs_as_that_many_pooled_boots(tmp_path, monkeypatch, capsys):
    """#6724: BOOT_SUITE_SHARDS=N is N steps of the one boot pool, the k-th
    run with BOOT_SUITE_SHARD=k/N and named for it; 1 is the step as it
    was; anything else is refused at load."""
    log = tmp_path / "log"
    wf = tmp_path / "main.yml"
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    monkeypatch.setattr(ci_local, "REPO_ROOT", tmp_path)
    monkeypatch.setenv("RZ_BOOT_POOL", "3")
    calls, _ = _spy_pool(monkeypatch)
    monkeypatch.setattr(ci_local.boot_costs, "load", lambda: {})
    wf.write_text(SHARDED_WF.format(log=log, n=2))
    assert ci_local.main(["--job", "build-all"]) == 0
    assert [sorted(c) for c in calls] == [
        ["Boot other", "Boot suites [shard 1/2]", "Boot suites [shard 2/2]"]]
    assert sorted(log.read_text().split()) == ["1/2", "2/2", "other"]
    wf.write_text(SHARDED_WF.format(log=log, n=1))
    assert [s.name for s in ci_local.load_steps()] == ["Boot suites", "Boot other"]
    assert ci_local.SHARD_ENV not in ci_local.load_steps()[0].env
    for bad in ("0", "two"):
        wf.write_text(SHARDED_WF.format(log=log, n=bad))
        with pytest.raises(SystemExit, match="BOOT_SUITE_SHARDS"):
            ci_local.load_steps()


def test_boot_groups_run_longest_first():
    """#6642: each pooled group is sorted by cost, longest first; an unknown
    boot sorts as the table's longest; ties and the groups themselves keep
    their order (a non-pooled step still splits them)."""
    def row(costs, names, pooled, want):
        steps = [_step("j", n) for n in names]
        by_name = {s.name: s for s in steps if s.name in pooled}
        got = [[s.name for s in g]
               for g in ci_local.plan_boot_groups(steps, by_name, costs)]
        assert got == want, got

    assert_rows(row, [
        ("longest first", ({"Boot a": 10, "Boot b": 600, "Boot c": 60},
                           ["Build x", "Boot a", "Boot b", "Boot c"],
                           {"Boot a", "Boot b", "Boot c"},
                           [["Boot b", "Boot c", "Boot a"]])),
        ("unknown is the max", ({"Boot a": 10, "Boot b": 600},
                                ["Boot a", "Boot new", "Boot b"],
                                {"Boot a", "Boot new", "Boot b"},
                                [["Boot new", "Boot b", "Boot a"]])),
        ("ties keep order", ({"Boot a": 5, "Boot b": 5, "Boot c": 9},
                             ["Boot a", "Boot b", "Boot c"],
                             {"Boot a", "Boot b", "Boot c"},
                             [["Boot c", "Boot a", "Boot b"]])),
        ("groups stay apart", ({"Boot a": 1, "Boot b": 2, "Boot c": 3, "Boot d": 4},
                               ["Boot a", "Boot b", "E2E", "Boot c", "Boot d"],
                               {"Boot a", "Boot b", "Boot c", "Boot d"},
                               [["Boot b", "Boot a"], ["Boot d", "Boot c"]])),
        ("a skipped boot splits", ({"Boot a": 1, "Boot b": 2, "Boot c": 3},
                                   ["Boot a", "Boot b", "Boot c"],
                                   {"Boot a", "Boot c"},
                                   [["Boot a"], ["Boot c"]])),
    ])


def test_boot_cost_model():
    """The makespan model run_pool's scheduling implies, and the refresh
    tool's p50 over gate logs' passing END lines."""
    bc = ci_local.boot_costs

    def span(jobs, width, want):
        assert bc.makespan(jobs, width) == want

    assert_rows(span, [
        ("long boot last", ([(10, None)] * 5 + [(100, None)], 2, 120)),
        ("long boot first", ([(100, None)] + [(10, None)] * 5, 2, 100)),
        ("a lane is one wide while others are pending",
         ([(50, "p"), (50, "p")] + [(10, None)] * 6, 2, 100)),
        ("a drained pool runs three of a lane",
         ([(50, "p")] * 6 + [(10, None)], 8, 100)),
        ("never more than the pool's width", ([(50, "p")] * 4, 2, 100)),
        ("empty", ([], 6, 0)),
    ])
    log1 = ("[Boot a] START 2026-12-15T10:00:00+00:00\n"
            "[Boot a] END 2026-12-15T10:01:40+00:00 100.0s rc=0\n"
            "[Boot b] END 2026-12-15T10:01:40+00:00 900.0s rc=1\n"
            "[E2E x] END 2026-12-15T10:01:40+00:00 50.0s rc=0\n")
    log2 = "[Boot a] END 2026-12-15T11:00:00+00:00 300.4s rc=0\n"
    log3 = "[Boot a] END 2026-12-15T12:00:00+00:00 200.6s rc=0\n"
    got = bc.p50_costs({"1": log1, "2": log2, "3": log3}, {"Boot b": 7.0, "Boot a": 1.0})
    assert got == {"Boot a": 201.0, "Boot b": 7.0}, got
    text = bc.render({"Boot \"q\" a": 5.0, "Boot b": 9.0}, ["train-1.log"])
    assert "#   train-1.log" in text
    assert text.index("Boot b") < text.index("Boot \\\"q\\\" a")
    import tomllib
    assert tomllib.loads(text)["boots"] == {"Boot \"q\" a": {"cost": 5},
                                            "Boot b": {"cost": 9}}
    # A shard's name ends in `[shard k/N]`: its END line still parses.
    shard = "Boot s (suites) [shard 1/2]"
    assert bc.parse_runs(f"[{shard}] END 2026-12-15T10:00:00+00:00 9.5s rc=0\n") \
        == {shard: [9.5]}
    # A suite test's seconds come from boot_suite.py's line for a
    # test that did what it should, to the millisecond.
    tlog = ("  ok  core/a                           PASS       secs=0.0104\n"
            "  BAD core/b                           FAIL       secs=9.000\n"
            "  ok  smoke/fail                       FAIL       secs=0.020\n"
            "  ok  core/x                           INCOMPLETE secs=-\n"
            "  Boot y / core/a                        3.0s  rc=0\n")
    tests = bc.p50_costs({"1": tlog, "2": tlog.replace("0.0104", "0.0304")},
                         {"core/b": 1.5}, bc.parse_test_runs, 3)
    assert tests == {"core/a": 0.02, "core/b": 1.5, "smoke/fail": 0.02}, tests
    text = bc.render({"Boot b": 9.0}, ["t.log"], tests=tests)
    assert tomllib.loads(text)["tests"] == tests


# A recorded parallel gate log, as run-gate.sh and ci_local write it: the
# header, two job sections (alpha with its `job wall:` line, beta, an older
# log's shape, with only its steps' START/END), a boot, the factor the tools
# suite's budget line measured.
WALL_LOG = """\
SHA=0123456789ab
BUDGET_SCALE={scale}
CPU_FACTOR={header_factor}
[ci-local] job section: alpha
[A] START 2026-12-15T10:00:00+00:00
[Boot fast] END 2026-12-15T10:00:30+00:00 {boot}s rc=0
[Boot slow] END 2026-12-15T10:00:30+00:00 9999.0s rc=1
{budget_line}
[A] END 2026-12-15T10:01:40+00:00 100.0s rc=0
[ci-local] job section: beta
[B] START 2026-12-15T10:00:00+00:00
[B] END 2026-12-15T10:05:00+00:00 300.0s rc=0
job wall: alpha 110.0s
concurrent jobs wall time: 300.0s (alpha, beta)
EXIT=2
"""
WALL_TABLE = """\
[jobs]
alpha = { ceiling = 400 }
beta = { ceiling = 600 }

[boots]
"Boot fast" = { cost = 20, ceiling = 100 }
"Boot slow" = { cost = 50, ceiling = 100 }
"Boot new" = { cost = 14 }
"""


def _wall_log(boot=40.0, scale="", header_factor="(measured)",
              budget_line="test budget: ok, 100.0 CPU-s raw, factor 0.500 "
                          "measured, 200.0 normalised (cap 1600.0)"):
    return WALL_LOG.format(boot=boot, scale=scale, header_factor=header_factor,
                           budget_line=budget_line)


def test_wall_budget_reads_a_recorded_gate_log(tmp_path, capsys):
    """The walls a gate log records, normalised by the log's factor
    and scale, against boot_costs.toml's ceilings: a breach is named alone
    and exits EXIT_WALL_BUDGET; within budget prints 0 breach(es)."""
    bc = ci_local.boot_costs
    table = tmp_path / "boot_costs.toml"
    table.write_text(WALL_TABLE)
    assert bc.load(table) == {"Boot fast": 20.0, "Boot slow": 50.0, "Boot new": 14.0}
    assert bc.load_ceilings(table) == (
        {"alpha": 400.0, "beta": 600.0}, {"Boot fast": 100.0, "Boot slow": 100.0})
    # The explicit line wins; a section without one is its steps' span.
    assert bc.job_walls(_wall_log()) == {"alpha": 110.0, "beta": 300.0}
    # Passing runs only: a failed boot is a failure, not a wall.
    assert bc.boot_walls(_wall_log()) == {"Boot fast": 40.0}

    def check(log, want_lines, want_rc):
        lines, rc = bc.check_text(log, table)
        assert (lines, rc) == (want_lines, want_rc)

    head = "wall budget: {n} breach(es), factor {f}, scale {s} (boot_costs.toml)"
    assert_rows(check, [
        # 40 / 0.5 = 80 <= 100; alpha 220 <= 400; beta 600 <= 600.
        ("within budget", (_wall_log(), [head.format(
            n=0, f="0.500 measured", s="1")], 0)),
        ("one boot over", (_wall_log(boot=60.0), [
            head.format(n=1, f="0.500 measured", s="1") + ":",
            "  [boot] Boot fast: 60.0s raw, 120.0s normalised > ceiling 100s"],
            bc.EXIT_WALL_BUDGET)),
        # The scale loosens every ceiling the way it does the CPU cap.
        ("scale loosens", (_wall_log(boot=60.0, scale="1.5"), [head.format(
            n=0, f="0.500 measured", s="1.5")], 0)),
        # No budget line: the header's fixed factor, else 1.
        ("header factor", (_wall_log(boot=60.0, budget_line="",
                                     header_factor="0.600 (host.env)"), [
            head.format(n=0, f="0.600 fixed", s="1")], 0)),
        ("uncalibrated", (_wall_log(boot=200.0, budget_line=""), [
            head.format(n=1, f="1, uncalibrated", s="1") + ":",
            "  [boot] Boot fast: 200.0s raw, 200.0s normalised > ceiling 100s"],
            bc.EXIT_WALL_BUDGET)),
        ("a job over", (_wall_log().replace("job wall: alpha 110.0s",
                                            "job wall: alpha 250.0s"), [
            head.format(n=1, f="0.500 measured", s="1") + ":",
            "  [job] alpha: 250.0s raw, 500.0s normalised > ceiling 400s"],
            bc.EXIT_WALL_BUDGET)),
    ])
    # The CLI: the same lines, and the budget exit code.
    log = tmp_path / "train-x-1@host.log"
    log.write_text(_wall_log(boot=60.0))
    assert bc.main(["check", str(log), "--table", str(table)]) == bc.EXIT_WALL_BUDGET
    out = capsys.readouterr().out.splitlines()
    assert out == [head.format(n=1, f="0.500 measured", s="1") + ":",
                   "  [boot] Boot fast: 60.0s raw, 120.0s normalised > ceiling 100s"]
    # Several logs: each block names its log.
    ok = tmp_path / "train-y-1@host.log"
    ok.write_text(_wall_log())
    assert bc.main(["check", str(ok), str(log), "--table", str(table)]) \
        == bc.EXIT_WALL_BUDGET
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "train-y-1@host.log: " + head.format(n=0, f="0.500 measured", s="1")
    assert out[1].startswith("train-x-1@host.log: wall budget: 1 breach(es)")


def test_wall_ceilings_are_the_normalised_p90_plus_20_percent():
    """Refresh's ceilings: each wall over its log's factor x scale,
    nearest-rank p90 of those, +20% and at least +60 s, rounded up; a
    failed boot is no sample, and one gate copied under a host-suffixed
    name counts once."""
    bc = ci_local.boot_costs
    logs = {f"l{k}": _wall_log(boot=10.0 * k, scale="2").replace(
        "job wall: alpha 110.0s", f"job wall: alpha {100.0 * k}s")
        for k in range(1, 11)}
    logs["l3@other.log"] = logs["l3"].replace("job wall: alpha 300.0s",
                                              "job wall: alpha 99999.0s")
    jobs, boots = bc.ceilings_from(logs)
    # p90 of k=1..10 is k=9: boot 90 / (0.5 x 2) = 90 -> 150 (the minute
    # floor); alpha 900 -> 1080 (20%).  beta's span, 300 in every log -> 360.
    assert boots == {"Boot fast": 150.0}
    assert jobs == {"alpha": 1080.0, "beta": 360.0}


POOL_WF = """\
jobs:
  build-all:
    steps:
      - name: Build the OS image (ritz0)
        run: echo build >> {log}
      - name: E2E unrelated
        run: echo e2e >> {log}
      - name: Boot one
        run: echo boot1 >> {log}
      - name: Boot two
        run: echo boot2 >> {log}
"""


@pytest.fixture
def pool_wf(tmp_path, monkeypatch):
    log = tmp_path / "log"
    wf = tmp_path / "main.yml"
    wf.write_text(POOL_WF.format(log=log))
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    monkeypatch.setattr(ci_local, "REPO_ROOT", tmp_path)
    monkeypatch.setenv("RZ_BOOT_POOL", "2")
    return log, (lambda: log.read_text().split() if log.exists() else [])


def _spy_pool(monkeypatch):
    calls = []
    width = {"seen": None}
    real = ci_local.boot_pool.run_pool

    def spy(jobs, w, **kw):
        calls.append([j.name for j in jobs])
        width["seen"] = w
        return real(jobs, w, **kw)

    monkeypatch.setattr(ci_local.boot_pool, "run_pool", spy)
    return calls, width


@pytest.mark.integration
def test_boot_steps_run_as_one_pool(pool_wf, monkeypatch):
    """G7: the two boots are one pool call at the host's width, not two runs."""
    _, ran = pool_wf
    calls, width = _spy_pool(monkeypatch)
    monkeypatch.delenv("RZ_BOOT_POOL")
    assert ci_local.main(["--job", "build-all"]) == 0
    assert calls == [["Boot one", "Boot two"]]
    assert width["seen"] >= 1
    # No --diff-base: the declared order stands (the pool is the only change).
    assert ran()[:2] == ["build", "e2e"]
    assert set(ran()[2:]) == {"boot1", "boot2"}


@pytest.mark.integration
def test_likely_boots_run_before_the_unrelated_rest(pool_wf, monkeypatch, capsys):
    """G8: a reachable boot read set pulls the boots ahead of E2E, and
    within them the longest starts first (#6642), in the pool and in --list."""
    _, ran = pool_wf
    calls, _ = _spy_pool(monkeypatch)
    monkeypatch.setattr(ci_local.boot_costs, "load",
                        lambda: {"Boot one": 10.0, "Boot two": 600.0})
    monkeypatch.setattr(
        ci_local.ritz0_scope, "decide",
        lambda repo, base, step=ci_local.ritz0_scope.RITZ0:
        ci_local.ritz0_scope.Decision(False, [f"running {step.name}"]))
    assert ci_local.main(["--job", "build-all", "--diff-base", BASE]) == 0
    assert calls == [["Boot two", "Boot one"]]
    got = ran()
    assert got[0] == "build"
    assert set(got[1:3]) == {"boot1", "boot2"}
    assert got[-1] == "e2e"
    capsys.readouterr()
    assert ci_local.main(["--list"]) == 0
    listed = [ln.strip() for ln in capsys.readouterr().out.splitlines() if "Boot " in ln]
    assert listed == ["[.] Boot two  (~600s)", "[.] Boot one  (~10s)"], listed


FAILING_BOOT_WF = """\
jobs:
  build-all:
    steps:
      - name: Build the OS image (ritz0)
        run: echo build
      - name: Boot good
        run: echo boot-good
      - name: Boot bad
        run: exit 5
"""


@pytest.mark.integration
def test_one_failed_boot_fails_the_gate_and_the_rest_still_runs(
        tmp_path, monkeypatch, capsys):
    wf = tmp_path / "main.yml"
    wf.write_text(FAILING_BOOT_WF)
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    monkeypatch.setattr(ci_local, "REPO_ROOT", tmp_path)
    monkeypatch.setenv("RZ_BOOT_POOL", "2")
    assert ci_local.main(["--job", "build-all"]) == 1
    out = capsys.readouterr().out
    assert "[build-all] Boot bad (exit 5)" in out
    assert "Boot good" in out


# A boot suite's step: its boot writes suite-results.tsv into its KEEP_WORK
# (projects/harland/tools/boot_suite.py), one row a test.
SUITE_BOOT_WF = """\
jobs:
  build-all:
    steps:
      - name: Build the OS image (ritz0)
        run: echo build
      - name: Boot suites
        run: KEEP_WORK="$PWD/logs" bash -c 'printf "smoke/pass\\tPASS\\t0.012\\tok\\ncore/stuck\\tTIMEOUT\\t10.001\\tbad\\n" > "$KEEP_WORK/suite-results.tsv"; exit {rc}'
"""


@pytest.mark.integration
def test_a_boot_suite_reports_each_test_as_a_step(tmp_path, monkeypatch, capsys):
    wf = tmp_path / "main.yml"
    wf.write_text(SUITE_BOOT_WF.format(rc=1))
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    monkeypatch.setattr(ci_local, "REPO_ROOT", tmp_path)
    monkeypatch.setenv("RZ_BOOT_POOL", "2")
    assert ci_local.main(["--job", "build-all"]) == 1
    out = capsys.readouterr().out
    assert "[build-all] Boot suites / core/stuck (TIMEOUT)" in out
    assert "Boot suites / smoke/pass (PASS)" not in out, "a pass is not a failure"
    timing = [ln for ln in out.splitlines() if ln.strip().startswith("Boot suites / ")]
    assert len(timing) == 2, out
    assert re.search(r"Boot suites / smoke/pass\s+0\.0s\s+rc=0", out), out
    assert re.search(r"Boot suites / core/stuck\s+10\.0s\s+rc=1", out), out


@pytest.mark.integration
def test_a_boot_suite_reports_no_rows_a_previous_run_left(tmp_path, monkeypatch, capsys):
    wf = tmp_path / "main.yml"
    wf.write_text(SUITE_BOOT_WF.replace("printf", "false && printf").format(rc=1))
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    monkeypatch.setattr(ci_local, "REPO_ROOT", tmp_path)
    monkeypatch.setenv("RZ_BOOT_POOL", "2")
    stale = tmp_path / "logs" / "00-boot-suites"
    stale.mkdir(parents=True)
    (stale / "suite-results.tsv").write_text("old/test\tFAIL\t1.000\tbad\n")
    assert ci_local.main(["--job", "build-all"]) == 1
    out = capsys.readouterr().out
    assert "[build-all] Boot suites (exit 1)" in out
    assert "old/test" not in out


# Each boot step the session suites replaced: the tests that carry it, which
# ci_local reports by these names, and its script, which still runs it alone.
H = "projects/harland/tools/"
FOLDED_BOOTS = [
    ("rzsh-prompt", ["console/shell", "console/reboot", "net/exit"], None),
    ("dig-against-hermetic-dns", ["net/dig", "net-e1000e/dig", "lan/dig-lease"], H + "test_dig_boot.sh"),
    ("grab-against-hermetic-http", ["net/grab"], H + "test_grab_boot.sh"),
    ("clone-fetch-deckard", ["net/deckard"], H + "test_deckard_boot.sh"),
    ("deckard-ssh", ["net/deckard-ssh"], H + "test_deckard_ssh_boot.sh"),
    ("indium-rperf-rzsh", ["net/rperf"], "projects/rperf/tools/test_indium_boot.sh"),
    ("resolve-through-resolvd-against", ["net/resolvd", "net-e1000e/resolvd"], H + "test_resolvd_boot.sh"),
    ("resolve-name-resolver-profiles", ["net/resolve"], H + "test_resolve_boot.sh"),
    ("indium-sshd", ["net/sshd"], "projects/ssh/tools/test_sshd_boot.sh"),
    ("indium-dump-page-tempest", ["net/tempest"], "projects/tempest/tools/test_indium_boot.sh"),
    ("fakelan-dns", ["lan/dns-acceptance", "lan-e1000e/dns-acceptance"], None),
    ("ritz1-ritz-lsp", ["console/ritz1"], H + "test_ritz1_boot.sh"),
    ("toolchain-ritz1-rllvm-rld", ["console/toolchain"], H + "test_toolchain_boot.sh"),
    ("compiler-sources-src-rz", ["console/selfhost"], H + "test_selfhost_boot.sh"),
]


def test_every_folded_boot_is_a_test_of_a_suite_the_gate_boots():
    sys.path.insert(0, str(ci_local.REPO_ROOT / H))
    import session_suite
    booted = {s.run.split()[-1] for s in ci_local.load_steps() if "session_suite.sh" in s.run}
    real = {f"{suite}/{t.name}" for suite in booted for t in session_suite.SUITES[suite].tests}

    def check(_step, tests, script):
        assert set(tests) <= real, sorted(real)
        if script is not None:
            text = (ci_local.REPO_ROOT / script).read_text()
            assert "session_suite.sh" in text
            assert all(re.search(rf"(?<![\w/-]){t}(?![\w-])", text) for t in tests), text

    assert booted == set(session_suite.SUITES), "every suite is a step"
    assert_rows(check, [(row[0], row) for row in FOLDED_BOOTS])


PARALLEL_BOOT_WF = """\
jobs:
  build-all:
    steps:
      - name: Build the OS image (ritz0)
        run: echo build >> {log}
      - name: E2E unrelated
        run: echo e2e >> {log}
      - name: Boot one
        run: echo boot1 >> {log}
      - name: Boot two
        run: echo boot2 >> {log}
  beta:
    steps:
      - name: Beta step
        run: "true"
"""


@pytest.mark.integration
def test_parallel_carries_the_boot_pool_and_boots_first(
        tmp_path, monkeypatch, capsys):
    """AGAST #5057/#5063/#5064: a --parallel child runs its own job's boots
    as one pool, and --diff-base pulls them ahead of the unrelated rest -- so
    --parallel is not a second, simpler runner that drops the pool.

    The pool runs in a separate interpreter, so no in-process spy reaches
    it: its evidence is the pool's own line in the job's replayed log and
    the order the steps wrote to a file."""
    log = tmp_path / "log"
    wf = tmp_path / "main.yml"
    wf.write_text(PARALLEL_BOOT_WF.format(log=log))
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    monkeypatch.setattr(ci_local, "REPO_ROOT", tmp_path)
    monkeypatch.setenv("RZ_BOOT_POOL", "2")
    monkeypatch.setattr(
        ci_local.ritz0_scope, "decide",
        lambda repo, base, step=ci_local.ritz0_scope.RITZ0:
        ci_local.ritz0_scope.Decision(False, [f"running {step.name}"]))
    assert ci_local.main(["--parallel", "--job", "build-all", "--job", "beta",
                          "--diff-base", BASE]) == 0
    # One pool call carrying both boots, as the sequential path does.
    pools = re.findall(r"^\[boot pool\] \d+ boot\(s\), width .*$",
                       capsys.readouterr().out, re.M)
    assert pools == ["[boot pool] 2 boot(s), width 2"], pools
    got = log.read_text().split()
    assert got[0] == "build"
    # ... and the boots ran ahead of E2E (G8), not after it.
    assert set(got[1:3]) == {"boot1", "boot2"}
    assert got[-1] == "e2e"



# --------------------------------------------------------------------------
# One OS image per gate, built by ritz1: build-all builds it,
# naming no compiler (build_os.sh's and os_out.sh's default is ritz1), and
# every boot, the Tier-1 boot included, reads it in every tier.  The ritz0
# image and its Tier-1 boot are compiler steps of the ritz0-os job, so a gate
# whose compiler closure is unchanged builds no second image.
# --------------------------------------------------------------------------

OS_BUILD_CMD = "bash projects/indium/tools/build_os.sh"
RITZ0_OS_STEPS = ("Build the OS image (ritz0)",
                  "Boot harland built by ritz0 (native + GRUB-EFI, init Tier-1 suite)",
                  "OS package suites (ritz0)")


def _gate(changed: bool):
    return ci_local.compiler_closure.Decision(changed, ["verdict", "  why"])


@pytest.mark.unit
def test_build_all_builds_the_one_os_image_with_the_default_compiler():
    """build_os.sh and os_out.sh default to ritz1, and build-all's build step
    names no compiler, so the image every boot reads is ritz1's."""
    root = ci_local.REPO_ROOT
    build_os = (root / "projects/indium/tools/build_os.sh").read_text()
    assert 'COMPILER="${1:-${COMPILER:-${RZ_OS_COMPILER:-ritz1}}}"' in build_os
    assert "--compiler ritz0" not in build_os, "the DNS fixture follows the image"
    os_out = (root / "projects/harland/tools/os_out.sh").read_text()
    assert 'OS_COMPILER="${COMPILER:-${RZ_OS_COMPILER:-ritz1}}"' in os_out
    builds = [s.run.strip() for s in ci_local.load_steps()
              if s.job == "build-all" and OS_BUILD_CMD in s.run]
    assert builds == [OS_BUILD_CMD], builds


@pytest.mark.unit
def test_a_gate_with_an_unchanged_closure_builds_one_os_image():
    """Every OS build outside build-all is a compiler step: on CI its `if:`
    reads the toolchain job's compiler-gate output, and ci_local skips it
    on an unchanged closure."""
    steps = [s for s in ci_local.load_steps() if OS_BUILD_CMD in s.run]
    others = [s for s in steps if s.job != "build-all"]
    assert [s.name for s in others] == [RITZ0_OS_STEPS[0]]
    for name in RITZ0_OS_STEPS:
        assert name in ci_local.COMPILER_STEPS, name
    for s in (s for s in ci_local.load_steps() if s.name in RITZ0_OS_STEPS):
        assert s.job == "ritz0-os", s
        assert ci_local.CI_COMPILER_GATE_OUTPUT in s.if_, s
    os_steps = [s for s in ci_local.load_steps() if s.job == "ritz0-os"]
    skip, lines = ci_local.scope_compiler_steps(os_steps, _gate(False), None, [], {})
    assert set(skip) == set(RITZ0_OS_STEPS), lines
    assert ci_local.scope_compiler_steps(os_steps, _gate(True), None, [], {})[0] == []


@pytest.mark.unit
def test_ritz0_os_runs_goliaths_suite_under_ritz0_on_the_sweep_pool():
    """AGAST #7246: #7101's second ritz0 regression failed only goliath's
    suite under ritz0, which no gate step ran.  The step sweeps the OS
    packages (`--all --only`, a pool unit per test file, at the job's
    share) under ritz0, in the release tier."""
    [step] = [s for s in ci_local.load_steps() if s.name == RITZ0_OS_STEPS[2]]
    assert step.job == "ritz0-os"
    words = shlex.split(step.run.splitlines()[-1])
    assert words[:3] == ["./rz", "test", "--all"], words
    assert words[words.index("--compiler") + 1] == "ritz0", words
    assert "goliath" in words[words.index("--only") + 1].split(","), words
    assert '"${RZ_GATE_JOBS:-$(nproc)}"' in step.run and "--jobs-file" in step.run


@pytest.mark.unit
def test_the_ritz0_os_build_is_release_only():
    """A train gate and a push to main build no ritz0 OS image.
    The ritz0-os job's `if:` spares main's push the runner, and every step
    that builds, boots or tests the ritz0 image carries the release marker
    ci_local reads, so `--tier train` (and spec) skips it and `--tier
    release` runs it."""
    spec = yaml.safe_load(ci_local.WORKFLOW.read_text())
    release_jobs = sorted(name for name, job in spec["jobs"].items()
                          if ci_local.RELEASE_MARKER in str(job.get("if", "")))
    assert release_jobs == sorted(ci_local.RELEASE_JOBS), release_jobs
    assert "release-seed" not in release_jobs
    ritz0_steps = [s for s in ci_local.load_steps()
                   if s.job == "ritz0-os"
                   and ("build_os.sh ritz0" in s.run or "COMPILER=ritz0 " in s.run
                        or "--compiler ritz0" in s.run)]
    assert {s.name for s in ritz0_steps} == set(RITZ0_OS_STEPS), ritz0_steps
    for s in ritz0_steps:
        assert s.job in ci_local.RELEASE_JOBS, s
        assert ci_local.is_release_only(s), (s.name, s.if_)
        assert ci_local.tier_skips(s, "train") and ci_local.tier_skips(s, "spec"), s.name
        assert not ci_local.tier_skips(s, "release"), s.name


@pytest.mark.unit
def test_the_ritz0_package_suites_are_keyed_by_ritz0s_own_sources():
    """A compiler change that leaves ritz0's sources alone runs none of the
    ritz0 OS steps; one that moves them (reverting d78bcfde609f's
    move_checker fix, say) runs the package suites."""
    os_steps = [s for s in ci_local.load_steps() if s.job == "ritz0-os"]
    still = ci_local.compiler_closure.Decision(True, ["verdict"], ritz0_key="k0",
                                               ritz0_moved=False)
    skip, _ = ci_local.scope_compiler_steps(os_steps, still, None, [], {})
    assert RITZ0_OS_STEPS[2] in skip
    moved = ci_local.compiler_closure.Decision(True, ["verdict"], ritz0_key="k1",
                                               ritz0_moved=True)
    assert ci_local.scope_compiler_steps(os_steps, moved, None, [], {})[0] == []


@pytest.mark.unit
def test_build_all_boots_the_tier1_suite_in_every_tier():
    """The Tier-1 boot of the ritz1 image is no longer release-only: the
    self-hosted job that used to boot ritz1's image is gone."""
    tier1 = [s for s in ci_local.load_steps()
             if s.job == "build-all" and "test_tier1_boot.sh" in s.run]
    # One step per ESP: native (+ KVM), and the grub disk's four boots.
    assert len(tier1) == 2, [s.name for s in tier1]
    for step in tier1:
        assert ci_local.is_boot_step(step.name), step.name
        assert not ci_local.is_release_only(step), step.if_
        assert "COMPILER=" not in step.run, "it boots build-all's image"


@pytest.mark.unit
def test_no_step_sets_the_os_compiler_of_build_all():
    """ci_local no longer swaps build-all's image to ritz0 in a compiler gate:
    a compiler gate builds ritz0's in ritz0-os, beside ritz1's."""
    assert not hasattr(ci_local, "scope_os_compiler")
    for s in ci_local.load_steps():
        if s.job == "build-all":
            assert "RZ_OS_COMPILER" not in s.env and "COMPILER=" not in s.run, s


@pytest.mark.unit
def test_the_compiler_gate_verdict_asks_the_closure_only_for_auto_with_a_base(monkeypatch):
    asked = []
    monkeypatch.setattr(ci_local.compiler_closure, "decide",
                        lambda repo, base: asked.append(base) or _gate(False))
    assert ci_local.compiler_gate(BASE, "auto").changed is False
    assert asked == [BASE]
    assert ci_local.compiler_gate(BASE, "run").changed     # RZ_GATE_COMPILER=1
    assert ci_local.compiler_gate(None, "auto").changed    # CI on main: no base
    assert asked == [BASE]


# --------------------------------------------------------------------------
# `needs:`.  The bootstrap chain is a short `toolchain` job and
# jobs that `needs: toolchain`.  --parallel starts a job only once every job
# it needs has passed, runs the jobs that wait on one job side by side, and
# gives each running job a share of the host's -j and boot pool instead of
# all of it.  Table rows, not a matrix: the tools/ suite has a test cap.
# --------------------------------------------------------------------------

NEEDS_JOBS = """\
jobs:
  first:
    steps:
      - name: Boot f
        run: {f}
  left:
    needs: [first]
    steps:
      - name: L
        run: {l}
  right:
    needs: first
    steps:
      - name: R
        run: {r}
  loner:
    steps:
      - name: Boot o
        run: {o}
"""


def _needs_jobs(tmp_path, monkeypatch, f="'true'", l="'true'", r="'true'", o="'true'"):
    wf = tmp_path / "main.yml"
    wf.write_text(NEEDS_JOBS.format(f=f, l=l, r=r, o=o))
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    monkeypatch.setattr(ci_local, "REPO_ROOT", tmp_path)


@pytest.mark.unit
def test_needs_and_the_shares_of_the_host(tmp_path, monkeypatch):
    _needs_jobs(tmp_path, monkeypatch)
    needs = ci_local.load_needs()
    # A list or a single job; a job runs after, and with, what it needs.
    assert needs == {"first": [], "left": ["first"], "right": ["first"], "loner": []}
    assert ci_local.with_needs(["left"], needs) == ["left", "first"]
    assert ci_local.needs_order(["left", "loner", "first"], needs) == [
        "loner", "first", "left"]
    # A running job's -j: (total, running jobs) -> share, at least 1.
    for total, running, share in [(12, 4, 3), (12, 6, 2), (12, 1, 12),
                                  (12, 5, 2), (3, 8, 1)]:
        assert ci_local.job_share(total, running) == share, (total, running)
    monkeypatch.setenv("RZ_GATE_JOBS", "10")
    assert ci_local.gate_jobs_total() == 10
    monkeypatch.delenv("RZ_GATE_JOBS")
    assert ci_local.gate_jobs_total() == len(os.sched_getaffinity(0))
    # Under every name a gate's parallelism reaches a tool.
    assert ci_local.share_env(3) == {k: "3" for k in (
        "RZ_GATE_JOBS", "RITZ1_JOBS", "PYTEST_J", "RATCHETS_J", "REGRESSION_JOBS")}
    # Two jobs that boot at once split the host's pool by their boots, each
    # at least one guest, rather than each taking all of it.
    for width, counts, shares in [
            (6, {"build-all": 25, "ritz0-os": 1},
             {"build-all": 5, "ritz0-os": 1}),
            (4, {"a": 1, "b": 1}, {"a": 2, "b": 2}),
            (1, {"a": 3, "b": 1}, {"a": 1, "b": 1}),
            (8, {"a": 4, "c": 0}, {"a": 8}),
            (8, {}, {})]:
        assert ci_local.boot_pool_shares(width, counts) == shares, (width, counts)


@pytest.mark.integration
def test_the_handoff_script_refuses_what_it_cannot_hand_off(tmp_path):
    # scripts/toolchain-handoff.sh: no directory to use, no compilers to
    # pack, nothing (or not one thing) to seed from.  Each a named error,
    # never a pack of half a build or a seed of the wrong one.
    script = HERE.parent / "scripts" / "toolchain-handoff.sh"
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    base = {k: v for k, v in os.environ.items()
            if k not in ("RZ_TOOLCHAIN_HANDOFF", "RUNNER_TEMP")}
    handoff = tmp_path / "handoff"
    for why, argv, env, rc, says in [
            ("no directory", ["seed"], {}, 2, "set RZ_TOOLCHAIN_HANDOFF"),
            ("no subcommand", ["unpack"], {"RZ_TOOLCHAIN_HANDOFF": str(handoff)}, 2, "usage"),
            ("nothing built", ["pack"], {"RUNNER_TEMP": str(tmp_path)}, 1,
             "no projects/ritz/ritz1/build/ritz1_bootstrap"),
            ("nothing packed", ["seed"], {"RZ_TOOLCHAIN_HANDOFF": str(handoff)}, 1,
             "found 0; did the toolchain job run?")]:
        r = subprocess.run(["bash", str(script), *argv], cwd=repo, env={**base, **env},
                           capture_output=True, text=True)
        assert r.returncode == rc and says in r.stderr, (why, r.returncode, r.stderr)
    # the native rz goes with the compilers, or every job that
    # runs `./rz` builds it again.
    build = repo / "projects/ritz/ritz1/build"
    build.mkdir(parents=True)
    for compiler in ("ritz1_bootstrap", "ritz1"):
        (build / compiler).write_text("")
        (build / compiler).chmod(0o755)
    r = subprocess.run(["bash", str(script), "pack"], cwd=repo,
                       env={**base, "RZ_TOOLCHAIN_HANDOFF": str(handoff)},
                       capture_output=True, text=True)
    assert r.returncode == 1 and "no projects/rz/build/debug/rz" in r.stderr, r.stderr


@pytest.mark.integration
def test_the_handoff_carries_the_runtime_shims_the_native_rz_lowered(tmp_path):
    # The seeded rz.harland is current, so a seeded job's `./rz` never
    # lowers runtime/ritz_start.harland.x86_64.ll; whatever links that
    # object itself (rz's test_harland_ritzunit) needs the toolchain job's.
    script = HERE.parent / "scripts" / "toolchain-handoff.sh"
    repo = tmp_path / "repo"
    tools = repo / "projects/ritz/tools"
    tools.mkdir(parents=True)
    _git(repo, "init", "-q")
    # The key, the tarball and the seed are toolchain_tarball's and
    # toolchain_gate's own tests; here they only name the one key.
    (tools / "builder_src_key.py").write_text("print('k1')\n")
    (tools / "toolchain_tarball.py").write_text(
        "import pathlib, sys\n"
        "out = pathlib.Path(sys.argv[sys.argv.index('--out') + 1])\n"
        "(out / 'toolchain-k1.json').write_text('{}')\n"
        "rz = pathlib.Path(sys.argv[sys.argv.index('--rz') + 1])\n"
        "build = rz / 'projects/ritz/ritz1/build'\n"
        "print(sorted(p.name for p in build.iterdir()), file=sys.stderr)\n")
    (tools / "toolchain_gate.py").write_text("")
    built = {"projects/ritz/ritz1/build/ritz1_bootstrap": "bootstrap",
             "projects/ritz/ritz1/build/ritz1": "ritz1",
             "projects/rz/build/debug/rz": "rz",
             "projects/rz/build/.native-key": "k1"}
    shims = {f"projects/ritz/runtime/{shim}{suffix}": f"{shim}{suffix}"
             for shim in ("ritz_start.harland.x86_64.o", "ritz_start.x86_64.clang.o")
             for suffix in ("", ".source", ".producer")}
    for rel, text in {**built, **shims}.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
        (repo / rel).chmod(0o755)
    (repo / "projects/ritz/runtime/ritz_start.harland.x86_64.ll").write_text("tracked")
    env = {**{k: v for k, v in os.environ.items() if k != "RUNNER_TEMP"},
           "RZ_TOOLCHAIN_HANDOFF": str(tmp_path / "handoff")}
    # Across filesystems `cp -al` makes the directories and then fails; a
    # copy into what it left packed build/build, and every job rebuilt ritz1.
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "cp").write_text(
        '#!/bin/sh\n[ "$1" = -al ] && { mkdir -p "$3"; exit 1; }\n'
        f'exec {shutil.which("cp")} "$@"\n')
    (bindir / "cp").chmod(0o755)
    for path in (env["PATH"], f"{bindir}:{env['PATH']}"):
        r = subprocess.run(["bash", str(script), "pack"], cwd=repo,
                           env={**env, "PATH": path}, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        assert r.stderr.strip() == "['ritz1', 'ritz1_bootstrap']"
    for rel in shims:
        (repo / rel).unlink()
    r = subprocess.run(["bash", str(script), "seed"], cwd=repo, env=env,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert {rel: (repo / rel).read_text() for rel in shims if (repo / rel).exists()} == shims
    # An artifact that installs no compiler is an error, not a slow job.
    (repo / "projects/ritz/ritz1/build/ritz1").unlink()
    r = subprocess.run(["bash", str(script), "seed"], cwd=repo, env=env,
                       capture_output=True, text=True)
    assert r.returncode == 1 and "installed no" in r.stderr, r.stderr


@pytest.mark.integration
def test_parallel_runs_a_job_after_its_needs_with_a_share_and_the_handoff(
        tmp_path, monkeypatch, capsys):
    # first and loner start together on 12: 6 each.  left and right start
    # once first has passed, together (their barrier is crossed only if both
    # are alive at once), with loner still running (it waits for left): 3
    # running jobs, 4 each.  first and loner each boot once, so they split
    # the pool of 3: 2 and 1.  first packs into the run's one hand-off
    # directory and left finds it there; it is gone after the run.
    monkeypatch.delenv(ci_local.HANDOFF_ENV, raising=False)
    monkeypatch.setenv("RZ_GATE_JOBS", "12")
    monkeypatch.setenv("RZ_BOOT_POOL", "3")
    done, up = tmp_path / "first.done", tmp_path / "left.up"
    lr, rr = tmp_path / "left.ready", tmp_path / "right.ready"
    barrier = ("touch {me}; test -e " + str(done) + " && timeout 30 bash -c "
               "'until [ -e {peer} ]; do sleep 0.02; done'")
    _needs_jobs(
        tmp_path, monkeypatch,
        f=json.dumps(f"sleep 0.3; echo F=$RZ_GATE_JOBS/$PYTEST_J/$RZ_BOOT_POOL; "
                     f"echo HANDOFF=$RZ_TOOLCHAIN_HANDOFF; "
                     f"touch $RZ_TOOLCHAIN_HANDOFF/packed {done}"),
        l=json.dumps(barrier.format(me=lr, peer=rr)
                     + "; test -e $RZ_TOOLCHAIN_HANDOFF/packed"
                     + f" && echo L=$RZ_GATE_JOBS:$RZ_TOOLCHAIN_HANDOFF; touch {up}"),
        r=json.dumps(barrier.format(me=rr, peer=lr) + "; echo R=$RZ_GATE_JOBS"),
        o=json.dumps(f"echo O=$RZ_GATE_JOBS/$RZ_BOOT_POOL; timeout 30 bash -c "
                     f"'until [ -e {up} ]; do sleep 0.02; done'"))
    assert ci_local.main(["--parallel", "--job", "left", "--job", "right",
                          "--job", "loner"]) == 0
    out = capsys.readouterr().out
    assert "[ci-local] --job left needs first: running it too" in out
    assert "[ci-local] first passed: starting left, right" in out
    assert "all steps passed for: first, left, right, loner" in out
    assert "F=6/6/2" in out and "O=6/1" in out and "R=4" in out
    handoff = re.search(r"HANDOFF=(\S+)", out).group(1)
    assert f"L=4:{handoff}" in out
    assert not Path(handoff).exists(), "the hand-off directory outlived the run"


@pytest.mark.unit
def test_rz_parity_runs_beside_the_package_sweep_not_after_it():
    """The parity step (~600 s) ran after Test workspace (~1,000 s) in
    test-all, the gate's last job on most compiler trains.  Its own job,
    needing only the toolchain, runs it beside the sweep; every gate runs it
    (run-gate.sh's COMPILER_JOBS), and ci_local still skips its step when
    neither the closure nor rz changed."""
    jobs = yaml.safe_load(ci_local.WORKFLOW.read_text())["jobs"]
    owners = [name for name, job in jobs.items()
              if any(s.get("name") == ci_local.RZ_PARITY_STEP
                     for s in job.get("steps") or [])]
    assert owners == [ci_local.RZ_PARITY_JOB], owners
    assert jobs[ci_local.RZ_PARITY_JOB]["needs"] == ["toolchain"]
    assert ci_local.RZ_PARITY_JOB in ci_local.GATE_JOBS
    assert ci_local.RZ_PARITY_JOB in jobs["release-seed"]["needs"]


PARITY_FREED_WF = """\
jobs:
  quick:
    steps:
      - name: Quick
        run: timeout 30 bash -c 'until [ -e sweep-started ]; do sleep 0.02; done'
  sweep:
    steps:
      - name: Sweep
        run: |
          echo START=$RZ_GATE_JOBS/$(cat "$RZ_GATE_JOBS_FILE")
          touch sweep-started
          timeout 30 bash -c 'until [ "$(cat "$RZ_GATE_JOBS_FILE")" = 12 ]; do sleep 0.02; done'
          echo WIDENED=$(cat "$RZ_GATE_JOBS_FILE")
"""


@pytest.mark.integration
def test_parallel_raises_a_running_jobs_share_as_others_exit(
        tmp_path, monkeypatch, capsys):
    # The sweep ran on its start-time share (4 of ~28 CPUs on a compiler
    # train) for its whole run, though it ran alone for the last ~500 s.
    # quick and sweep start together on 12: 6 each, in RZ_GATE_JOBS and in
    # the job's jobs file.  When quick exits, sweep's file says 12.
    # quick waits for sweep to have read its share, however slow the host.
    wf = tmp_path / "main.yml"
    wf.write_text(PARITY_FREED_WF)
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    monkeypatch.setattr(ci_local, "REPO_ROOT", tmp_path)
    monkeypatch.setenv("RZ_GATE_JOBS", "12")
    assert ci_local.main(["--parallel", "--job", "quick", "--job", "sweep"]) == 0
    out = capsys.readouterr().out
    assert "START=6/6" in out and "WIDENED=12" in out, out


QUIET_BOOT_WF = """\
jobs:
  timing:
    steps:
      - name: Build image
        run: echo build >> {log}
      - name: Boot timed
        run: echo timed >> {log}; sleep 0.3; echo timed-end >> {log}
        env:
          GATE_QUIET: '1'
      - name: Boot timed too
        run: echo too >> {log}; sleep 0.3; echo too-end >> {log}
        env:
          GATE_QUIET: '1'
      - name: Boot other
        run: echo other >> {log}
      - name: E2E
        run: echo e2e >> {log}
  slow:
    steps:
      - name: Slow
        run: |
          timeout 30 bash -c 'until grep -q e2e {log}; do sleep 0.02; done'
          sleep 0.5
          echo slow >> {log}
"""


@pytest.mark.integration
def test_a_quiet_boot_runs_last_and_alone(tmp_path, monkeypatch, capsys):
    """A GATE_QUIET boot judges how late work runs, so load fails it: it runs
    after its job's other steps and, under --parallel, once every other job
    has exited.  Two of them run one after the other, however wide the pool.
    A second job with one could wait for the first for ever, so that gate is
    refused."""
    timed = ["timed", "timed-end", "too", "too-end"]
    log = tmp_path / "log"
    wf = tmp_path / "main.yml"
    wf.write_text(QUIET_BOOT_WF.format(log=log))
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    monkeypatch.setattr(ci_local, "REPO_ROOT", tmp_path)
    monkeypatch.setenv("RZ_BOOT_POOL", "2")
    assert ci_local.main(["--job", "timing"]) == 0
    assert log.read_text().split() == ["build", "other", "e2e", *timed]
    log.unlink()
    assert ci_local.main(["--parallel", "--job", "timing", "--job", "slow"]) == 0
    assert log.read_text().split() == ["build", "other", "e2e", "slow", *timed]
    assert "[ci-local] Boot timed: the host is quiet after" in capsys.readouterr().out
    wf.write_text(wf.read_text().replace(
        "      - name: Slow\n", "      - name: Boot slow\n        env: {GATE_QUIET: '1'}\n"))
    with pytest.raises(SystemExit, match="GATE_QUIET.*slow, timing|GATE_QUIET.*timing, slow"):
        ci_local.main(["--parallel", "--job", "timing", "--job", "slow"])


QUIET_TEST_WF = """\
jobs:
  timing:
    steps:
      - name: Timed test
        run: echo timed:$GATE_QUIET_TEST >> {log}
        env:
          GATE_QUIET: '1'
          GATE_QUIET_TEST: 'p/test/test_t.ritz'
      - name: Build image
        run: echo build >> {log}
  sweep:
    steps:
      - name: Test workspace
        run: |
          sleep 0.5
          echo sweep:${{RZ_GATE_EXCEPT:-all}} >> {log}
"""


@pytest.mark.integration
def test_the_sweep_leaves_out_a_timing_test_only_when_a_quiet_step_runs_it(
        tmp_path, monkeypatch):
    """A package test judged on time runs in a GATE_QUIET step, once every
    other job has exited, and not in the loaded sweep too.  The sweep keeps it
    in every run whose quiet step is not selected or is skipped."""
    log = tmp_path / "log"
    wf = tmp_path / "main.yml"
    wf.write_text(QUIET_TEST_WF.format(log=log))
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    monkeypatch.setattr(ci_local, "REPO_ROOT", tmp_path)
    monkeypatch.delenv("RZ_GATE_EXCEPT", raising=False)
    timed = "p/test/test_t.ritz"
    both = ["--parallel", "--job", "timing", "--job", "sweep"]
    for argv, ran in ((both, ["build", f"sweep:{timed}", f"timed:{timed}"]),
                      (["--job", "sweep"], ["sweep:all"]),
                      ([*both, "--skip", "Timed test"], ["build", "sweep:all"])):
        log.unlink(missing_ok=True)
        assert ci_local.main(argv) == 0
        assert log.read_text().split() == ran, argv


@pytest.mark.integration
def test_the_gate_runs_the_tcp_snapshot_budget_quietly(tmp_path):
    """main.yml's own commands, with a stub `./rz`: the sweep passes what it
    is told to leave out, and the quiet step runs that file, in every tier,
    unless the diff does not reach its package."""
    steps = ci_local.load_steps()
    quiet = [s for s in steps if ci_local.QUIET_TEST_ENV in s.env]
    assert [s.env[ci_local.QUIET_TEST_ENV] for s in quiet] == [
        "harland/netstack/test/test_tcp_snapshot.ritz"]
    step = quiet[0]
    assert ci_local.is_quiet(step) and not ci_local.tier_skips(step, "spec")
    assert step.job in ci_local.GATE_JOBS
    assert (ci_local.REPO_ROOT / "projects" / step.env[ci_local.QUIET_TEST_ENV]).is_file()

    rz = tmp_path / "rz"
    rz.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > argv\n')
    rz.chmod(0o755)

    def argv(s, **env):
        (tmp_path / "argv").unlink(missing_ok=True)
        base = {k: v for k, v in os.environ.items()
                if k not in (ci_local.PACKAGES_ENV, ci_local.EXCEPT_ENV)}
        subprocess.run(["bash", "-e", "-o", "pipefail", "-c", s.run], cwd=tmp_path,
                       env={**base, **s.env, **env}, check=True)
        out = tmp_path / "argv"
        return out.read_text().split("\n")[:-1] if out.exists() else None

    run = ["test", "harland/netstack", "test/test_tcp_snapshot.ritz", "--compiler", "ritz1"]
    assert argv(step) == run
    assert argv(step, **{ci_local.PACKAGES_ENV: "rz,harland/netstack"}) == run
    assert argv(step, **{ci_local.PACKAGES_ENV: "rz,harland"}) is None
    sweep = next(s for s in steps if s.name == ci_local.SWEEP_STEP)
    assert "--except" not in argv(sweep)
    swept = argv(sweep, **{ci_local.EXCEPT_ENV: "a/test/test_b.ritz"})
    assert swept[swept.index("--except") + 1] == "a/test/test_b.ritz"


@pytest.mark.unit
def test_the_boots_judged_on_timing_are_the_quiet_ones():
    """Each holds a time or a rate that the gate's own load moves past its
    limit.  A quiet boot adds its whole length to the gate's wall, so a boot
    joins this list only for that."""
    quiet = [s.run.split("projects/harland/tools/")[-1].strip()
             for s in ci_local.load_steps() if ci_local.is_boot_step(s.name) and ci_local.is_quiet(s)]
    assert sorted(quiet) == ["boot_suite.sh lx", "test_scaling_boot.sh",
                             "test_selfbuild_boot.sh",
                             "test_service_sched_boot.sh"]


@pytest.mark.unit
def test_write_share_replaces_the_file_whole(tmp_path):
    # rz reads the file while the gate rewrites it: a reader sees the old
    # count or the new one, never an empty or half-written file.
    path = tmp_path / "test-all.jobs"
    ci_local.write_share(path, 4)
    assert path.read_text() == "4\n"
    with open(path) as reading:
        ci_local.write_share(path, 28)
        assert reading.read() == "4\n", "rewritten in place, under a reader"
    assert path.read_text() == "28\n"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["test-all.jobs"]


@pytest.mark.integration
def test_a_job_whose_need_failed_never_starts(tmp_path, monkeypatch, capsys):
    # No --fail-fast: an independent job runs on; a dependent cannot, in
    # either runner.  Selecting it alone selects what it needs, first.
    ran = tmp_path / "dependent-ran"
    _needs_jobs(tmp_path, monkeypatch, f="exit 1",
                l=f"'touch {ran}'", r=f"'touch {ran}'")
    every = ["--job", "first", "--job", "left", "--job", "right", "--job", "loner"]
    for argv in (["--parallel"] + every, every):
        assert ci_local.main(argv) == 1, argv
        out = capsys.readouterr().out
        assert not ran.exists(), argv
        assert "[Boot o] START" in out, argv
        for job in ("left", "right"):
            assert f"  - [{job}] (not started: needs first, which did not pass)" in out
        assert "failed:\n  - [first] Boot f (exit 1)" in out
    assert ci_local.main(["--dry-run", "--job", "right"]) == 0
    out = capsys.readouterr().out
    assert out.index("[Boot f] START") < out.index("[R] START")
    assert "[L] START" not in out and "[Boot o] START" not in out


# the toolchain job builds ritz1_bootstrap, ritz1 and the native
# rz once and hands them on.  A job's log that shows one built anywhere else,
# or ritz1 linked twice, fails the gate: a hand-off that stopped working would
# otherwise cost only time, and nobody reads the time.
@pytest.mark.integration
def test_a_job_that_builds_ritz1_itself_fails_the_gate(tmp_path, monkeypatch, capsys):
    ritz1 = "=== Linking self-hosted ritz1 ===\n"
    stage1 = "=== Linking ritz1_bootstrap ===\n"
    native = "rz: building native rz (projects/rz) with rz0...\n"
    for job, log, says in [
            ("toolchain", stage1 + ritz1 + native, []),
            ("toolchain", stage1 + stage1 + ritz1, []),
            ("toolchain", "", []),
            ("test-all", "PKG PASS rz\n", []),
            ("toolchain", ritz1 + ritz1,
             ["[toolchain] linked ritz1 2 times (the gate builds it once)"]),
            ("test-all", native + stage1 + ritz1,
             ["[test-all] built ritz1_bootstrap (the toolchain job hands it off)",
              "[test-all] built ritz1 (the toolchain job hands it off)",
              "[test-all] built the native rz (the toolchain job hands it off)"])]:
        assert ci_local.compiler_builds(job, log) == says, (job, log)
    # And the gate reads every job's log for them.
    wf = tmp_path / "main.yml"
    wf.write_text("jobs:\n"
                  "  toolchain:\n    steps:\n      - name: Build\n"
                  "        run: echo '=== Linking self-hosted ritz1 ==='\n"
                  "  test-all:\n    needs: [toolchain]\n    steps:\n      - name: Test\n"
                  "        run: echo '=== Linking self-hosted ritz1 ==='\n")
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    monkeypatch.setattr(ci_local, "REPO_ROOT", tmp_path)
    assert ci_local.main(["--parallel", "--job", "test-all"]) == 1
    out = capsys.readouterr().out
    assert "  - [test-all] built ritz1 (the toolchain job hands it off)" in out
    assert "[toolchain] linked ritz1" not in out


# the compiler steps run only when a change moves ritz1's
# build closure (tools/compiler_closure.py; its own tests pin the verdict).
# With `--compiler-gate auto` (the default) and a base, an unchanged closure
# skips them and says so with both keys; packages, the OS image and its boots
# still run.  `run` (RZ_GATE_COMPILER=1) keeps every step, as does no base.
# --------------------------------------------------------------------------

CLOSURE_WF = """\
jobs:
  bootstrap:
    steps:
      - name: Build ritz1_bootstrap + ritz1
        run: echo build >> {log}
      - name: ritz1 unit suites
        run: echo ritz1unit >> {log}
      - name: Build every package with ritz1_bootstrap + ritz1
        run: echo sweep >> {log}
      - name: Test every package with ritz1
        run: echo pkgtest >> {log}
      - name: Build the OS image (ritz1)
        run: echo os >> {log}
      - name: Bootstrap chain + regression matrix
        run: echo matrix >> {log}
"""


@pytest.fixture
def closure(tmp_path, monkeypatch):
    log = tmp_path / "log"
    wf = tmp_path / "main.yml"
    wf.write_text(CLOSURE_WF.format(log=log))
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    state = {"changed": False, "asked": []}

    def fake(repo, base, tip="HEAD"):
        state["asked"].append(base)
        word = "changed" if state["changed"] else "unchanged"
        return ci_local.compiler_closure.Decision(
            state["changed"], [f"compiler closure {word}: K1 at T, K1 at base B"])

    monkeypatch.setattr(ci_local.compiler_closure, "decide", fake)
    state["ran"] = lambda: log.read_text().split() if log.exists() else []
    return state


@pytest.mark.integration
def test_an_unchanged_closure_skips_the_compiler_steps(closure, capsys):
    assert ci_local.main(["--job", "bootstrap", "--diff-base", BASE,
                          "--compiler-gate", "auto"]) == 0
    assert closure["asked"] == [BASE]
    assert closure["ran"]() == ["build", "sweep", "pkgtest", "os"]
    out = capsys.readouterr().out
    assert "compiler closure unchanged: K1 at T, K1 at base B" in out
    for name in ("ritz1 unit suites", "Bootstrap chain + regression matrix"):
        assert f"SKIPPED {name}: the compiler closure is unchanged" in out
        assert f"[bootstrap] {name}" in out[out.index("step timings:"):]


@pytest.mark.integration
def test_a_changed_closure_runs_every_compiler_step(closure, capsys):
    closure["changed"] = True
    assert ci_local.main(["--job", "bootstrap", "--diff-base", BASE,
                          "--compiler-gate", "auto"]) == 0
    assert closure["ran"]() == ["build", "ritz1unit", "sweep", "pkgtest", "os", "matrix"]
    assert "compiler closure changed: K1" in capsys.readouterr().out


@pytest.mark.integration
def test_the_compiler_steps_run_unless_auto_with_a_base(closure):
    for argv in (["--compiler-gate", "run", "--diff-base", BASE],  # RZ_GATE_COMPILER=1
                 ["--compiler-gate", "auto"],                      # no base: CI on main
                 []):                                              # the default, no base
        (Path(ci_local.WORKFLOW).parent / "log").unlink(missing_ok=True)
        assert ci_local.main(["--job", "bootstrap", *argv]) == 0
        assert closure["asked"] == [], argv
        assert closure["ran"]() == ["build", "ritz1unit", "sweep", "pkgtest", "os",
                                    "matrix"], argv


@pytest.mark.integration
def test_no_closure_check_when_no_compiler_step_would_run(closure):
    skips = [x for n in ci_local.COMPILER_STEPS for x in ("--skip", n)
             if n in CLOSURE_WF]
    assert ci_local.main(["--job", "bootstrap", "--diff-base", BASE,
                          "--compiler-gate", "auto", *skips]) == 0
    assert closure["asked"] == []


@pytest.mark.integration
def test_the_default_gate_skips_the_compiler_steps_on_an_unchanged_closure(closure):
    """AGAST #6104: a train with no compiler car pays for no compiler step."""
    assert ci_local.COMPILER_GATE_DEFAULT == "auto"
    assert ci_local.main(["--job", "bootstrap", "--diff-base", BASE]) == 0
    assert closure["asked"] == [BASE]
    assert closure["ran"]() == ["build", "sweep", "pkgtest", "os"]


@pytest.mark.unit
def test_every_compiler_step_is_a_gate_step_and_packages_are_not():
    """A renamed step would silently fall out of the skip; and the steps
    that always run (ritz1's build, the package sweeps under ritz1, ritzlib
    under ritz1, the OS image and its boots) must never be in it.  rz's
    parity with rz0 is one (AGAST #6104): it compares two implementations
    under ritz0, which a compiler gate proves; so are ritz0's OS image and
    its boot (AGAST #6107)."""
    steps = {s.name: s for s in ci_local.load_steps()
             if s.job in ci_local.GATE_JOBS}
    assert ci_local.RZ_PARITY_STEP in ci_local.COMPILER_STEPS
    assert steps[ci_local.RZ_PARITY_STEP].job == ci_local.RZ_PARITY_JOB
    for name in ci_local.COMPILER_STEPS:
        assert name in steps, name
    for name in steps:
        if name in ci_local.RITZ0_OS_STEPS:
            continue
        if (name.startswith(("Build ", "Boot ")) or "ritzlib" in name
                or "builder-matrix" in name):
            assert name not in ci_local.COMPILER_STEPS, name


@pytest.mark.integration
def test_a_step_ritz0_scope_reaches_from_outside_projects_ritz_still_runs(
        closure, monkeypatch, tmp_path, capsys):
    """The ritz0 suite and the differential read package trees the closure
    key does not cover (tools/ritz0_scope.py measures them); a change there
    that can reach the step keeps it, whatever the closure says.  A path
    inside projects/ritz is the closure key's to judge."""
    log = tmp_path / "log"
    step = ci_local.ritz0_scope.REGRESSION.name
    (tmp_path / "main.yml").write_text(f"""\
jobs:
  bootstrap:
    steps:
      - name: Build ritz1_bootstrap + ritz1
        run: echo build >> {log}
      - name: {step}
        run: echo regression >> {log}
""")
    for reach, ran in ((["projects/harland/kernel/a.ritz"], ["build", "regression"]),
                       (["projects/ritz/tools/x.py"], ["build"])):
        log.unlink(missing_ok=True)
        monkeypatch.setattr(
            ci_local.ritz0_scope, "decide",
            lambda repo, base, s=None, reach=reach: ci_local.ritz0_scope.Decision(
                False, [f"running {s.name}: {reach[0]} may reach it"], reach))
        assert ci_local.main(["--job", "bootstrap", "--diff-base", BASE,
                              "--compiler-gate", "auto"]) == 0
        assert closure["ran"]() == ran, reach
        out = capsys.readouterr().out
        outside = f"running {step}: {reach[0]} is outside the compiler closure"
        assert (outside in out) == (len(ran) == 2), out


# rz's parity with rz0 runs under ritz0 and is a compiler step,
# but it also compares two implementations of rz that live outside the
# compiler closure.  A change to either keeps it on an unchanged closure.
PARITY_WF = """\
jobs:
  test-all:
    steps:
      - name: Test workspace
        run: echo sweep >> {log}
      - name: rz parity with rz0 (ritz0)
        run: echo parity >> {log}
"""


PARITY_ROWS = [
    ("projects/rz/src/cli.ritz", ["sweep", "parity"]),
    ("rz0", ["sweep", "parity"]),
    ("tools/rz-routes", ["sweep", "parity"]),
    ("projects/harland/kernel/a.ritz", ["sweep"]),
]


@pytest.mark.integration
def test_rz_parity_runs_on_an_unchanged_closure_only_when_rz_or_rz0_changed(
        closure, monkeypatch, tmp_path, capsys):
    log = tmp_path / "log"
    (tmp_path / "main.yml").write_text(PARITY_WF.format(log=log))

    def check(path, ran):
        log.unlink(missing_ok=True)
        monkeypatch.setattr(ci_local.ritz0_scope, "changes",
                            lambda repo, base: [("M", path)])
        assert ci_local.main(["--job", "test-all", "--diff-base", BASE]) == 0
        assert closure["ran"]() == ran, closure["ran"]()
        out = capsys.readouterr().out
        step = ci_local.RZ_PARITY_STEP
        if len(ran) == 2:
            assert f"running {step}: {path} is one of its own inputs" in out, out
        else:
            assert f"SKIPPED {step}: the compiler closure is unchanged" in out, out

    assert_rows(check, [(path, (path, ran)) for path, ran in PARITY_ROWS])


@pytest.mark.integration
def test_rz_parity_runs_when_the_diff_cannot_be_listed(closure, monkeypatch, tmp_path):
    log = tmp_path / "log"
    (tmp_path / "main.yml").write_text(PARITY_WF.format(log=log))

    def broken(repo, base):
        raise subprocess.CalledProcessError(128, ["git", "diff"])
    monkeypatch.setattr(ci_local.ritz0_scope, "changes", broken)
    assert ci_local.main(["--job", "test-all", "--diff-base", BASE]) == 0
    assert closure["ran"]() == ["sweep", "parity"]


# --------------------------------------------------------------------------
# The proven-closure ledger (tools/compiler_ledger.py).  A
# compiler step that passed at a closure key is recorded; a later gate with
# `--ledger` and that key skips it even though the key moved from its base
# (a fix-forward train holding a compiler car).  A failed step is never
# recorded, `--compiler-gate run` (RZ_GATE_COMPILER=1) never reads the
# ledger, and the ritz0 OS image runs only when ritz0's own key moved.
# --------------------------------------------------------------------------

KEYS = ci_local.compiler_closure.Keys("c" * 40, "K2", "R2")


@pytest.fixture
def ledgered(closure, tmp_path, monkeypatch):
    """`closure`, with a changed closure keyed K2 (ritz0 R2) and a ledger in
    a throwaway repo with no remote."""
    from compiler_ledger import Proof
    repo = tmp_path / "ledger-repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    monkeypatch.setattr(ci_local, "LEDGER_REPO", repo)
    monkeypatch.setenv(ci_local.compiler_ledger.REMOTE_ENV, "none")
    monkeypatch.delenv(ci_local.compiler_ledger.DIR_ENV, raising=False)
    monkeypatch.delenv(ci_local.compiler_closure.FORCE_ENV, raising=False)
    monkeypatch.setattr(ci_local, "closure_keys", lambda: KEYS)
    closure["changed"] = True
    closure["ritz0_moved"] = True

    def fake(repo_, base, tip="HEAD"):
        closure["asked"].append(base)
        return ci_local.compiler_closure.Decision(
            True, ["compiler closure changed: K2 at T, K1 at base B"],
            tip_sha=KEYS.sha, tip_key=KEYS.closure, ritz0_key=KEYS.ritz0,
            ritz0_moved=closure["ritz0_moved"])

    monkeypatch.setattr(ci_local.compiler_closure, "decide", fake)
    closure["prove"] = lambda key, step, tier="train": ci_local.compiler_ledger.record(
        repo, [Proof(key, step, "a" * 40, "2026-12-18T10:00:00Z", tier)])
    closure["repo"] = repo
    closure["proofs"] = lambda: {
        (p.key, p.step, p.sha, p.tier)
        for p in ci_local.compiler_ledger.load(repo).proofs}
    return closure


@pytest.mark.integration
def test_a_proven_step_is_skipped_on_a_moved_closure(ledgered, capsys):
    ledgered["prove"]("K2", "ritz1 unit suites")
    assert ci_local.main(["--job", "bootstrap", "--diff-base", BASE, "--ledger"]) == 0
    assert ledgered["ran"]() == ["build", "sweep", "pkgtest", "os", "matrix"]
    out = capsys.readouterr().out
    assert ("SKIPPED ritz1 unit suites: compiler closure K2 proven at aaaaaaa "
            "(2026-12-18)") in out, out


@pytest.mark.integration
def test_a_proof_at_another_key_or_tier_skips_nothing(ledgered):
    ledgered["prove"]("K1", "ritz1 unit suites")              # the base's key
    ledgered["prove"]("K2", "Bootstrap chain + regression matrix", tier="spec")
    assert ci_local.main(["--job", "bootstrap", "--diff-base", BASE, "--ledger"]) == 0
    assert ledgered["ran"]() == ["build", "ritz1unit", "sweep", "pkgtest", "os", "matrix"]


@pytest.mark.integration
def test_without_ledger_the_ledger_is_neither_read_nor_written(ledgered):
    ledgered["prove"]("K2", "ritz1 unit suites")
    before = ledgered["proofs"]()
    assert ci_local.main(["--job", "bootstrap", "--diff-base", BASE]) == 0
    assert "ritz1unit" in ledgered["ran"]()
    assert ledgered["proofs"]() == before


@pytest.mark.integration
def test_a_gate_records_the_steps_that_passed_and_not_one_that_failed(
        ledgered, tmp_path, capsys):
    wf = tmp_path / "main.yml"
    wf.write_text(wf.read_text().replace("echo matrix >> ", "exit 1; echo "))
    assert ci_local.main(["--job", "bootstrap", "--diff-base", BASE, "--ledger"]) == 1
    assert ledgered["proofs"]() == {("K2", "ritz1 unit suites", KEYS.sha, "train")}
    assert "compiler ledger: recorded ritz1 unit suites at K2" in capsys.readouterr().out


@pytest.mark.integration
def test_a_gate_whose_compiler_steps_all_pass_proves_the_suites(ledgered):
    """Every compiler step keyed by the closure passed or was proven: the
    key is proven for planning too (compiler_closure.py --proven)."""
    ledgered["prove"]("K2", "ritz1 unit suites")
    assert ci_local.main(["--job", "bootstrap", "--diff-base", BASE, "--ledger",
                          "--tier", "release"]) == 0
    proofs = ledgered["proofs"]()
    assert ("K2", "Bootstrap chain + regression matrix", KEYS.sha, "release") in proofs
    assert ("K2", ci_local.compiler_ledger.SUITES, KEYS.sha, "release") in proofs


@pytest.mark.integration
def test_the_last_shard_to_record_proves_the_suites(ledgered):
    """A sharded gate (tools/shard_gate.py): each shard records only its own
    steps, and another shard's proofs land after this one loaded its ledger.
    The suites are judged on the ledger as it stands after this shard
    records, so whichever shard records last proves them."""
    stale = ci_local.compiler_ledger.load(ledgered["repo"])   # loaded at start
    ledgered["prove"]("K2", "ritz1 unit suites", tier="release")  # another shard
    timings = [("Bootstrap chain + regression matrix", 1.0, 0)]
    ci_local.record_proofs(ci_local.load_steps(), timings, KEYS, "release", stale)
    assert ("K2", ci_local.compiler_ledger.SUITES, KEYS.sha, "release") in ledgered["proofs"]()


@pytest.mark.integration
def test_a_gate_missing_a_compiler_job_proves_no_suites(ledgered, monkeypatch):
    """A step the gate never ran (its job not selected, run-gate.sh's
    userland plan) is not proven, so neither are the suites."""
    real = ci_local.load_steps
    monkeypatch.setattr(ci_local, "load_steps", lambda *a, **k: [
        *real(*a, **k), ci_local.Step("other", "ritz0 unit tests", "true", ".")])
    assert ci_local.main(["--job", "bootstrap", "--diff-base", BASE, "--ledger"]) == 0
    assert not any(step == ci_local.compiler_ledger.SUITES
                   for _, step, _, _ in ledgered["proofs"]())


@pytest.mark.integration
def test_force_runs_a_proven_step_and_still_records(ledgered):
    ledgered["prove"]("K2", "ritz1 unit suites")
    assert ci_local.main(["--job", "bootstrap", "--diff-base", BASE, "--ledger",
                          "--compiler-gate", "run"]) == 0
    assert "ritz1unit" in ledgered["ran"]()
    assert ("K2", "ritz1 unit suites", KEYS.sha, "train") in ledgered["proofs"]()


@pytest.mark.integration
def test_a_dirty_tree_or_a_dry_run_records_nothing(ledgered, monkeypatch, capsys):
    monkeypatch.setattr(ci_local, "closure_keys", lambda: None)
    assert ci_local.main(["--job", "bootstrap", "--diff-base", BASE, "--ledger"]) == 0
    assert ledgered["proofs"]() == set()
    assert "compiler ledger: nothing recorded" in capsys.readouterr().out
    monkeypatch.setattr(ci_local, "closure_keys", lambda: KEYS)
    assert ci_local.main(["--job", "bootstrap", "--diff-base", BASE, "--ledger",
                          "--dry-run"]) == 0
    assert ledgered["proofs"]() == set()


RITZ0_OS_WF = """\
jobs:
  ritz0-os:
    steps:
      - name: Build ritz1_bootstrap + ritz1
        run: echo build >> {log}
      - name: Build the OS image (ritz0)
        run: echo os0 >> {log}
"""


@pytest.mark.integration
def test_the_ritz0_os_image_runs_only_when_ritz0_itself_moved(ledgered, tmp_path, capsys):
    """A ritz1 or ritzlib car moves the closure but not ritz0: userland
    ritz0 cannot compile must not block it.  When ritz0 moved, the image
    runs once; the gate records it at ritz0's own key, and the next gate
    skips it as any proven step is skipped."""
    (tmp_path / "main.yml").write_text(RITZ0_OS_WF.format(log=tmp_path / "log"))
    step = "Build the OS image (ritz0)"
    for moved, ran in ((False, ["build"]), (True, ["build", "os0"]), (True, ["build"])):
        (tmp_path / "log").unlink(missing_ok=True)
        ledgered["ritz0_moved"] = moved
        assert ci_local.main(["--job", "ritz0-os", "--diff-base", BASE, "--ledger"]) == 0
        assert ledgered["ran"]() == ran, moved
        out = capsys.readouterr().out
        if not moved:
            assert f"SKIPPED {step}: ritz0's own sources are unchanged" in out, out
        elif ran == ["build"]:
            assert f"SKIPPED {step}: compiler closure R2 proven at ccccccc" in out, out
    assert {p for p in ledgered["proofs"]() if p[1] == step} == {("R2", step, KEYS.sha, "train")}


@pytest.mark.unit
def test_a_train_tier_gate_takes_the_ritz0_pre_pass_as_proof():
    """The train tier runs only the ritz0 suite's likely-first pre-pass; a
    passed pre-pass proves what that tier runs, never a release gate's."""
    full = next(s for s in ci_local.load_steps() if s.name == ci_local.PYTEST_STEP)
    prepass = ci_local.PYTEST_STEP + ci_local.PREPASS_SUFFIX
    assert ci_local.tier_skips(full, "train")
    assert ci_local.proof_names(full, "train") == [ci_local.PYTEST_STEP, prepass]
    assert ci_local.proof_names(full, "release") == [ci_local.PYTEST_STEP]
    other = ci_local.Step("j", "ritz1 unit suites", "true", ".")
    assert ci_local.proof_names(other, "train") == ["ritz1 unit suites"]



# The negative of the default `auto` gate: a diff that can
# break a compiler step must never skip it, or main goes red with no gate
# that saw it.  Judged end to end on a throwaway repo: the real closure key
# (tools/compiler_closure.py), the real diff listing and the real gate's
# steps; nothing stubbed.  ritz0_scope's `reach` is left empty, since it only
# ever adds steps.
GATE_TREE = {
    "projects/ritz/ritz0/ritz0.py": "x = 1\n",
    "projects/ritz/ritz1/src/main.ritz": "import ritzlib.io\n\nfn main() -> i32\n    0\n",
    "projects/ritz/ritzlib/io.ritz": "fn f() -> i32\n    0\n",
    "projects/ritz/ritzlib/net.ritz": "fn g() -> i32\n    0\n",
    "projects/ritz/test/t1/main.ritz": "fn main() -> i32\n    0\n",
    "projects/rz/src/main.ritz": "fn main() -> i32\n    0\n",
    "rz": "#!/bin/sh\n",
    "rz0": "#!/bin/sh\n",
    "tools/rz-routes": "build\n",
    "projects/prism/src/main.ritz": "fn main() -> i32\n    0\n",
    "docs/guide.md": "# guide\n",
}
EVERY_COMPILER_STEP = set(ci_local.COMPILER_STEPS)
# A closure diff that leaves ritz0's own sources alone keeps every compiler
# step but ritz0's OS image and its boot.
BUT_RITZ0_OS = EVERY_COMPILER_STEP - set(ci_local.RITZ0_OS_STEPS)
GATE_CASES = [
    # A compiler diff keeps every compiler step: parity, ritz1-unit,
    # enum layout, the matrix and the rest; ritz0's OS image only when
    # ritz0 itself moved.
    ("projects/ritz/ritz1/src/main.ritz", BUT_RITZ0_OS),
    ("projects/ritz/ritzlib/io.ritz", BUT_RITZ0_OS),   # ritz1 imports it
    ("projects/ritz/ritz0/ritz0.py", EVERY_COMPILER_STEP),
    ("projects/ritz/test/t1/main.ritz", BUT_RITZ0_OS),  # the matrix corpus
    # An rz or rz0 diff keeps rz's parity with rz0.
    ("projects/rz/src/main.ritz", {ci_local.RZ_PARITY_STEP}),
    ("rz", {ci_local.RZ_PARITY_STEP}),
    ("rz0", {ci_local.RZ_PARITY_STEP}),
    ("tools/rz-routes", {ci_local.RZ_PARITY_STEP}),
    # The control: a diff no compiler step reads skips them all, so the rows
    # above can tell a kept step from a skipped one.
    ("projects/ritz/ritzlib/net.ritz", set()),
    ("projects/prism/src/main.ritz", set()),
    ("docs/guide.md", set()),
]


def _git_in(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.mark.integration
def test_the_default_gate_never_skips_a_compiler_step_a_diff_can_break(
        tmp_path, monkeypatch):
    monkeypatch.delenv(ci_local.compiler_closure.FORCE_ENV, raising=False)
    repo = tmp_path / "repo"
    repo.mkdir()
    _git_in(repo, "init", "-q")
    _git_in(repo, "config", "user.email", "t@t")
    _git_in(repo, "config", "user.name", "t")
    for rel, text in GATE_TREE.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
    _git_in(repo, "add", "-A")
    _git_in(repo, "commit", "-qm", "base")
    monkeypatch.setattr(ci_local, "REPO_ROOT", repo)
    steps = [s for s in ci_local.load_steps() if s.job in ci_local.GATE_JOBS]
    assert EVERY_COMPILER_STEP <= {s.name for s in steps}
    for path, kept in GATE_CASES:
        (repo / path).write_text(GATE_TREE[path] + "# edited\n")
        _git_in(repo, "commit", "-qam", f"edit {path}")
        gate = ci_local.compiler_gate("HEAD^", "auto")
        out, lines = ci_local.scope_compiler_steps(steps, gate, "HEAD^", [], {})
        assert EVERY_COMPILER_STEP - set(out) == kept, (path, lines)


@pytest.mark.unit
def test_one_package_test_sweep_in_the_gate():
    """AGAST #6104: every package's tests run once per gate, under ritz1, in
    test-all, which every gate runs (run-gate.sh's COMPILER_JOBS).  A second
    `rz test --all` would test the same packages with the same compiler.
    A sweep narrowed by `--only` names another compiler (AGAST #7246),
    except the gate's own sweep, which a gate narrows to the packages its
    diff reaches (RZ_GATE_PACKAGES, AGAST #7359)."""
    gate_scoped = f'--only "${ci_local.PACKAGES_ENV}"'
    sweeps = [s for s in ci_local.load_steps()
              if re.search(r"(^|\s)\./rz test --all\b", s.run)]
    whole = [(s.job, s.name) for s in sweeps
             if "--only" not in s.run.replace(gate_scoped, "")]
    assert whole == [("test-all", ci_local.SWEEP_STEP)], whole
    for s in sweeps:
        if "--only" in s.run.replace(gate_scoped, ""):
            assert "--compiler ritz0" in s.run, (s.job, s.name)
    assert "selfhosted-test" not in ci_local.BOOTSTRAP_JOBS


@pytest.mark.unit
def test_ci_on_main_runs_the_compiler_steps_only_for_a_compiler_push():
    """main.yml mirrors --compiler-gate auto (AGAST #6104): the toolchain job
    asks tools/compiler_closure.py about the pushed range and publishes the
    verdict; each compiler step runs on it, or is release-only (a tag runs
    the whole gate).  The verdict step stands aside under ci_local, which
    decides for itself."""
    spec = yaml.safe_load(ci_local.WORKFLOW.read_text())
    toolchain = spec["jobs"]["toolchain"]
    out = toolchain["outputs"][ci_local.CI_COMPILER_GATE_OUTPUT]
    (verdict,) = [s for s in toolchain["steps"] if s.get("id") == "compiler-gate"]
    assert out == "${{ steps.compiler-gate.outputs.run }}"
    assert "tools/compiler_closure.py" in verdict["run"]
    assert 'if [ -z "${GITHUB_OUTPUT:-}" ]' in verdict["run"]
    cond = f"needs.toolchain.outputs.{ci_local.CI_COMPILER_GATE_OUTPUT} != 'false'"
    for s in ci_local.load_steps():
        if s.name in ci_local.COMPILER_STEPS:
            assert cond in s.if_ or ci_local.is_release_only(s), (s.name, s.if_)
            assert "toolchain" in spec["jobs"][s.job]["needs"], s.job


@pytest.mark.integration
def test_the_ci_compiler_gate_step_stands_aside_under_ci_local():
    spec = yaml.safe_load(ci_local.WORKFLOW.read_text())
    (verdict,) = [s for s in spec["jobs"]["toolchain"]["steps"]
                  if s.get("id") == "compiler-gate"]
    env = {k: v for k, v in os.environ.items() if k != "GITHUB_OUTPUT"}
    r = subprocess.run(["bash", "-c", verdict["run"]], cwd=ci_local.REPO_ROOT,
                       env={**env, **{k: str(v) for k, v in verdict["env"].items()}},
                       capture_output=True, text=True, timeout=30, check=False)
    assert r.returncode == 0, r.stderr
    assert "ci_local" in r.stdout


# --------------------------------------------------------------------------
# The boot shards.  On GitHub, build-all builds the workspace
# and the OS image once and hands them to the `boots` job, whose matrix
# shards run the boots side by side, each on a runner of its own.  The local
# gate keeps one boot pool: ci_local folds the shards' boots back into
# build-all, so its steps and their order are those of the one build-all job
# the shards came out of.
# --------------------------------------------------------------------------

# build-all's boots as the gate sees them, in declared order: the set the
# boot pool runs before and after the split.  A boot added to or dropped from
# the gate is a row here.
BOOT_STAGE_BOOTS = [
    'Boot harland under OVMF (native ESP + KVM, init Tier-1 suite)',
    'Boot harland under OVMF (GRUB-EFI, its reboot + Goliath 1 conversion, init Tier-1 suite)',
    'Boot the hardware-inventory stick under OVMF (dump ACPI/SMBIOS/PCI to the ESP)',
    'Boot harland with virtio-net + NVMe (MSI-X interrupt counter)',
    'Boot harland from NVMe (pattern read, initramfs, persist write)',
    'Boot harland from NVMe with 4 KiB LBAs (sector translation, RMW, PRP list)',
    'Boot harland from AHCI (initramfs, Tier-1, persist)',
    'Boot harland with an empty AHCI controller',
    'Boot harland on 2 CPUs (AP-issued NVMe command, per-CPU MSI-X)',
    "Boot harland on an SVM CPU and run the vm self-tests and lx's suite (a result per test)",
    'Boot harland with a VMX guest (hypercalls, timer, EPT)',
    'Boot harland with an SVM guest on KVM (hypercalls, timer, NPT, exception loops)',
    'Boot harland and run ntk under wx on VMX',
    'Boot harland with the initramfs on the ESP (no virtio-blk)',
    'Boot harland and run the smoke, core and crash suites (a result per test)',
    'Boot harland under power cuts (/var intact after each, scrub repairs a flipped block)',
    'Boot harland with a damaged /var (the scrub repairs it, damage is named by path)',
    'Boot the console suite (rzsh, ritz1, the toolchain, reboot)',
    'Boot the net suite (dig, resolvd, resolve, tempest, grab, rperf, sshd, deckard)',
    'Boot the net-e1000e suite (link up, dig, resolvd, no debugger)',
    'Boot the lan suite (dig and DNS end to end on fakelan)',
    'Boot the lan-e1000e suite (DNS end to end on fakelan)',
    "Boot harland and keep an adele room's session past a killed steven and a killed adele",
    "Boot harland and run Alpine's apk under lx on VMX (install, reboot, vfork storm, nginx)",
    'Boot harland and run apk, curl, wget, git, nc -l and a Prism build under lx on VMX',
    "Boot harland and run lx's vCPUs from runner APs on SVM (install, vfork storm)",
    "Boot harland and run Alpine's apk, curl, wget, git and nc -l under lx on SVM (every stage)",
    'Boot Indium and open an Alpine shell with linux',
    "Boot make shell's machine and run linux, then on a CPU with no VMX or SVM",
    'Boot a 20G desktop disk and check df shows it on /home and /var',
    'Boot indium on an encrypted volume (right and wrong passphrase, plain disk)',
    "Boot indium with its disk's key in a TPM (unattended, changed kernel, changed system)",
    'Boot harland off a root pool, and race spawns on it',
    'Boot indium for the first time and set it up (answer file, a person, EC2)',
    'Boot Indium through indium-run (answer file, reboot, a second run)',
    'Boot harland with svcd supervising a service from its manifest',
    'Boot harland with svcd keeping a root-critical service up',
    'Boot harland with svcd putting memory, CPU and process limits on jobs',
    'Boot harland and time requests to a marked service',
    'Boot harland with a service name handed over between two builds',
    'Boot harland with services started on demand',
    'Boot harland with svcd supervising and restarting netd',
    'Boot harland and scan for a WiFi access point on a simulated radio',
    'Boot harland capturing a ping in netd',
    'Boot harland over TCP on virtio-net (lossy bulk, HTTP, reset, timeout, accept, SYN flood)',
    'Boot harland over TCP on an e1000e (lossy bulk, HTTP, reset, timeout, accept, SYN flood)',
    'Boot the developer image with svcd in the shell and desktop modes',
    'Boot harland with netd on an igb PF and 2 SR-IOV VFs',
    'Boot harland with rperf on a NIC queue pair of its own',
    'Boot harland with two rperf servers each on an SR-IOV VF of its own',
    'Boot indium on a bridged LAN, lease from DHCP and ssh in by key',
    'Boot harland handing the NIC between two processes without a reset',
    'Boot harland giving a disk to one service after another',
    'Boot harland giving an NVMe disk to one service after another',
    'Boot harland giving a SATA disk to one service after another',
    'Boot harland with a disk driven from user space',
    'Boot harland with an NVMe disk driven from user space',
    'Boot harland with a SATA disk driven from user space',
    'Boot harland with a pool served by goliathd',
    "Boot harland handing a service's app exchanges over with the NIC",
    'Boot harland swapping netd live under traffic',
    'Boot indium and crash netd under rperf and ssh',
    'Boot harland to the console login and log in through authd',
    "Boot harland and run an account's own services past its logout and a reboot",
    "Boot indium and log in to the host's sshd with ssh-keygen and ssh from rzsh",
    'Boot harland with no serial port (framebuffer console, panic screen)',
    'Boot the laptop stick, built at its default size, and read its kernel log back',
    "Boot harland with the loader's splash and quiet (splash kept, panic screen)",
    'Boot into Prism (the session, no serial console)',
    'Boot into Prism (the session with COM1 on a file)',
    "Boot into Prism (the PS/2 session, the M1.5 split session, a live resize, and the app checks in one login)",
    "Boot into Prism (VGA fallback, sudo and a system update through the trusted prompt, DOOM and prismd)",
    "Boot into Prism (prismd's clients jamz, jamz-window, imgview, richtext and vidz, a result per test)",
    'Boot into Prism (/home across a reboot, vkcube, panda, a signing key trusted through the prompt and a package channel followed)',
    'Boot into Prism (the prism-image rebuild and dash)',
    'Boot into Prism (a scripted steven session builds the weather app)',
    'Boot into Prism (rzsh edited, built, installed, pushed and rolled back in a clone in the home)',
    'Boot into Prism on fakelan and ping a name from the terminal',
    'Boot harland with an APIC ID 256 CPU (MSI-X / I/O APIC destinations, VT-d and AMD-Vi remapping)',
    'Boot harland with xHCI + USB keyboards (enumeration on MSI-X events)',
    "Boot harland and read a USB mouse, a virtio tablet and a virtio mouse through the input syscalls",
    "Boot harland and type into rzsh on a USB keyboard, on a root port and behind a hub (no COM1)",
    'Boot harland and type into rzsh on a USB keyboard on plain MSI',
    'Boot harland and type into rzsh on a USB keyboard polled from the tick',
    "Boot Buddhafinger on harland's serial console (edit, save, reboot)",
    "Boot the dev box and build ritz1 on the guest (ritz1 -> rllvm -> rld), byte-identical to the host's build",
    "Boot the dev box and build release netd on the guest, byte-identical to the host's build",
    "Boot the dev box on 16, 8, 4, 2 and 1 CPUs and hold the build's scaling to its stored limits",
    'Boot the dev box and run rz test on each package of the native-passing set',
    ("Boot the dev box and package the reproducible set on the guest, "
     "byte-identical to Linux's packages"),
    'Boot the dev box, build netd on the guest and restart netd with it signed',
    'Boot the dev box, edit netd on the guest and swap it live under an ssh session',
]


def test_the_gate_boots_the_same_boots_in_build_all():
    steps = ci_local.load_steps()
    # A BOOT_SUITE_SHARDS step is its `[shard k/N]` boots here, one in main.yml.
    local = [re.sub(r" \[shard \d+/\d+\]$", "", s.name) for s in steps
             if s.job == "build-all" and ci_local.is_boot_step(s.name)]
    assert [n for i, n in enumerate(local) if i == 0 or local[i - 1] != n] == BOOT_STAGE_BOOTS
    # One stage: build-all ends in its boots, so they make one pooled group.
    build_all = [s for s in steps if s.job == "build-all"]
    assert build_all[-len(local):][0].name == BOOT_STAGE_BOOTS[0]
    assert ci_local.BOOT_SHARD_JOB not in ci_local.jobs_in(steps)


def test_main_yml_runs_the_boots_in_the_shard_job():
    spec = yaml.safe_load(ci_local.WORKFLOW.read_text())
    jobs = spec["jobs"]
    assert not [s for s in jobs["build-all"]["steps"]
                if ci_local.is_boot_step(str(s.get("name", "")))], "a boot left in build-all"
    shard = jobs[ci_local.BOOT_SHARD_JOB]
    assert shard["needs"] == ["build-all"]
    assert shard["strategy"]["fail-fast"] is False
    assert len(shard["strategy"]["matrix"]["shard"]) >= 2
    ids = [s["id"] for s in shard["steps"] if ci_local.is_boot_step(str(s.get("name", "")))]
    assert len(ids) == len(BOOT_STAGE_BOOTS) and len(set(ids)) == len(ids)
    names = {str(s.get("name", "")) for job in jobs.values() for s in job.get("steps", [])}
    assert set(ci_local.BOOT_SHARD_PLUMBING) <= names
    (plan,) = [s for s in shard["steps"] if s.get("id") == ci_local.BOOT_SHARD_PLAN_ID]
    assert "${{ strategy.job-index }}" in plan["run"] and "${{ strategy.job-total }}" in plan["run"]
    # Every job that waited on build-all's boots waits on the shards.
    for job, spec_ in jobs.items():
        needs = spec_.get("needs") or []
        if "build-all" in needs and job != ci_local.BOOT_SHARD_JOB:
            assert ci_local.BOOT_SHARD_JOB in needs, job
    assert ci_local.BOOT_SHARD_JOB in jobs["release-seed"]["needs"]


SHARD_WORKFLOW = """\
jobs:
  build-all:
    steps:
      - name: Build the OS image
        run: echo os
      - name: Hand the build to the boot shards
        run: echo pack
  ritz0-os:
    steps:
      - name: Boot r0
        run: echo r0
  boots:
    needs: [build-all]
    steps:
      - name: Unpack build-all's build
        run: echo unpack
      - name: Plan this shard's boots
        id: shard
        run: echo plan
      - name: Install test tools (QEMU)
        run: echo install
      - name: Boot a
        id: a
        if: contains(steps.shard.outputs.boots, ' a ')
        run: echo a
      - name: Boot b
        id: b
        if: contains(steps.shard.outputs.boots, ' b ') && (github.event.inputs.tier != 'spec')
        run: echo b
      - name: The OS image is build-all's (no boot rebuilt it)
        run: echo check
"""


def test_the_shards_fold_into_build_all(tmp_path):
    """A shard's boots and setup steps are build-all's, after its own steps,
    with the shard's clause gone from their `if:`; its plumbing, and
    build-all's hand-off, are GitHub's alone."""
    wf = tmp_path / "main.yml"
    wf.write_text(SHARD_WORKFLOW)
    got = [(s.job, s.name, s.if_, s.shard_id) for s in ci_local.load_steps(wf)]
    assert got == [
        ("build-all", "Build the OS image", "", None),
        ("build-all", "Install test tools (QEMU)", "", None),
        ("build-all", "Boot a", "", "a"),
        ("build-all", "Boot b", "github.event.inputs.tier != 'spec'", "b"),
        ("ritz0-os", "Boot r0", "", None),
    ]


def test_a_shard_step_the_fold_cannot_place_is_an_error(tmp_path):
    def row(step: str, says: str) -> None:
        wf = tmp_path / "main.yml"
        wf.write_text("jobs:\n  build-all:\n    steps:\n      - name: B\n        run: echo\n"
                      "  boots:\n    steps:\n" + step)
        with pytest.raises(ValueError, match=re.escape(says)):
            ci_local.load_steps(wf)

    assert_rows(row, [
        ("not a boot", ("      - name: E2E x\n        run: echo\n",
                        "boots's step 'E2E x' is not a boot")),
        ("no shard clause", ("      - name: Boot a\n        id: a\n        run: echo\n",
                             "'Boot a' runs on every shard")),
        ("clause names another", ("      - name: Boot a\n        id: a\n"
                                  "        if: contains(steps.shard.outputs.boots, ' b ')\n"
                                  "        run: echo\n",
                                  "'Boot a' runs on every shard")),
        ("not a GitHub step id", ("      - name: Boot a\n        id: 2a\n"
                                  "        if: contains(steps.shard.outputs.boots, ' 2a ')\n"
                                  "        run: echo\n",
                                  "'Boot a' runs on every shard")),
        ("no id", ("      - name: Boot a\n"
                   "        if: contains(steps.shard.outputs.boots, ' a ')\n"
                   "        run: echo\n",
                   "'Boot a' runs on every shard")),
    ])


def test_a_second_os_build_fails_the_gate():
    """Each OS image is built once, by its own job: a boot that rebuilt it
    (a stale or missing out/) cost the gate a build nobody sees."""
    r1 = "=== Building the OS layer with ritz1 ===\n"
    r0 = "=== Building the OS layer with ritz0 ===\n"

    def row(job: str, log: str, says: list[str]) -> None:
        assert ci_local.os_builds(job, log) == says

    assert_rows(row, [
        ("build-all once", ("build-all", "x\n" + r1, [])),
        ("ritz0-os once", ("ritz0-os", r0, [])),
        ("none", ("test-all", "PKG PASS rz\n", [])),
        ("build-all twice", ("build-all", r1 + r1,
                             ["[build-all] built the ritz1 OS image 2 times (the gate builds it once)"])),
        ("another job", ("test-all", r1,
                         ["[test-all] built the ritz1 OS image (build-all builds it)"])),
        ("ritz0's in build-all", ("build-all", r1 + r0,
                                  ["[build-all] built the ritz0 OS image (ritz0-os builds it)"])),
    ])


def test_shard_ids_deal_one_github_boot_per_id():
    """A suite step's local `[shard k/N]` boots are one GitHub boot: its id
    once, costing their sum; tier-skipped steps are dealt to no shard."""
    bc = ci_local.boot_costs

    def step(name, sid, if_=""):
        return ci_local.Step("build-all", name, "true", ".", if_=if_, shard_id=sid)

    def skips(s, tier):
        return tier == "train" and s.if_ == "release"

    def row(steps, tier, n, costs, want):
        assert bc.shard_ids(steps, tier, n, costs, skips) == want

    suite = [step("Boot s [shard 1/2]", "s"), step("Boot s [shard 2/2]", "s")]
    assert_rows(row, [
        ("suite is one id at its sum", (suite + [step("Boot a", "a"), step("Boot b", "b")],
                                         "train", 2, {"Boot s [shard 1/2]": 9,
                                                      "Boot s [shard 2/2]": 9,
                                                      "Boot a": 20, "Boot b": 15},
                                         [["a"], ["s", "b"]])),
        ("tier skip is no shard's", ([step("Boot a", "a"), step("Boot r", "r", "release")],
                                     "train", 2, {"Boot a": 5, "Boot r": 99}, [["a"], []])),
        ("unsharded steps are not boots", ([step("Install x", None), step("Boot a", "a")],
                                           "train", 1, {"Boot a": 5}, [["a"]])),
    ])


@pytest.mark.parametrize("tier", ci_local.TIERS)
def test_every_boot_runs_on_exactly_one_shard(tier, capsys):
    """The plan step's ids, over every shard, are the tier's boots once each."""
    want = sorted({s.shard_id for s in ci_local.load_steps()
                   if s.shard_id and not ci_local.tier_skips(s, tier)})
    for n in (1, 5):
        got = []
        for k in range(n):
            assert ci_local.boot_costs.main(["shard", "--index", str(k), "--of", str(n),
                                             "--tier", tier]) == 0
            (line,) = capsys.readouterr().out.splitlines()
            assert line.startswith("boots= ") and line.endswith(" "), line
            got += line.removeprefix("boots=").split()
        assert sorted(got) == want, (tier, n)


# --------------------------------------------------------------------------
# --shard-plan: the gate's jobs as <= N balanced sets, by the
# recorded job costs in tools/job_costs.toml (tools/shard_plan.py).  The
# manifest is what a sharded gate runs, so a job it drops is a job no host
# runs, and a job it lists twice runs twice.
# --------------------------------------------------------------------------

import shard_plan  # noqa: E402

SHARD_COSTS = {"first": 10.0, "left": 40.0, "right": 30.0, "loner": 20.0}


def _shard_manifest(capsys, argv):
    assert ci_local.main(argv) == 0
    return json.loads(capsys.readouterr().out)


@pytest.fixture
def sharded(tmp_path, monkeypatch):
    _needs_jobs(tmp_path, monkeypatch)
    monkeypatch.setattr(shard_plan, "load", lambda path=None: dict(SHARD_COSTS))
    monkeypatch.setattr(ci_local, "head_sha", lambda: "c0ffee")


def test_shard_plan_covers_the_single_host_job_set_once(sharded, capsys):
    """Each shard set, unioned, is the job set and order a single-host run
    selects: none dropped, none twice; N=1 is exactly that run."""
    def row(argv, n):
        ran = ci_local.main(argv + ["--dry-run"]) == 0
        order = list(dict.fromkeys(
            m.group(1) for m in re.finditer(r"^\[(\w+)\] \S", capsys.readouterr().out,
                                            re.M)
            if m.group(1) in SHARD_COSTS))
        m = _shard_manifest(capsys, argv + ["--shard-plan", str(n)])
        flat = [j for s in m["shards"] for j in s["jobs"]]
        assert ran and m["jobs"] == order, (m["jobs"], order)
        assert sorted(flat) == sorted(order), flat
        assert 1 <= len(m["shards"]) <= n and all(s["jobs"] for s in m["shards"])
        for s in m["shards"]:
            assert s["jobs"] == [j for j in order if j in s["jobs"]], s
        if n == 1:
            assert m["shards"][0]["jobs"] == order
    assert_rows(row, [
        ("one", (["--jobs"], 1)),
        ("two", (["--jobs"], 2)),
        ("more-than-jobs", (["--jobs"], 9)),
        ("needs-pulled-in", (["--job", "left", "--job", "loner"], 2)),
    ])


def test_shard_plan_is_deterministic_and_names_its_inputs(sharded, capsys):
    argv = ["--jobs", "--shard-plan", "2", "--tier", "spec", "--diff-base", "HEAD~3"]
    m = _shard_manifest(capsys, argv)
    assert _shard_manifest(capsys, argv) == m
    assert (m["format"], m["sha"], m["diff_base"], m["tier"]) == \
        (shard_plan.FORMAT, "c0ffee", "HEAD~3", "spec")
    # LPT: left|right ~ 40|30, then loner onto right, first onto left.
    assert [(s["jobs"], s["seconds"]) for s in m["shards"]] == \
        [(["first", "left"], 50), (["right", "loner"], 50)]
    # right needs first, which runs on the other shard.
    assert [s["needs"] for s in m["shards"]] == [[], ["first"]]
    assert m["needs"] == {"first": [], "left": ["first"], "right": ["first"],
                          "loner": []}


def test_shard_plan_refuses_fewer_than_one_shard(sharded, capsys):
    with pytest.raises(SystemExit):
        ci_local.main(["--jobs", "--shard-plan", "0"])


def test_lpt_partition_is_within_one_job_of_optimal():
    """On the recorded costs and a skewed fixture, the largest shard is at
    most one job over the best partition (found by brute force), and an
    unknown job costs as much as the longest known one."""
    import itertools

    def optimal(costs, n):
        jobs = list(costs)
        best = float("inf")
        for assign in itertools.product(range(n), repeat=len(jobs) - 1):
            loads = [0.0] * n
            for job, k in zip(jobs, (0, *assign)):
                loads[k] += costs[job]
            best = min(best, max(loads))
        return best

    def row(costs, n):
        sets = shard_plan.partition(list(costs), costs, n)
        worst = max(sum(costs[j] for j in s) for s in sets)
        opt = optimal(costs, n)
        assert worst <= opt + min(costs.values()), (worst, opt, sets)
    assert_rows(row, [
        ("recorded-4", (shard_plan.load(), 4)),
        ("recorded-3", (shard_plan.load(), 3)),
        ("skewed-3", ({"a": 7.0, "b": 7.0, "c": 6.0, "d": 6.0, "e": 5.0,
                       "f": 5.0, "g": 4.0, "h": 4.0}, 3)),
    ])
    assert shard_plan.cost_of("new-job", {"a": 3.0, "b": 9.0}) == 9.0


def test_shard_plan_on_the_real_gate_jobs(capsys, monkeypatch):
    """Every gate job has a recorded cost, and four shards of the real gate
    each predict at most a third of the whole."""
    monkeypatch.setattr(ci_local, "head_sha", lambda: "c0ffee")
    costs = shard_plan.load()
    assert set(ci_local.GATE_JOBS) <= set(costs), \
        "no job_costs.toml entry: tools/shard_plan.py refresh <gate logs>"
    argv = [a for j in ci_local.GATE_JOBS for a in ("--job", j)]
    m = _shard_manifest(capsys, argv + ["--shard-plan", "4"])
    total = sum(costs[j] for j in m["jobs"])
    assert len(m["shards"]) == 4
    assert max(s["seconds"] for s in m["shards"]) <= total / 3, m["shards"]


def test_job_costs_come_from_each_jobs_section_in_a_gate_log():
    """A job's cost is its section's first START to last END; a section
    with a failed step is no measurement, one over budget is."""
    log = "\n".join([
        "[ci-local] job section: broken",
        "[c] START 2026-12-17T18:00:00-08:00",
        "[c] END 2026-12-17T18:00:05-08:00 5.0s rc=1",
        "[ci-local] job section: fast",
        "[a] START 2026-12-17T18:00:00-08:00",
        "[a] END 2026-12-17T18:00:30-08:00 30.0s rc=0",
        "[b] START 2026-12-17T18:00:30-08:00",
        f"[b] END 2026-12-17T18:01:40-08:00 70.0s rc={ci_local.EXIT_BUDGET}",
        "concurrent jobs wall time: 100.0s (broken, fast)",
        "[z] START 2026-12-17T17:00:00-08:00",
    ])
    assert shard_plan.parse_runs(log) == {"fast": 100.0}
    assert shard_plan.p50_costs({"x": log}, {"broken": 9.0, "fast": 1.0}) == \
        {"broken": 9.0, "fast": 100.0}


# --------------------------------------------------------------------------
# --results PATH: each selected job's verdict as JSON, the record a sharded
# gate (tools/shard_gate.py) aggregates.  A job missing from it is a job
# with no verdict, which the sharded gate reruns rather than passes.
# --------------------------------------------------------------------------

def _results(path):
    data = json.loads(path.read_text())
    assert data["format"] == ci_local.RESULTS_FORMAT
    return data["jobs"], data["rc"]


@pytest.mark.integration
@pytest.mark.parametrize("parallel", [False, True], ids=["sequential", "parallel"])
def test_results_name_each_selected_jobs_verdict(tmp_path, monkeypatch, parallel):
    """A failed job, the job that needs it (never started) and a passing
    job each get their own verdict, under both runners."""
    _needs_jobs(tmp_path, monkeypatch, f="exit 1")
    out = tmp_path / "results.json"
    argv = ["--job", "left", "--job", "loner", "--results", str(out)]
    rc = ci_local.main(argv + (["--parallel"] if parallel else []))
    assert rc == 1
    assert _results(out) == ({"first": "fail", "left": "not-run",
                              "loner": "pass"}, 1)


@pytest.mark.unit
def test_job_verdicts_rank_failure_over_the_rest():
    jobs = ["a", "b", "c", "d", "e"]
    got = ci_local.job_verdicts(
        jobs,
        failures=["[a] Step (exit 1)", "[a] built ritz1 (the toolchain job hands it off)"],
        setup_errors=["[b] Boot (exit 3)", "[a] Other (exit 3)"],
        budgets=["[c] Budget (exit 6)", "[b] Budget (exit 6)"],
        not_run=["[d] (not started: needs a, which did not pass)"])
    assert got == {"a": "fail", "b": "setup", "c": "budget", "d": "not-run",
                   "e": "pass"}


# --------------------------------------------------------------------------
# The gate's QEMU starts, QEMU-seconds and boot-stage wall.
# --------------------------------------------------------------------------

QEMU_WF = """\
jobs:
  alpha:
    steps:
      - name: Boot two guests
        run: |
          . "{epoll}"
          qemu-system-x86_64 -machine none
          qemu-system-x86_64 -m 1G
          qemu-system-x86_64 -m 2G
      - name: Unit tests with a fake QEMU
        run: |
          . "{epoll}"
          qemu-system-x86_64 -m 1G
  beta:
    steps:
      - name: Boot one guest
        run: |
          . "{epoll}"
          qemu-system-x86_64 -m 1G
"""


@pytest.fixture
def exec_bin(tmp_path):
    """A directory a fake program on PATH can run from.

    tmp_path when its mount allows exec, else a fresh dir under
    exec_tmpdir's fallback (bangerang's /tmp is noexec).  A fake that can't
    run is skipped by the PATH lookup, which then finds the real program:
    a real `qemu-system-x86_64 -machine none` that waits on its console
    forever.  So when neither dir can run a file, fail now, saying why."""
    if exec_tmpdir.probe(tmp_path) is None:
        yield tmp_path / "bin"
        return
    fallback = exec_tmpdir.default_fallback()
    fallback.mkdir(parents=True, exist_ok=True)
    d = Path(tempfile.mkdtemp(prefix="fake_bin_", dir=fallback))
    try:
        why = exec_tmpdir.probe(d)
        if why is not None:
            pytest.fail(f"no exec-able dir for a fake program: {tmp_path} is noexec, "
                        f"and {why}; the real one on PATH would run instead")
        yield d / "bin"
    finally:
        shutil.rmtree(d, ignore_errors=True)


@pytest.mark.integration
@pytest.mark.parametrize("mode", [[], ["--parallel"]])
def test_the_gate_prints_its_qemu_starts_and_boot_wall(tmp_path, exec_bin, monkeypatch, capsys, mode):
    fake = exec_bin / "qemu-system-x86_64"
    fake.parent.mkdir()
    fake.write_text("#!/bin/sh\nsleep 0.3\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}{os.pathsep}{os.environ['PATH']}")
    outer = tmp_path / "outer.tsv"
    monkeypatch.setenv(ci_local.qemu_log.LOG_ENV, str(outer))
    wf = tmp_path / "main.yml"
    wf.write_text(QEMU_WF.format(epoll=ci_local.WORKFLOW.parents[2]
                                 / "projects/harland/tools/qemu_epoll.sh"))
    monkeypatch.setattr(ci_local, "WORKFLOW", wf)
    monkeypatch.setattr(ci_local, "REPO_ROOT", tmp_path)
    assert ci_local.main(["--job", "alpha", "--job", "beta", *mode]) == 0
    out = capsys.readouterr().out
    table = out[out.index("step timings:"):]
    assert re.search(r"Boot two guests .* rc=0  qemu: 2 starts, \d+\.\d s$", table, re.M), table
    assert re.search(r"Boot one guest .* rc=0  qemu: 1 start, \d+\.\d s$", table, re.M), table
    # Only a boot step's guests count: a unit test's fake is no boot.
    assert re.search(r"Unit tests with a fake QEMU .* rc=0$", table, re.M), table
    m = re.search(r"^boot stage: 3 QEMU starts, (\S+) QEMU-seconds, (\S+) s wall$", table, re.M)
    assert m, table
    assert float(m[1]) >= 0.9 and float(m[2]) >= 0.6
    # A gate run inside another's step keeps its guests out of the outer log.
    assert os.environ[ci_local.qemu_log.LOG_ENV] == str(outer) and not outer.exists()


@pytest.mark.integration
def test_a_gate_with_no_boot_prints_no_boot_stage(three_steps, capsys):
    ci_local.main([])
    out = capsys.readouterr().out
    assert "boot stage:" not in out and "qemu:" not in out
