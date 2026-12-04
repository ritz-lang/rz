"""cas.target_id's `clang --version` probe is bounded (AGAST #4148).

It ran as `with Popen(...) as proc: proc.communicate(timeout=30)`. On a
timeout, Popen.__exit__ ran before the `except` and wait()ed for the hung
clang with no bound, so the timeout never took effect and a wedged clang
hung every build. A fake `clang` on PATH that sleeps must now give up
within the bound.

The version line is remembered in CLANG_VERSION_MEMO under the clang
binary's path, size and mtime, so a build after the bootstrap runs no clang
at all; a changed binary is probed again.
"""

import importlib
import os
import sys
import time
from pathlib import Path

import pytest

PKG_DIR = Path(__file__).resolve().parents[1]
if str(PKG_DIR) not in sys.path:
    sys.path.insert(0, str(PKG_DIR))

cas = importlib.import_module("cas")


def _fake_clang(tmp_path: Path, monkeypatch, body: str) -> None:
    clang = tmp_path / "clang"
    clang.write_text("#!/bin/sh\n" + body + "\n")
    clang.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setattr(cas, "_TARGET", None)
    monkeypatch.setattr(cas, "CLANG_VERSION_MEMO", tmp_path / "memo" / "clang-version")


@pytest.mark.integration
def test_hung_clang_version_gives_up_within_the_bound(tmp_path, monkeypatch):
    # `sleep` without exec: a grandchild holds stdout open after the
    # shell is killed, so the fix must not read the pipe to EOF either.
    _fake_clang(tmp_path, monkeypatch, "sleep 10")
    monkeypatch.setattr(cas, "CLANG_VERSION_TIMEOUT", 0.3)
    start = time.monotonic()
    tid = cas.target_id()
    elapsed = time.monotonic() - start
    assert elapsed < 5, f"target_id() took {elapsed:.1f}s past a 0.3s bound"
    assert tid.endswith("/clang-missing"), tid


@pytest.mark.integration
def test_clang_version_first_line_is_the_target(tmp_path, monkeypatch):
    _fake_clang(tmp_path, monkeypatch, "echo 'fake clang 99.0'; echo second")
    assert cas.target_id().endswith("/fake clang 99.0")


# --- the version memo: clang runs once per clang binary ------------------------

def _memo(tmp_path: Path, monkeypatch) -> Path:
    memo = tmp_path / "memo" / "clang-version"
    monkeypatch.setattr(cas, "CLANG_VERSION_MEMO", memo)
    return memo


def _counting_clang(tmp_path: Path, monkeypatch, version: str) -> Path:
    runs = tmp_path / "runs"
    _fake_clang(tmp_path, monkeypatch, f"echo x >> {runs}; echo '{version}'")
    return runs


@pytest.mark.integration
def test_an_unchanged_clang_is_not_run_again(tmp_path, monkeypatch):
    _memo(tmp_path, monkeypatch)
    runs = _counting_clang(tmp_path, monkeypatch, "fake clang 99.0")
    assert cas.target_id().endswith("/fake clang 99.0")
    monkeypatch.setattr(cas, "_TARGET", None)
    assert cas.target_id().endswith("/fake clang 99.0")
    assert runs.read_text().count("x") == 1


@pytest.mark.integration
def test_a_changed_clang_is_probed_again(tmp_path, monkeypatch):
    _memo(tmp_path, monkeypatch)
    runs = _counting_clang(tmp_path, monkeypatch, "fake clang 99.0")
    assert cas.target_id().endswith("/fake clang 99.0")
    _counting_clang(tmp_path, monkeypatch, "fake clang 100.0 with a longer line")
    assert cas.target_id().endswith("/fake clang 100.0 with a longer line")
    assert runs.read_text().count("x") == 2


@pytest.mark.integration
def test_no_clang_on_path_is_missing_without_a_memo(tmp_path, monkeypatch):
    memo = _memo(tmp_path, monkeypatch)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.setattr(cas, "_TARGET", None)
    assert cas.target_id().endswith("/clang-missing")
    assert not memo.exists()


@pytest.mark.integration
def test_a_failed_probe_is_not_remembered(tmp_path, monkeypatch):
    memo = _memo(tmp_path, monkeypatch)
    _fake_clang(tmp_path, monkeypatch, "sleep 10")
    monkeypatch.setattr(cas, "CLANG_VERSION_TIMEOUT", 0.3)
    assert cas.target_id().endswith("/clang-missing")
    assert not memo.exists()
