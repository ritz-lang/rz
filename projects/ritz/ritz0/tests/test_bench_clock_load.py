"""A bench timed on the CPU clock reports the same figure on a loaded host.

The FDE crypt floor (projects/harland/tools/check_fde_bench.py) is a
throughput a bench must reach. On the monotonic clock a busy runner fails it:
one 64 MiB call spans many scheduler slices, and every slice another process
takes is counted as the routine's. On the CPU clock (`--clock cpu`) only the
time the bench thread ran is counted.

These tests build a bench whose one call spins for longer than a scheduler
slice, then run it pinned to one CPU, first alone and then beside spinning
processes pinned to the same CPU. The wall-clock figure is expected to
degrade (that shows the load is real) while the CPU-clock figure holds.
"""

import os
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bench_runner  # noqa: E402

pytestmark = pytest.mark.integration

# ritz0 builds the bench: these tests check the harness's clock at run time,
# and ritz0 needs no compiler build first.
COMPILER = "ritz0"

# One call's work: well beyond a CFS slice (a few ms), as a 64 MiB crypt call
# is, so a competing process takes slices in the middle of every call.
SPIN_ITERATIONS = 20_000_000

HOGS = 3
BUDGET_MS = 400

# Beside HOGS spinners the routine gets about 1/(HOGS+1) of the CPU, so its
# wall-clock time per call grows by about HOGS+1. Requiring half of that
# shows the load took hold; the CPU-clock figure may move by scheduling and
# cache noise only.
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
import ritzunit.bench {{ Bencher, black_box }}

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


@contextmanager
def _load_on(cpu: int):
    """HOGS processes spinning on `cpu` for the duration of the block."""
    hogs = [subprocess.Popen(["taskset", "-c", str(cpu), sys.executable,
                              "-c", "while True: pass"])
            for _ in range(HOGS)]
    try:
        time.sleep(0.2)  # let the scheduler give them their share
        yield
    finally:
        for hog in hogs:
            hog.kill()
        for hog in hogs:
            hog.wait()


def _median_ns(exe: str, cpu: int, clock: str) -> int:
    proc = subprocess.run(
        ["taskset", "-c", str(cpu), exe, "--json", "--clock", clock,
         "--time", str(BUDGET_MS)],
        check=False, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr or proc.stdout
    report = bench_runner.parse_report(proc.stdout)
    assert len(report) == 1, proc.stdout
    assert report[0]["median_ns"] > 0, proc.stdout
    return report[0]["median_ns"]


def test_an_unknown_clock_is_a_usage_error(bench_exe):
    proc = subprocess.run([bench_exe, "--clock", "sundial"], check=False,
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 2
    assert "--clock" in proc.stderr


def test_a_loaded_cpu_slows_the_wall_clock_but_not_the_cpu_clock(bench_exe):
    cpu = _cpu()
    idle_wall = _median_ns(bench_exe, cpu, "wall")
    idle_cpu = _median_ns(bench_exe, cpu, "cpu")
    with _load_on(cpu):
        loaded_wall = _median_ns(bench_exe, cpu, "wall")
        loaded_cpu = _median_ns(bench_exe, cpu, "cpu")

    assert loaded_wall / idle_wall >= WALL_SLOWDOWN_FLOOR, (
        f"the load did not take: wall {idle_wall} -> {loaded_wall} ns")
    assert loaded_cpu / idle_cpu <= CPU_SLOWDOWN_CEILING, (
        f"the CPU clock moved under load: {idle_cpu} -> {loaded_cpu} ns")
