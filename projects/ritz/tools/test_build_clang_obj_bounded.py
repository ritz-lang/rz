"""`clang -c -O2 <x>.ll` must be bounded, and its failure must fail the build.

AGAST #1731: build.py caught a failed per-source `clang -c -O2` and quietly
linked the .ll instead. That hid #1730 for a whole gate. Under `ulimit -v`
clang hit the cap on ritz1's tokens.ll and build.py reported success. Without
the ulimit, the same compile ran unbounded and took the host down.

These tests put a fake `clang` first on PATH. It intercepts only the `-O2`
object compile and passes every other clang call (the runtime object, the link)
through to the real clang. The fake can:

* exit 1                -> the build must fail, naming the file, status, stderr
* sleep (with a child)  -> the timeout must fire, and kill the whole group
* allocate past the cap -> RLIMIT_AS must stop it, and the build must fail
* pass through          -> the build succeeds with zero recorded failures

Nothing here runs a real -O2 compile on large IR (see the #1731 memory-safety
note): the passthrough case compiles a one-function program.
"""

import importlib.util
import os
import shutil
import signal
import stat
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

PKG_DIR = Path(__file__).resolve().parents[1]
REAL_CLANG = shutil.which("clang")

pytestmark = pytest.mark.skipif(REAL_CLANG is None, reason="clang not on PATH")

FAKE_CLANG = textwrap.dedent(
    """\
    #!{python}
    import os, subprocess, sys, time
    args = sys.argv[1:]
    mode = os.environ.get("FAKE_CLANG_MODE", "pass")
    if "-O2" not in args:
        os.execv({real!r}, [{real!r}] + args)
    with open({log!r}, "a") as f:
        f.write(" ".join(args) + "\\n")
    if mode == "pass":
        os.execv({real!r}, [{real!r}] + args)
    if mode == "fail":
        sys.stderr.write("noise line\\n" * 50)
        sys.stderr.write("fake clang: LLVM ERROR: deliberate -O2 failure\\n")
        sys.exit(1)
    if mode == "crash":
        # The shape of a real clang backend crash (AGAST #1736): the cause is
        # at the top, followed by dozens of stack frames.
        sys.stderr.write(
            "fatal error: error in backend: Cannot select: intrinsic %llvm.x86.sha256rnds2\\n"
            "PLEASE submit a bug report to https://github.com/llvm/llvm-project/issues/\\n"
            "Stack dump:\\n"
            "0.\\tProgram arguments: clang -c -O2 sha256.ll\\n"
            "1.\\tCode generation\\n"
            "2.\\tRunning pass 'Function Pass Manager' on module 'sha256.ll'.\\n"
            "3.\\tRunning pass 'X86 DAG->DAG Instruction Selection' on function '@sha256_transform_ni'\\n")
        for i in range(40):
            sys.stderr.write(f" {{i}} libLLVM.so.21.1 0x00007ebc2792ec2c frame{{i}}\\n")
        sys.stderr.write("clang: error: clang frontend command failed with exit code 70\\n")
        sys.exit(1)
    if mode == "sleep":
        # A grandchild too, so the test can prove the whole group is killed.
        child = subprocess.Popen(["sleep", "600"])
        with open({pids!r}, "w") as f:
            f.write(f"{{os.getpid()}} {{child.pid}}\\n")
        time.sleep(600)
        sys.exit(0)
    if mode == "hog":
        try:
            buf = bytearray(1024 * 1024 * 1024)  # 1 GiB, far over the test cap
        except MemoryError:
            sys.stderr.write("fake clang: MemoryError under the cap\\n")
            sys.exit(70)
        sys.stderr.write("fake clang: allocation was NOT capped\\n")
        sys.exit(0)
    sys.exit(99)
    """
)


@pytest.fixture
def buildpy(request):
    # build.py does `from cache import BuildCache`; load fresh per test so the
    # module-level failure counter starts at zero.
    sys.path.insert(0, str(PKG_DIR))
    request.addfinalizer(lambda: sys.path.remove(str(PKG_DIR)))
    spec = importlib.util.spec_from_file_location("ritz_buildpy_1731", PKG_DIR / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeClang:
    def __init__(self, tmp_path: Path, monkeypatch):
        bindir = tmp_path / "fakebin"
        bindir.mkdir()
        self.log = tmp_path / "o2_calls.log"
        self.pids = tmp_path / "o2_pids"
        self.log.write_text("")
        path = bindir / "clang"
        path.write_text(FAKE_CLANG.format(
            python=sys.executable, real=REAL_CLANG, log=str(self.log), pids=str(self.pids)))
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
        self._mp = monkeypatch
        self.mode("pass")

    def mode(self, m: str) -> None:
        self._mp.setenv("FAKE_CLANG_MODE", m)

    def o2_calls(self):
        return self.log.read_text().splitlines()


@pytest.fixture
def fake_clang(tmp_path, monkeypatch):
    return FakeClang(tmp_path, monkeypatch)


@pytest.fixture
def pkg(tmp_path):
    p = tmp_path / "o2pkg"
    (p / "src").mkdir(parents=True)
    (p / "ritz.toml").write_text(
        '[package]\nname = "o2pkg"\nversion = "0.1.0"\nsources = ["src"]\n\n'
        '[[bin]]\nname = "o2pkg"\nentry = "main::main"\n'
    )
    (p / "src" / "main.ritz").write_text("fn main() -> i32\n    return 42\n")
    return p


def _build(buildpy, monkeypatch, pkg, *extra):
    monkeypatch.setattr(sys, "argv", ["build.py", "build", str(pkg), "--no-cache", *extra])
    return buildpy.main() or 0


def _text(capsys):
    out = capsys.readouterr()
    return out.out + out.err


def _pids(fake: "FakeClang") -> list[int]:
    """The sleeping fake clang's pid and its child's, once it has written
    both; none before."""
    try:
        return [int(p) for p in fake.pids.read_text().split()]
    except (FileNotFoundError, ValueError):
        return []


def _gone(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().split(") ", 1)[1].startswith("Z")  # zombie = dead
    except (FileNotFoundError, ProcessLookupError):
        # ENOENT: no such pid. ESRCH: reaped between open() and read().
        return True


@pytest.mark.integration
def test_gone_treats_a_pid_reaped_between_open_and_read_as_gone(monkeypatch):
    # a process reaped after open() of /proc/<pid>/stat but before
    # read() makes read() raise ProcessLookupError (ESRCH). Pin that window:
    # open the real file, then kill and reap the child, then hand it back.
    child = subprocess.Popen(["sleep", "30"])
    real_open = open

    def open_then_reap(path, *a, **kw):
        f = real_open(path, *a, **kw)
        child.kill()
        child.wait()
        return f

    monkeypatch.setitem(globals(), "open", open_then_reap)
    assert _gone(child.pid)


# --- the acceptance tests from the ticket ----------------------------------


@pytest.mark.integration
def test_passing_o2_compile_succeeds_with_zero_failures(buildpy, fake_clang, pkg,
                                                        monkeypatch, capsys):
    rc = _build(buildpy, monkeypatch, pkg)
    assert rc == 0, _text(capsys)
    assert len(fake_clang.o2_calls()) == 1, "the -O2 object compile never ran"
    assert buildpy.CLANG_OBJ_FAILURES == 0


@pytest.mark.integration
def test_failing_o2_compile_fails_the_build_loudly(buildpy, fake_clang, pkg,
                                                   monkeypatch, capsys):
    fake_clang.mode("fail")
    rc = _build(buildpy, monkeypatch, pkg)
    text = _text(capsys)

    assert len(fake_clang.o2_calls()) == 1, "the -O2 object compile never ran"
    assert rc != 0, "a failed clang -c -O2 must not be linked around"
    assert buildpy.CLANG_OBJ_FAILURES == 1
    assert "clang -c failed" in text
    assert "flags: -c --target=x86_64-unknown-linux-gnu -O2 " in text, "must name the object flags"
    assert ".ll" in text and "main.ritz" in text, "must name the file"
    assert "exit status 1" in text
    # The stderr *tail*: the real error is the last line, after 50 lines of noise.
    assert "deliberate -O2 failure" in text
    assert text.count("noise line") < 50, "should show the tail, not all of stderr"
    assert "Linking" not in text, "a failed object compile must stop before the link"


@pytest.mark.integration
def test_clang_crash_report_shows_the_cause_not_just_stack_frames(
        buildpy, fake_clang, pkg, monkeypatch, capsys):
    """AGAST #1736: CI showed only the last 20 stack frames of a clang crash,
    so the cause (the backend error and the pass that crashed) was cut off.
    The report must keep both, plus the tail, and still not dump everything."""
    fake_clang.mode("crash")
    rc = _build(buildpy, monkeypatch, pkg)
    text = _text(capsys)

    assert rc != 0
    assert buildpy.CLANG_OBJ_FAILURES == 1
    assert "Cannot select: intrinsic %llvm.x86.sha256rnds2" in text
    assert "Running pass 'X86 DAG->DAG Instruction Selection'" in text
    assert "@sha256_transform_ni" in text
    assert "exit code 70" in text, "the tail must still be shown"
    assert text.count("libLLVM.so.21.1") < 40, "should not dump every stack frame"


@pytest.mark.integration
def test_o2_timeout_fires_and_kills_the_process_group(buildpy, fake_clang, pkg,
                                                      monkeypatch, capsys):
    fake_clang.mode("sleep")
    monkeypatch.setenv(buildpy.CLANG_OBJ_TIMEOUT_ENV, "2")

    # Run the build on a daemon thread so a broken timeout (or killing only
    # the driver, which leaves the grandchild holding the stderr pipe open)
    # fails this test instead of hanging the suite.
    result = {}
    worker = threading.Thread(
        target=lambda: result.setdefault("rc", _build(buildpy, monkeypatch, pkg)),
        daemon=True)
    worker.start()
    # The build reaches its -O2 step only after the stages before it, which
    # a loaded host slows down: time the kill from the fake clang's start,
    # its pid file, not from the build's.
    started = time.monotonic() + 600
    while worker.is_alive() and len(_pids(fake_clang)) < 2 and time.monotonic() < started:
        time.sleep(0.1)
    worker.join(30)
    if worker.is_alive():
        for pid in _pids(fake_clang):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        worker.join(10)
        pytest.fail("build hung past the 2s clang timeout (process group not killed?)")
    rc = result["rc"]
    text = _text(capsys)

    assert rc != 0
    assert buildpy.CLANG_OBJ_FAILURES == 1
    assert "timed out after 2s" in text
    driver, grandchild = _pids(fake_clang)
    deadline = time.monotonic() + 5
    while not (_gone(driver) and _gone(grandchild)) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert _gone(driver), "timed-out clang driver still running"
    assert _gone(grandchild), "timed-out clang's child still running (group not killed)"


@pytest.mark.integration
def test_o2_compile_is_address_space_capped(buildpy, fake_clang, pkg,
                                            monkeypatch, capsys):
    fake_clang.mode("hog")
    monkeypatch.setenv(buildpy.CLANG_OBJ_MEM_ENV, "256")
    rc = _build(buildpy, monkeypatch, pkg)
    text = _text(capsys)

    assert "allocation was NOT capped" not in text, "RLIMIT_AS was not applied"
    assert "MemoryError under the cap" in text
    assert rc != 0
    assert buildpy.CLANG_OBJ_FAILURES == 1
    assert "address space 256 MiB" in text


# --- the bounds themselves ---------------------------------------------------


@pytest.mark.unit
def test_bounds_have_safe_defaults_and_ignore_garbage(buildpy, monkeypatch):
    monkeypatch.delenv(buildpy.CLANG_OBJ_TIMEOUT_ENV, raising=False)
    assert buildpy._env_int(buildpy.CLANG_OBJ_TIMEOUT_ENV, 300) == 300
    for bad in ("abc", "0", "-5"):
        monkeypatch.setenv(buildpy.CLANG_OBJ_TIMEOUT_ENV, bad)
        assert buildpy._env_int(buildpy.CLANG_OBJ_TIMEOUT_ENV, 300) == 300
    monkeypatch.setenv(buildpy.CLANG_OBJ_TIMEOUT_ENV, "7")
    assert buildpy._env_int(buildpy.CLANG_OBJ_TIMEOUT_ENV, 300) == 7


@pytest.mark.unit
def test_no_silent_fallback_remains_in_build_py():
    # Grep guard: no code but the bounded helper's caller spells an object
    # compile's level. build_pipeline.py holds build.py's compile code.
    src = "".join((PKG_DIR / f).read_text() for f in (
        "build.py", "build_pipeline.py", "build_testrun.py", "build_cli.py", "manifest.py"))
    assert '"-O2"' not in src, "an unbounded clang -O2 call appeared"
    assert src.count('*level, "-fPIC"') == 1, "a second hosted object compile appeared"
