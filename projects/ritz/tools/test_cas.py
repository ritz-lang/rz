"""Content-addressed artifact store (AGAST #1808).

The ticket's acceptance tests:

1. change an imported module -> every dependent misses;
2. change the compiler fingerprint -> miss, old entries untouched;
3. two concurrent build.py processes on one store -> no corruption (20x);
4. flags differ -> distinct entries.

Plus what makes the store worth having: a second worktree (here: a fresh
BuildCache, an empty `.ritz-cache` and no linked binary) hits on everything,
and test_runner fetches dependency objects that build.py stored instead of
recompiling them.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

PKG_DIR = Path(__file__).resolve().parents[1]
RITZ0_DIR = PKG_DIR / "ritz0"
for d in (str(PKG_DIR), str(RITZ0_DIR)):
    if d not in sys.path:
        sys.path.insert(0, d)

# Loaded by name rather than `import cas` / `import test_runner`, which
# test_tools_requirements would read as undeclared third-party imports.
cas = importlib.import_module("cas")

HAS_CLANG = shutil.which("clang") is not None


@pytest.fixture(autouse=True)
def private_store(tmp_path, monkeypatch):
    """Never touch the real ~/.cache/ritz/cas; reset per-process counters."""
    root = tmp_path / "cas"
    monkeypatch.setenv(cas.CAS_DIR_ENV, str(root))
    monkeypatch.delenv(cas.STATS_LOG_ENV, raising=False)
    monkeypatch.delenv("RITZ_NO_CAS", raising=False)
    monkeypatch.setattr(cas, "STATS", cas.Stats())
    return root


def _key(src, closure, fp="fp-1", flags=None, repo_root=None):
    return cas.module_key(compiler_fp=fp, source=src, closure=closure,
                          flags=flags or {"opt": "-O2"}, target="t",
                          repo_root=repo_root)


def _tree(root: Path) -> dict:
    """main -> mid -> leaf, plus an unrelated `other`."""
    root.mkdir(parents=True, exist_ok=True)
    files = {
        "leaf": "pub struct S\n    x: i32\n",
        "mid": "pub import leaf { S }\n",
        "main": "import mid { S }\nfn main() -> i32\n    0\n",
        "other": "fn other() -> i32\n    1\n",
    }
    out = {}
    for name, text in files.items():
        p = root / f"{name}.ritz"
        p.write_text(text)
        out[name] = p
    return out


def _keys(t: dict, **kw) -> dict:
    return {
        "main": _key(t["main"], [t["mid"], t["leaf"]], **kw),
        "mid": _key(t["mid"], [t["leaf"]], **kw),
        "leaf": _key(t["leaf"], [], **kw),
        "other": _key(t["other"], [], **kw),
    }


# --- keys ------------------------------------------------------------------


@pytest.mark.unit
def test_changing_an_import_changes_every_dependents_key(tmp_path):
    """Acceptance 1: direct and transitive dependents miss, others hit."""
    t = _tree(tmp_path / "src")
    before = _keys(t)
    t["leaf"].write_text("pub struct S\n    x: i64\n")
    after = _keys(t)
    assert after["leaf"] != before["leaf"]
    assert after["mid"] != before["mid"], "direct dependent kept its key"
    assert after["main"] != before["main"], "transitive dependent kept its key"
    assert after["other"] == before["other"], "unrelated module was invalidated"


def _count_opens(monkeypatch) -> list:
    """Record every path `cas` opens. A module global shadows the builtin."""
    opened = []

    def spy(path, *a, **kw):
        opened.append(Path(path))
        return open(path, *a, **kw)

    monkeypatch.setattr(cas, "open", spy, raising=False)
    return opened


@pytest.mark.unit
def test_same_size_rewrite_within_one_mtime_tick_rehashes(tmp_path):
    """AGAST #2689: a coarse-mtime filesystem gives a same-size rewrite the
    old (size, mtime_ns). Restoring the stamp by hand reproduces that on any
    host, whatever its clock granularity."""
    p = tmp_path / "leaf.ritz"
    p.write_text("pub struct S\n    x: i32\n")
    st = p.stat()
    before = cas.file_sha256(p)
    p.write_text("pub struct S\n    x: i64\n")
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert p.stat().st_size == st.st_size
    assert p.stat().st_mtime_ns == st.st_mtime_ns
    assert cas.file_sha256(p) != before, "stale memoised digest for a rewritten file"


@pytest.mark.unit
def test_unchanged_old_file_hits_the_memo(tmp_path, monkeypatch):
    """The memo still saves the read for a file last written long ago."""
    p = tmp_path / "old.ritz"
    p.write_text("fn f() -> i32\n    1\n")
    old = p.stat().st_mtime_ns - 3600 * 10**9
    os.utime(p, ns=(old, old))
    opened = _count_opens(monkeypatch)
    first = cas.file_sha256(p)
    assert cas.file_sha256(p) == first
    assert cas.file_sha256(p) == first
    assert opened == [p], f"expected one read, got {len(opened)}"


@pytest.mark.unit
def test_fresh_file_is_memoised_once_it_ages(tmp_path, monkeypatch):
    """A racy entry is re-read, not poisoned: once the file is old it sticks."""
    p = tmp_path / "fresh.ritz"
    p.write_text("fn f() -> i32\n    1\n")
    opened = _count_opens(monkeypatch)
    cas.file_sha256(p)
    cas.file_sha256(p)
    assert len(opened) == 2, "a just-written file must not be trusted from the memo"
    old = p.stat().st_mtime_ns - 3600 * 10**9
    os.utime(p, ns=(old, old))
    cas.file_sha256(p)
    cas.file_sha256(p)
    assert len(opened) == 3, "an aged file was not memoised"


@pytest.mark.unit
def test_compiler_change_misses_and_leaves_old_entries(tmp_path):
    """Acceptance 2."""
    t = _tree(tmp_path / "src")
    store = cas.ArtifactStore()
    artifact = tmp_path / "x.o"
    artifact.write_bytes(b"built-by-v1")
    k1 = _key(t["leaf"], [], fp="ritz0-v1")
    store.put(k1, "o", artifact)

    k2 = _key(t["leaf"], [], fp="ritz0-v2")
    assert k2 != k1
    assert store.get(k2, "o") is None, "new compiler hit an old object"
    artifact.write_bytes(b"built-by-v2")
    store.put(k2, "o", artifact)
    assert store.get(k1, "o").read_bytes() == b"built-by-v1", "old entry was disturbed"
    assert store.get(k2, "o").read_bytes() == b"built-by-v2"


@pytest.mark.unit
def test_different_flags_are_distinct_entries(tmp_path):
    """Acceptance 4."""
    t = _tree(tmp_path / "src")
    keys = {
        _key(t["leaf"], [], flags={"opt": "-O2", "verify_ir": False}),
        _key(t["leaf"], [], flags={"opt": "-O0", "verify_ir": False}),
        _key(t["leaf"], [], flags={"opt": "-O2", "verify_ir": True}),
    }
    assert len(keys) == 3


# --- fingerprint narrowing ---------------------------------


def _copy_ritz_tree(tmp_path: Path) -> Path:
    """A private copy of projects/ritz's Python (compiler + drivers), so a
    test can edit a driver without touching the checkout."""
    def ignore(d, names):
        return [n for n in names
                if n in ("__pycache__", ".pytest_cache", "test", "tests")
                or (not n.endswith(".py") and not Path(d, n).is_dir())
                or (n.startswith("test_") and n != "test_runner.py")]
    root = tmp_path / "ritz"
    shutil.copytree(RITZ0_DIR, root / "ritz0", ignore=ignore)
    for f in PKG_DIR.glob("*.py"):
        shutil.copy(f, root)
    return root


def _module_key(build, project_root: Path, src: Path, object_flags=None) -> str:
    """`build.cas_module_key` on a fresh cache rooted at `project_root`."""
    cache = build.BuildCache(project_root=project_root, compiler="ritz0")
    cache.set_import_context(project_root=project_root)
    return build.cas_module_key(src, cache, "ritz0", object_flags)


def _pin_no_process(monkeypatch):
    """Keep these pure tests subprocess-free (AGAST #3807, spawn_guard):
    a pinned target, and clang as the producer so rllvm is never built."""
    monkeypatch.setattr(cas, "_TARGET", "test-os/test-machine/test-clang")
    monkeypatch.setenv("RITZ_OBJ_PRODUCER", "clang")


@pytest.mark.unit
def test_a_driver_edit_that_does_not_touch_codegen_keeps_the_module_key(tmp_path, monkeypatch):
    """AGAST #5066: the key's compiler component is the codegen hash, so an
    edit to a build-driver file (cas.py here) leaves the module key alone."""
    _pin_no_process(monkeypatch)
    build = importlib.import_module("build_pipeline")
    tree = _copy_ritz_tree(tmp_path)
    src = tmp_path / "m.ritz"
    src.write_text("fn f() -> i32\n    1\n")
    before = _module_key(build, tree, src)
    (tree / "cas.py").write_text((tree / "cas.py").read_text() + "\n# driver edit\n")
    after = _module_key(build, tree, src)
    assert after == before, "a driver edit changed the module key"


@pytest.mark.unit
def test_editing_compiler_codegen_changes_the_module_key(tmp_path, monkeypatch):
    """The other half of the split: an edit to ritz0's own codegen moves it."""
    _pin_no_process(monkeypatch)
    build = importlib.import_module("build_pipeline")
    tree = _copy_ritz_tree(tmp_path)
    src = tmp_path / "m.ritz"
    src.write_text("fn f() -> i32\n    1\n")
    before = _module_key(build, tree, src)
    (tree / "ritz0" / "emitter_llvmlite.py").write_text(
        (tree / "ritz0" / "emitter_llvmlite.py").read_text() + "\n# codegen edit\n")
    after = _module_key(build, tree, src)
    assert after != before, "a codegen edit did not change the module key"


@pytest.mark.unit
def test_a_codegen_flag_change_changes_the_module_key(tmp_path, monkeypatch):
    """AGAST #5066: codegen flags are in the key's `flags`, so changing them
    changes the key even with the compiler and source untouched."""
    _pin_no_process(monkeypatch)
    build = importlib.import_module("build_pipeline")
    tree = _copy_ritz_tree(tmp_path)
    src = tmp_path / "m.ritz"
    src.write_text("fn f() -> i32\n    1\n")
    a = _module_key(build, tree, src, object_flags={"clang": ["-O2"]})
    b = _module_key(build, tree, src, object_flags={"clang": ["-O0"]})
    assert a != b


@pytest.mark.unit
def test_target_is_part_of_the_key(tmp_path):
    t = _tree(tmp_path / "src")
    a = cas.module_key(compiler_fp="f", source=t["leaf"], closure=[], flags={}, target="x86_64")
    b = cas.module_key(compiler_fp="f", source=t["leaf"], closure=[], flags={}, target="aarch64")
    assert a != b


@pytest.mark.unit
def test_two_worktrees_agree_on_keys(tmp_path):
    """Identities are repo-relative, so a second checkout shares entries."""
    wt1, wt2 = tmp_path / "wt1", tmp_path / "wt2"
    t1, t2 = _tree(wt1 / "projects" / "ritz"), _tree(wt2 / "projects" / "ritz")
    assert _keys(t1, repo_root=wt1) == _keys(t2, repo_root=wt2)


@pytest.mark.unit
def test_a_moved_module_is_a_different_module(tmp_path):
    """Same bytes at another path in the repo: a different identity."""
    t = _tree(tmp_path / "a")
    moved = tmp_path / "b" / "leaf.ritz"
    moved.parent.mkdir()
    moved.write_text(t["leaf"].read_text())
    assert _key(t["leaf"], [], repo_root=tmp_path) != _key(moved, [], repo_root=tmp_path)


@pytest.mark.unit
def test_closure_order_and_self_do_not_matter(tmp_path):
    t = _tree(tmp_path / "src")
    assert _key(t["main"], [t["mid"], t["leaf"]]) == _key(t["main"], [t["leaf"], t["main"], t["mid"]])


# --- store -----------------------------------------------------------------


@pytest.mark.unit
def test_store_layout_and_counters(tmp_path, private_store):
    store = cas.ArtifactStore()
    assert store.root == private_store
    k = "ab" + "0" * 62
    src = tmp_path / "x.o"
    src.write_bytes(b"obj")
    assert store.get(k, "o") is None
    store.put(k, "o", src, identity="ritzlib/io.ritz")
    store.put_meta(k, {"module": "ritzlib/io.ritz"})
    assert store.get(k, "o") == private_store / "objects" / "ab" / f"{k}.o"
    assert json.loads(store.meta_path(k).read_text())["module"] == "ritzlib/io.ritz"
    assert (cas.STATS.hits, cas.STATS.misses, cas.STATS.bytes_written) == (1, 1, 3)
    leftovers = [p for p in private_store.rglob(".*") if p.is_file()]
    assert leftovers == [], f"temp files left behind: {leftovers}"


@pytest.mark.unit
def test_miss_reason_names_what_changed(tmp_path, private_store):
    """AGAST #5066: the store records why a module's key is new, by diffing
    its material against the last build recorded for that module identity."""
    store = cas.ArtifactStore()
    material = {"compiler": "fp-1", "target": "t", "flags": {"opt": "-O2"},
                "module": ["m.ritz", "src-1"], "imports": []}
    meta = {"module": "m.ritz", "compiler": "ritz0", "material": material}
    assert store.classify_miss("m.ritz", meta) == "new"
    store.put_meta("k1", meta)
    assert store.classify_miss("m.ritz", meta) == "other"
    assert store.classify_miss("m.ritz", {"module": "m.ritz",
                                          "material": {**material, "compiler": "fp-2"}}) == "compiler"
    assert store.classify_miss("m.ritz", {"module": "m.ritz",
                                          "material": {**material, "module": ["m.ritz", "src-2"]}}) == "source"
    assert store.classify_miss("m.ritz", {"module": "m.ritz",
                                          "material": {**material, "flags": {"opt": "-O0"}}}) == "flags"
    assert store.classify_miss("m.ritz", {"module": "m.ritz",
                                          "material": {**material, "target": "aarch64"}}) == "target"


def _hammer(args):
    root, key, n, payload_len = args
    store = cas.ArtifactStore(Path(root))
    tmp = Path(root).parent / f"src-{n}"
    tmp.write_bytes(bytes([n % 251]) * payload_len)
    store.put(key, "o", tmp)
    got = store.get(key, "o")
    data = got.read_bytes()
    return len(data) == payload_len and len(set(data)) == 1


@pytest.mark.unit
def test_concurrent_writers_never_expose_a_partial_entry(tmp_path, private_store):
    """Many writers on one key: every read is one writer's complete file."""
    payload = 1 << 20
    with ThreadPoolExecutor(8) as ex:
        ok = list(ex.map(_hammer, [(str(private_store), "cd" + "1" * 62, n, payload)
                                   for n in range(40)]))
    assert all(ok)


@pytest.mark.unit
def test_gc_drops_least_recently_used_first(tmp_path):
    store = cas.ArtifactStore()
    src = tmp_path / "x.o"
    src.write_bytes(b"x" * 100)
    keys = [f"{i:02d}" + "e" * 62 for i in range(5)]
    for i, k in enumerate(keys):
        store.put(k, "o", src)
        store.put_meta(k, {})
        os.utime(store.path(k, "o"), (1000 + i, 1000 + i))
    # Using the oldest makes it the most recent.
    os.utime(store.path(keys[0], "o"), (5000, 5000))
    removed, freed = store.gc(max_bytes=250)
    assert (removed, freed) == (3, 300)
    survivors = {k for k in keys if store.path(k, "o").exists()}
    assert survivors == {keys[0], keys[4]}
    assert not store.meta_path(keys[1]).exists(), "meta of a collected entry left behind"
    assert store.gc(max_bytes=250) == (0, 0), "gc trimmed below the cap"


@pytest.mark.unit
def test_stats_log_summary_flags_double_compiles(tmp_path):
    log = tmp_path / "cas.log"
    recs = [
        {"hits": 3, "misses": 1, "bytes_written": 10, "missed": [["k1", "o", "ritzlib/io.ritz"]]},
        {"hits": 4, "misses": 1, "bytes_written": 10, "missed": [["k1", "o", "ritzlib/io.ritz"]]},
        {"hits": 9, "misses": 1, "bytes_written": 5, "missed": [["k2", "o", "ritzlib/sys.ritz"]]},
    ]
    log.write_text("".join(json.dumps(r) + "\n" for r in recs))
    s = cas.summarise(log)
    assert (s["processes"], s["hits"], s["misses"], s["compiled"]) == (3, 16, 3, 2)
    assert list(s["compiled_more_than_once"].values()) == ["ritzlib/io.ritz"]


@pytest.mark.unit
def test_stats_log_summary_counts_interfaces(tmp_path):
    # interface hits/misses are summed apart from objects.
    # Records from before it carry no interface counts.
    log = tmp_path / "cas.log"
    recs = [{"hits": 1, "misses": 0, "iface_hits": 5, "iface_misses": 2},
            {"hits": 2, "misses": 1, "iface_hits": 1, "iface_misses": 0},
            {"hits": 1, "misses": 0}]
    log.write_text("".join(json.dumps(r) + "\n" for r in recs))
    s = cas.summarise(log)
    assert (s["hits"], s["misses"], s["iface_hits"], s["iface_misses"]) == (4, 1, 6, 2)
    assert "interfaces: hits=6 misses=2" in cas.format_summary(s)[0]


@pytest.mark.unit
def test_stats_log_summary_counts_miss_reasons(tmp_path):
    """AGAST #5066: the gate summary names the reason behind each miss."""
    log = tmp_path / "cas.log"
    recs = [{"hits": 0, "misses": 1, "missed": [["k1", "o", "a.ritz", "", "source"]]},
            {"hits": 0, "misses": 1, "missed": [["k2", "o", "b.ritz", "", "compiler"]]},
            {"hits": 0, "misses": 1, "missed": [["k3", "o", "c.ritz", "", "source"]]}]
    log.write_text("".join(json.dumps(r) + "\n" for r in recs))
    s = cas.summarise(log)
    assert s["miss_reasons"] == {"source": 2, "compiler": 1}
    assert "miss reasons: compiler=1 source=2" in cas.format_summary(s)[1]


@pytest.mark.integration
def test_stats_env_reports_at_exit(tmp_path):
    log = tmp_path / "cas.log"
    code = ("import cas, pathlib; s = cas.ArtifactStore(); "
            "s.get('ff' + '0'*62, 'o')")
    env = {**os.environ, cas.STATS_ENV: "1", cas.STATS_LOG_ENV: str(log)}
    r = subprocess.run([sys.executable, "-c", code], cwd=PKG_DIR, env=env,
                       capture_output=True, text=True, timeout=60)
    assert "[ritz-cas]" in r.stderr and "misses=1" in r.stderr
    assert json.loads(log.read_text())["misses"] == 1


# --- build.py --------------------------------------------------------------


def _load_build(name):
    spec = importlib.util.spec_from_file_location(name, PKG_DIR / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _pkg(tmp_path: Path, width="i32") -> tuple:
    pkg = tmp_path / "pkg"
    (pkg / "src").mkdir(parents=True, exist_ok=True)
    (pkg / "src" / "b.ritz").write_text(f"pub struct S\n    x: {width}\n")
    main = pkg / "src" / "main.ritz"
    main.write_text("import b { S }\nfn main() -> i32\n    return sizeof(S) as i32\n")
    return pkg, main


def _fresh_worktree_build(buildpy, tmp_path, pkg, main, tag):
    """compile_binary as a new process in another worktree would run it:
    empty per-worktree .ritz-cache, no linked binary, only the shared store."""
    cache = buildpy.BuildCache(project_root=PKG_DIR)
    cache._cache_dir = tmp_path / f".ritz-cache-{tag}"
    buildpy._build_cache["ritz0"] = cache
    out = tmp_path / f"out-{tag}"
    out.mkdir()
    bin_path = buildpy.compile_binary("app", main, out, use_cache=True,
                                      pkg_dir=pkg, source_roots=["src"])
    assert bin_path is not None, "build failed"
    return subprocess.run([str(bin_path)], timeout=30).returncode


@pytest.mark.integration
@pytest.mark.skipif(not HAS_CLANG, reason="clang not on PATH")
def test_second_worktree_build_compiles_nothing(tmp_path, monkeypatch):
    buildpy = _load_build("ritz_buildpy_1808_a")
    pkg, main = _pkg(tmp_path)
    assert _fresh_worktree_build(buildpy, tmp_path, pkg, main, "wt1") == 4
    first = (cas.STATS.hits, cas.STATS.misses)
    assert first[1] >= 2 and first[0] == 0

    calls = []
    real_run = buildpy.subprocess.run

    def spy(cmd, *a, **kw):
        if any(str(c).endswith("ritz0.py") for c in cmd):
            calls.append(cmd)
        return real_run(cmd, *a, **kw)
    monkeypatch.setattr(buildpy.subprocess, "run", spy)

    assert _fresh_worktree_build(buildpy, tmp_path, pkg, main, "wt2") == 4
    assert calls == [], "a module was recompiled although the store had it"
    assert cas.STATS.misses == first[1], "second worktree missed"

    # Acceptance 1 end to end: change the import, the dependent rebuilds.
    (pkg / "src" / "b.ritz").write_text("pub struct S\n    x: i64\n")
    assert _fresh_worktree_build(buildpy, tmp_path, pkg, main, "wt3") == 8
    assert len(calls) == 2, "b and main must both recompile"


@pytest.mark.integration
@pytest.mark.skipif(not HAS_CLANG, reason="clang not on PATH")
def test_concurrent_build_py_processes_share_one_store(tmp_path, private_store):
    """Acceptance 3: two build.py processes, one cold store, 8 rounds.

    Each round is two whole build.py processes; 20 cost the suite ~6 CPU-s a
    round more than the race needs to show the store is shared (AGAST #5422).
    """
    pkg, main = _pkg(tmp_path)
    (pkg / "ritz.toml").write_text(
        '[package]\nname = "app"\nversion = "0.1.0"\nsources = ["src"]\n\n'
        '[[bin]]\nname = "app"\npath = "src/main.ritz"\n')
    env = {**os.environ, "RITZ_PATH": str(PKG_DIR), cas.CAS_DIR_ENV: str(private_store)}

    def build(i):
        # Each process its own copy of the package, so only the store is shared.
        mine = tmp_path / f"p{i}"
        shutil.copytree(pkg, mine)
        r = subprocess.run([sys.executable, str(PKG_DIR / "build.py"), "build", str(mine)],
                           cwd=PKG_DIR, env=env, capture_output=True, text=True, timeout=300)
        assert r.returncode == 0, r.stdout + r.stderr
        return subprocess.run([str(mine / "build" / "debug" / "app")], timeout=30).returncode

    for rnd in range(8):
        shutil.rmtree(private_store, ignore_errors=True)
        with ThreadPoolExecutor(2) as ex:
            codes = list(ex.map(build, [f"{rnd}a", f"{rnd}b"]))
        assert codes == [4, 4], f"round {rnd}: {codes}"
        objs = list((private_store / "objects").rglob("*.o"))
        assert len(objs) == 2, f"round {rnd}: {objs}"
        leftovers = [p for p in private_store.rglob(".*") if p.is_file()]
        assert leftovers == [], f"round {rnd}: temp files left: {leftovers}"


# --- test_runner -----------------------------------------------------------


@pytest.mark.integration
@pytest.mark.skipif(not HAS_CLANG, reason="clang not on PATH")
def test_test_runner_takes_dependency_objects_from_the_store(tmp_path, monkeypatch, warm_store,
                                                            ritzunit_objects_replay):
    """From a store holding ritzunit's closure (conftest.py), so the store
    and RITZ_NO_CAS are proved on this package's own dependency `b`; the
    RITZ_NO_CAS run replays ritzunit's objects rather than recompiling its
    closure."""
    test_runner = importlib.import_module("test_runner")
    pkg = tmp_path / "pkg"
    (pkg / "src").mkdir(parents=True)
    (pkg / "ritz.toml").write_text('[package]\nname = "t"\nversion = "0.1.0"\nsources = ["src"]\n')
    (pkg / "src" / "b.ritz").write_text("pub fn seven() -> i32\n    7\n")
    t = pkg / "src" / "test_b.ritz"
    t.write_text("import b\n\n[[test]]\nfn test_seven() -> i32\n    assert seven() == 7\n    0\n")

    ritz0_dep_compiles = []
    real_run = test_runner.subprocess.run

    def spy(cmd, *a, **kw):
        if (any(str(c).endswith("ritz0.py") for c in cmd) and "--no-runtime" in cmd):
            ritz0_dep_compiles.append(Path(cmd[2]).name)
        return real_run(cmd, *a, **kw)
    monkeypatch.setattr(test_runner.subprocess, "run", spy)

    seeded = set(warm_store.rglob("*.o"))
    assert test_runner.run_test_file(str(t))[:2] == (1, 0)
    assert "b.ritz" in ritz0_dep_compiles
    stored = set(warm_store.rglob("*.o")) - seeded
    assert stored, "test_runner did not store its dependency objects"

    ritz0_dep_compiles.clear()
    assert test_runner.run_test_file(str(t))[:2] == (1, 0)
    assert ritz0_dep_compiles == [], "dependencies recompiled despite store hits"

    ritzunit_objects_replay()
    monkeypatch.setenv("RITZ_NO_CAS", "1")
    assert test_runner.run_test_file(str(t))[:2] == (1, 0)
    assert "b.ritz" in ritz0_dep_compiles, "RITZ_NO_CAS did not bypass the store"


@pytest.mark.unit
def test_ci_local_prints_the_gate_summary(tmp_path, capsys):
    """The gate log carries the proof the ticket asks for."""
    ci_local = importlib.import_module("ci_local")
    log = tmp_path / "gate.jsonl"
    log.write_text(json.dumps({"hits": 7, "misses": 2, "bytes_written": 9,
                               "missed": [["k1", "o", "ritzlib/io.ritz"],
                                          ["k1", "o", "ritzlib/io.ritz"]]}) + "\n")
    ci_local.print_cas_summary(log)
    out = capsys.readouterr().out
    assert "[ritz-cas] gate: processes=1 hits=7 misses=2 compiled=1" in out
    assert "compiled more than once: ritzlib/io.ritz" in out


# --- package identity (docs/PACKAGES.md "Identity") ------------

def _package(root: Path, name: str = "mylib", marker: str | None = None) -> Path:
    """`root` holding a `ritz-package.toml` naming `name`, and `sub/m.ritz`."""
    (root / "sub").mkdir(parents=True, exist_ok=True)
    if marker is None:
        marker = f'[package]\nname = "{name}"\nversion = "0.1.0"\n'
    (root / cas.PACKAGE_MARKER).write_text(marker)
    src = root / "sub" / "m.ritz"
    src.write_text("fn helper() -> i32\n    1\npub fn wrap<T>(v: T) -> i32\n    helper()\n")
    return src


@pytest.mark.unit
def test_package_name_reads_the_package_table():
    name = cas.package_marker_name
    assert name('[package]\nname = "ritzlib"\n') == "ritzlib"
    assert name('# c\n[package]\n  name="a-b_1"   # trailing\n') == "a-b_1"
    # Only `[package]`'s `name`; the first one wins.
    assert name('[x]\nname = "no"\n[package]\nname = "yes"\nname = "no"\n') == "yes"
    # No usable name: not a marker. The same rule as ritz1's scanner.
    for text in ('', 'name = "top"\n', '[package]\nname = ""\n',
                 '[package]\nname = "a/b"\n', "[package]\nname = 'q'\n",
                 '[package]\nname = "x" y\n'):
        assert name(text) is None, text


@pytest.mark.unit
def test_a_marked_module_is_named_by_its_package(tmp_path):
    """Two installs of one package name a module alike, whatever their path,
    and the marker wins over a `.git` further up."""
    a = _package(tmp_path / "a" / "0.1.0")
    b = _package(tmp_path / "repo" / "deep" / "0.1.0")
    (tmp_path / "repo" / ".git").write_text("gitdir: /nowhere\n")
    assert cas.module_identity(a) == "pkg/mylib/sub/m.ritz"
    assert cas.module_identity(b, repo_root=tmp_path / "repo") == "pkg/mylib/sub/m.ritz"
    assert _key(a, []) == _key(b, [], repo_root=tmp_path / "repo")
    # Another package's file of the same relative path is another module.
    c = _package(tmp_path / "c", name="otherlib")
    assert cas.module_identity(c) == "pkg/otherlib/sub/m.ritz"


@pytest.mark.unit
def test_an_unusable_marker_or_a_nearer_git_is_not_a_package(tmp_path):
    bad = _package(tmp_path / "bad", marker="[package]\nversion = \"1\"\n")
    assert cas.module_identity(bad) == "ext/m.ritz"
    # A checkout inside the package directory: the nearer anchor names it.
    inner = _package(tmp_path / "outer")
    (inner.parent / ".git").write_text("gitdir: /nowhere\n")
    assert cas.module_identity(inner, repo_root=inner.parent) == "m.ritz"


@pytest.mark.unit
def test_path_bound_modules_skips_package_modules(tmp_path):
    """A `pkg/` module's symbols don't depend on its directory, so its path
    stays out of the key; an unmarked copy outside a checkout still joins."""
    bp = importlib.import_module("build_pipeline")
    marked = _package(tmp_path / "marked")
    plain = tmp_path / "plain" / "m.ritz"
    plain.parent.mkdir()
    plain.write_text(marked.read_text())
    assert bp._path_bound_modules(marked, [], []) == []
    assert bp._path_bound_modules(plain, [], []) == [str(plain.resolve())]


@pytest.mark.unit
@pytest.mark.parametrize("text", [
    "struct S\n    a: i64\n",
    "enum E\n    A\n",
    "const N: i64 = 2\n\npub struct S\n    xs: [N]i64\n",
    "fn helper() -> i32\n    1\n\npub fn id<T>(x: T) -> T\n    x\n",
], ids=["private-struct", "private-enum", "private-const-in-a-type", "private-fn-and-generic"])
def test_a_path_bound_module_is_keyed_by_the_search_path(tmp_path, monkeypatch, text):
    """A file outside every checkout and package spells its symbols by its
    path below the longest search entry, so two search paths that spell them
    differently give two keys, and two that agree give one."""
    bp = importlib.import_module("build_pipeline")
    share = tmp_path / "share"
    src = share / "lib" / "m.ritz"
    src.parent.mkdir(parents=True)
    src.write_text(text)

    def bound(compiler, *entries):
        monkeypatch.setenv("RITZ_PATH", ":".join(str(e) for e in entries))
        cache = bp.BuildCache(compiler=compiler)
        return bp._path_bound_modules(src, [], bp._symbol_search_entries(cache, compiler))

    for compiler in ("ritz0", "ritz1"):
        wide = bound(compiler, share)
        assert wide and wide != bound(compiler, share, share / "lib")
        assert wide == bound(compiler, "/nowhere", share)


@pytest.mark.unit
def test_a_public_module_is_not_path_bound(tmp_path):
    bp = importlib.import_module("build_pipeline")
    src = tmp_path / "m.ritz"
    src.write_text("pub struct S\n    a: i64\n\npub fn f() -> i32\n    1\n")
    assert bp._path_bound_modules(src, [], []) == []


@pytest.mark.unit
def test_ritz1_symbol_search_entries_hold_a_namespace_parent(tmp_path):
    """ritz1_env puts the parent of a namespace named after its directory on
    the search path; ritz0 is not given it."""
    bp = importlib.import_module("build_pipeline")
    dep = tmp_path / "squeeze"
    cache = bp.BuildCache(compiler="ritz1")
    cache.set_import_context(project_root=tmp_path, dependencies={"squeeze": (dep, ["lib"])})
    assert str(tmp_path) in bp._symbol_search_entries(cache, "ritz1")
    assert str(tmp_path) not in bp._symbol_search_entries(cache, "ritz0")


def test_search_entry_key_is_the_path_below_the_longest_entry(tmp_path):
    """`search_entry_key` (AGAST #5803), ritz1's diag_below_search_entry:
    the longest entry holding the file wins; a name that only starts like an entry, the
    filesystem root and an empty entry hold nothing."""
    root = tmp_path.resolve()
    share = root / "share"
    src = str(share / "ritzlib" / "cstr.ritz")
    assert cas.search_entry_key(src, ["/nowhere", str(root), f"{share}/"]) \
        == "ritzlib/cstr.ritz"
    assert cas.search_entry_key(src, [str(share / "ritzlib"), str(share)]) == "cstr.ritz"
    assert cas.search_entry_key(f"{share}x/a.ritz", [str(share)]) is None
    assert cas.search_entry_key(src, ["/", ""]) is None
    assert cas.search_entry_key(str(share), [str(share)]) is None
