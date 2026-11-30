"""repro_check.py: the reproducible-build gate's own logic (AGAST #5187).

The expensive half -- building the compiler twice -- runs as
`make repro-check`.  These tests pin the parts that decide what that run
compares, so a gate that silently compares nothing (an empty glob, a group
whose artifact stopped being produced) fails here instead of passing there.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
import repro_check  # noqa: E402

pytestmark = pytest.mark.unit


def _touch(root: Path, rel: str, data: bytes = b"x") -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def test_collect_hashes_every_matched_artifact(tmp_path):
    _touch(tmp_path, "a/x.ll", b"one")
    _touch(tmp_path, "a/x.o", b"two")
    got = repro_check.collect(tmp_path, (("a/*.ll",), ("a/*.o",)))
    assert set(got) == {"a/x.ll", "a/x.o"}
    assert got["a/x.ll"] == hashlib.sha256(b"one").hexdigest()


def test_collect_refuses_a_group_that_matches_nothing(tmp_path):
    """The cardinal sin: an artifact the build should produce is missing, so
    the comparison would cover less than it claims."""
    _touch(tmp_path, "a/x.ll", b"one")
    with pytest.raises(repro_check.ReproError, match="no artifact matched"):
        repro_check.collect(tmp_path, (("a/*.ll",), ("a/*.o",)))


def test_collect_accepts_any_alternative_that_matches(tmp_path):
    """A group is a tuple of alternatives; whichever the build produced is
    collected, and an alternative that matches nothing is not an error."""
    _touch(tmp_path, "build/ritz1", b"binary")
    got = repro_check.collect(
        tmp_path, (("build/ritz1", "build/ritz1.moved"),))
    assert set(got) == {"build/ritz1"}


def test_compare_names_each_side_of_every_difference():
    first = {"m.ll": "a" * 64, "only-first": "x" * 64}
    second = {"m.ll": "b" * 64, "only-second": "y" * 64}
    problems = repro_check.compare(first, second)
    assert len(problems) == 3, problems
    assert any("m.ll" in p and "sha256" in p for p in problems)
    assert any("only-first" in p and "first checkout" in p for p in problems)
    assert any("only-second" in p and "second checkout" in p for p in problems)


def test_compare_is_empty_for_identical_manifests():
    assert repro_check.compare({"m": "x"}, {"m": "x"}) == []


def test_build_env_isolates_and_varies_every_knob(tmp_path):
    base = {"PATH": "/bin", "KEEP": "1", "MAKEFLAGS": "-j8", "MAKELEVEL": "1"}
    e0 = repro_check.build_env(tmp_path / "a", 0, 2, base=base)
    e1 = repro_check.build_env(tmp_path / "b", 1, 8, base=base)
    for key in ("HOME", "TMPDIR", "XDG_CACHE_HOME", "RITZ_CACHE_DIR", "LC_ALL"):
        assert e0[key] != e1[key], key
    assert (e0["RITZ1_JOBS"], e1["RITZ1_JOBS"]) == ("2", "8")
    assert e0["PATH"] == e1["PATH"] == "/bin"
    assert e0["KEEP"] == e1["KEEP"] == "1"
    # The ticket asks for a different environment order too; `environ` is an
    # ordered sequence a child process sees.
    assert list(e0) != list(e1)
    # A surrounding `make -j` must not leak its jobserver into the child.
    assert "MAKEFLAGS" not in e0 and "MAKELEVEL" not in e0


def test_artifact_groups_cover_both_halves_of_the_claim():
    """`collect` fails on an empty group, so this pins that the groups name
    the compiler build's .ll/.o/binaries and the freestanding target's
    kept artifacts and binaries."""
    compiler = [pat for group in repro_check.COMPILER_GROUPS for pat in group]
    assert any(p.endswith("*.ll") for p in compiler)
    assert any(p.endswith("*.o") for p in compiler)
    assert any(p.endswith("ritz1_bootstrap") for p in compiler)
    free = [pat for group in repro_check.FREESTANDING_GROUPS for pat in group]
    assert any(p.endswith("*.ll") for p in free)
    assert any(p.endswith("*.o") for p in free)
    assert any(p.endswith(".elf") for p in free)


@pytest.mark.integration
def test_extract_reads_the_commit_not_the_working_tree(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "a.txt").write_text("committed\n")
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t",
                    "-c", "user.name=t", "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t",
                    "-c", "user.name=t", "commit", "-qm", "one"], check=True)
    (repo / "a.txt").write_text("uncommitted\n")
    dest = tmp_path / "out"
    repro_check.extract(repo, "HEAD", dest)
    assert (dest / "a.txt").read_text() == "committed\n"
