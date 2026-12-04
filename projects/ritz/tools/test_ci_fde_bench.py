#!/usr/bin/env python3
"""The FDE crypt layer's performance floor must hold on a loaded runner.

projects/harland/tools/check_fde_bench.py checks that the crypt layer moves
at least 300 MB/s sequentially and adds at most 20 us to a 4 KiB random I/O.
Timed on the monotonic clock, it measured 380-396 MB/s alone and 189-276 MB/s
next to a smoke run at load 40: every scheduler slice another process took
in the middle of a 64 MiB call was counted against the cipher. It times the
benches on the bench thread's CPU time (`rz bench --clock cpu`), which a
loaded host does not inflate; ritz0/tests/test_bench_clock_load.py shows
that clock holding under real load.

These tests pin:

  * the wiring: the CI step runs the check, and the check asks `rz bench`
    for the CPU clock on both its runs;
  * the verdicts: a figure under the floor still fails, one over it passes,
    and a bench that reports nothing is MISSING.

`rz bench` is stubbed, so no compiler or harland build is needed.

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


def _report(seq_ns: int) -> str:
    """`rz bench harland` output for every bench the check reads."""
    lines = []
    for sector in check.SECTORS:
        for op in ("read", "write"):
            for name, ns in ((f"seq_{op}_{sector}_crypt", seq_ns),
                             (f"seq_{op}_{sector}_plain", seq_ns // 2),
                             (f"rand_{op}_{sector}_crypt", CRYPT_RAND_NS),
                             (f"rand_{op}_{sector}_plain", PLAIN_RAND_NS)):
                lines.append(f"bench fde/{name}: {ns} ns/op (p95 {ns}, "
                             f"min {ns}, mad 0), 10 ops/s")
    return "\n".join(lines) + "\n"


class _FakeRz:
    """Stands in for `./rz bench`: records each argv, prints a report."""

    def __init__(self, stdout: str):
        self.stdout = stdout
        self.argvs = []

    def __call__(self, argv, **_kw):
        self.argvs.append(argv)
        return type("Done", (), {"returncode": 0, "stdout": self.stdout,
                                 "stderr": ""})


@pytest.fixture
def fake_rz(monkeypatch):
    def install(stdout: str) -> _FakeRz:
        fake = _FakeRz(stdout)
        monkeypatch.setattr(check.subprocess, "run", fake)
        monkeypatch.setattr("sys.argv", ["check_fde_bench.py"])
        return fake
    return install


def test_ci_runs_the_check():
    assert "python projects/harland/tools/check_fde_bench.py" in (
        WORKFLOW.read_text())


def test_both_runs_time_on_the_cpu_clock(fake_rz):
    fake = fake_rz(_report(PASSING_SEQ_NS))
    assert check.main() == 0
    assert [argv[3] for argv in fake.argvs] == ["seq", "rand"]
    for argv in fake.argvs:
        assert argv[:3] == ["./rz", "bench", "harland"]
        assert argv[argv.index("--clock") + 1] == "cpu", argv


def test_a_figure_under_the_floor_still_fails(fake_rz, capsys):
    # 64 MiB in 300 ms is 224 MB/s.
    fake_rz(_report(300_000_000))
    assert check.main() == 1
    assert "FAIL" in capsys.readouterr().out


def test_a_bench_that_reports_nothing_is_missing(fake_rz, capsys):
    fake_rz(_report(0))
    assert check.main() == 1
    assert "MISSING" in capsys.readouterr().out
