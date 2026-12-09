"""build.py compiles a package's modules concurrently (AGAST #6127).

`compile_modules` runs each module's emit -> verify -> object step on up to
`RITZ_BUILD_JOBS` workers (`build.py build -j N`; the CPU count by default),
and what the build prints and returns is the serial build's: objects in
source order, each module's diagnostics in source order, every failure
reported. `rz` passes its own `-j` down to a one-package build and `1` to
each unit of its `--all` pool, so `-j` stays the ceiling on processes.

The compiler and object steps are faked: no process starts. Three tests,
each a table of cases, so the tools suite stays under its test cap.
"""

import importlib.machinery
import importlib.util
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

PKG_DIR = Path(__file__).resolve().parents[1]
RZ_PATH = Path(__file__).resolve().parents[3] / "rz0"
if str(PKG_DIR) not in sys.path:
    sys.path.insert(0, str(PKG_DIR))


@pytest.fixture
def buildpy(tmp_path):
    spec = importlib.util.spec_from_file_location(
        f"ritz_buildpy_6127_{tmp_path.name}", PKG_DIR / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeSteps:
    """Stands in for the compiler and the object step. `delay[name]` holds a
    module's compile back; `stderr[name]` is what its compiler prints;
    `fail[name]` makes its compile exit 1. Records the most modules ever
    compiling at once, and which threads compiled."""

    def __init__(self, buildpy, monkeypatch, barrier=None):
        self.delay, self.stderr, self.fail = {}, {}, set()
        self.barrier = barrier
        self.running = self.peak = 0
        self.threads = set()
        self.lock = threading.Lock()
        monkeypatch.setattr(buildpy, "module_compile_cmd",
                            lambda compiler, src, ll_path, target, **kw: [str(src), str(ll_path)])
        monkeypatch.setattr(buildpy.build_pipeline.bounded_run, "step", self.step)
        monkeypatch.setattr(buildpy, "compile_ll_to_obj", self.obj)

    def step(self, cmd, **kwargs):
        name = Path(cmd[0]).name
        with self.lock:
            self.running += 1
            self.peak = max(self.peak, self.running)
            self.threads.add(threading.current_thread())
        try:
            if self.barrier is not None:
                self.barrier.wait()
            time.sleep(self.delay.get(name, 0.0))
        finally:
            with self.lock:
                self.running -= 1
        Path(cmd[1]).write_text("; ir\n")
        code = 1 if name in self.fail else 0
        return subprocess.CompletedProcess(cmd, code, "", self.stderr.get(name, ""))

    def obj(self, ll_path, obj_path, src, flags=None):
        print(f"  obj {Path(src).name}", file=sys.stderr)
        Path(obj_path).write_bytes(b"obj")


def _compile(buildpy, tmp_path, n):
    srcs = []
    for i in range(n):
        p = tmp_path / f"m{i}.ritz"
        p.write_text("fn f() -> i32\n    0\n")
        srcs.append(p)
    out = tmp_path / "artifacts"
    out.mkdir(exist_ok=True)
    objs = buildpy.compile_modules(srcs, out, cache=None, store=None, use_cache=False,
                                   compiler="ritz0")
    return srcs, objs


def test_modules_compile_concurrently_up_to_jobs(buildpy, tmp_path, monkeypatch):
    # Four compiles that each wait for the other three: a serial loop never
    # gets past the first.
    monkeypatch.setenv("RITZ_BUILD_JOBS", "4")
    FakeSteps(buildpy, monkeypatch, barrier=threading.Barrier(4, timeout=10))
    (tmp_path / "j4").mkdir()
    assert _compile(buildpy, tmp_path / "j4", 4)[1] is not None

    for jobs, n, peak in [("2", 6, 2), ("1", 3, 1)]:
        monkeypatch.setenv("RITZ_BUILD_JOBS", jobs)
        fake = FakeSteps(buildpy, monkeypatch)
        fake.delay = {f"m{i}.ritz": 0.05 for i in range(n)}
        d = tmp_path / f"j{jobs}"
        d.mkdir()
        assert _compile(buildpy, d, n)[1] is not None
        assert fake.peak == peak, f"-j{jobs}: {fake.peak} modules at once"
        if jobs == "1":
            assert fake.threads == {threading.main_thread()}, "-j1 left the calling thread"


def test_a_parallel_build_reads_as_the_serial_one(buildpy, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("RITZ_BUILD_JOBS", "4")
    real_obj = buildpy.compile_ll_to_obj

    # The last module finishes first: objects and lines still in source order.
    fake = FakeSteps(buildpy, monkeypatch)
    for i in range(4):
        fake.delay[f"m{i}.ritz"] = 0.05 * (4 - i)
        fake.stderr[f"m{i}.ritz"] = f"m{i}.ritz:1:1: warning: w{i}\nnoise\n"
    (tmp_path / "order").mkdir()
    srcs, objs = _compile(buildpy, tmp_path / "order", 4)
    assert [o.stem for o in objs] == [buildpy.module_stem(s) for s in srcs]
    expected = []
    for i in range(4):
        expected += [f"m{i}.ritz:1:1: warning: w{i}", f"  obj m{i}.ritz"]
    assert capsys.readouterr().err.splitlines() == expected

    # Every failure is reported, in source order, whichever finished first.
    fake = FakeSteps(buildpy, monkeypatch)
    fake.fail = {"m1.ritz", "m3.ritz"}
    fake.delay = {"m1.ritz": 0.2}
    fake.stderr = {"m1.ritz": "error one", "m3.ritz": "error three"}
    (tmp_path / "fail").mkdir()
    assert _compile(buildpy, tmp_path / "fail", 4)[1] is None
    err = capsys.readouterr().err
    assert "failed for 2 source files" in err
    assert err.index("error one") < err.index("error three")

    # The real object step with no producer to be had: each of 16 modules
    # fails and is counted once, from eight threads.
    monkeypatch.setenv("RITZ_BUILD_JOBS", "8")
    FakeSteps(buildpy, monkeypatch)
    monkeypatch.setattr(buildpy, "compile_ll_to_obj", real_obj)
    producers = buildpy.build_pipeline.producers

    def no_producer(flags):
        time.sleep(0.01)
        raise producers.ProducerError("none")
    monkeypatch.setattr(producers, "routes_to_rllvm", no_producer)
    before = buildpy.CLANG_OBJ_FAILURES
    (tmp_path / "count").mkdir()
    assert _compile(buildpy, tmp_path / "count", 16)[1] is None
    assert buildpy.CLANG_OBJ_FAILURES - before == 16


def test_the_job_count_reaches_the_compile(buildpy, monkeypatch):
    # RITZ_BUILD_JOBS, else the CPU count.
    monkeypatch.setattr(buildpy.build_pipeline.os, "cpu_count", lambda: 6)
    for env, expected in [(None, 6), ("3", 3), ("0", 6), ("lots", 6)]:
        if env is None:
            monkeypatch.delenv("RITZ_BUILD_JOBS", raising=False)
        else:
            monkeypatch.setenv("RITZ_BUILD_JOBS", env)
        assert buildpy.module_jobs() == expected, f"RITZ_BUILD_JOBS={env}"

    # `build.py build -j 5`.
    monkeypatch.setenv("RITZ_BUILD_JOBS", "2")   # restored after the test
    seen = []
    monkeypatch.setattr(buildpy, "cmd_build", lambda args: seen.append(buildpy.module_jobs()) or 0)
    monkeypatch.setattr(sys, "argv", ["build.py", "build", "-j", "5", "somepkg"])
    assert buildpy.main() == 0
    assert seen == [5]

    # rz: its -j (else rz.toml, else the CPU count) to a one-package build,
    # 1 to each unit of the --all pool.
    loader = importlib.machinery.SourceFileLoader("rz_cli_6127", str(RZ_PATH))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    rz = importlib.util.module_from_spec(spec)
    loader.exec_module(rz)
    envs = []

    def child(cmd, **kwargs):
        envs.append(kwargs["env"])
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(rz.bounded_run, "child", child)
    monkeypatch.setattr(rz.os, "cpu_count", lambda: 6)
    monkeypatch.setattr(rz, "load_workspace_config", dict)
    for argv, expected in [(["build", "ritz", "-j", "3"], "3"), (["build", "ritz"], "6")]:
        assert rz.cmd_build(rz.build_parser().parse_args(argv)) == 0
        assert envs.pop()["RITZ_BUILD_JOBS"] == expected, argv
    rz.run_unit(rz.Unit(project="p", order=(0,), sched=(0,), kind="build",
                        cmd=["true"], env={"RITZ_BUILD_JOBS": "12"}))
    assert envs.pop()["RITZ_BUILD_JOBS"] == "1"
