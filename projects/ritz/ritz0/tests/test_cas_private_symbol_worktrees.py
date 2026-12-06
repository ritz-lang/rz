"""AGAST #4626: the artifact store must not serve one worktree's object to
another when the object's symbols name its worktree.

A private free fn's symbol is `name__<sha256(absolute path)[:8]>` (AGAST
#1858, ritz0 LLVMEmitter._symbol_name / ritz1 fn_symbol), so the object of
`lib/a.ritz` defines `helper__<hash of its path>`. Since #4608 a test
harness that emits `wrap<T>`'s instance declares that same symbol. The
store (~/.cache/ritz/cas, shared by every worktree on a host) keyed modules
by their repo-relative identity and content only, so two worktrees at
different paths shared one key while their objects named different symbols.

When the harness missed the store (its file changed) but `lib/a.ritz`'s
object hit, the harness declared `helper__<this worktree>` and linked
against an object defining `helper__<other worktree>`: lexis's
test_tree_builder_start_tag failed with "undefined reference to
tag_is_p__72f14a7b" in one room's worktree and passed in fresh ones.

    wt1/lib/a.ritz, wt1/t.ritz    built first: fills the shared store
    wt2/lib/a.ritz (same bytes),  wt2/t.ritz (one comment more: the
    harness misses, lib/a.ritz's object would hit)

The fix has two halves, one test each:
* the symbol hashes the path relative to the file's checkout (the nearest
  directory holding `.git`, or a workspace's `rz.toml`), so worktrees of one
  repository and the builder image's `git archive` agree and keep sharing
  the store (test_private_symbol_is_relative_to_its_checkout,
  test_private_symbol_is_relative_to_its_workspace_root);
* a file outside any checkout (its store identity is `ext/<name>`) keeps
  its absolute path in the symbol, so that path joins the store key
  (test_second_worktree_links_against_its_own_private_symbols: tmp dirs).
"""

import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from ritz0_inproc import run_ritz0
import test_table_rows as table_rows

# One worker runs the file, so the warm stores below are seeded once (#4897).
pytestmark = [pytest.mark.integration,
              pytest.mark.xdist_group("cas_private_symbol_worktrees")]

RITZ_ROOT = Path(__file__).resolve().parents[2]
RITZ1_BUILD = RITZ_ROOT / "ritz1" / "build"

COMPILERS = ["ritz0", "ritz1_bootstrap", "ritz1"]

LIB_A = """\
fn helper(x: i32) -> i32
    x + 1

pub fn wrap<T>(v: T, x: i32) -> i32
    helper(x)
"""

TEST_FILE = """\
import lib.a { wrap }

[[test]]
fn test_wrap() -> i32
    assert wrap<i64>(5, 41) == 42
    0
"""


# A test file importing nothing: its build stores ritzunit's and ritzlib's
# objects and no object of `lib/a.ritz` or of TEST_FILE's harness.
SEED_TEST = """\
[[test]]
fn test_seed() -> i32
    0
"""

_WARM: dict = {}


def _warm_store(store: Path, compiler: str, tmp_path_factory, monkeypatch) -> None:
    """Make `store` a copy of one store seeded, once per compiler, by
    building SEED_TEST (AGAST #4897): each test's first build otherwise
    compiled ritzunit and ritzlib into an empty store, the file's whole cost.

    The seed and every build after this one run with cas.REPO_ROOT at a
    directory holding none of their sources (the store; a test may point it
    at its own checkout), so ritzlib's identities read `ext/<name>` in all of
    them and the seed's objects serve each test. It holds no object these
    tests count or assert on: the modules under test (`lib/a.ritz`,
    TEST_FILE's harness) miss in it as in an empty store, and their
    identities are what they were (`ext/`, `pkg/` or checkout-relative)."""
    import test_runner
    cas = test_runner._build_module().cas
    if compiler != "ritz0":
        # Never skip (#1327): the gate builds both ritz1 binaries before pytest.
        assert (RITZ1_BUILD / compiler).exists(), \
            f"{compiler} missing; run `make -C ritz1 bootstrap`"
    warm = _WARM.get(compiler)
    if warm is None:
        root = tmp_path_factory.mktemp(f"seed-{compiler}")
        warm = root / "cas"
        warm.mkdir()
        src = root / "seed.ritz"
        src.write_text(SEED_TEST)
        (root / "scratch").mkdir()
        with monkeypatch.context() as m:
            m.setenv("RITZ_CACHE_DIR", str(warm))
            m.setenv("RITZ_PATH", f"{root}:{RITZ_ROOT}")
            m.delenv("RITZ_NO_CAS", raising=False)
            m.setattr(cas, "REPO_ROOT", warm)
            _, error = test_runner.build_test_binary(
                str(src), str(root / "scratch"), compiler)
        assert error is None, f"{compiler} seed: {error}"
        _WARM[compiler] = warm
    shutil.copytree(warm, store)
    monkeypatch.setattr(cas, "REPO_ROOT", store)


def _worktree(root: Path, test_src: str) -> Path:
    (root / "lib").mkdir(parents=True)
    (root / "lib" / "a.ritz").write_text(LIB_A)
    src = root / "t.ritz"
    src.write_text(test_src)
    return src


def _build_and_run(test_runner, src: Path, compiler: str, monkeypatch) -> None:
    wt = src.parent
    monkeypatch.setenv("RITZ_PATH", f"{wt}:{RITZ_ROOT}")
    scratch = wt / "scratch"
    scratch.mkdir()
    exe, error = test_runner.build_test_binary(str(src), str(scratch), compiler)
    assert error is None, f"{compiler} in {wt.name}: {error}"
    run = subprocess.run([exe, *test_runner.runner_args()],
                         capture_output=True, timeout=60)
    status = {t["name"]: t["status"] for t in json.loads(run.stdout)["tests"]}
    assert run.returncode == 0 and status == {"test_wrap": "pass"}, run


@pytest.mark.parametrize("compiler", COMPILERS)
def test_second_worktree_links_against_its_own_private_symbols(
        compiler, tmp_path, tmp_path_factory, monkeypatch):
    sys.path.insert(0, str(RITZ_ROOT / "ritz0"))
    import test_runner

    # One store for both worktrees, as on a host; nothing of theirs in it.
    _warm_store(tmp_path / "cas", compiler, tmp_path_factory, monkeypatch)
    monkeypatch.setenv("RITZ_CACHE_DIR", str(tmp_path / "cas"))
    monkeypatch.delenv("RITZ_NO_CAS", raising=False)
    wt1 = _worktree(tmp_path / "wt1", TEST_FILE)
    wt2 = _worktree(tmp_path / "wt2", "# a second worktree\n" + TEST_FILE)
    _build_and_run(test_runner, wt1, compiler, monkeypatch)
    _build_and_run(test_runner, wt2, compiler, monkeypatch)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_two_checkouts_share_the_store_and_link(compiler, tmp_path, tmp_path_factory,
                                                monkeypatch):
    """One package built from two checkout paths over one store, as two gate
    trees (`.trees/ritz-gate-train-N`) on one host do: the second checkout's
    harness misses, `lib/a.ritz`'s object hits, and the binary links.

    Each `wtN` stands for the repository (cas.REPO_ROOT points at it while
    it builds), so `lib/a.ritz` has the same repository-relative identity,
    and therefore the same store key, in both. Train 1 failed this way:
    tempest-tab's harness declared `tag_is_p__7628e583` against a lexis
    object cached from another gate tree.
    """
    sys.path.insert(0, str(RITZ_ROOT / "ritz0"))
    import test_runner
    cas = test_runner._build_module().cas

    store = tmp_path / "cas"
    _warm_store(store, compiler, tmp_path_factory, monkeypatch)
    monkeypatch.setenv("RITZ_CACHE_DIR", str(store))
    monkeypatch.delenv("RITZ_NO_CAS", raising=False)
    srcs = [_worktree(tmp_path / "wt1", TEST_FILE),
            _worktree(tmp_path / "wt2", "# a second checkout\n" + TEST_FILE)]
    objects = []
    for src in srcs:
        (src.parent / ".git").write_text("gitdir: /nowhere\n")
        monkeypatch.setattr(cas, "REPO_ROOT", src.parent)
        _build_and_run(test_runner, src, compiler, monkeypatch)
        objects.append(set(store.rglob("*.o")))
    # Only the second harness is new: lib/a.ritz's object was served.
    assert len(objects[1] - objects[0]) == 1, sorted(objects[1] - objects[0])


def _helper_symbol(compiler: str, wt: Path, on_path: bool = True) -> str:
    """The symbol `wt/lib/a.ritz`'s `--no-runtime` object defines for
    `helper`, compiled with `wt` on RITZ_PATH unless `on_path` is false."""
    src, out = wt / "lib" / "a.ritz", wt / "a.ll"
    ritz_path = f"{wt}:{RITZ_ROOT}" if on_path else str(RITZ_ROOT)
    env = dict(os.environ, RITZ_PATH=ritz_path)
    if compiler == "ritz0":
        proc = run_ritz0([str(src), "-o", str(out), "--no-runtime"],
                         cwd=wt, env=env, timeout=300)
    else:
        binary = RITZ1_BUILD / compiler
        assert binary.exists(), f"{binary} missing; run `make -C ritz1 bootstrap`"
        proc = subprocess.run([str(binary), str(src), "-o", str(out)], cwd=wt, env=env,
                              capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    names = re.findall(r"^define [^@]*@\"?(helper__[0-9a-f]{8})", out.read_text(), re.M)
    assert len(names) == 1, out.read_text()
    return names[0]


@pytest.mark.parametrize("compiler", COMPILERS)
def test_private_symbol_is_relative_to_its_checkout(compiler, tmp_path):
    """Two checkouts (a `.git`, as a worktree has) name a file's private fn
    alike, so the store's repository-relative key is enough for them; two
    plain directories on no search path still do not, which is why their
    path joins the key."""
    for name in ("wt1", "wt2", "plain1", "plain2"):
        _worktree(tmp_path / name, TEST_FILE)
    for name in ("wt1", "wt2"):
        (tmp_path / name / ".git").write_text("gitdir: /nowhere\n")
    assert _helper_symbol(compiler, tmp_path / "wt1") == _helper_symbol(compiler, tmp_path / "wt2")
    assert (_helper_symbol(compiler, tmp_path / "plain1", on_path=False)
            != _helper_symbol(compiler, tmp_path / "plain2", on_path=False))


def _emitted_ir(compiler: str, wt: Path) -> str:
    """The `.ll` `wt`'s compiler emits for `lib/a.ritz`, as text."""
    src, out = wt / "lib" / "a.ritz", wt / "a.ll"
    env = dict(os.environ, RITZ_PATH=f"{wt}:{RITZ_ROOT}")
    if compiler == "ritz0":
        proc = run_ritz0([str(src), "-o", str(out), "--no-runtime"],
                         cwd=wt, env=env, timeout=300)
    else:
        binary = RITZ1_BUILD / compiler
        assert binary.exists(), f"{binary} missing; run `make -C ritz1 bootstrap`"
        proc = subprocess.run([str(binary), str(src), "-o", str(out)], cwd=wt, env=env,
                              capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    return out.read_text()


# AGAST #5187: `DIFile`'s directory is a checkout-relative path, like a
# private fn's symbol (AGAST #4626), so two worktrees emit byte-identical IR.
# It used to be the absolute directory, which made every module's `.ll` differ
# between worktrees and put the path into each object's `.debug_str` (clang
# emits the debug info the IR carries, -g or not), so an object from the
# shared store did not match a rebuild of the same source elsewhere.
@pytest.mark.parametrize("compiler", COMPILERS)
def test_emitted_ir_is_relative_to_its_checkout(compiler, tmp_path):
    """The same source in two checkouts emits the same `.ll` bytes."""
    for name in ("wt1", "wt2"):
        _worktree(tmp_path / name, TEST_FILE)
        (tmp_path / name / ".git").write_text("gitdir: /nowhere\n")
    first, second = (_emitted_ir(compiler, tmp_path / n) for n in ("wt1", "wt2"))
    assert first == second, (
        f"{compiler}: emitted IR differs between two checkouts of one source\n"
        + "".join(line + "\n" for line in difflib.unified_diff(
            first.splitlines(), second.splitlines(), "wt1/a.ll", "wt2/a.ll", n=2)))


def test_module_stem_is_relative_to_its_checkout(tmp_path):
    """AGAST #5187: a module's `.ll`/`.o` stem -- which clang records in the
    object's STT_FILE -- is checkout-relative, so `cas.py get-or-build` and
    `build.py` name one module's object alike in two worktrees and the store
    holds one object per key."""
    sys.path.insert(0, str(RITZ_ROOT))
    import build_pipeline

    for name in ("wt1", "wt2"):
        _worktree(tmp_path / name, TEST_FILE)
        (tmp_path / name / ".git").write_text("gitdir: /nowhere\n")
    stems = [build_pipeline.module_stem(tmp_path / n / "lib" / "a.ritz")
             for n in ("wt1", "wt2")]
    assert stems[0] == stems[1], stems
    assert stems[0].startswith("a_")


# AGAST #5211: the builder image compiles at `/src`, a `git archive` with no
# `.git`, so its objects hashed the absolute `/src/...` path while a CI
# checkout hashed the path below its repository root.  A published
# toolchain seeded into the checkout and partly recompiled there linked the
# two conventions: `sema_probe_aggregate_default__1c57d890` against a
# definition named `__a0664ea5`.  `rz.toml` marks a workspace root, so both
# trees name a file alike.
@pytest.mark.parametrize("compiler", COMPILERS)
def test_private_symbol_is_relative_to_its_workspace_root(compiler, tmp_path):
    """A `git archive` tree (the image's `/src`: `rz.toml`, no `.git`) names
    a file's private fns as a checkout of the same tree does."""
    def mangled(key: str) -> str:
        return "helper__" + hashlib.sha256(key.encode()).hexdigest()[:8]

    for name in ("img", "checkout", "plain"):
        _worktree(tmp_path / name, TEST_FILE)
    for name in ("img", "checkout"):
        (tmp_path / name / "rz.toml").write_text("[workspace]\n")
    (tmp_path / "checkout" / ".git").write_text("gitdir: /nowhere\n")
    assert _helper_symbol(compiler, tmp_path / "img") == mangled("lib/a.ritz")
    assert _helper_symbol(compiler, tmp_path / "checkout") == mangled("lib/a.ritz")
    # Without either marker or a search-path entry holding it, the absolute
    # path still names the symbol.
    assert (_helper_symbol(compiler, tmp_path / "plain", on_path=False)
            != mangled("lib/a.ritz"))


# AGAST #5803 (M1.6): ritzlib installed outside any checkout, as the
# Harland dev box's /share/ritzlib, is found through `-I /share`; the host
# builds the same plan with `-I <image root>/share`.  The file key named the
# absolute path, so the two ritz1 binaries differed in `.debug_line` and in
# the private symbols.  A file under no checkout or package is named below
# the search-path entry holding it.
def _install(root: Path) -> Path:
    """`lib/a.ritz` installed at `root/share`, with no marker above it."""
    share = root / "share"
    (share / "lib").mkdir(parents=True)
    (share / "lib" / "a.ritz").write_text(LIB_A)
    return share


@pytest.mark.parametrize("compiler", COMPILERS)
def test_two_install_roots_emit_one_ll(compiler, tmp_path):
    """One source installed under two roots, each compiled with its own root
    on RITZ_PATH, emits the same `.ll` and names its private fn below that
    entry."""
    irs = [_emitted_ir(compiler, _install(tmp_path / n)) for n in ("host", "guest")]
    assert irs[0] == irs[1], (
        f"{compiler}: emitted IR differs between two install roots\n"
        + "".join(line + "\n" for line in difflib.unified_diff(
            irs[0].splitlines(), irs[1].splitlines(), "host/a.ll", "guest/a.ll", n=2)))
    want = "helper__" + hashlib.sha256(b"lib/a.ritz").hexdigest()[:8]
    assert re.search(rf"^define [^@]*@\"?{want}\b", irs[0], re.M), irs[0]
    assert str(tmp_path) not in irs[0]


def test_file_anchor_names_a_workspace_root_without_git(tmp_path):
    """`cas.file_anchor`'s half, without compiling: the marker rules agree."""
    sys.path.insert(0, str(RITZ_ROOT))
    import cas

    for name in ("img", "checkout"):
        (tmp_path / name / "projects" / "x").mkdir(parents=True)
        (tmp_path / name / "projects" / "x" / "a.ritz").write_text("fn x()\n")
        (tmp_path / name / "rz.toml").write_text("[workspace]\n")
    (tmp_path / "checkout" / ".git").write_text("")
    img = cas.file_anchor(str((tmp_path / "img" / "projects/x/a.ritz").resolve()))
    checkout = cas.file_anchor(
        str((tmp_path / "checkout" / "projects/x/a.ritz").resolve()))
    assert img == checkout == ("git", "projects/x/a.ritz")
    # The same marker is the repository root, so module identities inside
    # the image are repository-relative too.
    assert cas._find_repo_root(tmp_path / "img" / "projects" / "x") \
        == tmp_path / "img"


# AGAST #4863 (docs/PACKAGES.md "Identity"): a directory holding
# `ritz-package.toml` names its files `pkg/<package name>/<relative path>`,
# in private fns' symbols and in the store's module identity alike, so an
# installed package's prebuilt objects link against an importer's instances
# wherever either was built.
PACKAGE_MARKER = '[package]\nname = "lib"\nversion = "0.1.0"\n'


def _mark(wt: Path, text: str = PACKAGE_MARKER) -> None:
    (wt / "lib" / "ritz-package.toml").write_text(text)


def _each_compiler(tmp_path: Path, check) -> None:
    """`check(compiler, its own directory)` for every compiler, as one test
    (docs/TESTING.md, "What a ritz0 pytest case costs"): a row per compiler,
    and the failure names each failing compiler with its detail."""
    failures = []
    for compiler in COMPILERS:
        try:
            check(compiler, tmp_path / compiler)
        except AssertionError as exc:
            failures.append((compiler, f"{compiler}: {exc}"))
    table_rows._assert_none("COMPILERS", failures, len(COMPILERS))


def test_private_symbol_is_named_by_its_package(tmp_path):
    """The symbol hashes `pkg/lib/a.ritz` in any directory, and the marker
    wins over a `.git` above it; a marker naming no package is no marker."""
    def mangled(key: str) -> str:
        return "helper__" + hashlib.sha256(key.encode()).hexdigest()[:8]

    def check(compiler: str, root: Path) -> None:
        for name in ("pkg1", "pkg2", "nameless"):
            _worktree(root / name, TEST_FILE)
        _mark(root / "pkg1")
        _mark(root / "pkg2")
        (root / "pkg2" / ".git").write_text("gitdir: /nowhere\n")
        _mark(root / "nameless", '[package]\nversion = "0.1.0"\n')
        assert _helper_symbol(compiler, root / "pkg1") == mangled("pkg/lib/a.ritz")
        assert _helper_symbol(compiler, root / "pkg2") == mangled("pkg/lib/a.ritz")
        nameless = (root / "nameless" / "lib" / "a.ritz").resolve()
        assert (_helper_symbol(compiler, root / "nameless", on_path=False)
                == mangled(str(nameless)))
    _each_compiler(tmp_path, check)


def test_marked_package_links_across_directories(tmp_path, tmp_path_factory, monkeypatch):
    """A generic in a marked package calls a private fn. Built in one
    directory, its object serves a harness built against a copy of the
    package in another directory, and the binary links: neither directory
    is a checkout, so before the marker the copies' symbols differed and
    their paths joined the key (two objects for lib/a.ritz)."""
    sys.path.insert(0, str(RITZ_ROOT / "ritz0"))
    import test_runner

    monkeypatch.delenv("RITZ_NO_CAS", raising=False)

    def check(compiler: str, root: Path) -> None:
        store = root / "cas"  # each compiler's own, with nothing of the package's
        _warm_store(store, compiler, tmp_path_factory, monkeypatch)
        monkeypatch.setenv("RITZ_CACHE_DIR", str(store))
        srcs = [_worktree(root / "install1", TEST_FILE),
                _worktree(root / "install2", "# another directory\n" + TEST_FILE)]
        objects = []
        for src in srcs:
            _mark(src.parent)
            _build_and_run(test_runner, src, compiler, monkeypatch)
            objects.append(set(store.rglob("*.o")))
        # Only the second harness is new: the package's object was served.
        assert len(objects[1] - objects[0]) == 1, sorted(objects[1] - objects[0])
    _each_compiler(tmp_path, check)
