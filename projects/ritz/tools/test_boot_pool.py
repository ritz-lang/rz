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


@pytest.mark.parametrize("pending, running, want", [
    (["p", "p", None], [], 0),
    (["p", "p", None], ["p"], 2),            # an outside job is pending: one wide
    (["p", "q"], ["p"], 1),                  # so is another lane's
    (["p", "q"], ["p", "q"], None),
    (["p", "p"], ["p", None, None], 0),      # outside jobs only running: drained
    (["p", "p"], ["p", "p"], 0),
    (["p", "p"], ["p", "p", "p"], None),     # three at most
])
def test_a_lane_is_one_wide_until_only_its_jobs_are_pending(pending, running, want):
    assert boot_pool.next_job(pending, running) == want


def test_a_drained_pool_widens_the_lane():
    """run_pool keeps a lane to one job while an outside job is pending, then
    runs three at once and never more, though five workers are free.

    The lane's jobs come first in job order, `o1` ends at once, and every
    other running job waits for `o5`: so a lane job started while `o5` was
    pending shows up before it in `starts`.  Each lane job then waits until
    three are in flight, which a one-wide lane never reaches."""
    import time
    lock = threading.Lock()
    starts: list[str] = []
    live = peak = 0
    last_outside = threading.Event()
    three = threading.Barrier(3, timeout=10)

    def outside(name):
        def run():
            with lock:
                starts.append(name)
            if name == "o5":
                last_outside.set()
            return 0 if name == "o1" or last_outside.wait(10) else 1
        return run

    def in_lane(name):
        def run():
            nonlocal live, peak
            with lock:
                starts.append(name)
                live += 1
                peak = max(peak, live)
            try:
                three.wait()
                time.sleep(0.05)  # a fourth job would start meanwhile
            finally:
                with lock:
                    live -= 1
            return 0
        return run

    jobs = [boot_pool.BootJob(n, in_lane(n), lane="prism")
            for n in ("p1", "p2", "p3", "p4", "p5", "p6")]
    jobs += [boot_pool.BootJob(n, outside(n)) for n in ("o1", "o2", "o3", "o4", "o5")]
    results = boot_pool.run_pool(jobs, 5)
    before = starts[:starts.index("o5")]
    assert [n for n in before if n.startswith("p")] == ["p1"], starts
    assert [r.rc for r in results] == [0] * len(jobs), "the lane never ran three at once"
    assert peak == 3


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
    lines = [f"line {i}" for i in range(100)] + ["~/hello> rz run hello", "  compile src.main"]
    (log_dir / "shell.log").write_text("\r\n".join(lines) + "\r\n")

    def stalled():
        return 124

    boot_pool.run_pool([boot_pool.BootJob("Boot stall", stalled, log=str(log_dir))], 1)
    out = capsys.readouterr().out
    assert "TIMEOUT Boot stall" in out
    assert "shell.log" in out and "  compile src.main" in out, out
    assert "line 0\n" not in out, "the tail is the last lines, not the whole log"


def test_a_failure_prints_its_verdict_lines_before_the_serial_tails(capsys, tmp_path):
    """A boot step's stdout interleaves with the other boots' in the gate
    log, so the FAIL lines a script keeps in `*.verdict` are printed beside
    its FAILED line, and its PASS lines are not."""
    log_dir = tmp_path / "18-boot"
    log_dir.mkdir()
    (log_dir / "fde-write.verdict").write_text("PASS: `cat /sys/storage/state` prints ['mounted']\n")
    (log_dir / "fde-read.verdict").write_text(
        "PASS: the right passphrase unlocks the volume and rzsh prompts\n"
        "FAIL: `cat /sys/storage/state` printed ['locked'], not ['mounted']\n")
    (log_dir / "fde.verdict").write_text("SETUP ERROR: QEMU could not be started\n")
    (log_dir / "fde-read.log").write_text("/> \r\n")

    boot_pool.run_pool([boot_pool.BootJob("Boot fde", lambda: 1, log=str(log_dir))], 1)
    out = capsys.readouterr().out.splitlines()
    failed = next(i for i, ln in enumerate(out) if "FAILED Boot fde" in ln)
    assert out[failed + 1:failed + 3] == [
        "fde-read.verdict: FAIL: `cat /sys/storage/state` printed ['locked'], not ['mounted']",
        "fde.verdict: SETUP ERROR: QEMU could not be started",
    ], out
    assert not any("PASS:" in ln for ln in out), "only the verdicts that failed"
    assert any("fde-read.log" in ln for ln in out[failed + 3:]), "the tails follow"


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
