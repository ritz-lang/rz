"""toolchain_tarball.py: the content-addressed builder toolchain (AGAST #5071).

A room gate has no Docker, so the toolchain bytes it builds with come from
a tarball exported out of the builder image.  The two rules the ticket
names, and their tests:

- `test_tarball_whose_sha256_does_not_match_its_key_is_refused`: a tarball
  whose bytes do not hash to the sha256 its key's descriptor records never
  reaches a build, and leaves no cache entry;
- `test_unpacking_the_same_key_twice_is_a_no_op`: a second demand for the
  same key and sha256 returns the first extraction untouched.

Mutation checks: break `verify` and the refusal test goes red; make
`unpack` extract unconditionally and the no-op test (mtime, `created`) goes
red; make `pack` write uid/mtime and the determinism test goes red.

Cost (AGAST #5071 train gate): the image trees and the packed artifact are
module-scoped.  Tests that only read them share the one pack; a test that
corrupts or removes the tarball copies it first (`_copy`).  Packing is the
only work here that costs CPU, so one pack per module instead of one per
test keeps `tools/ unit tests`' CPU-s budget clear of this file.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tarfile
from pathlib import Path

import pytest

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
import toolchain_tarball as tt  # noqa: E402

pytestmark = pytest.mark.unit

KEY = "0123456789abcdef"


def _trees(tmp_path: Path) -> tuple[Path, Path]:
    """A stand-in for the image's /rz and /toolchain."""
    rz = tmp_path / "src" / "rz"
    toolchain = tmp_path / "src" / "toolchain"
    (rz / "projects" / "ritz" / "ritz1" / "build").mkdir(parents=True)
    (rz / "rz").write_text("#!/usr/bin/env python3\n")
    (rz / "projects" / "ritz" / "ritz1" / "build" / "ritz1_selfhosted").write_text(
        "#!/bin/sh\nexit 0\n")
    (rz / "projects" / "ritz" / "ritz1" / "build" / "ritz1_selfhosted").chmod(0o755)
    (rz / "link").symlink_to("rz")
    (toolchain / "usr" / "lib" / "llvm-21" / "bin").mkdir(parents=True)
    (toolchain / "usr" / "lib" / "llvm-21" / "bin" / "clang").write_text("#!/bin/sh\n")
    (toolchain / "usr" / "lib" / "llvm-21" / "bin" / "clang").chmod(0o755)
    (toolchain / "usr" / "lib" / "x86_64-linux-gnu").mkdir(parents=True)
    (toolchain / "usr" / "lib" / "x86_64-linux-gnu" / "libLLVM.so").write_bytes(b"L")
    return rz, toolchain


def _pack(tmp_path: Path, key: str = KEY) -> tt.Artifact:
    rz, toolchain = _trees(tmp_path)
    return tt.pack(rz, toolchain, tmp_path / "out", key)


@pytest.fixture(scope="module")
def trees(tmp_path_factory) -> tuple[Path, Path]:
    """The two image trees, built once for the module."""
    return _trees(tmp_path_factory.mktemp("trees"))


@pytest.fixture(scope="module")
def artifact(trees: tuple[Path, Path]) -> tt.Artifact:
    """One packed tarball + descriptor, shared by every read-only test."""
    rz, toolchain = trees
    return tt.pack(rz, toolchain, rz.parent.parent / "out", KEY)


def _copy(artifact: tt.Artifact, dest: Path) -> tt.Artifact:
    """The shared artifact's two files, copied so a test may alter them."""
    dest.mkdir(parents=True, exist_ok=True)
    tarball = dest / artifact.tarball.name
    descriptor = dest / artifact.descriptor.name
    shutil.copy2(artifact.tarball, tarball)
    shutil.copy2(artifact.descriptor, descriptor)
    return tt.Artifact(artifact.key, artifact.sha256, tarball, descriptor)


def test_pack_is_deterministic(tmp_path: Path) -> None:
    """The same two trees pack to the same sha256, twice."""
    first = _pack(tmp_path / "one")
    second = _pack(tmp_path / "two")
    assert first.sha256 == second.sha256
    assert first.tarball.read_bytes() == second.tarball.read_bytes()


def test_pack_round_trips_the_image_layout(tmp_path: Path,
                                           artifact: tt.Artifact) -> None:
    assert artifact.tarball.name == f"toolchain-{KEY}.tar.gz"
    body = json.loads(artifact.descriptor.read_text())
    assert body == {"layout": 1, "key": KEY, "sha256": artifact.sha256,
                    "tarball": f"toolchain-{KEY}.tar.gz"}

    result = tt.unpack(artifact.tarball, KEY, artifact.sha256, tmp_path / "cache")
    assert result.created
    assert (result.root / "rz" / "rz").is_file()
    assert (result.root / "rz" / "link").is_symlink()
    assert (result.root / "toolchain" / "usr" / "lib" / "llvm-21" / "bin" / "clang").is_file()
    # The compiler keeps its executable bit; a build must be able to run it.
    assert (result.root / "rz" / "projects" / "ritz" / "ritz1" / "build"
            / "ritz1_selfhosted").stat().st_mode & 0o111


def test_tarball_whose_sha256_does_not_match_its_key_is_refused(
        tmp_path: Path, artifact: tt.Artifact) -> None:
    """A corrupted tarball never reaches the cache, and never a build."""
    local = _copy(artifact, tmp_path / "artifact")
    local.tarball.write_bytes(local.tarball.read_bytes() + b"corruption")
    cache = tmp_path / "cache"

    with pytest.raises(tt.ToolchainError, match="sha256"):
        tt.unpack(local.tarball, local.key, local.sha256, cache)
    assert not (cache / local.key).exists()
    assert not (cache / ".downloads").exists()


def test_unpacking_the_same_key_twice_is_a_no_op(tmp_path: Path,
                                                 artifact: tt.Artifact) -> None:
    """The second demand returns the first tree untouched."""
    local = _copy(artifact, tmp_path / "artifact")
    cache = tmp_path / "cache"
    first = tt.unpack(local.tarball, KEY, local.sha256, cache)
    marker = first.root / tt.COMPLETE
    stamp = marker.stat().st_mtime_ns
    deep = first.root / "rz" / "projects" / "ritz" / "ritz1" / "build" / "ritz1_selfhosted"
    deep_stamp = deep.stat().st_mtime_ns

    # Even with the source tarball gone, the cache answers: no re-verify and
    # no re-extract is needed to reuse an extraction already made.
    local.tarball.unlink()
    second = tt.unpack(local.tarball, KEY, local.sha256, cache)
    assert not second.created
    assert second.root == first.root
    assert second.sha256 == local.sha256
    assert marker.stat().st_mtime_ns == stamp
    assert deep.stat().st_mtime_ns == deep_stamp


def test_cached_key_at_a_different_sha256_is_refused(tmp_path: Path,
                                                     artifact: tt.Artifact) -> None:
    """A key names one artifact: a different sha256 for it is not reused."""
    cache = tmp_path / "cache"
    tt.unpack(artifact.tarball, KEY, artifact.sha256, cache)
    with pytest.raises(tt.ToolchainError, match="sha256"):
        tt.unpack(artifact.tarball, KEY, "0" * 64, cache)


def test_descriptor_for_another_key_is_refused(tmp_path: Path,
                                               artifact: tt.Artifact) -> None:
    """A descriptor names one key; asking for another with it is a refusal."""
    cache = tmp_path / "cache"
    rc = tt.main(["unpack", str(artifact.tarball),
                  "--descriptor", str(artifact.descriptor),
                  "--key", "deadbeef", "--cache", str(cache)])
    assert rc == 1
    assert not (cache / "deadbeef").exists()
    # The descriptor's own key is fine, so only the bad request failed.
    assert tt.unpack_descriptor(artifact.descriptor, artifact.tarball,
                                cache).created


def test_member_outside_the_layout_is_refused(tmp_path: Path) -> None:
    """A tarball that would write outside rz/ and toolchain/ is refused."""
    evil = tmp_path / "evil.tar.gz"
    with tarfile.open(evil, "w:gz") as tar:
        info = tarfile.TarInfo("../escape")
        info.size = 0
        tar.addfile(info)
        info = tarfile.TarInfo("rz/file")
        info.size = 0
        tar.addfile(info)
    with pytest.raises(tt.ToolchainError, match="escapes|not under"):
        tt.unpack(evil, KEY, tt.file_sha256(evil), tmp_path / "cache")
    assert not (tmp_path / "escape").exists()


def test_pack_refuses_a_key_that_is_not_hex(tmp_path: Path,
                                            trees: tuple[Path, Path]) -> None:
    rz, toolchain = trees
    with pytest.raises(tt.ToolchainError, match="lowercase hex"):
        tt.pack(rz, toolchain, tmp_path / "out", "../../etc")


def test_absolute_link_inside_the_tree_is_packed_relative(tmp_path: Path) -> None:
    """A host that resolves clang through /usr/local/bin leaves an absolute
    link; the artifact must name its own copy, not the unpacking host's."""
    toolchain = tmp_path / "toolchain"
    (toolchain / "usr" / "lib" / "llvm-21" / "bin").mkdir(parents=True)
    (toolchain / "usr" / "lib" / "llvm-21" / "bin" / "clang").write_text("x")
    (toolchain / "usr" / "local" / "bin").mkdir(parents=True)
    (toolchain / "usr" / "local" / "bin" / "clang").symlink_to(
        "/usr/lib/llvm-21/bin/clang")
    rz = tmp_path / "rz"
    rz.mkdir()

    artifact = tt.pack(rz, toolchain, tmp_path / "out", KEY)
    result = tt.unpack(artifact.tarball, KEY, artifact.sha256, tmp_path / "cache")
    link = result.root / "toolchain" / "usr" / "local" / "bin" / "clang"
    assert link.is_symlink()
    assert os.readlink(link) == "../../lib/llvm-21/bin/clang"
    assert link.resolve().is_file()


def test_absolute_link_outside_the_tree_is_refused(tmp_path: Path) -> None:
    """An absolute link the artifact cannot carry is refused when packing."""
    toolchain = tmp_path / "toolchain"
    (toolchain / "usr" / "bin").mkdir(parents=True)
    (toolchain / "usr" / "bin" / "escape").symlink_to("/etc/passwd")
    rz = tmp_path / "rz"
    rz.mkdir()
    with pytest.raises(tt.ToolchainError, match="not inside"):
        tt.pack(rz, toolchain, tmp_path / "out", KEY)


def test_missing_top_level_tree_is_refused(tmp_path: Path,
                                           trees: tuple[Path, Path]) -> None:
    only_rz = tmp_path / "only-rz.tar.gz"
    rz, _ = trees
    with tarfile.open(only_rz, "w:gz") as tar:
        tar.add(rz, arcname="rz")
    with pytest.raises(tt.ToolchainError, match="no toolchain"):
        tt.unpack(only_rz, KEY, tt.file_sha256(only_rz), tmp_path / "cache")


@pytest.mark.integration
def test_export_from_a_fake_image(tmp_path: Path,
                                  trees: tuple[Path, Path]) -> None:
    """`export` copies /rz and /toolchain out of an image and packs them.

    A fake `docker` stands in for the daemon: `create` prints an id, `cp`
    copies a fixture tree, `rm` is a no-op.  The point is that the export
    asks for exactly the image's /rz and /toolchain and names the artifact
    by the key it was given, on hosts that have no Docker at all.
    """
    rz, toolchain = trees
    image_root = tmp_path / "image"
    image_root.mkdir()
    (image_root / "rz").symlink_to(rz)
    (image_root / "toolchain").symlink_to(toolchain)

    fake = tmp_path / "bin" / "docker"
    fake.parent.mkdir()
    fake.write_text(
        "#!/bin/bash\nset -eu\n"
        f'root="{image_root}"\n'
        'case "$1" in\n'
        "  create) echo fake-container ;;\n"
        "  cp)\n"
        '    src=${2#fake-container:}; dest=$3\n'
        '    cp -aL "$root$src" "$dest" ;;\n'
        "  rm) exit 0 ;;\n"
        '  *) echo "fake docker: unknown $*" >&2; exit 2 ;;\n'
        "esac\n")
    fake.chmod(0o755)

    artifact = tt.export_image("rz-builder:test", tmp_path / "exported",
                               key=KEY, docker=str(fake))
    assert artifact.key == KEY
    assert artifact.tarball.is_file()
    assert json.loads(artifact.descriptor.read_text())["sha256"] == artifact.sha256
    # An image that exists passed its bootstrap stage's fixed-point check;
    # the result rides with the key so a fetching gate need not re-run it.
    assert tt.read_descriptor(artifact.descriptor)["fixed_point"] is True
    result = tt.unpack(artifact.tarball, KEY, artifact.sha256,
                       tmp_path / "cache")
    assert (result.root / "rz" / "rz").is_file()
    assert (result.root / "toolchain" / "usr" / "lib" / "llvm-21" / "bin"
            / "clang").is_file()


def test_pack_records_the_fixed_point_only_when_asked(
        tmp_path: Path, trees: tuple[Path, Path]) -> None:
    rz, toolchain = trees
    plain = tt.pack(rz, toolchain, tmp_path / "plain", KEY)
    assert "fixed_point" not in tt.read_descriptor(plain.descriptor)
    checked = tt.pack(rz, toolchain, tmp_path / "checked", KEY, fixed_point=True)
    assert tt.read_descriptor(checked.descriptor)["fixed_point"] is True


@pytest.mark.integration
def test_export_build_takes_the_compiler_build_tree(tmp_path: Path) -> None:
    """`export-build` ships the bootstrap image's whole ritz1/build tree (both
    compilers and intermediates), so seeding it makes `make ritz1-bootstrap`
    a no-op; the runtime image's single binary would not (AGAST #5072)."""
    image = tmp_path / "image"
    build = image / "src" / "projects" / "ritz" / "ritz1" / "build"
    build.mkdir(parents=True)
    for name in ("ritz1_bootstrap", "ritz1_selfhosted"):
        binary = build / name
        binary.write_text("#!/bin/sh\n")
        binary.chmod(0o755)
    (build / "main.o").write_bytes(b"OBJ")
    (build / "main.d").write_text("build/main.ll: src/main.ritz\n")
    (image / "toolchain" / "usr" / "bin").mkdir(parents=True)
    (image / "toolchain" / "usr" / "bin" / "clang").write_text("#!/bin/sh\n")

    fake = tmp_path / "bin" / "docker"
    fake.parent.mkdir()
    fake.write_text(
        "#!/bin/bash\nset -eu\n"
        f'root="{image}"\n'
        'case "$1" in\n'
        "  create) echo fake-container ;;\n"
        "  cp)\n"
        '    src=${2#fake-container:}; dest=$3\n'
        '    cp -aL "$root$src" "$dest" ;;\n'
        "  rm) exit 0 ;;\n"
        '  *) echo "fake docker: unknown $*" >&2; exit 2 ;;\n'
        "esac\n")
    fake.chmod(0o755)

    artifact = tt.export_build("rz-builder-bootstrap:test",
                               tmp_path / "out", key=KEY, docker=str(fake))
    result = tt.unpack(artifact.tarball, KEY, artifact.sha256, tmp_path / "cache")
    shipped = result.root / "rz" / "projects" / "ritz" / "ritz1" / "build"
    assert (shipped / "main.o").is_file()
    assert (shipped / "main.d").is_file()
    assert (shipped / "ritz1_bootstrap").stat().st_mode & 0o111
    assert (shipped / "ritz1_selfhosted").stat().st_mode & 0o111
    assert (result.root / "toolchain" / "usr" / "bin" / "clang").is_file()
    assert tt.read_descriptor(artifact.descriptor)["fixed_point"] is True
