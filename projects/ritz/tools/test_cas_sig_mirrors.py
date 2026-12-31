"""AGAST #6087: a deleted tree's compile caches must not outlive it.

ritz0 and ritz1 keep a sig per source at
`<sig root>/<compiler>/<realpath of source>.sig` (ritz0/emitter/fn_cache.py,
ritz1/src/fn_cache.ritz), so every gate tree, per-job checkout and gate
TMPDIR leaves a mirror of itself in every compiler's namespace. Nothing
removed them: bangerang ran out of disk with ~20 GB of mirrors of deleted
gate trees. This file pins the two cures:

* `forget_tree` drops a tree's mirror from every namespace (the teardown
  run-gate.sh and ci_local's per-job checkouts call);
* `gc` evicts a mirror whose source directory is gone (a run killed before
  its teardown), past a short grace, and never one whose source exists or
  sits under a per-unit private mount (/tmp, /run).

Mirrors are of real directories under pytest's tmp_path, so the tests make
tmp_path's top directory walkable even when it is /tmp.
"""

import importlib
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

PKG_DIR = Path(__file__).resolve().parents[1]
for p in (PKG_DIR, PKG_DIR / "ritz0"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

cas = importlib.import_module("cas")

HOUR = 60 * 60
NAMESPACES = ("ritz0", "ritz1_bootstrap", "ritz1")


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A host's layout in a throwaway HOME: the sig root ~/.cache/ritz with
    the CAS at ~/.cache/ritz/cas; the real ~/.cache/ritz is never touched.
    tmp_path's top directory (often /tmp) is taken off the private-mount
    list so its mirrors are walked."""
    monkeypatch.delenv(cas.CAS_DIR_ENV, raising=False)  # RITZ_CACHE_DIR
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    monkeypatch.delenv(cas.STATS_LOG_ENV, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "h"))
    root = tmp_path / "h" / ".cache" / "ritz"
    (root / "cas").mkdir(parents=True)
    assert cas.sig_root() == root and cas.default_root() == root / "cas"
    top = Path(os.path.realpath(tmp_path)).parts[1]
    monkeypatch.setattr(cas, "PRIVATE_MOUNT_ROOTS",
                        frozenset(cas.PRIVATE_MOUNT_ROOTS) - {top})
    return root


def _mirror(root: Path, ns: str, tree: Path) -> Path:
    return root / ns / os.path.realpath(tree).lstrip("/")


def _age(tree: Path, hours: float) -> None:
    """Set the mtime of `tree` and of everything under it."""
    stamp = time.time() - hours * HOUR
    for p in [*tree.rglob("*"), tree]:
        os.utime(p, (stamp, stamp))


def _compile_into(root: Path, tree: Path, *, age_hours: float = 0) -> list:
    """What a gate's compiles leave: a sig per source in every namespace."""
    if tree.is_dir():
        (tree / "projects" / "ritz").mkdir(parents=True, exist_ok=True)
    mirrors = []
    for ns in NAMESPACES:
        m = _mirror(root, ns, tree)
        (m / "projects" / "ritz").mkdir(parents=True)
        (m / "projects" / "ritz" / "a.ritz.sig").write_text("{}")
        _age(m, age_hours)
        mirrors.append(m)
    return mirrors


@pytest.mark.unit
def test_sig_root_agrees_with_both_compilers(monkeypatch, tmp_path):
    """cas.sig_root is ritz0's sig_cache_root (and so ritz1's, which
    implements the same chain), for every rung of the chain."""
    fn_cache = importlib.import_module("emitter.fn_cache")
    cases = [
        {"RITZ_CACHE_DIR": str(tmp_path / "x"), "XDG_CACHE_HOME": "/x", "HOME": "/h"},
        {"XDG_CACHE_HOME": str(tmp_path / "xdg"), "HOME": "/h"},
        {"HOME": str(tmp_path / "home")},
        {},
    ]
    for case in cases:
        for var in ("RITZ_CACHE_DIR", "XDG_CACHE_HOME", "HOME"):
            if var in case:
                monkeypatch.setenv(var, case[var])
            else:
                monkeypatch.delenv(var, raising=False)
        assert cas.sig_root() == fn_cache.sig_cache_root(), case


@pytest.mark.unit
def test_forget_tree_drops_the_tree_from_every_namespace_and_nothing_else(env, tmp_path, capsys):
    """Through the API and the CLI, before and after the tree is deleted;
    never `/`, a top-level directory or a relative path."""
    trees = [tmp_path / "trees" / f"gate-{i}" for i in range(3)]
    for t in trees:
        t.mkdir(parents=True)
    api, cli, kept = (_compile_into(env, t) for t in trees)
    objects = env / "cas" / "objects" / "ab"
    objects.mkdir(parents=True)
    shutil.rmtree(trees[0])

    removed, freed = cas.forget_tree(trees[0])
    assert cas.main(["forget-tree", str(trees[1])]) == 0

    assert not any(m.exists() for m in api + cli)
    assert all(m.is_dir() for m in kept)
    assert objects.is_dir()
    assert removed == len(NAMESPACES) and freed == 2 * len(NAMESPACES)
    assert "forgot 1 tree(s)" in capsys.readouterr().out
    for path in ("/", "/home", "relative/tree"):
        with pytest.raises(ValueError):
            cas.forget_tree(Path(path))


@pytest.mark.unit
def test_gc_evicts_mirrors_of_deleted_trees_past_the_grace(env, tmp_path):
    """A live tree's mirror is kept however old; a fresh orphan (a tree
    created between gc's existence check and its eviction) waits for the
    next gc."""
    live, dead, young = (tmp_path / "trees" / n for n in ("live", "dead", "young"))
    for t in (live, dead, young):
        t.mkdir(parents=True)
    kept = _compile_into(env, live, age_hours=48)
    evicted = _compile_into(env, dead, age_hours=2)
    fresh = _compile_into(env, young)
    shutil.rmtree(dead)
    shutil.rmtree(young)
    lines = []

    removed, freed = cas.ArtifactStore().gc(10 ** 12, log=lines.append)

    assert all(m.is_dir() for m in kept + fresh)
    assert not any(m.exists() for m in evicted)
    assert removed == len(NAMESPACES) and freed == 2 * len(NAMESPACES)
    assert sum("evict orphan mirror" in line for line in lines) == len(NAMESPACES)
    assert sum("skip orphan mirror" in line for line in lines) == len(NAMESPACES)


@pytest.mark.unit
def test_a_fresh_sig_deep_in_an_old_orphan_mirror_holds_the_grace(env, tmp_path):
    """A gate that reuses a dead gate's path writes into its old mirror, and
    may do so just after gc saw the path missing."""
    tree = tmp_path / "trees" / "gate"
    tree.mkdir(parents=True)
    mirrors = _compile_into(env, tree, age_hours=2)
    shutil.rmtree(tree)
    for m in mirrors:
        (m / "a_first.sig").write_text("{}")
        _age(m, 2)
        (m / "projects" / "ritz" / "a.ritz.sig").write_text("{}")

    assert cas.ArtifactStore().gc(10 ** 12) == (0, 0)

    assert all((m / "a_first.sig").is_file() for m in mirrors)
    assert all((m / "projects" / "ritz" / "a.ritz.sig").is_file() for m in mirrors)


@pytest.mark.unit
def test_an_orphan_inside_a_stale_copy_does_not_make_it_look_live(env, tmp_path, monkeypatch):
    """Evicting the orphan moves its parent directory's mtime."""
    repo = tmp_path / "repo"
    dead = repo / "trees" / "dead"
    dead.mkdir(parents=True)
    _compile_into(env, dead, age_hours=48)
    copy = _mirror(env, "ritz0", repo)
    # tmp_path is not under a `home/**/ritz-lang`, where the pass looks.
    monkeypatch.setattr(cas.ArtifactStore, "_sandbox_copies", lambda self: [copy])
    _age(copy, 48)
    shutil.rmtree(dead)

    cas.ArtifactStore().gc(10 ** 12)

    assert not copy.exists()


@pytest.mark.unit
def test_gc_never_walks_private_mounts_the_store_or_from_a_private_store(env, tmp_path, monkeypatch):
    """/tmp and /run can be per-unit (a PrivateTmp unit's): a path gc
    cannot see may be a live gate's. The CAS's own objects are not mirrors.
    A private store's gc (a test's) leaves the environment's sig root alone."""
    dead = tmp_path / "trees" / "dead"
    dead.mkdir(parents=True)
    mirrors = _compile_into(env, dead, age_hours=2)
    shutil.rmtree(dead)
    cas.ArtifactStore(tmp_path / "private" / "cas").gc(10 ** 12)
    assert all(m.is_dir() for m in mirrors)

    monkeypatch.setattr(cas, "PRIVATE_MOUNT_ROOTS",
                        frozenset(cas.PRIVATE_MOUNT_ROOTS) | {"tmp"})
    private = env / "ritz1" / "tmp" / "no-such-gate" / "src"
    private.mkdir(parents=True)
    (private / "a.ritz.sig").write_text("{}")
    store_obj = env / "cas" / "objects" / "ab"
    store_obj.mkdir(parents=True)
    (store_obj / "k.o").write_bytes(b"o")
    for p in (private.parent, store_obj):
        _age(p, 2)

    cas.ArtifactStore().gc(10 ** 12)

    assert private.is_dir()
    assert (store_obj / "k.o").is_file()


@pytest.mark.unit
def test_gc_and_forget_spare_the_store_when_it_shares_the_sig_root(env, tmp_path, monkeypatch):
    """$RITZ_CACHE_DIR is both roots: objects/ and meta/ sit beside ritz0/."""
    shared = tmp_path / "shared"
    monkeypatch.setenv(cas.CAS_DIR_ENV, str(shared))
    assert cas.sig_root() == cas.default_root() == shared
    dead = tmp_path / "trees" / "dead"
    dead.mkdir(parents=True)
    mirrors = _compile_into(shared, dead, age_hours=2)
    shutil.rmtree(dead)
    for sub in ("objects", "meta"):
        # A store directory laid out like a mirror of the dead tree's parent.
        own = shared / sub / os.path.realpath(dead).lstrip("/")
        own.mkdir(parents=True)
        (own / "k.o").write_bytes(b"o")
        _age(own, 2)

    cas.forget_tree(dead)
    cas.ArtifactStore().gc(10 ** 12)

    assert not any(m.exists() for m in mirrors)
    for sub in ("objects", "meta"):
        assert (shared / sub / os.path.realpath(dead).lstrip("/") / "k.o").is_file()


@pytest.mark.integration
def test_ci_local_per_job_checkouts_take_their_caches_with_them(env, tmp_path, monkeypatch):
    """--parallel's per-job checkouts (`.ritz-ci-jobs-*`) are trees too."""
    sys.path.insert(0, str(PKG_DIR / "tools"))
    ci_local = importlib.import_module("ci_local")
    repo = tmp_path / "repo"
    repo.mkdir()
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(repo)]
    subprocess.run(git + ["init", "-q"], check=True)
    subprocess.run(git + ["commit", "-q", "--allow-empty", "-m", "init"], check=True)
    monkeypatch.setattr(ci_local, "REPO_ROOT", repo)

    trees, scratch = ci_local._job_checkouts(["smoke", "bootstrap"])
    assert scratch is not None and scratch.parent == tmp_path
    mirrors = [m for t in trees.values() for m in _compile_into(env, t)]
    ci_local._remove_checkouts(trees, scratch)

    assert not scratch.exists()
    assert not any(m.exists() for m in mirrors)
    assert not any(_mirror(env, ns, scratch).exists() for ns in NAMESPACES)
