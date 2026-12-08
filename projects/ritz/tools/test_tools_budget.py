"""The tools/ suite's CPU-s budget (AGAST #5059).

The ritz0 suite has been held to `tools/test_budget.toml` since #3453:
`ritz0/cost_meter.py` measures each test file's CPU-seconds, and
`tools/check_test_budget.py` fails the gate on a slow file or suite.  tools/
had no such cap: the step grew ~350 s -> 458 s in four trains (epic #5056).
It now uses the same model against its own `tools/tools_budget.toml`, so
the same plugin, the same checker, and a cap sized from a measurement.

`make tools-unit` runs the suite; main.yml's tools step calibrates the host,
runs the same pytest with `--cost-report`, and checks it.  These tests pin
that wiring and that the budget still bites when a slow test is injected.

The ~100 s this ticket removed was not a budget matter: the msix boot-stub
file ran every one of the script's seven boots in each of its 145 tests, and
the default `BOOTS` grew 3 -> 5 -> 7 with the e1000e/e1000e-msi variants in
the same four trains.  tools/test_ci_msix_boot.py now names the boots a test
asserts; `test_a_test_runs_only_the_boot_it_asks_for_by_default` there holds
it.  This file is the cap that stops the next such growth.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

TOOLS = Path(__file__).resolve().parent
PKG = TOOLS.parent
REPO = PKG.parent.parent
MAIN_YML = REPO / ".github" / "workflows" / "main.yml"
BUDGET = TOOLS / "tools_budget.toml"
RITZ0 = PKG / "ritz0"

sys.path.insert(0, str(TOOLS))

import check_suite_count as csc  # noqa: E402
import check_test_budget as ctb  # noqa: E402
from case_table import assert_rows  # noqa: E402

BUDGET_ENV = ("RITZ_TEST_BUDGET_SCALE", "RITZ_TEST_BUDGET_PARTIAL")


@pytest.fixture(autouse=True)
def _hermetic_budget_env(monkeypatch):
    """These assert on scale-1, unpartial output (AGAST #4138's lesson):
    a host's `systemctl --user set-environment` must not reach them."""
    for k in BUDGET_ENV:
        monkeypatch.delenv(k, raising=False)


def report(files: dict[str, float], tests: dict[str, int] | None = None) -> dict:
    """A cost report as cost_meter writes it: per-file CPU-seconds."""
    tests = tests or {}
    return {
        "wall_s": 10.0,
        "files": {
            f: {"tests": tests.get(f, 1), "cpu_s": cpu, "wall_s": cpu}
            for f, cpu in files.items()
        },
    }


# --- the budget file ---------------------------------------------------------


@pytest.mark.unit
def test_real_tools_budget_loads_and_every_override_names_a_ticket():
    b = ctb.load_budget(BUDGET)
    assert b["calibration"]["reference_cpu_s"] > 0
    assert b["suite"]["cpu_s"] > 0
    assert b["suite"]["tests"] > 0
    assert b["file"]["default_cpu_s"] > 0
    for name, o in b["file"]["override"].items():
        assert int(o["ticket"]) > 0, name
        assert o["cpu_s"] > b["file"]["default_cpu_s"], (
            f"{name}: an override at or under the default does nothing; drop it")
        assert (TOOLS / name).is_file(), f"{name}: override for a missing file"


@pytest.mark.unit
def test_tools_budget_uses_the_same_reference_workload_as_ritz0():
    """cpu_calibrate.py times one fixed workload; its factor is a host
    property, so both budgets must divide by the same reference (or the
    tools caps silently move to another host's scale)."""
    ritz0 = float(ctb.load_budget(ctb.DEFAULT_BUDGET)["calibration"]["reference_cpu_s"])
    tools = float(ctb.load_budget(BUDGET)["calibration"]["reference_cpu_s"])
    assert tools == ritz0


# Measured on skronk: 651.3 CPU-s raw / factor 0.487 = 1,336.6 normalised,
# 3,437 tests, 231 files (AGAST #5059).  The 2026-11-30 train's enum-layout
# harness (#5383) and ci_local/budget tests (#5390, #5391) took it to 768.8
# raw / factor 0.500 = 1,537.6 normalised with 3,761 tests; that train capped
# it at 1,700 (AGAST #5422).  #5422 then measured those named cases as ~2,
# ~2 and ~6 CPU-s and found the overage was the compile-heavy cas cases, not
# them: consolidating their duplicate cold runs and sizing the concurrency
# rounds read 682.5 raw / factor 0.485 = 1,407.0 normalised, 3,825 tests.
# The 12-job gate host read higher -- 799.8 raw / factor 0.533 = 1,501.4
# normalised: its tools-tests job starts with no built compiler, so its tests
# pay builds a warm room skips, and 12 workers contend more than the
# calibration's copies.  The cap (1,600) is ~14% over the room reading, ~6.6%
# over the gate's, and still under the pre-#5422 1,700.  A gate host's own
# variance cannot red it, but real growth still can (the pre-fix suite was
# ~792 raw / 0.487 = ~1,627 normalised, and this cap would have caught it).
MEASURED_SUITE_CPU_S = 1407.0
# Collected with this ticket's tests: `pytest --collect-only -q tools/`.
# 2026-11-30: 3,629 on train tip 87600287dfae, when Aaron raised the cap to
# 3,800 (tools_budget.toml).
# 2026-12-01: 3,813 collected on the merged train over 82894d040 (main reads
# 3,761): new tools tests for the bulk-MCP skills, harland zoneinfo, x0
# builder packages, the compiler-name guard and ritz-sec among the cars.  The
# cap moved to 4,000 (+4.9%) to match the reading; the CPU cap is unchanged.
# 2026-12-01, #5422: 3,825 after its consolidations, which fold four tests
# into two.  The cap stays 4,000.
# 2026-12-03, #5629: 3,923 after six single-body matrices (test_counting_rule,
# test_signature, the byte-view predicates, the indium boot consumers, the
# per-input scope rows and the c-literal rows) became table rows in one test,
# each failure naming its row, plus the helper's own two tests.  The cap stays
# 4,000; the collapse is headroom.
MEASURED_TESTS = 3923
# The costliest file is test_cas_harness_and_inprocess_units.py.  #5059 read
# it at 153.5 raw / 0.487 = 315.2 normalised; by 2026-12-01 the trains' ritz0
# compile-cost growth took it to 179.5 raw / the pinned 0.497 = 361.2, which
# needed an override.  #5422 consolidated its four duplicate cold-run
# scenarios into one cold + one warm run: ~125 raw / 0.485 = ~257.5
# normalised, under the default, so the override is gone.  test_ci_msix_boot.py
# (the file #5059 cut) is the next hot one at ~132.
MEASURED_HOT_FILE_CPU_S = 257.5


@pytest.mark.unit
def test_real_budget_cpu_cap_sits_just_above_the_measured_cost():
    cap = float(ctb.load_budget(BUDGET)["suite"]["cpu_s"])
    assert MEASURED_SUITE_CPU_S <= cap <= MEASURED_SUITE_CPU_S * 1.35, (
        f"[suite] cpu_s = {cap}: set it to the measured cost plus ~15-30%")


@pytest.mark.unit
def test_real_budget_test_cap_sits_just_above_the_collected_count():
    cap = int(ctb.load_budget(BUDGET)["suite"]["tests"])
    assert MEASURED_TESTS < cap <= MEASURED_TESTS * 1.06, (
        f"[suite] tests = {cap}: set it to the collected count plus ~5%")


@pytest.mark.unit
def test_real_budget_default_clears_the_hottest_file():
    default = float(ctb.load_budget(BUDGET)["file"]["default_cpu_s"])
    assert MEASURED_HOT_FILE_CPU_S <= default <= MEASURED_HOT_FILE_CPU_S * 1.5, (
        f"[file] default_cpu_s = {default}: clear the hottest measured file "
        f"({MEASURED_HOT_FILE_CPU_S}) with room, without making a slow file free")


@pytest.mark.integration
def test_the_tools_suite_collects_under_its_test_cap():
    """The concrete red shape (AGAST #5634): `pytest --collect-only tools/`
    read 4,079 against a 4,000 cap, so main.yml's tools step ran the whole
    suite, passed every test, and then exited 6 from check_test_budget.py.
    #5629 collapsed six matrices to 3,923; this asserts the live collection
    stays under the cap, so the next matrix that grows past it fails as a
    named test rather than as a bare exit 6 after every test passed."""
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q",
         "-p", "no:cacheprovider", "tools/"],
        cwd=PKG, capture_output=True, text=True, timeout=300, check=False)
    assert r.returncode == 0, r.stdout + r.stderr
    # parse_count, not a bare regex: a parametrized id above the summary can
    # itself read "26800 tests collected" (test_check_suite_count.py), so the
    # count is the last match, as check_suite_count.py already reads it.
    collected = csc.parse_count(r.stdout)
    assert collected is not None, r.stdout[-2000:]
    cap = int(ctb.load_budget(BUDGET)["suite"]["tests"])
    assert collected <= cap, (
        f"tools/ collects {collected} tests, over the {cap} cap in "
        f"tools/tools_budget.toml: collapse a matrix into table rows "
        f"(docs/TESTING.md) before adding cases")


# --- it still bites ----------------------------------------------------------


def _suite_report(total: float, files: int = 20) -> dict:
    """A whole suite costing `total` CPU-s, spread so no file trips the
    per-file cap.  A whole report carries every budgeted file, overrides
    included: the checker rejects an override whose file is missing."""
    costs = {f"test_planted_{i}.py": total / files for i in range(files)}
    for name in ctb.load_budget(BUDGET)["file"].get("override", {}):
        costs[name] = 0.0
    return report(costs)


@pytest.mark.unit
def test_real_budget_goes_red_on_a_planted_cost_increase():
    b = ctb.load_budget(BUDGET)
    cap = float(b["suite"]["cpu_s"])
    assert ctb.check(_suite_report(cap), b) == []
    errs = ctb.check(_suite_report(cap * 1.01), b)
    assert len(errs) == 1 and errs[0].startswith("suite:"), errs


@pytest.mark.unit
def test_real_budget_goes_red_on_a_planted_slow_file():
    """A single injected file over the per-file cap fails, naming it."""
    b = ctb.load_budget(BUDGET)
    default = float(b["file"]["default_cpu_s"])
    r = _suite_report(10.0)
    assert ctb.check(r, b) == []
    r["files"]["test_planted_slow.py"] = {
        "tests": 1, "cpu_s": default * 1.01, "wall_s": default}
    errs = ctb.check(r, b)
    assert len(errs) == 1 and "test_planted_slow.py" in errs[0], errs


@pytest.mark.unit
def test_a_count_breach_exits_6_naming_the_count_and_cap(tmp_path, capsys):
    """AGAST #5634: the tools step's exit 6 was this checker's EXIT_BUDGET, not
    a pytest internal error -- pytest had passed 4,063 and exited 0.  A count
    breach must stay an explicit, named result: the cap, the count, and where
    to read the rule.  A silent exit would hide that from the gate log."""
    cap = int(ctb.load_budget(BUDGET)["suite"]["tests"])
    rep = report({f"test_planted_{i}.py": 0.1 for i in range(2)})
    # One more test than the cap; CPU stays under every other limit.
    rep["files"]["test_planted_0.py"]["tests"] = cap
    path = tmp_path / "cost.json"
    path.write_text(json.dumps(rep))
    rc = ctb.main([str(path), "--budget", str(BUDGET)])
    out = capsys.readouterr().out
    assert rc == ctb.EXIT_BUDGET == 6
    assert f"suite: {cap + 1} tests over its cap of {cap}" in out
    assert "Size the matrix to the rule" in out


# --- end to end: a planted slow test, through the plugin, red then green ------

PLANTED = '''
import subprocess, sys, time

def _burn(seconds):
    end = time.process_time() + seconds
    while time.process_time() < end:
        pass

def test_slow_in_process():
    _burn(0.6)

def test_slow_in_a_child():
    # CPU a child spends is the test's cost too: where a compile spends it.
    subprocess.run([sys.executable, "-c",
        "import time\\nend=time.process_time()+0.6\\n"
        "while time.process_time()<end: pass"], check=True)
'''


@pytest.mark.integration
def test_a_planted_slow_test_goes_red_under_a_tools_budget_then_green(tmp_path):
    """The ticket's test: inject a slow file, watch the tools budget go red
    on it, then pass under a budget it fits.  cost_meter is loaded exactly as
    tools/conftest.py loads it, and the checker is the one main.yml runs."""
    (tmp_path / "test_planted_slow.py").write_text(PLANTED)
    out = tmp_path / "cost.json"
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "--disable-plugin-autoload", "-p", "cost_meter",
         f"--cost-report={out}", "--rootdir", str(tmp_path), str(tmp_path)],
        cwd=tmp_path, capture_output=True, text=True, timeout=120, check=False,
        env={**os.environ, "PYTHONPATH": str(RITZ0)})
    assert r.returncode == 0, r.stdout + r.stderr
    rep = json.loads(out.read_text())
    slow = rep["files"]["test_planted_slow.py"]
    assert slow["tests"] == 2 and slow["cpu_s"] >= 1.1, slow

    # A budget from the real file, with the per-file cap tight enough to bite.
    b = ctb.load_budget(BUDGET)
    b["file"]["default_cpu_s"] = 0.8
    b["file"]["override"] = {}
    errs = ctb.check(rep, b, partial=True)
    assert len(errs) == 1 and "test_planted_slow.py" in errs[0], errs

    # The real budget clears it: the default is well above 1.2 CPU-s.
    assert ctb.check(rep, ctb.load_budget(BUDGET), partial=True) == []


# --- wiring -------------------------------------------------------------------


def _step_text(name: str) -> str:
    text = MAIN_YML.read_text()
    start = text.index(f"- name: {name}")
    end = text.index("\n      - name:", start + 1)
    return text[start:end]


def _tools_step() -> str:
    return _step_text("tools/ unit tests")


def _tools_budget_step() -> str:
    """AGAST #6099: the budget check split out of `tools/ unit tests` into its
    own step, so its exit code is GitHub's only signal for this check alone --
    a correctness regression in the step above still fails the job."""
    return _step_text("tools/ budget check")


@pytest.mark.unit
def test_tools_unit_tests_are_their_own_gate_job():
    """AGAST #5409: the suite is the bootstrap chain's largest step (~266 s of
    ~875 s at p50), so the gate's wall is that chain's.  It runs as its own
    job, beside build-all/test-all/bootstrap, and no longer in the chain."""
    jobs = yaml.safe_load(MAIN_YML.read_text())["jobs"]
    owners = [name for name, job in jobs.items()
              if any(s.get("name") == "tools/ unit tests"
                     for s in job.get("steps") or [])]
    assert owners == ["tools-tests"], owners
    bootstrap = ("toolchain", "compiler-suites", "selfhosted-build",
                 "selfhosted-test", "selfhosted-os")
    assert "tools/ unit tests" not in {
        s.get("name") for j in bootstrap for s in jobs[j]["steps"]}, (
        "tools/ unit tests is still a serial bootstrap step")


@pytest.mark.unit
def test_tools_conftest_loads_the_cost_meter():
    """`--cost-report` exists because the conftest loads ritz0's plugin."""
    text = (TOOLS / "conftest.py").read_text()
    plugins = text.split("pytest_plugins", 1)[1].splitlines()[0]
    assert '"cost_meter"' in plugins


@pytest.mark.unit
def test_gate_tools_step_publishes_durations_and_a_cost_report():
    step = _tools_step()
    line = next(ln for ln in step.splitlines() if "-m pytest" in ln)
    assert "tools/" in line
    # The same invocation `make tools-unit` makes, so the gate and a room
    # smoke run the same suite (test_tools_unit_xdist.py pins the recipe).
    assert "-n " in line and "--dist loadgroup" in line
    assert "--durations=" in line, "every gate log needs a --durations section"
    assert "--cost-report=tools/pytest-cost.json" in line


@pytest.mark.unit
def test_gate_tools_step_calibrates_then_runs_then_checks_with_the_budget():
    """Calibration and the pytest run share `tools/ unit tests`; the check
    (AGAST #6099) is the next step, after correctness has already passed."""
    run_step = _tools_step()
    chk_step = _tools_budget_step()
    run_lines, chk_lines = run_step.splitlines(), chk_step.splitlines()
    cal = next(i for i, ln in enumerate(run_lines) if "cpu_calibrate.py" in ln)
    run = next(i for i, ln in enumerate(run_lines) if "-m pytest" in ln)
    assert cal < run
    chk = next(i for i, ln in enumerate(chk_lines) if "check_test_budget.py" in ln)
    out = run_lines[cal].split("--out", 1)[1].split()[0].lstrip("=")
    assert f"--calibration {out}" in chk_lines[chk] or f"--calibration={out}" in chk_lines[chk]
    assert "--budget tools/tools_budget.toml" in chk_lines[chk]


def _tools_budget_run() -> str:
    """The parsed `run:` body of the `tools/ budget check` step (real bash,
    not a text slice with the surrounding YAML keys still attached)."""
    jobs = yaml.safe_load(MAIN_YML.read_text())["jobs"]
    step = next(s for s in jobs["tools-tests"]["steps"]
                if s.get("name") == "tools/ budget check")
    return step["run"]


@pytest.mark.integration
def test_gate_tools_step_hands_the_budget_scale_to_the_check_only():
    """AGAST #4138: the host scale is for the budget line, never for pytest.

    AGAST #6099: GitHub's own run of the budget-check step reddened
    `tools-tests` on a bare CPU-cap overrun (EXIT_BUDGET, 6) even though
    every test passed -- ci_local.py's is_budget_exit and train.sh's `land`
    already treat that as a BUDGET result, a train lands it, and main went
    red anyway. Only rc 6 is turned into a pass, with a visible
    `::warning::`; anything else (a 2 for "no calibration", a crash, ...)
    must still fail the step. tools/'s own collected-test cap
    (docs/TESTING.md, "has its own collected-test cap") counts each
    collected case: that shape check and each stubbed rc are table rows of
    this test, not tests of their own, so every row still runs and still
    names itself on failure, but the suite collects one case for all of
    them."""
    chk_step = _tools_budget_step()
    assert "unset RZ_TEST_BUDGET_SCALE RITZ_TEST_BUDGET_SCALE" in chk_step
    line = next(ln for ln in chk_step.splitlines() if "check_test_budget.py" in ln)
    assert 'RITZ_TEST_BUDGET_SCALE="$BUDGET_SCALE"' in line
    # The pytest run must not see it: it is a different step, with its own env.
    run_step = _tools_step()
    run = next(ln for ln in run_step.splitlines() if "-m pytest" in ln)
    assert "RITZ_TEST_BUDGET_SCALE" not in run
    assert "RITZ_TEST_BUDGET_SCALE" not in run_step

    # The step's own rc-swallowing shape, a static check over its text.
    assert "check_test_budget.py" in chk_step
    assert "rc=$?" in chk_step
    assert 'if [ "$rc" -eq 6 ]; then' in chk_step
    assert "::warning::" in chk_step
    assert 'exit "$rc"' in chk_step, "a non-budget rc must still fail the step"

    # The step's own shell logic, run directly: the rc translation is a few
    # lines of bash, cheap enough to run for real rather than merely grep
    # for. `python` is stubbed to the rc under test, so each row exercises
    # the step's own translation, not check_test_budget.py.
    body = _tools_budget_run()

    def shell_exits_as(stub_rc, want_rc):
        # `return`, not `exit`: a function's `exit` would quit the whole
        # script immediately (it is not a subshell), never reaching `rc=$?`.
        script = f'python() {{ return {stub_rc}; }}\n{body}\n'
        r = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
        assert r.returncode == want_rc, (stub_rc, r.stdout, r.stderr)
        if stub_rc == 6:
            assert "::warning::" in r.stdout, r.stdout

    assert_rows(shell_exits_as, [
        (f"python-rc={stub_rc} -> step-exit={want_rc}", (stub_rc, want_rc))
        for stub_rc, want_rc in ((6, 0), (0, 0), (2, 2), (1, 1))
    ])
