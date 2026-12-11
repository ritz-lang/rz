#!/usr/bin/env python3
"""The FDE crypt layer's performance floor must hold on a loaded runner,
and on whichever CPU the runner has.

projects/harland/tools/check_fde_bench.py checks that the crypt layer moves
at least 300 MB/s sequentially and adds at most 20 us to a 4 KiB random I/O
on the laptop CPU, translated to the host by a one-copy cpu_calibrate.py
reading, less a tolerance for how loosely that reading tracks a cipher.
Timed on the monotonic clock, it measured 380-396 MB/s alone and 189-276 MB/s
next to a smoke run at load 40: every scheduler slice another process took
in the middle of a 64 MiB call was counted against the cipher. It times the
benches on the bench thread's CPU time (`rz bench --clock cpu`), which a
loaded host does not inflate; ritz0/tests/test_bench_clock_load.py shows
that clock holding under real load.

These tests pin:

  * the wiring: the CI step runs the check, and the check asks `rz bench`
    for the CPU clock on both its runs;
  * the verdicts: a figure under the floor fails on every attempt, one over
    it passes, and a bench that reports nothing is MISSING, not retried;
  * the load: each run is judged against the slower of the readings before
    and after it, and a miss is measured again with fresh readings;
  * the host scale: calibrated on one copy, a slower runner's floor falls
    and a faster one's rises, and the runners measured for #6100 pass.

`rz bench` and the calibration are stubbed, so no compiler or harland build
is needed.

Run with:
    python3 -m pytest projects/ritz/tools/test_ci_fde_bench.py -q
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
CHECK = REPO / "projects" / "harland" / "tools" / "check_fde_bench.py"
WORKFLOW = REPO / ".github" / "workflows" / "main.yml"


def _load_check():
    spec = importlib.util.spec_from_file_location("check_fde_bench", CHECK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check = _load_check()

# Medians at which every figure passes: 64 MiB in 100 ms is 671 MB/s, and a
# crypt random I/O 5 us slower than the plain one.
PASSING_SEQ_NS = 100_000_000
PLAIN_RAND_NS = 2_000
CRYPT_RAND_NS = 7_000


def _report(seq_ns: int, write_seq_ns: int | None = None) -> str:
    """`rz bench harland` output for every bench the check reads; the
    sequential writes take `write_seq_ns` if given."""
    lines = []
    for sector in check.SECTORS:
        for op in ("read", "write"):
            crypt_ns = (write_seq_ns if op == "write" and write_seq_ns
                        else seq_ns)
            for name, ns in ((f"seq_{op}_{sector}_crypt", crypt_ns),
                             (f"seq_{op}_{sector}_plain", seq_ns // 2),
                             (f"rand_{op}_{sector}_crypt", CRYPT_RAND_NS),
                             (f"rand_{op}_{sector}_plain", PLAIN_RAND_NS)):
                lines.append(f"bench fde/{name}: {ns} ns/op (p95 {ns}, "
                             f"min {ns}, mad 0), 10 ops/s")
    return "\n".join(lines) + "\n"


def _then_last(values, index):
    """values[index], or the last value once they run out."""
    return values[min(index, len(values) - 1)]


class _FakeRz:
    """Stands in for `./rz bench`: records each argv and prints a report,
    the next of `stdout` if it is a list (the last one once they run out)."""

    def __init__(self, stdout):
        self.stdouts = stdout if isinstance(stdout, list) else [stdout]
        self.argvs = []

    def __call__(self, argv, **_kw):
        stdout = _then_last(self.stdouts, len(self.argvs))
        self.argvs.append(argv)
        return type("Done", (), {"returncode": 0, "stdout": stdout,
                                 "stderr": ""})


class _FakeCalibration:
    """Stands in for cpu_calibrate.measure: records each call and returns
    cpu_s, the next of it if it is a list (the last once they run out)."""

    def __init__(self, cpu_s):
        self.readings = cpu_s if isinstance(cpu_s, list) else [cpu_s]
        self.calls = []

    def __call__(self, jobs, rounds, scratch=None):
        cpu_s = _then_last(self.readings, len(self.calls))
        self.calls.append(jobs)
        return {"cpu_s": cpu_s, "jobs": jobs, "rounds": rounds,
                "samples": [cpu_s] * rounds}


@pytest.fixture
def fake_rz(monkeypatch):
    """Install a stub `rz bench` on a host as fast as the reference laptop;
    `cpu_s=` sets the host's calibration reading (or readings) instead."""
    def install(stdout, cpu_s=check.REFERENCE_CPU_S) -> _FakeRz:
        fake = _FakeRz(stdout)
        monkeypatch.setattr(check.subprocess, "run", fake)
        monkeypatch.setattr(check.cpu_calibrate, "measure",
                            _FakeCalibration(cpu_s))
        monkeypatch.setattr("sys.argv", ["check_fde_bench.py"])
        return fake
    return install


def _ns_for(mbps: float) -> int:
    """The median ns/op of one 64 MiB sequential call at `mbps`."""
    return round(check.SEQ_BYTES * 1000.0 / mbps)


# The sequential floor on a host calibrated exactly as fast as the laptop.
_FLOOR_ON_THE_LAPTOP = check.SEQ_MBPS_FLOOR * (1.0 - check.TOLERANCE)


def test_ci_runs_the_check():
    assert "python projects/harland/tools/check_fde_bench.py" in (
        WORKFLOW.read_text())


def test_both_runs_time_on_the_cpu_clock_against_one_copy(fake_rz):
    fake = fake_rz(_report(PASSING_SEQ_NS))
    assert check.main() == 0
    assert [argv[3] for argv in fake.argvs] == ["seq", "rand"]
    for argv in fake.argvs:
        assert argv[:3] == ["./rz", "bench", "harland"]
        assert argv[argv.index("--clock") + 1] == "cpu", argv
    # The bench runs on one thread, so the calibration must too: four copies
    # on a 2-core SMT runner measure hyperthread contention the bench never
    # sees. One reading before and one after each run.
    assert check.cpu_calibrate.measure.calls == [1, 1, 1, 1]


def test_load_that_rises_after_calibrating_does_not_fail(fake_rz, capsys):
    # The gate's flake: calibrated at 0.35 CPU-s on a quiet host, the crypt
    # layer then ran at 270 MB/s beside a test-all, under its 391 floor.
    # The reading after the run saw the load too, and the slower one counts.
    fake_rz(_report(_ns_for(270.0)), cpu_s=[0.35, 0.56])
    assert check.main() == 0
    assert "FAIL" not in capsys.readouterr().out




def test_a_miss_is_measured_again_and_each_row_keeps_its_pass(fake_rz,
                                                             capsys):
    # A burst of load in each of the first two runs, gone by the reading
    # after it: writes miss on the first, reads on the second. Each row met
    # its floor once, so the check passes on both runs' verdicts.
    slow = 300_000_000
    fake = fake_rz([_report(PASSING_SEQ_NS, write_seq_ns=slow),
                    _report(slow, write_seq_ns=PASSING_SEQ_NS)])
    assert check.main() == 0
    assert [argv[3] for argv in fake.argvs] == ["seq", "seq", "rand"]
    assert len(check.cpu_calibrate.measure.calls) == 6
    assert "measuring again" in capsys.readouterr().out


def test_a_real_slowdown_fails_every_attempt(fake_rz, capsys):
    fake = fake_rz(_report(_ns_for(_FLOOR_ON_THE_LAPTOP * 0.9)))
    assert check.main() == 1
    assert [argv[3] for argv in fake.argvs] == ["seq"] * check.ATTEMPTS + [
        "rand"]
    assert "FAIL" in capsys.readouterr().out


def test_a_missing_bench_fails_and_is_not_measured_again(fake_rz, capsys):
    fake = fake_rz(_report(0))
    assert check.main() == 1
    assert [argv[3] for argv in fake.argvs] == ["seq", "rand"]
    assert "MISSING" in capsys.readouterr().out






def test_the_measured_runners_pass(fake_rz, capsys):
    # An EPYC 7763 runner: 274.8 MB/s at a one-copy calibration of 0.65
    # CPU-s, against the laptop's 345 MB/s at 0.57.
    fake_rz(_report(_ns_for(274.8)), cpu_s=0.65)
    assert check.main() == 0
    # An EPYC 9V45 runner: 485.7 MB/s at 0.34 CPU-s, the lowest MB/s x CPU-s
    # of any host measured. Without the tolerance its floor would be 503.
    # Given on the command line, the reading is not measured again.
    fake = fake_rz(_report(_ns_for(485.7)), cpu_s=99.0)
    check.sys.argv = ["check_fde_bench.py", "--cpu-s", "0.34"]
    assert check.main() == 0
    assert check.cpu_calibrate.measure.calls == []
    assert len(fake.argvs) == 2
    assert "FAIL" not in capsys.readouterr().out


def test_a_faster_host_raises_both_budgets(fake_rz, capsys):
    # The 7763's 274.8 MB/s on a host calibrated twice as fast is a slower
    # crypt path, not a slower CPU.
    fake_rz(_report(_ns_for(274.8)), cpu_s=0.325)
    assert check.main() == 1
    assert "FAIL" in capsys.readouterr().out
    # 22 us added per random I/O: inside the laptop's budget translated to a
    # host half as fast, outside it on a host twice as fast.
    medians = {}
    for op in ("read", "write"):
        for s in check.SECTORS:
            medians[f"fde/rand_{op}_{s}_plain"] = PLAIN_RAND_NS
            medians[f"fde/rand_{op}_{s}_crypt"] = PLAIN_RAND_NS + 22_000
            medians[f"fde/seq_{op}_{s}_crypt"] = PASSING_SEQ_NS
    slow = check.HostScale.from_cpu_s(check.REFERENCE_CPU_S * 2)
    fast = check.HostScale.from_cpu_s(check.REFERENCE_CPU_S / 2)
    assert check.report(medians, slow) is True
    assert check.report(medians, fast) is False
