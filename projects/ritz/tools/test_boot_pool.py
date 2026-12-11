#!/usr/bin/env python3
"""Self-tests for boot_pool.py — AGAST #5063 (G7), #5064 (G8).

The pool is only worth having if four things hold, so each has a test that
can actually go red:

  * chains keep their order -- a chain is one job, so its stages cannot
    interleave with anything else;
  * independent boots overlap -- two jobs take one job's wall time, not two;
  * one failure is reported with its log, and the other jobs still run
    (or, under --fail-fast, the unstarted ones are named, not dropped);
  * a stalled boot is a timeout result, not a hang.

Sizing is a rule with an injected host, so the host's real shape does not
decide the test's verdict.
"""

from __future__ import annotations

import subprocess
import sys
import threading
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import boot_pool  # noqa: E402


# --------------------------------------------------------------------------
# Sizing: from KVM and RAM headroom, with every host fact injected
# --------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _hermetic_pool_env(monkeypatch):
    """The sizing tests inject the host, so an ambient gate knob must not
    reach them: run under `RZ_GATE_JOBS=8` they would silently cap the
    width to 8.  The cap tests set the knob themselves."""
    for key in ("RZ_GATE_JOBS", "RZ_BOOT_POOL"):
        monkeypatch.delenv(key, raising=False)

def test_no_kvm_is_one_wide():
    """Without KVM the guests are TCG and compete with the gate's compiles."""
    assert boot_pool.pool_width(cpus=48, mem_available=10**12, is_kvm=False) == 1


def test_width_divides_cpus_by_vcpus_and_ram_by_guest_bytes():
    # 48 vCPU / 4 per guest = 12; 94 GiB / 2 GiB = 47, so the CPU rule binds.
    assert boot_pool.pool_width(cpus=48, mem_available=94 * 1024**3,
                               is_kvm=True) == 12
    # 8 vCPU / 4 = 2; only 5 GiB free / 2 GiB = 2, still 2.
    assert boot_pool.pool_width(cpus=8, mem_available=5 * 1024**3,
                               is_kvm=True) == 2
    # RAM binds: 4 vCPU fits 1 guest, 3 GiB fits 1.
    assert boot_pool.pool_width(cpus=4, mem_available=3 * 1024**3,
                               is_kvm=True) == 1


def test_width_is_never_zero():
    assert boot_pool.pool_width(cpus=1, mem_available=0, is_kvm=True) == 1


def test_explicit_override_wins(monkeypatch):
    monkeypatch.setenv("RZ_BOOT_POOL", "3")
    assert boot_pool.pool_width(cpus=48, mem_available=94 * 1024**3,
                               is_kvm=True) == 3
    assert boot_pool.pool_width(override=5, cpus=1, mem_available=0,
                               is_kvm=False) == 5


def test_gate_jobs_caps_the_width(monkeypatch):
    """The gate's own -j is the pool's ceiling too (AGAST #4971)."""
    monkeypatch.setenv("RZ_GATE_JOBS", "4")
    assert boot_pool.pool_width(cpus=48, mem_available=94 * 1024**3,
                               is_kvm=True) == 4


def test_mem_headroom_prefers_the_cgroup_cap(tmp_path):
    proc = tmp_path / "cgroup"
    proc.write_text("0::/room\n")
    root = tmp_path / "cg"
    (root / "room").mkdir(parents=True)
    (root / "room" / "memory.max").write_text(str(6 * 1024**3))
    (root / "room" / "memory.current").write_text(str(1024**3))
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemAvailable: 90000000 kB\n")
    head = boot_pool.mem_headroom_bytes(meminfo=meminfo, proc_cgroup=proc,
                                        root=root)
    # 6 GiB cap - 1 GiB charged - 768 MiB reserve.
    assert head == 6 * 1024**3 - 1024**3 - boot_pool.GATE_RESERVE_BYTES


def test_mem_headroom_falls_back_to_meminfo(tmp_path):
    proc = tmp_path / "cgroup"
    proc.write_text("no cgroup v2 line here\n")
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemAvailable: 4194304 kB\n")  # 4 GiB
    head = boot_pool.mem_headroom_bytes(meminfo=meminfo, proc_cgroup=proc,
                                        root=tmp_path / "nope")
    assert head == 4 * 1024**3 - boot_pool.GATE_RESERVE_BYTES


# --------------------------------------------------------------------------
# Chains, overlap, failure reporting, timeout
# --------------------------------------------------------------------------

def test_independent_boots_overlap(tmp_path):
    """Two 0.25 s boots at width 2 cost ~one boot's wall time, not two."""
    starts: list[float] = []
    import time

    def job(delay):
        def run():
            starts.append(time.monotonic())
            time.sleep(delay)
            return 0
        return run

    jobs = [boot_pool.BootJob("a", job(0.25)), boot_pool.BootJob("b", job(0.25))]
    t0 = time.monotonic()
    results = boot_pool.run_pool(jobs, 2)
    wall = time.monotonic() - t0
    assert [r.rc for r in results] == [0, 0]
    assert wall < 0.45, f"boots did not overlap: {wall:.2f}s for two 0.25s boots"
    assert max(starts) - min(starts) < 0.2, "one boot waited for the other"


def test_a_lane_runs_one_job_at_a_time_beside_the_others():
    """AGAST #6124: jobs that share a lane never overlap one another, but the
    lane overlaps the jobs outside it, and a free worker takes an outside job
    instead of idling behind a busy lane."""
    import time
    lock = threading.Lock()
    live: dict[str, int] = {"prism": 0}
    peak: dict[str, int] = {"prism": 0}
    spans: dict[str, tuple[float, float]] = {}

    def job(name, lane, delay):
        def run():
            t = time.monotonic()
            with lock:
                if lane:
                    live[lane] += 1
                    peak[lane] = max(peak[lane], live[lane])
            time.sleep(delay)
            with lock:
                if lane:
                    live[lane] -= 1
            spans[name] = (t, time.monotonic())
            return 0
        return run

    jobs = [boot_pool.BootJob("p1", job("p1", "prism", 0.2), lane="prism"),
            boot_pool.BootJob("p2", job("p2", "prism", 0.2), lane="prism"),
            boot_pool.BootJob("p3", job("p3", "prism", 0.2), lane="prism"),
            boot_pool.BootJob("other", job("other", None, 0.2))]
    results = boot_pool.run_pool(jobs, 3)
    assert [r.rc for r in results] == [0, 0, 0, 0]
    assert peak["prism"] == 1, "two jobs of one lane ran at once"
    assert spans["other"][0] < spans["p1"][1], "the lane held back an outside job"


def test_chain_stages_keep_their_order():
    """A chain is one job: its stages run in order even beside another boot."""
    import time
    order: list[str] = []
    lock = threading.Lock()

    def stage(label):
        with lock:
            order.append(label)
        time.sleep(0.02)
        return 0

    def chain():
        for label in ("first", "reboot", "after-faults"):
            rc = stage(label)
            if rc:
                return rc
        return 0

    def independent():
        time.sleep(0.01)
        stage("independent")
        return 0

    jobs = [boot_pool.BootJob("buddhafinger", chain,
                             chain=("first", "reboot", "after-faults")),
            boot_pool.BootJob("nvme", independent)]
    boot_pool.run_pool(jobs, 2)
    chain_seen = [x for x in order if x != "independent"]
    assert chain_seen == ["first", "reboot", "after-faults"]
    assert "independent" in order, "the independent boot never ran"


def test_one_failure_is_reported_with_its_log(capsys):
    def ok():
        return 0

    def bad():
        return 7

    jobs = [boot_pool.BootJob("Boot ok", ok, log="/logs/ok"),
            boot_pool.BootJob("Boot bad", bad, log="/logs/boot-bad.log")]
    results = boot_pool.run_pool(jobs, 2)
    assert [r.rc for r in results] == [0, 7]
    out = capsys.readouterr().out
    assert "Boot bad" in out and "exit 7" in out
    assert "/logs/boot-bad.log" in out, "a failure was reported without its log"


def test_fail_fast_does_not_start_new_jobs(capsys, tmp_path):
    """After a failure the unstarted jobs are named, not silently dropped."""
    marker = tmp_path / "second-ran"

    def bad():
        return 1

    def second():
        marker.write_text("ran")
        return 0

    jobs = [boot_pool.BootJob("Boot first", bad, log="/l/first.log"),
            boot_pool.BootJob("Boot second", second, log="/l/second.log")]
    results = boot_pool.run_pool(jobs, 1, stop_on_failure=True)
    assert results[0].rc == 1
    assert results[1].skipped
    assert not marker.exists(), "a job started after the pool had failed"
    out = capsys.readouterr().out
    assert "NOT RUN Boot second" in out


def test_a_stalled_boot_is_a_timeout_not_a_hang():
    """A subprocess timeout comes back as rc 124, and the pool returns."""
    import time

    def stalled():
        raise subprocess.TimeoutExpired("qemu-system-x86_64", 600)

    jobs = [boot_pool.BootJob("Boot stall", stalled, log="/l/stall.log")]
    t0 = time.monotonic()
    results = boot_pool.run_pool(jobs, 1)
    assert time.monotonic() - t0 < 2
    assert results[0].rc == 124
    assert results[0].timed_out


def test_a_timeout_prints_the_serial_tail_from_its_log_dir(capsys, tmp_path):
    """The gate's tree is deleted after the run, so a killed boot's last
    serial lines must reach the gate log itself."""
    log_dir = tmp_path / "08-boot"
    log_dir.mkdir()
    lines = [f"line {i}" for i in range(100)] + ["rzsh> rz run hello", "  compile src.main"]
    (log_dir / "shell.log").write_text("\r\n".join(lines) + "\r\n")

    def stalled():
        return 124

    boot_pool.run_pool([boot_pool.BootJob("Boot stall", stalled, log=str(log_dir))], 1)
    out = capsys.readouterr().out
    assert "TIMEOUT Boot stall" in out
    assert "shell.log" in out and "  compile src.main" in out, out
    assert "line 0\n" not in out, "the tail is the last lines, not the whole log"


def test_results_are_in_job_order_even_when_completion_is_not():
    import time

    def slow():
        time.sleep(0.15)
        return 0

    def fast():
        return 0

    jobs = [boot_pool.BootJob("slow", slow), boot_pool.BootJob("fast", fast)]
    results = boot_pool.run_pool(jobs, 2)
    assert [r.job.name for r in results] == ["slow", "fast"]


def test_the_cli_prints_the_width(capsys, monkeypatch):
    monkeypatch.setenv("RZ_BOOT_POOL", "2")
    assert boot_pool.main(["boot_pool.py"]) == 0
    assert capsys.readouterr().out.strip() == "2"


@pytest.mark.parametrize("bad", [["x", "y"]])
def test_cli_rejects_arguments(bad, capsys):
    assert boot_pool.main(["boot_pool.py", *bad]) == 2
