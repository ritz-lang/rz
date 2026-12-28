"""conftest item 17: the controller warms ritzunit's runner objects.

A test binary links ritzunit's closure (58 modules), compiled into the
session's private CAS.  Cold, that is ~86 CPU-s under ritz0 and ~26 under each
ritz1, billed to whichever test builds a test binary first (AGAST #7501:
test_match_assert_arm.py, 142.6 CPU-s against a 135.0 cap).  The xdist
controller warms each compiler's runner objects in the background instead,
holding a lock a test's build waits on, so the test finds them in the store.
"""

import fcntl
import os
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

import conftest
import runner_warm
import test_runner


def _held(lock: Path) -> bool:
    """Whether someone holds `lock` exclusively."""
    with open(lock, "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(f, fcntl.LOCK_UN)
        return False


@pytest.fixture
def warm_dir(tmp_path, monkeypatch):
    monkeypatch.setenv(runner_warm.WARM_DIR_ENV, str(tmp_path))
    return tmp_path


@pytest.mark.unit
def test_a_runner_build_waits_for_its_compilers_warmer(warm_dir, monkeypatch):
    built = threading.Event()
    monkeypatch.setattr(test_runner, "build_runner_objects",
                        lambda *a, **k: built.set() or ([], None))
    runner_warm.install(test_runner)
    lock = runner_warm.lock_path("ritz1")
    with open(lock, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        t = threading.Thread(target=test_runner.build_runner_objects,
                             args=("d", {}), kwargs={"compiler": "ritz1"})
        t.start()
        assert not built.wait(0.3), "built while the warmer held the lock"
        # Another compiler's runner does not wait on this one.
        test_runner.build_runner_objects("d", {}, compiler="ritz0")
    t.join(5)
    assert built.is_set()


@pytest.mark.unit
def test_install_is_idempotent_and_keeps_the_signature(warm_dir, monkeypatch):
    calls = []
    monkeypatch.setattr(test_runner, "build_runner_objects",
                        lambda *a, **k: calls.append((a, k)) or (["o"], None))
    runner_warm.install(test_runner)
    wrapped = test_runner.build_runner_objects
    runner_warm.install(test_runner)
    assert test_runner.build_runner_objects is wrapped
    assert test_runner.build_runner_objects("d", {}, (), "ritz0") == (["o"], None)
    assert calls == [(("d", {}, (), "ritz0"), {})]


@pytest.mark.unit
def test_no_warm_dir_no_wait(monkeypatch):
    monkeypatch.delenv(runner_warm.WARM_DIR_ENV, raising=False)
    assert runner_warm.lock_path("ritz0") is None
    runner_warm.wait_for("ritz0")  # returns at once


@pytest.mark.integration
def test_the_warmer_holds_its_lock_until_it_exits(warm_dir):
    proc = runner_warm.start("ritz0", cmd=[sys.executable, "-c",
                                           "import sys; sys.stdin.read()"],
                             stdin=subprocess.PIPE)
    lock = runner_warm.lock_path("ritz0")
    # Held by the time start() returns: no worker can get in ahead of it.
    assert _held(lock)
    proc.stdin.close()
    proc.wait(10)
    assert not _held(lock)


@pytest.mark.unit
@pytest.mark.parametrize("ritz1_verdict", ["", "make failed"], ids=["built", "broken"])
def test_the_controller_warms_each_compiler_once(warm_dir, monkeypatch, ritz1_verdict):
    started = []
    monkeypatch.setattr(conftest, "build_ritz1_artifacts", lambda: ritz1_verdict)
    monkeypatch.setattr(conftest, "build_producer", lambda name: "")
    monkeypatch.setattr(runner_warm, "start", lambda c, **k: started.append(c))
    monkeypatch.setattr(conftest, "_WARMERS", [])
    monkeypatch.setattr(conftest, "RITZ1_SELFHOSTED", warm_dir / "ritz1")
    (warm_dir / "ritz1").write_text("")
    config = SimpleNamespace(stash=pytest.Stash(), getoption=lambda name: False)
    for _ in range(2):
        conftest.pytest_configure_node(SimpleNamespace(config=config, workerinput={}))
    # A ritz1_bootstrap the session could not build is not warmed: its
    # tests fail on the verdict.
    assert started == (["ritz0", "ritz1", "ritz1_bootstrap"] if not ritz1_verdict
                       else ["ritz0", "ritz1"])


@pytest.mark.unit
def test_no_build_session_warms_nothing(warm_dir, monkeypatch):
    started = []
    monkeypatch.setattr(runner_warm, "start", lambda c, **k: started.append(c))
    monkeypatch.setattr(conftest, "_WARMERS", [])
    config = SimpleNamespace(stash=pytest.Stash(), getoption=lambda name: True)
    conftest.pytest_configure_node(SimpleNamespace(config=config, workerinput={}))
    assert started == []


@pytest.mark.unit
def test_this_session_set_the_warm_dir():
    # pytest_configure sets it on the controller, before xdist spawns a worker.
    assert os.environ.get(runner_warm.WARM_DIR_ENV)
