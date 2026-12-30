"""The builder image ships ritzlib and ritzunit packed (AGAST #4867).

docs/PACKAGES.md §5 "Consumers": the image's bootstrap stage packs the
staged ritzlib, then ritzunit (packed against that ritzlib), with the
image's own compiler, and leaves each packed tree at its usual path, so
every in-tree `ritz.toml` that names `../ritz/ritzlib` gets a package
without an edit. ritzunit's packed `ritz.toml` names ritzlib by version, so
each is also installed under `<stage>/packages` (the image's
RITZ_PACKAGES), as a link to the tree at its usual path: one copy, one real
path per module.

These pack a two-package stage shaped like the image's (a one-module
library with a private fn at ritzlib's path, one importing it at
ritzunit's) with ritz0, then
build a binary that reaches both: no module of either is compiled, both
archives are linked. That the image does it with ritz1, and that
buddhafinger's build and tests match a from-source build, is
projects/builder/test.sh's (it builds and runs the image).
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

RITZ = Path(__file__).resolve().parents[1]
REPO_ROOT = RITZ.parents[1]
PACK_TREE = REPO_ROOT / "projects" / "builder" / "pack_tree.py"

sys.path.insert(0, str(RITZ))
packages = importlib.import_module("packages")

needs_clang = pytest.mark.skipif(shutil.which("clang") is None, reason="clang not on PATH")


def _pack_tree():
    spec = importlib.util.spec_from_file_location("pack_tree_4867", PACK_TREE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip("\n"))


def _stage(stage: Path) -> None:
    """A stage with two packages at the image's packed paths, plus what pack
    must drop: ritzunit's demo package and examples. They are named
    `corelib` and `unitlib`, not ritzlib and ritzunit, so the real ritzlib
    on RITZ_PATH (the runtime's rllvm build reads it) never meets them;
    pack_tree takes each name from its ritz.toml."""
    _write(stage / "projects/ritz/ritzlib/ritz.toml", """
        [package]
        name = "corelib"
        version = "0.1.0"
        sources = [".", "!tests"]

        [[lib]]
        name = "corelib"
    """)
    _write(stage / "projects/ritz/ritzlib/mathx.ritz", """
        fn helper(x: i32) -> i32
            x + 1

        pub fn bump(x: i32) -> i32
            helper(x)
    """)
    _write(stage / "projects/ritzunit/ritz.toml", """
        [package]
        name = "unitlib"
        version = "0.1.0"
        sources = ["src"]

        [[lib]]
        name = "unitlib"

        [dependencies]
        corelib = { path = "../ritz/ritzlib" }
        unitlib = { path = ".", sources = ["src"] }
    """)
    _write(stage / "projects/ritzunit/src/twice.ritz", """
        import corelib.mathx

        pub fn twice_bumped(x: i32) -> i32
            bump(x) + bump(x)
    """)
    _write(stage / "projects/ritzunit/inventory/ritz.toml",
           '[package]\nname = "inventory"\nversion = "0.1.0"\n')
    _write(stage / "projects/ritzunit/examples/demo.ritz", "fn main() -> i32\n    0\n")


def _app(stage: Path) -> Path:
    app = stage / "projects/app"
    _write(app / "ritz.toml", """
        [package]
        name = "app"
        version = "0.1.0"
        sources = ["src"]

        [dependencies]
        corelib = { path = "../ritz/ritzlib" }
        unitlib = { path = "../ritzunit" }
    """)
    # 2*(3+1) + (5+1) - 14 == 0: both packages' code runs.
    _write(app / "src/main.ritz", """
        import corelib.mathx
        import unitlib.twice

        fn main() -> i32
            twice_bumped(3) + bump(5) - 14
    """)
    return app


@pytest.mark.integration
@needs_clang
def test_packed_in_place_and_a_build_links_both_archives(tmp_path, monkeypatch, capsys):
    stage = tmp_path / "stage"
    _stage(stage)
    monkeypatch.setenv("RITZ_CACHE_DIR", str(tmp_path / "cas"))
    monkeypatch.delenv("RITZ_NO_CAS", raising=False)
    # Fake producers: pack_tree stages whatever producers.tool names, and the
    # real ones are workspace packages a tools/ test may not build
    # (tools/conftest.py builds with clang, ld and as). A fake that runs fails.
    fakes = tmp_path / "fake-producers"
    fakes.mkdir()
    for tool in ("rllvm", "razm", "rld"):
        fake = fakes / tool
        fake.write_text(f"#!/bin/sh\necho 'fake {tool} ran' >&2\nexit 97\n")
        fake.chmod(0o755)
        monkeypatch.setenv(f"RITZ_{tool.upper()}", str(fake))

    packed = _pack_tree().pack_tree(stage, compiler="ritz0", driver=RITZ)

    # The producers the archives' rllvm objects came from ship beside them
    # (the image names them in RITZ_RLLVM / RITZ_RAZM, so every container
    # keys its objects by the same binaries), as plain executables; the
    # build trees that made them do not ship.
    for tool in ("rllvm", "razm", "rld"):
        binary = stage / "producers" / tool
        assert binary.is_file() and not binary.is_symlink() and os.access(binary, os.X_OK)
        assert sorted(p.name for p in binary.parent.iterdir()) == ["razm", "rld", "rllvm"]
    assert not [p for p in stage.rglob("*") if p.name in ("build", "__pycache__")
                or p.name.startswith(".ritz-cache")]

    assert [(name, version) for name, version, _ in packed] == [
        ("corelib", "0.1.0"), ("unitlib", "0.1.0")]
    # ritzlib's path also gets the Harland user archive (indium's, prism's
    # and buddhafinger's Harland ELFs); ritzunit's is hosted only (tests).
    harland = packages.archive_profile("harland-user")
    profiles = {"corelib": ["hosted", harland], "unitlib": ["hosted"]}
    for name, version, rel in packed:
        tree = stage / rel
        # The whole tree is the package and nothing else: the demo package
        # and examples under ritzunit would sit under its marker.
        info = packages.check_tree(tree)
        assert [a.profile for a in info.archives] == profiles[name]
        link = stage / "packages" / name / version
        assert link.is_symlink() and not Path(os.readlink(link)).is_absolute()
        assert link.resolve() == tree.resolve()
    assert not (stage / "projects/ritzunit/inventory").exists()
    unit = packages.read_package(stage / "projects/ritzunit")
    lib = packages.read_package(stage / "projects/ritz/ritzlib")
    assert unit.dependencies == {
        "corelib": {"version": "0.1.0", "source_sha256": lib.source_sha256}}

    # unitlib's packed ritz.toml names corelib by version: RITZ_PACKAGES.
    monkeypatch.setenv("RITZ_PACKAGES", str(stage / "packages"))
    app = _app(stage)
    config = importlib.import_module("manifest").load(app / "ritz.toml")
    bp = importlib.import_module("build_pipeline")
    resolve = importlib.import_module("resolve")
    capsys.readouterr()
    (tmp_path / "out").mkdir()
    binary = bp.compile_binary(
        "app", app / "src" / "main.ritz", tmp_path / "out",
        dependencies=resolve.package_import_namespaces(config, app),
        pkg_dir=app, source_roots=["src"])
    out = capsys.readouterr().out
    assert binary is not None, out
    for name in ("corelib", "unitlib"):
        assert f"📦 {name} 0.1.0: linking lib/hosted/lib{name}.a (prebuilt)" in out, out
    assert subprocess.run([str(binary)], timeout=30).returncode == 0


@pytest.mark.unit
def test_a_missing_package_dir_is_refused_before_anything_is_packed(tmp_path):
    stage = tmp_path / "stage"
    stage.mkdir()
    with pytest.raises(SystemExit, match="projects/ritz/ritzlib, projects/ritzunit: not staged"):
        _pack_tree().pack_tree(stage, compiler="ritz0", driver=RITZ)
