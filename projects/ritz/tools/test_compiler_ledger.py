"""tools/compiler_ledger.py: the proven-closure ledger (AGAST #6776).

A gate whose compiler step passed at a closure key records it; a later gate
on any host with that key skips the step.  The ledger is a git ref pushed
to origin (omegalisk and the skronks share nothing else) and, when set, a
file under RZ_TOOLCHAIN_PUBLISH_DIR.  A failed step is never recorded and a
ledger that cannot be read or written proves nothing: the step runs.

Each test builds throwaway repos: a bare "origin" and clones of it, one per
host.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import compiler_ledger
from compiler_ledger import Proof

pytestmark = pytest.mark.integration  # every test starts git


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def host(tmp_path: Path, name: str, origin: Path) -> Path:
    """A clone of `origin` with one commit of its own, as a gate host has."""
    r = tmp_path / name
    subprocess.run(["git", "clone", "-q", str(origin), str(r)], check=True,
                   capture_output=True)
    git(r, "config", "user.email", "t@t")
    git(r, "config", "user.name", "t")
    return r


@pytest.fixture
def origin(tmp_path: Path) -> Path:
    o = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", str(o)], check=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "init", "-q", str(seed)], check=True)
    git(seed, "config", "user.email", "t@t")
    git(seed, "config", "user.name", "t")
    (seed / "f").write_text("x\n")
    git(seed, "add", "-A")
    git(seed, "commit", "-qm", "seed")
    git(seed, "push", "-q", str(o), "HEAD:refs/heads/main")
    return o


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv(compiler_ledger.DIR_ENV, raising=False)
    monkeypatch.setenv(compiler_ledger.REMOTE_ENV, "origin")


def proof(key="K1", step="ritz1 unit suites", tier="train", sha="a" * 40) -> Proof:
    return Proof(key, step, sha, "2026-12-18T18:00:00Z", tier)


def test_a_recorded_step_is_found_by_its_key_and_step(tmp_path, origin):
    a = host(tmp_path, "a", origin)
    lines = compiler_ledger.record(a, [proof()])
    assert any("recorded" in ln for ln in lines), lines
    ledger = compiler_ledger.load(a)
    got = ledger.find("K1", ["ritz1 unit suites"], "train")
    assert got == proof()
    assert ledger.find("K2", ["ritz1 unit suites"], "train") is None
    assert ledger.find("K1", ["Bootstrap chain + regression matrix"], "train") is None
    assert proof(sha="0123456789" * 4).skip_line("ritz1 unit suites") == (
        "SKIPPED ritz1 unit suites: compiler closure K1 proven at 0123456 (2026-12-18)")


def test_a_proof_counts_for_its_tier_and_below_and_the_newest_is_named(tmp_path, origin):
    a = host(tmp_path, "a", origin)
    old = Proof("K1", "ritz1 unit suites", "b" * 40, "2026-12-01T00:00:00Z", "train")
    compiler_ledger.record(a, [old, proof(tier="train")])
    ledger = compiler_ledger.load(a)
    assert ledger.find("K1", ["ritz1 unit suites"], "spec") is not None
    assert ledger.find("K1", ["ritz1 unit suites"], "train") == proof()
    assert ledger.find("K1", ["ritz1 unit suites"], "release") is None


def test_two_hosts_recording_apart_keep_both_proofs(tmp_path, origin):
    """Host b records without having seen a's push: its push is not a fast
    forward, so it merges origin's ledger and pushes the union.  Host c,
    which recorded nothing, finds both through origin."""
    a, b = host(tmp_path, "a", origin), host(tmp_path, "b", origin)
    compiler_ledger.record(a, [proof("K1")])
    compiler_ledger.record(b, [proof("K2")])
    c = host(tmp_path, "c", origin)
    ledger = compiler_ledger.load(c)
    assert ledger.find("K1", ["ritz1 unit suites"], "train")
    assert ledger.find("K2", ["ritz1 unit suites"], "train")


def test_the_publish_dir_carries_the_ledger_without_a_remote(tmp_path, origin, monkeypatch):
    pub = tmp_path / "publish"
    pub.mkdir()
    monkeypatch.setenv(compiler_ledger.DIR_ENV, str(pub))
    monkeypatch.setenv(compiler_ledger.REMOTE_ENV, "none")
    a, b = host(tmp_path, "a", origin), host(tmp_path, "b", origin)
    compiler_ledger.record(a, [proof()])
    assert compiler_ledger.load(b).find("K1", ["ritz1 unit suites"], "train") == proof()


def test_an_unreachable_origin_says_so_and_keeps_the_local_proof(tmp_path, origin):
    a = host(tmp_path, "a", origin)
    git(a, "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    lines = compiler_ledger.record(a, [proof()])
    assert any("could not push" in ln for ln in lines), lines
    ledger = compiler_ledger.load(a)
    assert ledger.find("K1", ["ritz1 unit suites"], "train") == proof()
    assert any("could not fetch" in ln for ln in ledger.lines), ledger.lines


def test_an_empty_or_broken_ledger_proves_nothing(tmp_path, origin):
    a = host(tmp_path, "a", origin)
    assert compiler_ledger.load(a).find("K1", ["ritz1 unit suites"], "train") is None
    assert compiler_ledger.parse("not\ta\tproof\n\n" + proof().line() + "\n") == [proof()]
    assert compiler_ledger.load(tmp_path / "not-a-repo").proofs == []
