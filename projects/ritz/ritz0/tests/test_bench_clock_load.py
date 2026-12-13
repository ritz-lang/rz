"""A bench timed on the CPU clock reports the same figure on a loaded host.

The FDE crypt floor (projects/harland/tools/check_fde_bench.py) is a
throughput a bench must reach. On the monotonic clock a busy runner fails it:
one 64 MiB call spans many scheduler slices, and every slice another process
takes is counted as the routine's. On the CPU clock (`--clock cpu`) only the
time the bench thread ran is counted.

These tests build a bench whose one call spins for longer than a scheduler
slice, then run it pinned to one CPU, alone and beside spinning processes
pinned to the same CPU. The wall-clock figure is expected to degrade (that
shows the load is real) while the CPU-clock figure holds.

The CPU clock still counts what a shared host does to the bench's own
instructions: a busy SMT sibling, a hypervisor's neighbour on the same core, a
cache another room just flushed. On a busy host that cost holds for seconds
at a time, so every call of one run can take twice the CPU time of the run
before it, and no ordering or best-of of the runs cancels it. Each run's
timed total is therefore read in units of the CPU time the kernel charged its
process for the same calls (`_calibrated`): contention inflates the total and
its calibration alike, while time spent waiting for the CPU inflates only a
clock that counts it. Idle and loaded runs alternate over several rounds and
each side's best run is compared.
"""

import os
import resource
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bench_runner  # noqa: E402

# ritz0 builds the bench: these tests check the harness's clock at run time,
# and ritz0 needs no compiler build first.
COMPILER = "ritz0"

# One call's work: well beyond a CFS slice (a few ms), as a 64 MiB crypt call
# is, so a competing process takes slices in the middle of every call.
SPIN_ITERATIONS = 20_000_000

HOGS = 3
BUDGET_MS = 100

# Alternating idle/loaded rounds; each side is judged on its best run.
ROUNDS = 5

# Calls a run makes beyond the ones it times: one warmup call and one probe
# call that sizes the samples (ritzunit BenchConfig.new()).
UNSAMPLED_CALLS = 2

# Beside HOGS spinners the routine gets about 1/(HOGS+1) of the CPU, so its
# wall-clock time per call grows by about HOGS+1. Requiring half of that
# shows the load took hold; the CPU-clock figure may move by the cost of the
# context switches only.
WALL_SLOWDOWN_FLOOR = (HOGS + 1) / 2
CPU_SLOWDOWN_CEILING = 1.3

PACKAGE_TOML = """\
[package]
name = "clockload"
version = "0.1.0"

[dependencies]
ritzlib = { path = "RITZLIB" }
ritzunit = { path = "RITZUNIT", sources = ["src"] }
"""

BENCH_SOURCE = f"""\
import ritzlib.cpu {{ black_box }}
import ritzunit.bench {{ Bencher }}

fn spin()
    var total: i64 = 0
    for i in 0..{SPIN_ITERATIONS}
        total = black_box(total +% i)

[[bench]]
fn spin_past_a_slice(b: @&Bencher)
    b.iter(spin)
"""

REPO = Path(__file__).resolve().parents[4]


def _cpu() -> int:
    """One CPU this process may run on: the bench and the hogs share it."""
    return min(os.sched_getaffinity(0))


@pytest.fixture(scope="module")
def bench_exe(tmp_path_factory):
    root = tmp_path_factory.mktemp("clockload")
    (root / "ritz.toml").write_text(
        PACKAGE_TOML.replace("RITZLIB", str(REPO / "projects/ritz/ritzlib"))
        .replace("RITZUNIT", str(REPO / "projects/ritzunit")))
    (root / "bench").mkdir()
    source = root / "bench" / "spin.ritz"
    source.write_text(BENCH_SOURCE)
    build = tmp_path_factory.mktemp("clockload-build")
    exe, error = bench_runner.build_bench_binary(str(source), str(build),
                                                 COMPILER)
    assert error is None, error
    return exe


class _Hogs:
    """HOGS processes pinned to one CPU, spinning only while resumed."""

    def __init__(self, cpu: int):
        self.procs = [subprocess.Popen(["taskset", "-c", str(cpu),
                                        sys.executable, "-c",
                                        "while True: pass"])
                      for _ in range(HOGS)]
        self._signal(signal.SIGSTOP)

    def _signal(self, sig: int):
        for hog in self.procs:
            hog.send_signal(sig)

    @contextmanager
    def spinning(self):
        """The hogs compete for the CPU for the duration of the block."""
        self._signal(signal.SIGCONT)
        try:
            time.sleep(0.05)  # let the scheduler give them their share
            yield
        finally:
            self._signal(signal.SIGSTOP)

    def kill(self):
        for hog in self.procs:
            hog.kill()
        for hog in self.procs:
            hog.wait()


@contextmanager
def _hogs_on(cpu: int):
    hogs = _Hogs(cpu)
    try:
        yield hogs
    finally:
        hogs.kill()


def _cpu_ns(usage: resource.struct_rusage) -> int:
    return round((usage.ru_utime + usage.ru_stime) * 1e9)


def _report(exe: str, cpu: int, clock: str) -> dict:
    """One run's report, with `cpu_ns`: the CPU time its process used."""
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    proc = subprocess.run(
        ["taskset", "-c", str(cpu), exe, "--json", "--clock", clock,
         "--time", str(BUDGET_MS)],
        check=False, capture_output=True, text=True, timeout=120)
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    assert proc.returncode == 0, proc.stderr or proc.stdout
    report = bench_runner.parse_report(proc.stdout)
    assert len(report) == 1, proc.stdout
    assert report[0]["min_ns"] > 0, proc.stdout
    return {**report[0], "cpu_ns": _cpu_ns(after) - _cpu_ns(before)}


def _calibrated(report: dict) -> float:
    """The run's timed total over the CPU time its timed calls used.

    The kernel charges the process only for the time it ran, so a clock that
    counts no waiting reads about 1, and one that counts the time the bench
    waited for the CPU reads more by as much. A host that slows every
    instruction of the run raises the total and the calibration together.
    """
    timed = report["iterations"]
    timed_cpu_ns = report["cpu_ns"] * timed / (timed + UNSAMPLED_CALLS)
    return report["total_ns"] / timed_cpu_ns


@pytest.mark.integration
def test_an_unknown_clock_is_a_usage_error(bench_exe):
    proc = subprocess.run([bench_exe, "--clock", "sundial"], check=False,
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 2
    assert "--clock" in proc.stderr


@pytest.mark.integration
def test_a_loaded_cpu_slows_the_wall_clock_but_not_the_cpu_clock(bench_exe):
    cpu = _cpu()
    idle = {"wall": [], "cpu": []}
    loaded = {"wall": [], "cpu": []}
    with _hogs_on(cpu) as hogs:
        for _ in range(ROUNDS):
            for clock in idle:
                idle[clock].append(_report(bench_exe, cpu, clock))
            with hogs.spinning():
                for clock in loaded:
                    loaded[clock].append(_report(bench_exe, cpu, clock))

    idle_wall = min(_calibrated(r) for r in idle["wall"])
    loaded_wall = min(_calibrated(r) for r in loaded["wall"])
    idle_cpu = min(_calibrated(r) for r in idle["cpu"])
    loaded_cpu = min(_calibrated(r) for r in loaded["cpu"])
    assert loaded_wall / idle_wall >= WALL_SLOWDOWN_FLOOR, (
        f"the load did not take: wall clock {idle_wall:.2f} -> "
        f"{loaded_wall:.2f} times the CPU time")
    assert loaded_cpu / idle_cpu <= CPU_SLOWDOWN_CEILING, (
        f"the CPU clock moved under load: {idle_cpu:.2f} -> "
        f"{loaded_cpu:.2f} times the CPU time")


def test_calibration_cancels_a_slower_host_but_not_waiting():
    run = {"iterations": 8, "total_ns": 8_000, "cpu_ns": 10_000}
    contended = {**run, "total_ns": 16_000, "cpu_ns": 20_000}
    waited = {**run, "total_ns": 32_000}
    assert _calibrated(run) == 1.0
    assert _calibrated(contended) == 1.0
    assert _calibrated(waited) == 4.0
