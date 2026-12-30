#!/usr/bin/env python3
"""Self-tests for tools/smoke.py — the `make smoke` tier (AGAST #1803).

The smoke tier exists to say "fully broken" in under two minutes, so the
properties worth holding it to are the ones that would make it say "fine"
instead:

  * the canary list cannot rot silently: a canary renamed or deleted on disk
    fails the self-check, and so does a list shrunk below the floor (the
    "discovered, not listed, with a floor" rule from #1371, applied to a
    deliberately short list);
  * a failing step stops the run, and later steps do not run;
  * every step reports its wall time, and the summary names the failure;
  * the pytest subset is real: it collects hundreds of in-process tests,
    none of which needs a compiler build;
  * it is wired in where the ticket says: first in main.yml's bootstrap job,
    first in run-gate.sh's default command, and in the rz-iterate briefing.

Run with:
    python3 -m pytest projects/ritz/tools/test_smoke.py -q
"""

from __future__ import annotations

import importlib.util
import io
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
RITZ_ROOT = HERE.parent
REPO_ROOT = RITZ_ROOT.parent.parent
sys.path.insert(0, str(HERE))

import ci_local  # noqa: E402
import run_regression_matrix as matrix  # noqa: E402
import smoke  # noqa: E402


def _load_ritz0_conftest():
    spec = importlib.util.spec_from_file_location(
        "ritz0_conftest_for_smoke", RITZ_ROOT / "ritz0" / "conftest.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --------------------------------------------------------------------------
# Canary list
# --------------------------------------------------------------------------

@pytest.mark.unit
def test_load_canaries_ignores_comments_and_blanks(tmp_path):
    f = tmp_path / "c.txt"
    f.write_text("# header\n\ntest_a\n  test_b   # why b\n#test_c\n")
    assert smoke.load_canaries(f) == ["test_a", "test_b"]


@pytest.mark.unit
def test_canary_problems_clean_list_is_ok():
    assert smoke.canary_problems(["a", "b"], ["a", "b", "c"], floor=2) == []


@pytest.mark.unit
def test_canary_renamed_away_is_reported_by_name():
    # Negative control (d): a canary that is not discovered on disk.
    probs = smoke.canary_problems(["a", "gone"], ["a", "b"], floor=1)
    assert len(probs) == 1
    assert "gone" in probs[0]


@pytest.mark.unit
def test_canary_list_below_floor_fails():
    probs = smoke.canary_problems(["a"], ["a", "b"], floor=2)
    assert any("floor" in p for p in probs)


@pytest.mark.unit
def test_canary_duplicate_or_non_test_fails():
    probs = smoke.canary_problems(["a", "a"], ["a"], floor=1)
    assert any("twice" in p for p in probs)
    # NOT_TESTS entries are discovered as *.ritz but never run by the matrix.
    probs = smoke.canary_problems(["test_import_lib"], ["a"], floor=1)
    assert any("test_import_lib" in p for p in probs)


@pytest.mark.unit
def test_canary_regex_selects_exactly_the_list():
    rx = re.compile(smoke.canary_regex(["test_level1", "test_a.b"]))
    names = ["test_level1", "test_level10", "test_a.b", "test_aXb", "xtest_level1"]
    assert [n for n in names if rx.search(n)] == ["test_level1", "test_a.b"]


@pytest.mark.unit
def test_checked_in_canary_list_passes_against_disk():
    canaries = smoke.load_canaries(smoke.CANARY_FILE)
    assert smoke.canary_problems(canaries, matrix.discover_test_files()) == []
    assert len(canaries) >= smoke.CANARY_FLOOR >= 8


@pytest.mark.unit
def test_canaries_are_not_expected_failures():
    # A canary that is allowed to fail cannot report "broken".
    canaries = set(smoke.load_canaries(smoke.CANARY_FILE))
    for e in matrix.kf.load():
        if e.gate == "matrix":
            assert e.unit.partition("::")[0] not in canaries, e


# --------------------------------------------------------------------------
# Runner
# --------------------------------------------------------------------------

@pytest.mark.unit
def test_run_steps_stops_at_first_failure_and_reports_times():
    ran = []

    def ok(name):
        return lambda: ran.append(name) or 0

    steps = [
        smoke.Step("first", 5, ok("first")),
        smoke.Step("second", 5, lambda: ran.append("second") or 3),
        smoke.Step("third", 5, ok("third")),
    ]
    out = io.StringIO()
    rc = smoke.run_steps(steps, out=out)
    text = out.getvalue()
    assert rc != 0
    assert ran == ["first", "second"]
    assert re.search(r"first\s.*\d+\.\d s", text)
    assert re.search(r"second\s.*FAIL", text)
    assert "third" in text and "not run" in text


@pytest.mark.unit
def test_run_steps_all_green_returns_zero():
    out = io.StringIO()
    rc = smoke.run_steps([smoke.Step("only", 1, lambda: 0)], out=out)
    assert rc == 0
    assert "smoke passed" in out.getvalue()


@pytest.mark.unit
def test_run_steps_counts_an_exception_as_failure():
    def boom():
        raise RuntimeError("kaput")
    out = io.StringIO()
    assert smoke.run_steps([smoke.Step("x", 1, boom)], out=out) != 0
    assert "kaput" in out.getvalue()


@pytest.mark.unit
def test_step_order_is_the_design():
    # fast-iteration.md §4: cheapest, most-likely-broken first.
    assert [s.name for s in smoke.build_steps()] == [
        "exec-able TMPDIR", "timeout --signal=KILL", "check-no-s-strings", "regen-check", "pytest -m smoke",
        "build ritz1_bootstrap", "canary matrix", "ritz1 self-compile",
    ]


@pytest.mark.unit
def test_budgets_sum_within_two_minutes():
    assert sum(s.budget for s in smoke.build_steps()) <= 120


# --------------------------------------------------------------------------
# a noexec /tmp is a host problem, handled before any step runs
# --------------------------------------------------------------------------
# Every later step runs binaries from the temp dir.  The probe itself is
# tested in test_exec_tmpdir.py; here, smoke's use of it.

@pytest.mark.unit
def test_exec_tmpdir_step_switches_to_the_fallback(tmp_path, monkeypatch):
    bad = tmp_path / "noexec"
    bad.mkdir()
    fb = tmp_path / "fb"
    monkeypatch.setenv("TMPDIR", str(bad))
    monkeypatch.setattr(smoke.tempfile, "tempdir", None)

    def run(path):
        if Path(path).parent == bad:
            raise PermissionError(13, "Permission denied", path)
        return 0

    out = io.StringIO()
    try:
        assert smoke.exec_tmpdir_step(out=out, fallback=fb, exec_fn=run) == 0
        assert os.environ["TMPDIR"] == str(fb)
        assert "using" in out.getvalue() and str(fb) in out.getvalue()
    finally:
        smoke.tempfile.tempdir = None


@pytest.mark.unit
def test_exec_tmpdir_step_is_a_setup_error_when_nothing_runs(tmp_path, monkeypatch):
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setattr(smoke.tempfile, "tempdir", None)

    def run(path):
        raise PermissionError(13, "Permission denied", path)

    out = io.StringIO()
    try:
        rc = smoke.exec_tmpdir_step(out=out, fallback=tmp_path / "fb", exec_fn=run)
    finally:
        smoke.tempfile.tempdir = None
    assert rc == smoke.EXIT_SETUP
    assert "SETUP ERROR" in out.getvalue() and str(tmp_path) in out.getvalue()


# --------------------------------------------------------------------------
# `timeout --signal=KILL` must enforce its limit
# --------------------------------------------------------------------------
# uutils 0.2.x `timeout --signal=KILL 1s sleep 6` runs the full 6 s, so
# regression.sh's per-example run budgets silently stop existing and a hanging
# example hangs the gate. Smoke probes it first and calls it a SETUP ERROR.

def _fake_timeout(tmp_path, body: str) -> dict:
    """A PATH whose `timeout` is a shell script with `body`, then the real PATH."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "timeout"
    fake.write_text("#!/bin/sh\n" + body)
    fake.chmod(0o755)
    import os
    return {"PATH": f"{bindir}{os.pathsep}{os.environ.get('PATH', '')}"}


# Short probe parameters keep the tests fast; production uses 1s / 3 s.
FAST = {"limit": 0.2, "sleep": 1.5}


@pytest.mark.integration
def test_timeout_probe_passes_with_the_real_timeout():
    out = io.StringIO()
    assert smoke.timeout_kill_probe(out=out, **FAST) == 0
    assert "SETUP ERROR" not in out.getvalue()


@pytest.mark.integration
def test_timeout_probe_reports_setup_error_when_the_limit_is_ignored(tmp_path):
    # The uutils 0.2.x behaviour: ignore `--signal=KILL <limit>`, run the
    # command to completion, then exit 124 as if it had timed out -- so only
    # the wall time gives it away.
    env = _fake_timeout(tmp_path, 'shift 2\n"$@"\nexit 124\n')
    out = io.StringIO()
    rc = smoke.timeout_kill_probe(out=out, env=env, **FAST)
    text = out.getvalue()
    assert rc == smoke.EXIT_SETUP == 3
    assert "SETUP ERROR" in text
    assert "coreutils-from-gnu" in text  # names the fix


@pytest.mark.integration
def test_timeout_probe_passes_when_timeout_dies_by_sigkill_at_the_limit(tmp_path):
    # GNU `timeout --signal=KILL` (without --foreground) also
    # KILLs its own process group, so `timeout` itself dies by SIGKILL. A
    # shell reports 137; Python's returncode is -9. The limit WAS enforced.
    env = _fake_timeout(tmp_path, 'sleep "${2%s}"\nkill -KILL $$\n')
    out = io.StringIO()
    assert smoke.timeout_kill_probe(out=out, env=env, **FAST) == 0
    assert "SETUP ERROR" not in out.getvalue()


@pytest.mark.integration
def test_timeout_probe_reports_setup_error_when_sigkilled_after_the_limit(tmp_path):
    # Dying by SIGKILL is only accepted on time: the overrun check stays the
    # real test, so a timeout that ran the command out and then died fails.
    env = _fake_timeout(tmp_path, 'shift 2\n"$@"\nkill -KILL $$\n')
    out = io.StringIO()
    assert smoke.timeout_kill_probe(out=out, env=env, **FAST) == smoke.EXIT_SETUP
    assert "was not enforced" in out.getvalue()


@pytest.mark.integration
def test_timeout_probe_reports_setup_error_when_timeout_is_missing(tmp_path):
    out = io.StringIO()
    rc = smoke.timeout_kill_probe(out=out, env={"PATH": str(tmp_path)}, **FAST)
    assert rc == smoke.EXIT_SETUP
    assert "SETUP ERROR" in out.getvalue()


@pytest.mark.integration
def test_timeout_probe_reports_setup_error_when_the_command_is_not_killed(tmp_path):
    # Returns on time but never killed anything (exit 0): not a working timeout.
    env = _fake_timeout(tmp_path, "exit 0\n")
    out = io.StringIO()
    assert smoke.timeout_kill_probe(out=out, env=env, **FAST) == smoke.EXIT_SETUP
    assert "SETUP ERROR" in out.getvalue()


@pytest.mark.unit
def test_smoke_setup_error_exit_code_matches_ci_local():
    # run-gate.sh / ci_local read exit 3 as "the machine's fault".
    assert smoke.EXIT_SETUP == ci_local.EXIT_SETUP


@pytest.mark.integration
def test_self_compile_rejects_a_compiler_that_emits_garbage(tmp_path):
    fake = tmp_path / "fake_ritz1"
    fake.write_text('#!/bin/sh\n# args: <src> -o <out>\necho "not llvm" > "$3"\n')
    fake.chmod(0o755)
    rc = smoke.self_compile(fake, RITZ_ROOT / "ritz1" / "src" / "tokens_gen.ritz",
                            out=io.StringIO())
    assert rc != 0


@pytest.mark.integration
def test_self_compile_rejects_an_empty_module(tmp_path):
    # Valid IR with no function bodies is a compiler that dropped everything.
    fake = tmp_path / "fake_ritz1"
    fake.write_text('#!/bin/sh\nprintf "; empty\\n" > "$3"\n')
    fake.chmod(0o755)
    rc = smoke.self_compile(fake, RITZ_ROOT / "ritz1" / "src" / "tokens_gen.ritz",
                            out=io.StringIO())
    assert rc != 0


# --------------------------------------------------------------------------
# The ritz0 `smoke` marker
# --------------------------------------------------------------------------

@pytest.mark.unit
def test_smoke_files_all_exist():
    conftest = _load_ritz0_conftest()
    assert conftest.SMOKE_FILES, "SMOKE_FILES is empty"
    for rel in conftest.SMOKE_FILES:
        assert (RITZ_ROOT / "ritz0" / rel).is_file(), rel


@pytest.mark.integration
def test_smoke_marker_selects_in_process_tests_only():
    conftest = _load_ritz0_conftest()
    files = sorted(conftest.SMOKE_FILES)
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-m", "smoke",
         "-p", "no:cacheprovider", *files],
        cwd=RITZ_ROOT / "ritz0", capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    ids = [ln for ln in proc.stdout.splitlines() if "::" in ln]
    assert len(ids) >= 600, f"only {len(ids)} smoke tests collected"
    # Every listed file contributes: a file whose tests all fell out of the
    # marker is a rotted entry.
    for rel in files:
        assert any(i.startswith(rel + "::") for i in ids), f"{rel}: no smoke tests"
    # Nothing selected by -m smoke needs ritz1 built or is an integration test.
    proc2 = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q",
         "-m", "smoke and integration", "-p", "no:cacheprovider", *files],
        cwd=RITZ_ROOT / "ritz0", capture_output=True, text=True, timeout=300)
    assert not [ln for ln in proc2.stdout.splitlines() if "::" in ln]


@pytest.mark.unit
def test_smoke_marker_excludes_ritz1_fixture_users():
    conftest = _load_ritz0_conftest()

    class Item:
        def __init__(self, path, fixtures, markers=()):
            self.path = Path(path)
            self.fixturenames = list(fixtures)
            self._markers = set(markers)

        def get_closest_marker(self, name):
            return name if name in self._markers else None

    root = RITZ_ROOT / "ritz0"
    listed = root / conftest.SMOKE_FILES[0]
    assert conftest.is_smoke_item(Item(listed, ["tmp_path"]))
    assert not conftest.is_smoke_item(Item(listed, ["ritz1_bin"]))
    assert not conftest.is_smoke_item(Item(listed, ["ritz_start"]))
    assert not conftest.is_smoke_item(Item(listed, [], ["integration"]))
    assert not conftest.is_smoke_item(Item(root / "test_nonexistent_x.py", []))


# --------------------------------------------------------------------------
# run_regression_matrix: one run, two compilers
# --------------------------------------------------------------------------

@pytest.mark.unit
def test_matrix_accepts_a_compiler_list():
    assert matrix.parse_compilers("ritz0,ritz1_bootstrap") == ["ritz0", "ritz1_bootstrap"]
    assert matrix.parse_compilers("ritz1_bootstrap,ritz0") == ["ritz0", "ritz1_bootstrap"]
    assert matrix.parse_compilers("ritz0, ritz1") == ["ritz0", "ritz1"]
    assert matrix.parse_compilers("ritz1_bootstrap") == ["ritz1_bootstrap"]
    assert matrix.parse_compilers("all") == ["ritz0", "ritz1_bootstrap", "ritz1"]
    for bad in ("ritz0,ritz9", "", ","):
        with pytest.raises(ValueError):
            matrix.parse_compilers(bad)


# --------------------------------------------------------------------------
# Wiring
# --------------------------------------------------------------------------

@pytest.mark.unit
def test_smoke_is_a_make_target_and_first_gate_step_in_ci_toolchain_job():
    text = (RITZ_ROOT / "Makefile").read_text()
    assert re.search(r"^smoke:", text, re.M)
    assert re.search(r"^\t.*tools/smoke\.py", text, re.M)
    gates = [s for s in ci_local.load_steps()
             if s.job == "toolchain" and not s.is_setup]
    assert gates[0].name == "Smoke"
    assert gates[0].run.strip() == "make smoke"
    assert gates[0].workdir == "projects/ritz"


@pytest.mark.unit
def test_a_gates_smoke_builds_the_toolchain_jobs_compiler():
    """Under a gate (RZ_TOOLCHAIN_SEED_BASE), smoke's build is the toolchain
    job's own, toolchain-build.sh, so the job's build step finds it current
    instead of rebuilding over a ritz0 build.  Elsewhere it is make's
    default ritz1_bootstrap."""
    script = RITZ_ROOT / "scripts" / "toolchain-build.sh"
    cmd, _ = smoke.ritz1_build_command({"RZ_TOOLCHAIN_SEED_BASE": "0123abcd"})
    assert cmd == ["bash", str(script)]
    cmd, _ = smoke.ritz1_build_command({})
    assert cmd == smoke._make("ritz1_bootstrap")
    build = next(s for s in ci_local.load_steps()
                 if s.job == "toolchain" and s.name == "Build ritz1_bootstrap + ritz1")
    assert (REPO_ROOT / build.workdir / build.run.split()[-1]) == script, build.run


@pytest.mark.unit
def test_run_gate_runs_smoke_as_the_toolchain_jobs_first_step():
    """AGAST #1803: a broken commit fails in minutes.  AGAST #6103: smoke
    runs as the toolchain job's first step, in that job's checkout, so the
    ritz1_bootstrap it builds is the one the job hands off; run ahead of
    ci-local, in the gate's own tree, it was a build no job used.  Every job
    that compiles needs the toolchain job, so a red smoke still stops them
    all before they start.  The rest run to the end: one gate names every
    failure (RZ_GATE_FAIL_FAST=1 opts back into stopping at the first)."""
    text = (REPO_ROOT / ".claude" / "skills" / "rz-iterate" / "run-gate.sh").read_text()
    m = re.search(r'^CMD="\$\{RZ_GATE_CMD:-(.*)\}"$', text, re.M)
    assert m, "default RZ_GATE_CMD not found"
    # The default command, with what it runs: on one host or sharded, the
    # same ci-local args (CI_ARGS).
    runs = re.findall(r'^\s*RUN_CI="(.*)"$', text, re.M)
    args = re.search(r'^CI_ARGS="(.*)"$', text, re.M)
    assert runs and args, "RUN_CI / CI_ARGS not found"
    cmd = " ".join([m.group(1), *runs, args.group(1)]).replace('\\"', '"')
    assert "smoke" not in cmd and "Smoke" not in cmd, cmd
    assert "--fail-fast" not in cmd, cmd
    assert "${FAIL_FAST:+$FAIL_FAST }--parallel" in cmd, cmd
    assert '[[ "${RZ_GATE_FAIL_FAST:-0}" == 1 ]] && FAIL_FAST="--fail-fast"' in text
    compiler_line = next(line for line in text.splitlines()
                         if line.startswith("COMPILER_JOBS="))
    assert "--job toolchain" in compiler_line, compiler_line


@pytest.mark.unit
def test_rz_iterate_briefing_asks_for_smoke_before_gate():
    """AGAST #4580: a room runs smoke-plan.sh (smoke first, then its
    subsystems' targets) before REAP; the full suite (run-gate.sh) is the
    train's, named after it in ROOM.md."""
    # The room's rules moved from the briefing to ROOM.md.
    text = (REPO_ROOT / ".claude" / "skills" / "rz-iterate" / "ROOM.md").read_text()
    check_at = text.index("**Smoke-check your subsystems, in full**")
    run_at = text.index("smoke-plan.sh run", check_at)
    gate_at = text.index("run-gate.sh", check_at)
    assert run_at < gate_at
    # smoke-plan.sh always puts `make smoke` first.
    plan = (REPO_ROOT / ".claude" / "skills" / "rz-iterate" / "smoke-plan.sh").read_text()
    assert 'smoke)            echo "make -C projects/ritz smoke"' in plan
    assert re.search(r"^ORDER=\(smoke ", plan, re.M)


@pytest.mark.unit
def test_smoke_plan_tests_a_package_under_the_gates_sweep_compiler():
    """AGAST #5907: a room's `pkg:<p>` builds and tests the package under
    the compiler the gate sweeps every package's tests with (`./rz test
    --all --compiler <c>`), so a room cannot pass smoke on a compiler the
    gate no longer uses and then fail the gate."""
    sweeps = {m.group(1) for s in ci_local.load_steps()
              for m in [re.search(r"\./rz test --all --compiler (\S+)", s.run)] if m}
    assert len(sweeps) == 1, sweeps
    plan = (REPO_ROOT / ".claude" / "skills" / "rz-iterate" / "smoke-plan.sh").read_text()
    pkg = next(line for line in plan.splitlines() if line.lstrip().startswith("echo \"rc=0; kf()"))
    compilers = set(re.findall(r"--compiler (\w+)", pkg))
    assert compilers == sweeps, (compilers, sweeps)
    assert f"./rz test $p --compiler {sweeps.pop()}" in pkg
