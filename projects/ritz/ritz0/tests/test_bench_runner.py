"""AGAST #5249: `rz bench`'s result handling and its compare exit status.

The timing itself is ritzunit's (test/test_bench_bencher.ritz). These tests
cover the driver-side Python: the threshold parser, the regression rule, the
saved-file format, and the exit status `--compare` produces. They stub the
build-and-run step, so they never invoke the compiler.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bench_runner  # noqa: E402


def row(median, name="b"):
    return {"name": name, "iterations": 10, "samples": 5, "median_ns": median,
            "p95_ns": median, "min_ns": median, "mad_ns": 0, "ops_per_sec": 1}


@pytest.mark.parametrize("text, want", [
    ("10%", 10), ("10", 10), (" 5 % ", 5), ("0%", 0), ("100%", 100),
])
def test_threshold_takes_a_percentage(text, want):
    value, error = bench_runner.threshold_percent(text)
    assert error is None
    assert value == want


@pytest.mark.parametrize("text", ["", "ten", "10%%", "-1", "1.5"])
def test_a_bad_threshold_is_rejected(text):
    value, error = bench_runner.threshold_percent(text)
    assert value is None
    assert "percentage" in error


def test_regressions_reports_only_work_above_the_threshold():
    baseline = {"f/a": row(100), "f/b": row(100), "f/c": row(100)}
    current = {"f/a": row(110), "f/b": row(111), "f/c": row(90)}
    # a is exactly on 10%: not a regression. b is past it; c got faster.
    found = bench_runner.regressions(baseline, current, 10)
    assert [(key, base, now) for key, base, now, _ in found] == [("f/b", 100, 111)]


def test_regressions_ignores_a_bench_without_a_baseline():
    found = bench_runner.regressions({"f/a": row(100)}, {"f/a": row(200), "f/n": row(1)}, 10)
    assert [key for key, *_ in found] == ["f/a"]


def test_zero_threshold_flags_any_slowdown_and_never_a_speedup():
    found = bench_runner.regressions({"f/a": row(100), "f/b": row(100)},
                                     {"f/a": row(101), "f/b": row(100)}, 0)
    assert [key for key, *_ in found] == ["f/a"]


def test_results_round_trip_through_the_file(tmp_path):
    path = tmp_path / "bench" / "v1.json"
    benches = {"f/a": row(10), "f/b": row(20)}
    bench_runner.write_results(path, benches)
    loaded, error = bench_runner.load_results(path)
    assert error is None
    assert loaded == benches
    assert json.loads(path.read_text())["version"] == bench_runner.SAVE_VERSION


def test_loading_a_missing_or_foreign_file_is_an_error(tmp_path):
    _data, error = bench_runner.load_results(tmp_path / "absent.json")
    assert error and "cannot read" in error
    other = tmp_path / "other.json"
    other.write_text(json.dumps({"version": 999, "benches": {}}))
    _data, error = bench_runner.load_results(other)
    assert error and "version" in error


def test_parse_report_reads_the_json_lines_and_ignores_the_rest():
    text = ('{"name":"b","median_ns":3}\n'
            "noise\n"
            '{"name":"c","median_ns":4}\n')
    assert [r["name"] for r in bench_runner.parse_report(text)] == ["b", "c"]


class _Package:
    """A package with one bench file; collect() is stubbed per test."""

    def __init__(self, tmp_path):
        (tmp_path / "bench").mkdir()
        (tmp_path / "bench" / "one.ritz").write_text("[[bench]]\n")
        self.dir = tmp_path


@pytest.fixture
def package(tmp_path, monkeypatch):
    pkg = _Package(tmp_path)
    monkeypatch.setattr(bench_runner, "discover_files",
                        lambda _pkg: [pkg.dir / "bench" / "one.ritz"])
    return pkg


def _stub_collect(monkeypatch, results, failures=()):
    monkeypatch.setattr(bench_runner, "collect",
                        lambda *_a, **_k: (results, list(failures)))


def test_compare_exits_zero_when_nothing_is_slower(package, monkeypatch, capsys):
    bench_runner.write_results(bench_runner.save_path(package.dir, "base"),
                               {"one/a": row(100)})
    _stub_collect(monkeypatch, {"one/a": row(105)})
    assert bench_runner.bench_project(package.dir, compare="base", threshold="10%") == 0
    assert "no regression over 10%" in capsys.readouterr().out


def test_compare_exits_nonzero_on_a_regression(package, monkeypatch, capsys):
    bench_runner.write_results(bench_runner.save_path(package.dir, "base"),
                               {"one/a": row(100)})
    _stub_collect(monkeypatch, {"one/a": row(120)})
    assert bench_runner.bench_project(package.dir, compare="base", threshold="10%") == 1
    assert "regression one/a" in capsys.readouterr().out


def test_compare_reports_a_new_bench_without_failing(package, monkeypatch, capsys):
    bench_runner.write_results(bench_runner.save_path(package.dir, "base"),
                               {"one/old": row(100)})
    _stub_collect(monkeypatch, {"one/new": row(5)})
    assert bench_runner.bench_project(package.dir, compare="base") == 0
    out = capsys.readouterr().out
    assert "new one/new" in out and "missing one/old" in out


def test_a_bench_that_did_not_run_fails_the_command(package, monkeypatch):
    _stub_collect(monkeypatch, {}, failures=["one: trap"])
    assert bench_runner.bench_project(package.dir) == 1


def test_no_bench_files_is_a_usage_error(tmp_path):
    assert bench_runner.bench_project(tmp_path) == 1


def test_smoke_counts_the_benches_and_reports_a_trap(package, monkeypatch):
    answers = {(package.dir / "bench" / "one.ritz"): ([{"name": "a"}], None)}
    monkeypatch.setattr(bench_runner, "run_file",
                        lambda src, *a, **k: answers[Path(src)])
    count, failures = bench_runner.smoke_package(package.dir)
    assert (count, failures) == (1, [])
    answers[package.dir / "bench" / "one.ritz"] = ([], "trap")
    count, failures = bench_runner.smoke_package(package.dir)
    assert count == 0 and failures == ["one: trap"]


class _Ran:
    """What a stubbed bench binary was started with."""

    def __init__(self):
        self.argv = None
        self.cwd = None

    def __call__(self, argv, **kw):
        self.argv = argv
        self.cwd = kw.get("cwd")
        return type("Done", (), {"returncode": 0, "stdout": "", "stderr": ""})


@pytest.mark.parametrize("clock, want", [(None, []), ("cpu", ["--clock", "cpu"])])
def test_run_file_passes_the_clock_to_the_driver(tmp_path, monkeypatch,
                                                 clock, want):
    ran = _Ran()
    monkeypatch.setattr(bench_runner, "build_bench_binary",
                        lambda *_a, **_k: ("bench-exe", None))
    monkeypatch.setattr(bench_runner.subprocess, "run", ran)
    bench_runner.run_file(tmp_path / "one.ritz", None, None, clock=clock)
    assert ran.argv[0] == "bench-exe"
    tail = ran.argv[ran.argv.index("--clock"):] if "--clock" in ran.argv else []
    assert tail[:2] == want


def test_run_file_runs_the_binary_in_the_package_dir(tmp_path, monkeypatch):
    """A bench opens the package's files by paths relative to the package,
    as a test does: run from anywhere else it loads nothing and measures 0."""
    ran = _Ran()
    monkeypatch.setattr(bench_runner, "build_bench_binary",
                        lambda *_a, **_k: ("bench-exe", None))
    monkeypatch.setattr(bench_runner.subprocess, "run", ran)
    (tmp_path / "bench").mkdir()
    bench_runner.run_file(tmp_path / "bench" / "one.ritz", None, None)
    assert Path(ran.cwd).resolve() == tmp_path.resolve()


def test_bench_project_hands_the_clock_to_collect(package, monkeypatch):
    seen = {}

    def collect(*_a, **kw):
        seen.update(kw)
        return {"one/a": row(100)}, []

    monkeypatch.setattr(bench_runner, "collect", collect)
    assert bench_runner.bench_project(package.dir, clock="cpu") == 0
    assert seen.get("clock") == "cpu"


def test_collect_hands_the_clock_to_each_file(package, monkeypatch):
    seen = []
    monkeypatch.setattr(bench_runner, "run_file",
                        lambda *_a, **kw: (seen.append(kw.get("clock")), ([], None))[1])
    bench_runner.collect(package.dir, clock="cpu")
    assert seen == ["cpu"]
