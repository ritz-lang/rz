"""Tests for tools/shard_gate.py: one gate's ci-local jobs as shards across
hosts, aggregated into the verdict a single-host gate would give.

The runners are fakes: a shard's run is (verdicts, rc, log, lost), which is
everything the coordinator reads from a real host.  The real runners'
transport (ssh, run-gate.sh) is driven through an injected `ssh` callable.
"""

from __future__ import annotations

import io
import subprocess
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import shard_gate  # noqa: E402
from shard_gate import ShardRun  # noqa: E402

LOCAL = shard_gate.LOCAL


def manifest(*shards: list[str], seconds: int = 600) -> dict:
    """A shard_plan manifest with these shard sets, no needs."""
    jobs = [j for s in shards for j in s]
    return {
        "format": 1, "sha": "c0ffee", "diff_base": None, "tier": "train",
        "jobs": jobs, "needs": {j: [] for j in jobs},
        "shards": [{"jobs": list(s), "seconds": seconds, "needs": []} for s in shards],
    }


class FakeRunner:
    """`run(host, jobs, label)` from a script: host -> a function of jobs
    giving a ShardRun.  Records every call; a host it has no script for
    passes every job."""

    def __init__(self, **by_host):
        self.by_host = {h.replace("_", "-"): f for h, f in by_host.items()}
        self.calls: list[tuple[str, list[str]]] = []
        self.lock = threading.Lock()

    def __call__(self, host: str, jobs: list[str], label: str) -> ShardRun:
        with self.lock:
            self.calls.append((host, list(jobs)))
        f = self.by_host.get(host)
        if f is None:
            return passing(host, jobs)
        return f(host, jobs)


def passing(host, jobs, rc=0):
    return ShardRun(host, list(jobs), {j: "pass" for j in jobs}, rc,
                    f"ran {' '.join(jobs)} on {host}\n", None)


def gate(m, hosts, runner, minutes=None, margin_s=600):
    out = io.StringIO()
    rc = shard_gate.gate(m, hosts, runner,
                         minutes_left=lambda h: (minutes or {}).get(h),
                         margin_s=margin_s, out=out)
    return rc, out.getvalue()


# --------------------------------------------------------------------------
# Aggregation: one verdict from every shard's results.
# --------------------------------------------------------------------------

@pytest.mark.unit
def test_all_shards_green_is_green_and_each_runs_on_its_host():
    m = manifest(["a", "b"], ["c"], ["d"])
    run = FakeRunner()
    rc, out = gate(m, ["h1", "h2"], run)
    assert rc == 0
    assert sorted(run.calls) == sorted([(LOCAL, ["a", "b"]), ("h1", ["c"]), ("h2", ["d"])])
    assert "[shard-gate] verdicts: a=pass b=pass c=pass d=pass" in out


@pytest.mark.unit
@pytest.mark.parametrize("verdict, want", [
    ("fail", 1), ("not-run", 1), ("setup", 3), ("budget", 6)])
def test_one_job_decides_the_gate_as_ci_local_would(verdict, want):
    """The exit a single-host ci_local gives for that job's verdict."""
    m = manifest(["a"], ["b"])

    def h1(host, jobs):
        r = passing(host, jobs, rc=want)
        r.verdicts["b"] = verdict
        return r
    rc, out = gate(m, ["h1"], FakeRunner(h1=h1))
    assert rc == want
    assert f"b={verdict}" in out


@pytest.mark.unit
def test_failure_outranks_setup_and_budget():
    m = manifest(["a"], ["b"], ["c"])
    scripted = {"a": "budget", "b": "setup", "c": "fail"}

    def by(host, jobs):
        return ShardRun(host, jobs, {j: scripted[j] for j in jobs}, 1, "", None)
    rc, _ = gate(m, ["h1", "h2"], FakeRunner(local=by, h1=by, h2=by))
    assert rc == 1


@pytest.mark.unit
def test_a_shards_wall_budget_exit_carries_through_a_green_gate():
    m = manifest(["a"], ["b"])
    rc, _ = gate(m, ["h1"], FakeRunner(h1=lambda h, j: passing(h, j, rc=7)))
    assert rc == shard_gate.EXIT_WALL_BUDGET


@pytest.mark.unit
def test_a_pulled_in_jobs_failure_on_another_shard_is_red():
    """A shard runs the jobs its set needs too (the toolchain job); a
    failure there is a failure of the gate even if its owner passed it."""
    m = manifest(["toolchain"], ["b"])

    def h1(host, jobs):
        # `b` passing beside it isolates the rule: its own verdict is green.
        return ShardRun(host, jobs, {"toolchain": "fail", "b": "pass"}, 1, "", None)
    rc, _ = gate(m, ["h1"], FakeRunner(h1=h1))
    assert rc == 1


@pytest.mark.unit
def test_a_shard_logs_identity_lines_cannot_pass_for_the_gates():
    """run-gate.sh --wait ends at the first `^EXIT=` and train.sh reads the
    last `^SHA=`: a remote shard's own trailer must not reach column 0."""
    m = manifest(["a"], ["b"])

    def h1(host, jobs):
        r = passing(host, jobs)
        r.log = "UNIT=ritz-gate-x\nSHA=deadbeef\n[ci-local] job section: b\nEXIT=0\n"
        return r
    rc, out = gate(m, ["h1"], FakeRunner(h1=h1))
    assert rc == 0
    lines = out.splitlines()
    assert not [ln for ln in lines if ln.startswith(("EXIT=", "SHA=", "UNIT="))]
    # The job sections stay as they are: shard_plan.py refresh reads them.
    assert "[ci-local] job section: b" in lines


@pytest.mark.unit
def test_one_host_is_one_shard_here():
    m = manifest(["a", "b"])
    run = FakeRunner()
    assert gate(m, [], run)[0] == 0
    assert run.calls == [(LOCAL, ["a", "b"])]


# --------------------------------------------------------------------------
# A lost shard never passes silently.
# --------------------------------------------------------------------------

@pytest.mark.unit
def test_a_vanished_host_s_jobs_rerun_here_and_the_rerun_decides():
    m = manifest(["a"], ["b", "c"])

    def h1(host, jobs):
        return ShardRun(host, jobs, None, None, "", "ssh to h1 failed 5 times in a row")
    for rerun_verdict, want in (("pass", 0), ("fail", 1)):
        calls = []

        def local(host, jobs):
            calls.append(list(jobs))
            if jobs == ["a"]:
                return passing(host, jobs)
            return ShardRun(host, jobs, {j: rerun_verdict for j in jobs},
                            0 if rerun_verdict == "pass" else 1, "", None)
        rc, out = gate(m, ["h1"], FakeRunner(local=local, h1=h1))
        assert rc == want, rerun_verdict
        assert ["b", "c"] in calls
        assert "LOST on h1: ssh to h1 failed 5 times in a row" in out
        assert "rerunning b c here" in out


@pytest.mark.unit
def test_partial_results_rerun_only_the_jobs_without_a_verdict():
    m = manifest(["a"], ["b", "c", "d"])

    def h1(host, jobs):
        return ShardRun(host, jobs, {"b": "pass"}, 0, "", None)
    run = FakeRunner(h1=h1)
    rc, out = gate(m, ["h1"], run)
    assert rc == 0
    assert (LOCAL, ["c", "d"]) in run.calls
    assert "no verdict for c d" in out


@pytest.mark.unit
def test_a_lost_rerun_leaves_the_gate_red():
    m = manifest(["a"], ["b"])

    def lost(host, jobs):
        return ShardRun(host, jobs, None, None, "", f"{host} gone")

    def local(host, jobs):
        return passing(host, jobs) if jobs == ["a"] else lost(host, jobs)
    rc, out = gate(m, ["h1"], FakeRunner(local=local, h1=lost))
    assert rc == 1
    assert "b=missing" in out


@pytest.mark.unit
def test_a_host_short_of_time_gets_no_shard():
    """A spot host with less time left than the shard's predicted wall plus
    the margin never starts it: the shard runs here."""
    m = manifest(["a"], ["b"], ["c"], seconds=1200)
    run = FakeRunner()
    # 1200 s + 600 s margin = 30 min: h1 has 29, h2 has 31, h3 says nothing.
    rc, out = gate(m, ["h1", "h2"], run, minutes={"h1": 29, "h2": 31})
    assert rc == 0
    hosts = {tuple(jobs): host for host, jobs in run.calls}
    assert hosts[("b",)] == LOCAL and hosts[("c",)] == "h2"
    assert "h1 has 29 min left" in out


@pytest.mark.unit
def test_a_host_whose_time_left_is_unknown_is_trusted():
    m = manifest(["a"], ["b"])
    run = FakeRunner()
    gate(m, ["h1"], run, minutes={})
    assert ("h1", ["b"]) in run.calls


# --------------------------------------------------------------------------
# The remote runner's control flow over an injected ssh.
# --------------------------------------------------------------------------

class FakeSsh:
    """ssh(host, verb, *args) -> (rc, stdout), scripted per verb; `wait`
    takes its codes from a list, one per call."""

    def __init__(self, waits, log="L\n", results='{"format": 1, "rc": 0, "jobs": {"b": "pass"}}',
                 start=(0, "/gates/x-shard1-c0ffee000000-1.log\n")):
        self.waits = list(waits)
        self.log, self.results, self.start = log, results, start
        self.verbs: list[str] = []

    def __call__(self, host, verb, *args):
        self.verbs.append(verb)
        if verb == "start":
            return self.start
        if verb == "wait":
            return self.waits.pop(0), ""
        if verb == "cat":
            if args[0].endswith(".results.json"):
                return (0, self.results) if self.results is not None else (1, "")
            return 0, self.log
        raise AssertionError(verb)


def remote(ssh):
    return shard_gate.RemoteRunner(ssh, sha="c0ffee", ref="rz-train/c0ffee", base="",
                                   name="x", ci_args=["--tier", "train"],
                                   pause=0)


@pytest.mark.unit
def test_remote_shard_waits_out_slices_then_reads_its_results():
    ssh = FakeSsh(waits=[124, 124, 0])
    r = remote(ssh)("h1", ["b"], "shard1")
    assert r.lost is None and r.verdicts == {"b": "pass"} and r.rc == 0
    assert ssh.verbs == ["start", "wait", "wait", "wait", "cat", "cat"]


@pytest.mark.unit
@pytest.mark.parametrize("waits, why", [
    ([255] * shard_gate.SSH_FAILS, "ssh to h1 failed"),
    ([124, 98], "died without a verdict"),
])
def test_remote_shard_is_lost_when_its_host_or_unit_goes(waits, why):
    r = remote(FakeSsh(waits=waits))("h1", ["b"], "shard1")
    assert r.verdicts is None and why in r.lost


@pytest.mark.unit
def test_remote_shard_that_cannot_start_is_lost():
    ssh = FakeSsh(waits=[], start=(1, "error: origin rz-train/c0ffee is gone\n"))
    r = remote(ssh)("h1", ["b"], "shard1")
    assert "could not start" in r.lost
    assert ssh.verbs == ["start"]


@pytest.mark.unit
def test_remote_shard_without_a_results_file_has_no_verdicts():
    r = remote(FakeSsh(waits=[1], results=None))("h1", ["b"], "shard1")
    assert r.verdicts is None and r.lost is None and r.rc == 1


@pytest.mark.unit
def test_shard_args_drop_the_gates_own_job_selection():
    args = ["--tier", "train", "--parallel", "--job", "a", "--job=b",
            "--diff-base", "abc", "--results", "x"]
    assert shard_gate.shard_args(args) == ["--tier", "train", "--parallel",
                                           "--diff-base", "abc"]


@pytest.mark.unit
def test_exit_codes_are_ci_locals():
    import ci_local
    assert (shard_gate.EXIT_SETUP, shard_gate.EXIT_BUDGET, shard_gate.EXIT_WALL_BUDGET) \
        == (ci_local.EXIT_SETUP, ci_local.EXIT_BUDGET, ci_local.EXIT_WALL_BUDGET)
    assert set(ci_local.JOB_VERDICTS) == {"pass", "fail", "not-run", "setup", "budget"}


@pytest.fixture
def fake_ssh(tmp_path):
    """An `ssh` that drops the host and runs the command here, stdin and all.
    It prints what a host's login profile may (bangerang's pyenv.sh: "pyenv:
    cannot rehash ..."), which must never reach a verb's output."""
    ssh = tmp_path / "ssh"
    ssh.write_text('#!/usr/bin/env bash\nshift\necho "pyenv: cannot rehash"\n'
                   'echo "motd noise" >&2\nexec bash -c "$1"\n')
    ssh.chmod(0o755)
    return shard_gate.ssh_call([str(ssh)], timeout_s=30)


@pytest.mark.integration
def test_remote_sh_cat_and_left_over_ssh(fake_ssh, tmp_path):
    f = tmp_path / "x.results.json"
    f.write_text('{"format": 1, "rc": 0, "jobs": {"b": "pass"}}')
    assert fake_ssh("h", "cat", str(f)) == (0, f.read_text())
    assert fake_ssh("h", "cat", str(tmp_path / "none"))[0] != 0
    rc, out = fake_ssh("h", "left")
    assert rc == 0 and out.strip()  # a number on a spot host, else `-`


@pytest.mark.integration
def test_remote_sh_start_refuses_a_ref_that_is_not_the_sha(fake_ssh, tmp_path, monkeypatch):
    """The shard must test exactly the gate's commit."""
    origin = tmp_path / "origin"
    subprocess.run(["git", "init", "-q", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "-C", str(origin), "-c", "user.name=t", "-c", "user.email=t@t",
                    "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True)
    monkeypatch.setenv("RZ_SHARD_REPO", str(clone))
    monkeypatch.setenv("HOME", str(tmp_path))
    rc, out = fake_ssh("h", "start", "main", "0" * 40, "", "t-shard1", "true")
    assert rc != 0 and "not " + "0" * 40 in out
