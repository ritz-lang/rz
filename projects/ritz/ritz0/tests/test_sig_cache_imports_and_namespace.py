#!/usr/bin/env python3
"""ritz1's module-IR fast path must honour imports; sigs live per compiler (AGAST #1807).

Two defects, one cache.

1. Stale IR (correctness).  ``check_source_unchanged`` in
   ``ritz1/src/fn_cache.ritz`` reused a module's IR when its OWN source hash
   and the compiler matched — and never looked at its imports.  A module's
   ``.ll`` bakes in every imported struct layout (field offsets, GEP indices),
   constant and signature, so changing a struct in ``b.ritz`` left ``a.ll``
   reading fields at their old offsets.  ritz0 fixed the same hole in #1674
   (``import_hashes``); ritz1 never caught up.

2. Shared sig path (performance/design, #1280).  ritz0, ritz1 and
   ritz1 all wrote ``<src>.ritz.sig`` beside the source, with
   different schemas, so every compiler boundary in a gate evicted the
   others' entries.  Sigs now live in ``<cache root>/<compiler>/<realpath>.sig``
   (see ``emitter.fn_cache.sig_path_for``).

Each test sets ``RITZ_CACHE_DIR`` to its own directory, so the cache is
isolated per test and the expected sig location is computable.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

RITZ0_DIR = Path(__file__).resolve().parents[1]
RITZ_ROOT = RITZ0_DIR.parent
RITZ1 = RITZ_ROOT / "ritz1" / "build" / "ritz1_bootstrap"
sys.path.insert(0, str(RITZ0_DIR))

from emitter.fn_cache import sig_path_for  # noqa: E402
from ritz0_inproc import run_ritz0  # noqa: E402

SKIPPED = "Skipped (unchanged)"


@pytest.fixture(scope="module", autouse=True)
def _ritz1_built(ritz1_bin):
    """Every test here needs an up-to-date ritz1: conftest's session build (#1804)."""


@pytest.fixture
def cache_dir(tmp_path, monkeypatch):
    """A private sig cache for this test; returned so tests can inspect it."""
    d = tmp_path / "sigcache"
    monkeypatch.setenv("RITZ_CACHE_DIR", str(d))
    return d


def _env(**extra) -> dict:
    env = dict(os.environ)
    env.pop("RITZ_PATH", None)
    env.update(extra)
    return env


def _ritz1(src: Path, out: Path, *extra, env=None) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        [str(RITZ1), str(src), "-o", str(out), *extra],
        capture_output=True, text=True, cwd=str(src.parent), env=env or _env(),
        timeout=300,
    )
    assert proc.returncode == 0, f"ritz1 failed:\n{proc.stdout}\n{proc.stderr}"
    return proc


def _ritz0(src: Path, out: Path) -> subprocess.CompletedProcess:
    proc = run_ritz0([str(src), "-o", str(out)], cwd=str(src.parent), env=_env(),
                     timeout=300)
    assert proc.returncode == 0, f"ritz0 failed:\n{proc.stdout}\n{proc.stderr}"
    return proc


def _cold_ir(src: Path, tmp: Path) -> str:
    """What ritz1 emits for `src` with no cache at all — the ground truth."""
    out = tmp / "cold.ll"
    _ritz1(src, out, env=_env(RITZ_CACHE_DIR=str(tmp / "cold-cache")))
    return out.read_text()


# `a` reads Rec.b, whose offset depends on the type of Rec.a — declared in b.
REC_I32 = "pub struct Rec\n    a: i32\n    b: i32\n"
REC_I64 = "pub struct Rec\n    a: i64\n    b: i32\n"
A_SRC = (
    "import b\n\n"
    "fn get_b(r: *Rec) -> i32\n"
    "    r.b\n\n"
    "fn main() -> i32\n"
    "    0\n"
)


@pytest.fixture
def two_modules(tmp_path, cache_dir):
    """a imports b; a is compiled once with ritz1 so the cache is warm."""
    proj = tmp_path / "proj"
    proj.mkdir()
    b = proj / "b.ritz"
    b.write_text(REC_I32)
    a = proj / "a.ritz"
    a.write_text(A_SRC)
    out = proj / "a.ll"
    _ritz1(a, out)
    return a, b, out


# ---------------------------------------------------------------------------
# 1. Stale import → stale IR
# ---------------------------------------------------------------------------


@pytest.mark.integration
class TestRitz1FastPathChecksImports:

    def test_unchanged_imports_still_hit_the_fast_path(self, two_modules):
        """Guard: the import check must not turn the cache off."""
        a, _b, out = two_modules
        assert SKIPPED in _ritz1(a, out).stdout

    def test_path_a_recompiles_when_imported_struct_changes(self, two_modules, tmp_path):
        """Path (a): a.ll stays newer than a.ritz; only b.ritz changed."""
        a, b, out = two_modules
        stale = out.read_text()
        b.write_text(REC_I64)
        t = a.stat().st_mtime + 10
        os.utime(out, (t, t))

        second = _ritz1(a, out)
        assert SKIPPED not in second.stdout, "served a.ll built against b's old layout"
        fresh = _cold_ir(a, tmp_path)
        assert fresh != stale, "test is vacuous: b's change does not affect a's IR"
        assert out.read_text() == fresh

    def test_path_b_recompiles_when_imported_struct_changes(self, two_modules, tmp_path):
        """Path (b): make deleted a.ll; the splice must not resurrect stale IR."""
        a, b, out = two_modules
        b.write_text(REC_I64)
        out.unlink()

        second = _ritz1(a, out)
        assert SKIPPED not in second.stdout, "spliced module_ir built against b's old layout"
        assert out.read_text() == _cold_ir(a, tmp_path)

    def test_transitive_import_change_recompiles(self, tmp_path, cache_dir):
        """a → m → b: a change two hops away still invalidates a.  m
        re-exports b (`pub import`), so a sees Rec through it (AGAST #3891)."""
        proj = tmp_path / "proj"
        proj.mkdir()
        b = proj / "b.ritz"
        b.write_text(REC_I32)
        (proj / "m.ritz").write_text("pub import b\n\npub fn m_id(x: i32) -> i32\n    x\n")
        a = proj / "a.ritz"
        a.write_text(A_SRC.replace("import b\n", "import m\n"))
        out = proj / "a.ll"
        _ritz1(a, out)
        b.write_text(REC_I64)
        out.unlink()
        assert SKIPPED not in _ritz1(a, out).stdout

    def test_sig_records_import_hashes(self, two_modules):
        a, b, _out = two_modules
        data = json.loads(sig_path_for(a, "ritz1_bootstrap").read_text())
        hashes = data.get("import_hashes")
        assert isinstance(hashes, dict), data.keys()
        assert os.path.realpath(b) in hashes, hashes

    def test_sig_without_import_hashes_is_not_trusted(self, two_modules):
        """A sig that cannot vouch for its imports must fail closed."""
        a, _b, out = two_modules
        sig = sig_path_for(a, "ritz1_bootstrap")
        data = json.loads(sig.read_text())
        data.pop("import_hashes", None)
        sig.write_text(json.dumps(data))
        assert SKIPPED not in _ritz1(a, out).stdout

    def test_import_resolving_elsewhere_recompiles(self, tmp_path, cache_dir):
        """Same a.ritz, same b.ritz bytes on disk — but RITZ_PATH now finds another b."""
        v1 = tmp_path / "v1"
        v2 = tmp_path / "v2"
        proj = tmp_path / "proj"
        for d in (v1, v2, proj):
            d.mkdir()
        (v1 / "b.ritz").write_text(REC_I32)
        (v2 / "b.ritz").write_text(REC_I64)
        a = proj / "a.ritz"
        a.write_text(A_SRC)
        out = proj / "a.ll"
        _ritz1(a, out, env=_env(RITZ_PATH=str(v1)))
        out.unlink()
        second = _ritz1(a, out, env=_env(RITZ_PATH=str(v2)))
        assert SKIPPED not in second.stdout, "reused IR built against a different b.ritz"


# ---------------------------------------------------------------------------
# 2. Sig location: out of the source tree, one namespace per compiler
# ---------------------------------------------------------------------------


@pytest.mark.integration
class TestSigLocation:

    def test_ritz1_writes_no_sig_beside_the_source(self, two_modules):
        a, b, _out = two_modules
        assert not list(a.parent.glob("*.sig")), list(a.parent.iterdir())

    def test_ritz1_sig_lives_in_its_namespace(self, two_modules, cache_dir):
        a, _b, _out = two_modules
        expected = cache_dir / "ritz1_bootstrap" / (os.path.realpath(a).lstrip("/") + ".sig")
        assert sig_path_for(a, "ritz1_bootstrap") == expected
        assert expected.exists(), sorted(str(p) for p in cache_dir.rglob("*"))

    def test_ritz0_writes_no_sig_beside_the_source(self, tmp_path, cache_dir):
        src = tmp_path / "solo.ritz"
        src.write_text("fn main() -> i32\n    0\n")
        _ritz0(src, tmp_path / "solo.ll")
        assert not list(tmp_path.glob("*.sig"))
        assert sig_path_for(src, "ritz0").exists()

    def test_default_root_is_xdg_cache(self, tmp_path, monkeypatch):
        """No RITZ_CACHE_DIR: $XDG_CACHE_HOME/ritz/<compiler>/..."""
        monkeypatch.delenv("RITZ_CACHE_DIR", raising=False)
        xdg = tmp_path / "xdg"
        monkeypatch.setenv("XDG_CACHE_HOME", str(xdg))
        src = tmp_path / "solo.ritz"
        src.write_text("fn main() -> i32\n    0\n")
        _ritz1(src, tmp_path / "solo.ll")
        assert (xdg / "ritz" / "ritz1_bootstrap" / (os.path.realpath(src).lstrip("/") + ".sig")).exists()

    def test_ritz1_binaries_are_namespaced_by_name(self, tmp_path, cache_dir):
        """ritz1_bootstrap and ritz1 must not evict each other either."""
        # The namespace is the basename /proc/self/exe resolves to, so a
        # differently named copy stands in for ritz1.
        copy = tmp_path / "bin" / "ritz1_other"
        copy.parent.mkdir()
        copy.write_bytes(RITZ1.read_bytes())
        copy.chmod(0o755)
        src = tmp_path / "solo.ritz"
        src.write_text("fn main() -> i32\n    0\n")
        subprocess.run([str(copy), str(src), "-o", str(tmp_path / "solo.ll")],
                       check=True, capture_output=True, env=_env())
        assert sig_path_for(src, "ritz1_other").exists()
        assert not sig_path_for(src, "ritz1_bootstrap").exists()


@pytest.mark.integration
def test_ritz0_compile_between_ritz1_compiles_keeps_ritz1_warm(two_modules):
    """#1280: a ritz0 compile of the same file used to wipe ritz1's entry."""
    a, _b, out = two_modules
    _ritz0(a, out.with_name("a.ritz0.ll"))
    assert SKIPPED in _ritz1(a, out).stdout


# ---------------------------------------------------------------------------
# 3. A new file that shadows a resolved import
# ---------------------------------------------------------------------------
#
# `import_hashes` vouches only for the files the last compile READ.  Import
# resolution is first match (source dir, its ancestors, then each RITZ_PATH
# entry: direct, lib/, src/), so a NEW file at a candidate probed before the
# hit changes what the import resolves to while every recorded hash still
# matches.  The sig records those probed-and-missed candidates
# (`import_misses`) and the fast path requires them to still be missing.

TAG_SRC = "pub const LIB_TAG: i32 = {}\n"
TAG_MAIN = "import shared.tag\n\nfn main() -> i32\n    LIB_TAG\n"


def _tag_tree(tmp_path: Path, main_dir: str = "app"):
    """`<main_dir>/main.ritz` imports shared.tag, which only rootB provides (202)."""
    app = tmp_path / main_dir
    app.mkdir(parents=True)
    main = app / "main.ritz"
    main.write_text(TAG_MAIN)
    root_b = tmp_path / "rootB"
    (root_b / "shared").mkdir(parents=True)
    (root_b / "shared" / "tag.ritz").write_text(TAG_SRC.format(202))
    return main, root_b


def _place(path: Path, value: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(TAG_SRC.format(value))


def _cold(src: Path, tmp: Path, *extra, env: dict) -> str:
    out = tmp / "cold.ll"
    cold_env = dict(env, RITZ_CACHE_DIR=str(tmp / "cold-cache"))
    _ritz1(src, out, *extra, env=cold_env)
    return out.read_text()


def _has_tag(ir: str, value: int) -> bool:
    """`value` as a whole number in the IR's code, not its debug metadata.

    The `!DIFile` lines carry the pytest temp dir (`.../pytest-202/...`), so a
    bare substring search finds a tag that the code never mentions.
    """
    code = "\n".join(line for line in ir.splitlines() if not line.startswith("!"))
    return re.search(rf"(?<![\w.!%@]){value}(?![\w.])", code) is not None


def _assert_recompiled(second, out: Path, cold: str) -> None:
    assert SKIPPED not in second.stdout, (
        "fast path kept IR for the import's OLD resolution: " + second.stdout)
    assert _has_tag(cold, 101) and not _has_tag(cold, 202), (
        "test is vacuous: cold IR lacks the new tag")
    assert out.read_text() == cold


@pytest.mark.integration
class TestRitz1FastPathSeesShadowingImports:

    def test_ticket_repro_new_file_in_source_dir(self, tmp_path, cache_dir):
        """The #2030 repro: `-I rootB` resolved shared.tag; app/shared/tag.ritz appears."""
        main, root_b = _tag_tree(tmp_path)
        out = main.parent / "a.ll"
        _ritz1(main, out, "-I", str(root_b))
        assert _has_tag(out.read_text(), 202)
        _place(main.parent / "shared" / "tag.ritz", 101)
        second = _ritz1(main, out, "-I", str(root_b))
        _assert_recompiled(second, out, _cold(main, tmp_path, "-I", str(root_b), env=_env()))

    def test_new_file_in_ancestor_dir(self, tmp_path, cache_dir):
        """The resolver climbs the source dir's ancestors before RITZ_PATH."""
        main, root_b = _tag_tree(tmp_path, "app/sub")
        env = _env(RITZ_PATH=str(root_b))
        out = main.parent / "a.ll"
        _ritz1(main, out, env=env)
        _place(tmp_path / "app" / "shared" / "tag.ritz", 101)
        _assert_recompiled(_ritz1(main, out, env=env), out, _cold(main, tmp_path, env=env))

    def test_new_file_in_earlier_ritz_path_entry(self, tmp_path, cache_dir):
        """rootA precedes rootB in RITZ_PATH and gains shared/tag.ritz."""
        main, root_b = _tag_tree(tmp_path)
        root_a = tmp_path / "rootA"
        root_a.mkdir()
        env = _env(RITZ_PATH=f"{root_a}:{root_b}")
        out = main.parent / "a.ll"
        _ritz1(main, out, env=env)
        _place(root_a / "shared" / "tag.ritz", 101)
        _assert_recompiled(_ritz1(main, out, env=env), out, _cold(main, tmp_path, env=env))

    def test_new_file_in_earlier_entrys_lib_subdir(self, tmp_path, cache_dir):
        """The workspace probes (<entry>/<pkg>/lib/...) are candidates too."""
        main, root_b = _tag_tree(tmp_path)
        root_a = tmp_path / "rootA"
        root_a.mkdir()
        env = _env(RITZ_PATH=f"{root_a}:{root_b}")
        out = main.parent / "a.ll"
        _ritz1(main, out, env=env)
        _place(root_a / "shared" / "lib" / "tag.ritz", 101)
        _assert_recompiled(_ritz1(main, out, env=env), out, _cold(main, tmp_path, env=env))

    def test_spliced_output_also_rechecks_misses(self, tmp_path, cache_dir):
        """Path (b): make deleted a.ll; the splice must not resurrect the old tag."""
        main, root_b = _tag_tree(tmp_path)
        out = main.parent / "a.ll"
        _ritz1(main, out, "-I", str(root_b))
        _place(main.parent / "shared" / "tag.ritz", 101)
        out.unlink()
        second = _ritz1(main, out, "-I", str(root_b))
        _assert_recompiled(second, out, _cold(main, tmp_path, "-I", str(root_b), env=_env()))

    def test_new_file_after_the_hit_keeps_the_fast_path(self, tmp_path, cache_dir):
        """Guard: only candidates probed BEFORE the hit can shadow it."""
        main, root_b = _tag_tree(tmp_path)
        root_c = tmp_path / "rootC"
        root_c.mkdir()
        env = _env(RITZ_PATH=f"{root_b}:{root_c}")
        out = main.parent / "a.ll"
        _ritz1(main, out, env=env)
        _place(root_c / "shared" / "tag.ritz", 101)
        _place(root_b / "shared" / "lib" / "tag.ritz", 101)
        assert SKIPPED in _ritz1(main, out, env=env).stdout

    def test_sig_records_import_misses(self, tmp_path, cache_dir):
        main, root_b = _tag_tree(tmp_path)
        _ritz1(main, main.parent / "a.ll", "-I", str(root_b))
        data = json.loads(sig_path_for(main, "ritz1_bootstrap").read_text())
        misses = data.get("import_misses")
        assert isinstance(misses, list), data.keys()
        assert str(main.parent / "shared" / "tag.ritz") in misses, misses

    def test_sig_without_import_misses_is_not_trusted(self, tmp_path, cache_dir):
        """A sig that cannot vouch for its missed candidates must fail closed."""
        main, root_b = _tag_tree(tmp_path)
        out = main.parent / "a.ll"
        _ritz1(main, out, "-I", str(root_b))
        sig = sig_path_for(main, "ritz1_bootstrap")
        data = json.loads(sig.read_text())
        data.pop("import_misses", None)
        sig.write_text(json.dumps(data))
        assert SKIPPED not in _ritz1(main, out, "-I", str(root_b)).stdout
