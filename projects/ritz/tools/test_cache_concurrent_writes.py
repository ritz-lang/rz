"""The import-scan and closure stores under several build.py processes.

regression.sh builds up to REGRESSION_JOBS examples at once and `rz test --all`
runs a build.py per test file; they all share one `.ritz-cache` under
projects/ritz. So:

* a process that saves an entry must not drop one another process added;
* a reader must never see a truncated file, and two writers must not share a
  temp file;
* reading or saving an entry must cost that entry only, and wait for no other
  process: a sweep leaves ~13,000 scans in the store.
"""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

PKG_DIR = Path(__file__).resolve().parents[1]
if str(PKG_DIR / "tools") not in sys.path:
    sys.path.insert(0, str(PKG_DIR / "tools"))
from case_table import assert_rows  # noqa: E402

_spec = importlib.util.spec_from_file_location("ritz_cache_1806", PKG_DIR / "cache.py")
_cache_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_cache_mod)
BuildCache = _cache_mod.BuildCache


def _project(tmp_path: Path, names) -> list:
    """A project root with a ritz0/ tree (for the fingerprint) and sources."""
    (tmp_path / "ritz0").mkdir(exist_ok=True)
    (tmp_path / "ritz0" / "ritz0.py").write_text("# fake compiler\n")
    srcs = []
    for n in names:
        p = tmp_path / f"{n}.ritz"
        p.write_text(f"fn {n}() -> i32\n    0\n")
        srcs.append(p)
    return srcs


def _cache(root: Path) -> BuildCache:
    c = BuildCache(project_root=root)
    c.set_import_context(project_root=root)
    return c


def _scanned(root: Path) -> set:
    """Source paths with a persisted import scan."""
    return set(_cache(root).scanned_files())


def _scan(root: Path, src: Path) -> None:
    """What one build.py process does for one module."""
    _cache(root).get_transitive_dependencies(src)


def _reader_sees_old_content(path: Path, write) -> bool:
    """Open `path`, run `write()`, then read through the old descriptor.

    An atomic tmp+rename leaves the reader on the old inode, so it reads the
    old bytes intact. An in-place rewrite truncates the very file the reader
    holds, which is the torn read a concurrent process can hit.
    """
    old = path.read_bytes()
    with open(path, "rb") as f:
        write()
        return f.read() == old


@pytest.mark.unit
def test_an_entry_is_replaced_atomically(tmp_path):
    (a,) = _project(tmp_path, ["a"])
    _scan(tmp_path, a)
    (entry,) = (tmp_path / ".ritz-cache" / _cache_mod.IMPORTS_DIR).iterdir()
    a.write_text("fn a() -> i32\n    1\n")
    assert _reader_sees_old_content(entry, lambda: _scan(tmp_path, a))


@pytest.mark.unit
def test_compiler_hash_is_replaced_atomically(tmp_path):
    _project(tmp_path, ["a"])
    _cache(tmp_path).invalidate_if_compiler_changed()
    h = tmp_path / ".ritz-cache" / "compiler_hash"
    (tmp_path / "ritz0" / "ritz0.py").write_text("# changed compiler\n")
    assert _reader_sees_old_content(h, lambda: _cache(tmp_path).invalidate_if_compiler_changed())


class _NoImports:
    """A resolver for sources that do not exist: scanning one costs no parse."""

    def direct_imports(self, _path):
        return []


def _scan_one(root: Path) -> None:
    """Scan one new module and read its scan back, as two processes would."""
    path = str(root / "one.ritz")
    for _ in range(2):
        c = _cache(root)
        c._resolver = _NoImports()
        assert c._scan_direct_imports(path, "h") == []


def _record_one(root: Path) -> None:
    """Record one closure and read it back, as two processes would."""
    store = _cache_mod.ClosureStore(root / ".ritz-cache", identity="id")
    store.record("one", {"files": [], "misses": [], "configs": []})
    store = _cache_mod.ClosureStore(root / ".ritz-cache", identity="id")
    assert store.lookup("one") == []


def _fill_scans(root: Path, n: int) -> None:
    c = _cache(root)
    c.set_import_context(project_root=root, source_roots=["elsewhere"])
    c._resolver = _NoImports()
    for i in range(n):
        c._scan_direct_imports(str(root / f"other{i}.ritz"), "h")


def _fill_closures(root: Path, n: int) -> None:
    store = _cache_mod.ClosureStore(root / ".ritz-cache", identity="id")
    for i in range(n):
        store.record(f"other{i}", {"files": [], "misses": [], "configs": []})


STORES = [("scans", (_fill_scans, _scan_one)), ("closures", (_fill_closures, _record_one))]


def _io_bytes() -> int:
    """Bytes this thread has read and written so far."""
    counts = dict(line.split(": ") for line in
                  Path("/proc/thread-self/io").read_text().splitlines())
    return int(counts["rchar"]) + int(counts["wchar"])


@pytest.mark.unit
def test_an_entry_costs_the_same_in_a_full_store(tmp_path):
    def check(fill, use_one):
        def cost(name: str, others: int) -> int:
            root = tmp_path / f"{fill.__name__}_{name}"
            root.mkdir()
            _project(root, [])
            fill(root, others)
            before = _io_bytes()
            use_one(root)
            return _io_bytes() - before

        cost("warmup", 1)
        empty, full = cost("none", 0), cost("many", 1000)
        assert full <= empty + 1024, f"{empty} bytes with no other entry, {full} with 1000"

    assert_rows(check, STORES)


@pytest.mark.unit
def test_an_entry_waits_for_no_lock(tmp_path, monkeypatch):
    def refuse(*_args):
        raise AssertionError("took the cache directory's lock")

    _project(tmp_path, [])
    monkeypatch.setattr(_cache_mod.fcntl, "flock", refuse)
    assert_rows(lambda _fill, use_one: use_one(tmp_path), STORES)


@pytest.mark.unit
def test_a_save_survives_a_wipe_and_leaves_no_temp_file(tmp_path, monkeypatch):
    """Another process's compiler change removes the store mid-save: the entry
    is lost and the build goes on."""
    (a,) = _project(tmp_path, ["a"])
    store = tmp_path / ".ritz-cache" / _cache_mod.IMPORTS_DIR
    real_replace, tmps = os.replace, []

    def wiped(src, dst):
        if Path(dst).parent == store:
            tmps.append(src)
            _cache_mod.shutil.rmtree(store)
        return real_replace(src, dst)

    monkeypatch.setattr(_cache_mod.os, "replace", wiped)
    _scan(tmp_path, a)
    _scan(tmp_path, a)
    assert len(set(tmps)) == 2, "two writers shared a temp file"
    monkeypatch.setattr(_cache_mod.os, "replace", real_replace)
    _scan(tmp_path, a)
    assert [p.name.startswith(".") for p in store.iterdir()] == [False]


@pytest.mark.unit
def test_a_scan_by_another_compiler_is_not_reused(tmp_path):
    """A process that started before the compiler changed may save after the
    wipe; the new compiler must not read that scan."""
    _project(tmp_path, [])
    _scan_one(tmp_path)
    (tmp_path / "ritz0" / "ritz0.py").write_text("# another compiler\n")
    c = _cache(tmp_path)

    class Reparsed(Exception):
        pass

    class Resolver:
        def direct_imports(self, _path):
            raise Reparsed

    c._resolver = Resolver()
    with pytest.raises(Reparsed):
        c._scan_direct_imports(str(tmp_path / "one.ritz"), "h")


_WORKER = r"""
import importlib.util, sys, time
from pathlib import Path
spec = importlib.util.spec_from_file_location("c", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
root, name, go = Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4])
src = root / f"{name}.ritz"
c = m.BuildCache(project_root=root)
c.set_import_context(project_root=root)
while not go.exists():  # start together, like a pool's first wave
    time.sleep(0.005)
c.invalidate_if_compiler_changed()
c.get_transitive_dependencies(src)
"""


@pytest.mark.integration
def test_concurrent_processes_all_land(tmp_path):
    """Eight processes building at once, as regression.sh's pool does."""
    names = [f"m{i}" for i in range(8)]
    srcs = _project(tmp_path, names)
    go = tmp_path / "go"
    procs = [
        subprocess.Popen([sys.executable, "-c", _WORKER, str(PKG_DIR / "cache.py"),
                          str(tmp_path), n, str(go)])
        for n in names
    ]
    go.write_text("")
    for p in procs:
        assert p.wait(60) == 0
    scanned = _scanned(tmp_path)
    for n, s in zip(names, srcs):
        assert str(s.resolve()) in scanned, f"{n} lost from the store"
