"""The compiler fingerprint is cached by a cheap stamp (AGAST #5067).

`compute_compiler_hash` reads every file of ritz0 (~2 MB) and the build driver
files, once per process, so a no-op build still paid ~90 ms of file reading on
top of its import. `compute_compiler_hash_cached` records the hash beside a
(path, mtime_ns, size) stamp of those files; a fresh process whose stamp still
matches reuses the hash without re-reading them. A change to any stamped file
recomputes it, so the cache can never serve a stale fingerprint.
"""

import sys
from pathlib import Path

import pytest

PKG_DIR = Path(__file__).resolve().parents[1]
if str(PKG_DIR) not in sys.path:
    sys.path.insert(0, str(PKG_DIR))

import cache  # noqa: E402


@pytest.mark.unit
def test_cached_hash_equals_the_direct_one(tmp_path):
    root = PKG_DIR
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    direct = cache.compute_compiler_hash(root, "ritz0")
    cached = cache.compute_compiler_hash_cached(root, "ritz0", cache_dir)
    assert cached == direct
    assert (cache_dir / cache.COMPILER_STAMP_FILE).exists()


@pytest.mark.unit
def test_a_matching_stamp_serves_the_hash_without_rehashing(tmp_path, monkeypatch):
    root = PKG_DIR
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    direct = cache.compute_compiler_hash_cached(root, "ritz0", cache_dir)

    # A fresh process: make the full computation fail. The sidecar must serve
    # the hash from the stamp alone.
    monkeypatch.setattr(cache, "compute_compiler_hash",
                        lambda *a, **k: pytest.fail("recomputed the compiler hash"))
    assert cache.compute_compiler_hash_cached(root, "ritz0", cache_dir) == direct


@pytest.mark.unit
def test_a_changed_stamp_recomputes_the_hash(tmp_path, monkeypatch):
    root = PKG_DIR
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    first = cache.compute_compiler_hash_cached(root, "ritz0", cache_dir)

    # A driver file whose mtime/size changes must force a recompute: the stamp
    # is (path, mtime_ns, size), not the content.
    seen = []
    real = cache.compute_compiler_hash
    monkeypatch.setattr(cache, "compute_compiler_hash",
                        lambda *a, **k: seen.append(real(*a, **k)) or seen[-1])
    monkeypatch.setattr(cache, "_compiler_stamp", lambda *a, **k: "different")
    assert cache.compute_compiler_hash_cached(root, "ritz0", cache_dir) == first
    assert seen, "a changed stamp must recompute the hash"
