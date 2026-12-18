"""builder_src_key.py: the builder image's content key (AGAST #4903).

Pins what the key must do:

- a commit that touches only `projects/buddhafinger` (or another matrix
  package: `test_matrix_packages_are_not_inputs`) keeps the key, so
  `builder-image` can retag `:src-<key>` instead of re-bootstrapping
  `ritz1`;
- a commit that touches ritz0, ritz1, ritzlib, a runtime shim, a library
  package some shipped package path-depends on, or the builder's own
  recipe (Dockerfile, stage_tree.py, ...) changes the key;
- the input list is read from `stage_tree.py`'s own lists and
  `library_packages()`, not copied, so the two cannot drift apart
  (`test_staged_roots_tracks_stage_tree_py`).

Mutation-check for each "changes the key" test: only the fixture's own
commit moves (buddhafinger alone never does), so breaking one input's
plumbing cannot hide behind another test going green.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
import builder_src_key  # noqa: E402
import builder_matrix  # noqa: E402

REPO_ROOT = TOOLS_DIR.parents[2]

pytestmark = pytest.mark.integration  # git init/commit in a scratch repo


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def _write(repo: Path, rel: str, content: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)


def _commit(repo: Path, changes: dict[str, str], message: str) -> str:
    """Apply changes (path -> content), commit, return the new commit hash."""
    for rel, content in changes.items():
        _write(repo, rel, content)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                           check=True, capture_output=True, text=True).stdout.strip()


# A minimal tree with one of everything builder_src_key.input_roots() names:
# ritz0/ritz1 sources, ritzlib (also a library_packages() hit through
# widget's dependency), a runtime shim, the builder's recipe files, a
# library package (widget) a shipped package (sage) path-depends on, and
# buddhafinger, which nothing depends on.
_BASE = {
    "projects/ritz/ritz0/lexer.py": "# ritz0 v1\n",
    "projects/ritz/cas.py": "# symbol anchor v1\n",
    "projects/ritz/ritz1/src/main.ritz": "// ritz1 v1\n",
    "projects/ritz/requirements.lock": "llvmlite==1\n",
    "projects/ritz/Makefile": "ritz1-bootstrap:\n\t@echo v1\n",
    "projects/ritz/ritzlib/ritz.toml": "[package]\nname = \"ritzlib\"\n",
    "projects/ritz/ritzlib/io.ritz": "// ritzlib v1\n",
    "projects/ritz/runtime/ritz_start.ll": "; shim v1\n",
    "projects/builder/Dockerfile": "FROM scratch\n# v1\n",
    "projects/builder/stage_tree.py": "# placeholder, not imported by this fixture\n",
    "projects/builder/check_fixed_point.sh": "#!/bin/sh\n# v1\n",
    "projects/builder/collect_toolchain.sh": "#!/bin/sh\n# v1\n",
    "known-failures/placeholder.toml": "# none yet\n",
    "projects/ritz/ritz.toml": "[package]\nname = \"ritz\"\n",
    "projects/widget/ritz.toml": (
        "[package]\nname = \"widget\"\n\n"
        "[dependencies]\nritzlib = { path = \"../ritz/ritzlib\" }\n"),
    "projects/widget/src/lib.ritz": "// widget v1\n",
    "projects/sage/ritz.toml": (
        "[package]\nname = \"sage\"\n\n"
        "[dependencies]\nwidget = { path = \"../widget\" }\n"),
    "projects/sage/src/main.ritz": "// sage v1\n",
    "projects/buddhafinger/ritz.toml": "[package]\nname = \"buddhafinger\"\n",
    "projects/buddhafinger/src/main.ritz": "// buddhafinger v1\n",
    # Staged but not a compiler input: harland's kernel and a doc.  Edits
    # here move :src-<key> (layer 2) and must leave toolchain-<key> alone.
    "projects/harland/src/kernel.ritz": "// harland v1\n",
    "projects/ritz/docs/NOTES.md": "# notes v1\n",
}


@pytest.fixture
def repo(tmp_path):
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "test@example.com")
    _git(tmp_path, "config", "user.name", "test")
    sha = _commit(tmp_path, _BASE, "base")
    return tmp_path, sha


def test_staged_roots_includes_a_path_dependency_but_not_buddhafinger(repo):
    root, _ = repo
    roots = builder_src_key.staged_roots(root)
    assert "projects/widget" in roots
    assert "projects/buddhafinger" not in roots
    assert "projects/ritz/ritzlib" in roots


def test_buddhafinger_only_diff_keeps_the_key(repo):
    root, sha_a = repo
    sha_b = _commit(root, {"projects/buddhafinger/src/main.ritz": "// buddhafinger v2\n"},
                     "buddhafinger only")
    assert builder_src_key.src_key(root, sha_a) == builder_src_key.src_key(root, sha_b)


@pytest.mark.parametrize("rel,content", [
    ("projects/ritz/ritz0/lexer.py", "# ritz0 v2\n"),
    ("projects/ritz/ritz1/src/main.ritz", "// ritz1 v2\n"),
    ("projects/ritz/ritzlib/io.ritz", "// ritzlib v2\n"),
    ("projects/ritz/runtime/ritz_start.ll", "; shim v2\n"),
    ("projects/builder/Dockerfile", "FROM scratch\n# v2\n"),
    ("projects/builder/entrypoint.sh", "# rz-builder v2\n"),
    ("projects/builder/pack_tree.py", "# pack_tree v2\n"),
    ("projects/widget/src/lib.ritz", "// widget v2\n"),
])
def test_an_input_diff_changes_the_key(repo, rel, content):
    root, sha_a = repo
    sha_b = _commit(root, {rel: content}, f"touch {rel}")
    assert builder_src_key.src_key(root, sha_a) != builder_src_key.src_key(root, sha_b)


def test_a_new_library_dependency_starts_moving_the_key(repo):
    """A package nothing depends on (buddhafinger) does not move the key;
    the moment some shipped package names it as a path dependency,
    library_packages() picks it up and it does -- proving the exclusion is
    "not a dependency", not "named buddhafinger"."""
    root, sha_a = repo
    sha_b = _commit(root, {
        "projects/widget/ritz.toml": (
            "[package]\nname = \"widget\"\n\n"
            "[dependencies]\n"
            "ritzlib = { path = \"../ritz/ritzlib\" }\n"
            "buddhafinger = { path = \"../buddhafinger\" }\n"),
    }, "widget now depends on buddhafinger")
    assert builder_src_key.src_key(root, sha_a) != builder_src_key.src_key(root, sha_b)


# --- the key reads <commit>'s tree, never the work tree -------
#
# `rz test` leaves transient build/*/ritz.toml fixtures under projects/ritz/
# while other tests run, and a gate resolves a commit's image from whatever
# checkout it is in: a key read off the work tree raced them
# (FileNotFoundError mid-scan) and could move with an untracked file.


def test_an_untracked_manifest_does_not_move_the_key(repo):
    root, sha = repo
    before = builder_src_key.src_key(root, sha)
    _write(root, "projects/ritz/build/linked/x/ritz.toml",
           "[package]\nname = \"x\"\n\n"
           "[dependencies]\nbf = { path = \"../../../../buddhafinger\" }\n")
    _write(root, "known-failures/untracked.toml", "# not committed\n")
    assert builder_src_key.src_key(root, sha) == before


def test_a_vanishing_manifest_is_not_a_crash(repo):
    """A dangling ritz.toml is what a fixture deleted mid-scan looks like."""
    root, sha = repo
    before = builder_src_key.src_key(root, sha)
    link = root / "projects/ritz/build/gone/ritz.toml"
    link.parent.mkdir(parents=True)
    link.symlink_to(root / "nowhere")
    assert builder_src_key.src_key(root, sha) == before


@pytest.mark.parametrize("out_dir", ["build", ".ritz-cache"])
def test_a_build_output_manifest_vanishing_mid_scan_is_not_read(repo, monkeypatch, out_dir):
    """stage_tree's on-disk scan, while a parallel test deletes the package it
    built under build/: the scan must never read a build output's ritz.toml,
    nor follow the path dependencies one names."""
    root, _ = repo
    stage_tree = builder_src_key.stage_tree
    temp = root / f"projects/ritz/{out_dir}/linked/pkg/ritz.toml"
    _write(root, temp.relative_to(root).as_posix(),
           "[package]\nname = \"pkg\"\n\n"
           "[dependencies]\nbf = { path = \"../../../../buddhafinger\" }\n")
    real_read_text = Path.read_text

    def read_after_the_test_cleaned_up(path, *args, **kwargs):
        temp.unlink(missing_ok=True)
        return real_read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_after_the_test_cleaned_up)
    found = stage_tree.library_packages(root)
    assert (root / "projects/widget").resolve() in found
    assert (root / "projects/buddhafinger").resolve() not in found


def test_an_older_commits_key_reads_that_commits_manifests(repo):
    root, sha_a = repo
    before = builder_src_key.src_key(root, sha_a)
    _commit(root, {
        "projects/sage/ritz.toml": (
            "[package]\nname = \"sage\"\n\n"
            "[dependencies]\nwidget = { path = \"../widget\" }\n"
            "buddhafinger = { path = \"../buddhafinger\" }\n"),
    }, "sage depends on buddhafinger")
    assert builder_src_key.src_key(root, sha_a) == before
    assert "projects/buddhafinger" not in builder_src_key.input_roots(root, sha_a)
    assert "projects/buddhafinger" in builder_src_key.input_roots(root, "HEAD")


def test_missing_path_hashes_as_zeros_not_a_crash(repo):
    root, sha_a = repo
    lines = builder_src_key.key_lines(root, sha_a)
    assert any("known-failures" in line for line in lines)
    assert all(len(line.rsplit(" ", 1)[-1]) == 40 for line in lines)


def test_staged_roots_tracks_stage_tree_py(repo, monkeypatch):
    """staged_roots() reads stage_tree's lists; it must not keep a second,
    hand-maintained copy that can drift from them (the ticket's "a test
    fails if the key's input list and what the image stages drift apart")."""
    root, _ = repo
    monkeypatch.setattr(builder_src_key.stage_tree, "PYTHON_FILES",
                         [*builder_src_key.stage_tree.PYTHON_FILES,
                          "projects/ritz/a_new_module.py"])
    assert "projects/ritz/a_new_module.py" in builder_src_key.staged_roots(root)


def test_runtime_version_script_is_a_staged_input():
    """stage_tree.py ships runtime/*.ver beside the *.ll shims: a hosted link
    passes hosted_hide.ver to the linker, so a change to it must move the
    image's src key. staged_roots() reads stage_tree's suffix set."""
    roots = set(builder_src_key.staged_roots(REPO_ROOT, "HEAD"))
    assert "projects/ritz/runtime/hosted_hide.ver" in roots
    assert "projects/ritz/runtime/ritz_start.x86_64.ll" in roots
    # The Harland linker scripts ship too, one directory down.
    assert "projects/ritz/runtime/harland/linker_pie.ld" in roots


@pytest.fixture(scope="module")
def staged_tree(tmp_path_factory) -> Path:
    """stage_tree.stage() of this checkout: what the image's /rz holds.
    The checkout need not have built ritz1, so the shipped binary is
    stood in for by a file every checkout has."""
    stage_tree = builder_src_key.stage_tree
    dest = tmp_path_factory.mktemp("stage")
    saved = stage_tree.SELFHOSTED
    stage_tree.SELFHOSTED = "projects/ritz/ritz.toml"
    try:
        stage_tree.stage(REPO_ROOT, dest)
    finally:
        stage_tree.SELFHOSTED = saved
    return dest


def _linker_scripts(manifest: Path) -> list[str]:
    """Every `[bin.NAME.linker] script` a ritz.toml names."""
    bins = tomllib.loads(manifest.read_text()).get("bin", [])
    return [b[b["name"]]["linker"]["script"] for b in bins
            if "linker" in b.get(b.get("name", ""), {})
            and "script" in b[b["name"]]["linker"]]


# A file outside its package a test reads, named the way the tests name
# one: `const NAME: StrView = "../<project>/..."`. A bare "../x" literal is
# usually a path-traversal input, not a read.
SIBLING_READ = re.compile(r'^const \w+: StrView = "(\.\./[^"]+)"', re.MULTILINE)


def test_the_image_has_every_file_a_build_or_a_matrix_test_reads(staged_tree):
    """What the image's builds and builder_matrix.py's tests open outside a
    package must be staged with it:

    - the script each freestanding bin's manifest names, which `rz build
      --all` links with: the Harland scripts under
      projects/ritz/runtime/harland/ above all;
    - a sibling file a matrix package's tests read: each is mounted alone
      beside the image's /rz/projects (stage_tree.DATA_FILES)."""
    named = 0
    for manifest in sorted((staged_tree / "projects").rglob("ritz.toml")):
        for script in _linker_scripts(manifest):
            named += 1
            assert (manifest.parent / script).resolve().is_file(), \
                f"{manifest.relative_to(staged_tree)} names {script}, which the image lacks"
    assert named > 10  # a floor: a survey that finds no script proves nothing
    for pkg in builder_matrix.MATRIX_PACKAGES:
        for src in sorted((REPO_ROOT / "projects" / pkg / "test").rglob("*.ritz")):
            for rel in SIBLING_READ.findall(src.read_text()):
                assert (staged_tree / "projects" / pkg / rel).resolve().is_file(), \
                    f"{src.relative_to(REPO_ROOT)} reads {rel}, which the image lacks"


def test_matrix_packages_are_not_inputs():
    """Every package builder_matrix.py's MATRIX_PACKAGES runs (today just
    buddhafinger) must stay out of the real repo's input list: that is the
    whole point of the key (AGAST #4903). Read from HEAD's tree, which is
    what the key reads (#5035), so transient build/*/ritz.toml fixtures
    other workers leave in this checkout cannot reach it."""
    roots = set(builder_src_key.input_roots(REPO_ROOT, "HEAD"))
    for pkg in builder_matrix.MATRIX_PACKAGES:
        assert f"projects/{pkg}" not in roots


def test_each_key_is_a_stable_short_hex_string(repo):
    """The src key and the toolchain key: 16 hex digits, the same twice."""
    root, sha = repo
    for key_of in (builder_src_key.src_key, builder_src_key.toolchain_key):
        key = key_of(root, sha)
        assert len(key) == 16
        assert all(c in "0123456789abcdef" for c in key)
        assert key == key_of(root, sha)


# --- the toolchain key is layer 1 of the split --------------
#
# :src-<key> still covers the whole staged tree (layer 2), but the compiler
# build itself is named by a narrower key: only what `make ritz1-bootstrap`
# reads.  A gate fetches toolchain-<key> when it is published and skips the
# bootstrap; a harland or docs edit must not move it, or every train pays
# for a compiler build it does not need.


def test_toolchain_key_ignores_a_harland_edit(repo):
    """harland is staged but is not an input to the compiler build."""
    root, sha_a = repo
    sha_b = _commit(root, {"projects/harland/src/kernel.ritz": "// harland v2\n"},
                     "harland only")
    assert (builder_src_key.toolchain_key(root, sha_a)
            == builder_src_key.toolchain_key(root, sha_b))
    # But harland is part of the staged tree, so layer 2 still moves.
    assert builder_src_key.src_key(root, sha_a) != builder_src_key.src_key(root, sha_b)


def test_toolchain_key_ignores_a_docs_edit(repo):
    root, sha_a = repo
    sha_b = _commit(root, {"projects/ritz/docs/NOTES.md": "# notes v2\n"},
                     "docs only")
    assert (builder_src_key.toolchain_key(root, sha_a)
            == builder_src_key.toolchain_key(root, sha_b))


@pytest.mark.parametrize("rel,content", [
    ("projects/ritz/ritzlib/io.ritz", "// ritzlib v2\n"),
    ("projects/ritz/ritz1/src/main.ritz", "// ritz1 v2\n"),
    ("projects/ritz/runtime/ritz_start.ll", "; shim v2\n"),
    ("projects/ritz/ritz0/lexer.py", "# ritz0 v2\n"),
    ("projects/ritz/cas.py", "# symbol anchor v2\n"),
    ("projects/ritz/requirements.lock", "llvmlite==2\n"),
    ("projects/ritz/Makefile", "ritz1-bootstrap:\n\t@echo v2\n"),
    ("projects/builder/Dockerfile", "FROM scratch\n# v2\n"),
])
def test_toolchain_key_moves_on_a_compiler_input(repo, rel, content):
    root, sha_a = repo
    sha_b = _commit(root, {rel: content}, f"touch {rel}")
    assert (builder_src_key.toolchain_key(root, sha_a)
            != builder_src_key.toolchain_key(root, sha_b))


def test_toolchain_key_is_restored_by_a_revert(repo):
    """Tree hashes, not commit ids: restoring the tree restores the key."""
    root, sha_a = repo
    before = builder_src_key.toolchain_key(root, sha_a)
    _commit(root, {"projects/ritz/ritz1/src/main.ritz": "// ritz1 v2\n"},
            "change ritz1")
    sha_c = _commit(root, {"projects/ritz/ritz1/src/main.ritz": "// ritz1 v1\n"},
                    "revert ritz1")
    assert builder_src_key.toolchain_key(root, sha_c) == before


def test_src_key_includes_the_toolchain_key(repo):
    """Layer 2 is built from layer 1: a builder-recipe change (a toolchain
    input that is not a staged root) moves the src key too."""
    root, sha_a = repo
    sha_b = _commit(root, {"projects/builder/Dockerfile": "FROM scratch\n# v2\n"},
                     "recipe")
    assert (builder_src_key.toolchain_key(root, sha_a)
            != builder_src_key.toolchain_key(root, sha_b))
    assert builder_src_key.src_key(root, sha_a) != builder_src_key.src_key(root, sha_b)


# --- the seed replaces ritz0 in layer 1 (B5) ------------------
#
# The bootstrap is seeded by a published compiler (`make ritz1-bootstrap
# SEED=<toolchain key>`), not ritz0.  Once it is, ritz0's tree is not read
# by the build: it is replaced in the key by the seed's own key, so editing
# ritz0 does not force a compiler rebuild.  What still builds the
# compiler -- ritz1, ritzlib, the runtime shims, the recipe -- still moves
# the key.

SEED_A = "0123456789abcdef"
SEED_B = "fedcba9876543210"


def test_seeded_key_differs_from_the_ritz0_key(repo):
    root, sha = repo
    assert (builder_src_key.toolchain_key(root, sha, seed=SEED_A)
            != builder_src_key.toolchain_key(root, sha))


def test_the_seed_key_is_the_seed_identity(repo):
    """The key names *which* seed built the compiler: two seeds, two keys."""
    root, sha = repo
    assert (builder_src_key.toolchain_key(root, sha, seed=SEED_A)
            != builder_src_key.toolchain_key(root, sha, seed=SEED_B))


def test_ritz0_is_the_unseeded_key(repo):
    """`SEED=ritz0` is the escape hatch: it must name exactly today's build."""
    root, sha = repo
    assert (builder_src_key.toolchain_key(root, sha, seed="ritz0")
            == builder_src_key.toolchain_key(root, sha))
    assert (builder_src_key.toolchain_key(root, sha, seed=None)
            == builder_src_key.toolchain_key(root, sha, seed="ritz0"))


@pytest.mark.parametrize("rel,content", [
    ("projects/ritz/ritz0/lexer.py", "# ritz0 v2\n"),
    # ritz0-only inputs: cas.py is the ritz0 symbol anchor, requirements.lock
    # pins llvmlite.  The seed compiler replaces both.
    ("projects/ritz/cas.py", "# symbol anchor v2\n"),
    ("projects/ritz/requirements.lock", "llvmlite==2\n"),
])
def test_seeded_key_ignores_ritz0_only_inputs(repo, rel, content):
    root, sha_a = repo
    sha_b = _commit(root, {rel: content}, f"touch {rel}")
    assert (builder_src_key.toolchain_key(root, sha_a, seed=SEED_A)
            == builder_src_key.toolchain_key(root, sha_b, seed=SEED_A))
    # The ritz0-seeded key still moves: the cross-check build sees the edit.
    assert (builder_src_key.toolchain_key(root, sha_a)
            != builder_src_key.toolchain_key(root, sha_b))


@pytest.mark.parametrize("rel,content", [
    ("projects/ritz/ritz1/src/main.ritz", "// ritz1 v2\n"),
    ("projects/ritz/ritzlib/io.ritz", "// ritzlib v2\n"),
    ("projects/ritz/runtime/ritz_start.ll", "; shim v2\n"),
    ("projects/ritz/ritz1/Makefile", "bootstrap:\n\t@echo v2\n"),
    ("projects/ritz/Makefile", "ritz1-bootstrap:\n\t@echo v2\n"),
    ("projects/builder/Dockerfile", "FROM scratch\n# v2\n"),
])
def test_seeded_key_moves_on_a_compiler_input(repo, rel, content):
    root, sha_a = repo
    sha_b = _commit(root, {rel: content}, f"touch {rel}")
    assert (builder_src_key.toolchain_key(root, sha_a, seed=SEED_A)
            != builder_src_key.toolchain_key(root, sha_b, seed=SEED_A))


def test_seeded_src_key_tracks_the_seeded_toolchain_key(repo):
    """Layer 2 is defined through layer 1: the seed is part of the src key,
    and a compiler input (ritzlib) still moves both."""
    root, sha_a = repo
    assert (builder_src_key.src_key(root, sha_a, seed=SEED_A)
            != builder_src_key.src_key(root, sha_a))
    sha_b = _commit(root, {"projects/ritz/ritzlib/io.ritz": "// ritzlib v2\n"},
                     "ritzlib")
    assert (builder_src_key.src_key(root, sha_a, seed=SEED_A)
            != builder_src_key.src_key(root, sha_b, seed=SEED_A))


def test_a_seed_that_is_not_a_key_is_refused(repo):
    """`auto` is resolved by the Makefile, never hashed: a key that is not a
    toolchain key is a caller bug, not an input."""
    root, sha = repo
    for bad in ("auto", "RITZ0", "../../etc/passwd", "xyz", "ABCDEF"):
        with pytest.raises(ValueError):
            builder_src_key.toolchain_key(root, sha, seed=bad)


def test_cli_takes_the_seed():
    """The gate computes the key the Makefile will build with:
    `builder_src_key.py --toolchain --seed <key>`."""
    with_seed = subprocess.run(
        [sys.executable, str(TOOLS_DIR / "builder_src_key.py"),
         "--toolchain", "--seed", SEED_A, "HEAD"],
        check=True, capture_output=True, text=True, cwd=REPO_ROOT).stdout.strip()
    assert with_seed == builder_src_key.toolchain_key(REPO_ROOT, "HEAD", seed=SEED_A)
    assert with_seed != builder_src_key.toolchain_key(REPO_ROOT, "HEAD")
