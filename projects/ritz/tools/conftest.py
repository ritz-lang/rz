"""tools/ test configuration: load ritz0's spawn_guard (AGAST #4092).

`make tools-unit` runs `pytest tools/`, which never reads ritz0/conftest.py,
so AGAST #1805's rule (a test that starts a process must be `integration`)
went unenforced here: 454 unmarked tools/ tests spawned on 2026-11-18.  With
the guard loaded, an unmarked tools/ test that starts a process fails, naming
the command, and `-m "not integration"` really is the no-subprocess tier for
tools/ too.  tools/test_tools_spawn_guard.py checks this stays loaded.

cost_meter (AGAST #5059) is ritz0's pytest plugin for per-file CPU-seconds;
tools/test_tools_budget.py checks it stays loaded so main.yml's tools step
can write the report `tools/tools_budget.toml` is checked against.

ritz0/ and ritz0/harness/ (where spawn_guard lives, AGAST #3915) are
appended to sys.path (not prepended) so no tools/ module is shadowed.  In a mixed session (`pytest ritz0/tests/x.py tools/y.py`) both
conftests name the plugin, and pytest registers it once.
"""

import fcntl
import importlib
import os
import re
import shutil
import sys
from pathlib import Path

import pytest

_OBJ_PRODUCER_ENV = "RITZ_OBJ_PRODUCER"  # producers.OBJ_PRODUCER_ENV
_RITZ0 = Path(__file__).resolve().parent.parent / "ritz0"
for _dir in (str(_RITZ0), str(_RITZ0 / "harness")):
    if _dir not in sys.path:
        sys.path.append(_dir)

# warnings_gate: pytest's collection warnings are errors here
# too; tests/test_warnings_gate.py checks this line stays.
# cost_meter: the same per-file CPU-seconds plugin the ritz0
# suite uses, so main.yml's tools step can hold tools/ to its own budget.
pytest_plugins = ["spawn_guard", "warnings_gate", "cost_meter"]

# The system producers for every build in the suite, its children's too:
# rllvm, rld and razm are workspace packages, built cold on first use, and
# no tools/ test may run a package build. Set here, not defaulted: an outer
# RITZ_OBJ_PRODUCER=rllvm must not bring the build back.
# A test of the producer logic sets its own, with a fake tool behind
# RITZ_RLLVM / RITZ_RLD / RITZ_RAZM (test_tools_no_package_builds.py).
os.environ.update({_OBJ_PRODUCER_ENV: "clang", "RITZ_LINK_PRODUCER": "ld",
                   "RITZ_ASM_PRODUCER": "as"})


def _xdist_shared_dir(tmp_path_factory) -> Path:
    """A directory every worker of this session sees: the xdist workers'
    basetemps share a parent, a serial run has its own basetemp."""
    base = tmp_path_factory.getbasetemp()
    return base.parent if os.environ.get("PYTEST_XDIST_WORKER") else base


def _seed_package(root: Path) -> Path:
    """A test-only package whose names no test uses: its test file."""
    pkg = root / "seed"
    (pkg / "src").mkdir(parents=True)
    (pkg / "test").mkdir()
    (pkg / "ritz.toml").write_text(
        '[package]\nname = "seed"\nversion = "0.1.0"\nsources = ["src"]\n\n'
        '[build]\ntest_only = true\n')
    (pkg / "src" / "s.ritz").write_text("pub fn one() -> i32\n    1\n")
    seed = pkg / "test" / "test_seed.ritz"
    seed.write_text("import s\n\n[[test]]\nfn test_one() -> i32\n"
                    "    assert one() == 1\n    0\n")
    return seed


def _cas():
    for d in (str(_RITZ0.parent), str(_RITZ0)):
        if d not in sys.path:
            sys.path.insert(0, d)
    return importlib.import_module("cas")


def _build_closure_store(shared: Path, host: Path, target, producer) -> Path:
    """The shared store for one (target pin, object producer) pair, built by
    the first worker to hold its lock. Keys fold both in, so a store built
    under other settings would be a store of misses. `target` None is this
    host's: keyed by its value, since whichever build runs first caches it in
    `cas._TARGET`."""
    cas = _cas()
    target = target or cas.target_id()
    tag = re.sub(r"[^\w.-]", "_", f"{target}-{producer or 'default'}")
    store = shared / f"ritzunit-closure-{tag}"
    complete = shared / f"ritzunit-closure-{tag}.complete"
    with open(shared / f"ritzunit-closure-{tag}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if complete.is_file():
            return store
        work = shared / f"ritzunit-closure-{tag}.work"
        shutil.rmtree(work, ignore_errors=True)
        seed = _seed_package(work)
        with pytest.MonkeyPatch.context() as mp:
            if not os.environ.get("RITZ_NO_CAS"):
                importlib.import_module("host_store").read_through(mp, cas, cas.ArtifactStore(host))
            mp.setenv(cas.CAS_DIR_ENV, str(work / "cas"))
            mp.delenv(cas.STATS_LOG_ENV, raising=False)
            mp.delenv("RITZ_NO_CAS", raising=False)
            mp.setattr(cas, "STATS", cas.Stats())
            mp.setattr(cas, "_TARGET", target)
            if producer:
                mp.setenv(_OBJ_PRODUCER_ENV, producer)
            else:
                mp.delenv(_OBJ_PRODUCER_ENV, raising=False)
            result = importlib.import_module("test_runner").run_test_file(str(seed))
        assert result[:2] == (1, 0), f"the seed test file failed: {result}"
        shutil.rmtree(store, ignore_errors=True)
        (work / "cas").rename(store)
        complete.write_text("")
        return store


@pytest.fixture(scope="session")
def ritzunit_closure_store(tmp_path_factory):
    """`store(target, producer)`: an artifact store holding ritzunit's and
    ritzlib's closure as built under that `cas._TARGET` pin and
    RITZ_OBJ_PRODUCER, built once per session and shared by every worker.
    Copy it into a test's private store; never write to it.

    A cold closure is ~40 CPU-s of ritz0 for each test that runs a test file
    from an empty store, so what the host's store holds of it is copied
    (host_store.py). The seed package's name, sources and test file are
    its own, so a test's package and harness still miss (module identities
    are package-relative). Building it costs the first test that asks."""
    shared = _xdist_shared_dir(tmp_path_factory)
    # Now, before a test's own fixture points RITZ_CACHE_DIR at its store.
    host = _cas().default_root()
    return lambda target, producer: _build_closure_store(shared, host, target, producer)


@pytest.fixture
def warm_store(private_store, ritzunit_closure_store) -> Path:
    """The test file's own `private_store` fixture, holding the closure built
    under the settings that fixture left in effect (its target pin and object
    producer), so the test's keys find it."""
    cas = importlib.import_module("cas")
    store = ritzunit_closure_store(cas._TARGET, os.environ.get(_OBJ_PRODUCER_ENV))
    shutil.copytree(store, private_store, dirs_exist_ok=True)
    return private_store


@pytest.fixture
def ritzunit_objects_replay(monkeypatch, tmp_path):
    """`replay()`: from then on, test_runner.build_runner_objects hands back
    the ritzunit objects its last real call built (copied out of that call's
    scratch directory) instead of building them again.

    For a test whose claim is about its own modules or its harness under
    RITZ_NO_CAS: with the store off, the second build recompiles ritzunit's
    whole closure (~45 CPU-s) to prove nothing about that claim. The test's
    own dependencies and harness still compile, and the binary still links
    and runs."""
    test_runner = importlib.import_module("test_runner")
    real = test_runner.build_runner_objects
    keep = tmp_path / "ritzunit-objects"
    state = {"saved": None, "replay": False}

    def build_runner_objects(tmpdir, ll_cache, *args, **kwargs):
        if state["replay"]:
            assert state["saved"] is not None, "replay() before a real build"
            return list(state["saved"]), None
        objects, error = real(tmpdir, ll_cache, *args, **kwargs)
        if error is None:
            shutil.rmtree(keep, ignore_errors=True)
            keep.mkdir()
            state["saved"] = [str(shutil.copy2(o, keep / f"{i}-{Path(o).name}"))
                              for i, o in enumerate(objects)]
        return objects, error

    monkeypatch.setattr(test_runner, "build_runner_objects", build_runner_objects)
    return lambda: state.update(replay=True)
