#!/usr/bin/env python3
"""The Indium release build: `make -C projects/indium release`.

`indium_build.py release` refuses a tree that is not a release (dirty, an
INDIUM_VERSION override, no indium-v* tag unless RELEASE_DEV=1), then packs
dist/indium-<ver>/: one GPT+ESP boot disk holding exactly the four boot
files, its zstd, the loose files, manifest.json and SHA256SUMS. Two packs of
one commit are byte-identical. These tests run it on a fixture repository
with stand-in boot files; the QEMU boot of a real release disk is
projects/indium/tools/test_release_boot.sh.

Each test runs its cases as table rows (case_table.py): the tools/ suite's
collected count is capped (tools_budget.toml).

Run with:
    python3 -m pytest projects/ritz/tools/test_indium_release.py -q
"""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from case_table import assert_rows  # noqa: E402

ROOT = HERE.parents[2]
INDIUM = ROOT / "projects" / "indium"
sys.path.insert(0, str(INDIUM / "tools"))
sys.path.insert(0, str(ROOT / "projects" / "harland" / "inventory"))

import esp_image  # noqa: E402
import indium_build as ib  # noqa: E402
import indium_version as iv  # noqa: E402
import mkec2disk  # noqa: E402

CMDLINE = "quiet -- mode=prism-v2"
BOOT_FILES = {"efi/boot/bootx64.efi", "harland/kernel.elf", "harland/initramfs.tar",
              "harland/cmdline"}


def git(repo: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
    return subprocess.run(["git", "-C", str(repo), *args], env=env, check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    (r / ".gitignore").write_text("dist/\n")
    (r / "f").write_text("one\n")
    git(r, "add", ".")
    git(r, "commit", "-qm", "one")
    return r


def _tar(path: Path, entries: dict[str, bytes]) -> Path:
    with tarfile.open(path, "w", format=tarfile.USTAR_FORMAT) as tar:
        for name, data in entries.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return path


def _inputs(tmp: Path, root: Path, extra: dict[str, bytes] | None = None) -> ib.ReleaseInputs:
    """Stand-in boot files, and an initramfs carrying the version's
    os-release, for the tree at `root`."""
    v = iv.compute(root, {})
    stand = tmp / "inputs"
    stand.mkdir(exist_ok=True)
    (stand / "BOOTX64.EFI").write_bytes(b"MZ" + b"e" * 3000)
    (stand / "kernel.elf").write_bytes(b"\x7fELF" + b"k" * 70000)
    (stand / "ritz1").write_bytes(b"\x7fELF ritz1")
    (stand / "plan.json").write_text(json.dumps({"packages": [], "units": [], "skipped": []}))
    entries = {"./bin/init": b"init", "./etc/os-release": iv.os_release(v).encode(),
               "./src/rz/README": b"src", "./lib/ritz_start.o": b"o"}
    entries.update(extra or {})
    _tar(stand / "initramfs.tar", entries)
    return ib.ReleaseInputs(stand / "BOOTX64.EFI", stand / "kernel.elf",
                            stand / "initramfs.tar", CMDLINE, stand / "plan.json",
                            "ritz1", stand / "ritz1", "abc123", stand / "no-seeds")


DEV = {ib.RELEASE_DEV_ENV: "1"}


@pytest.mark.integration
def test_release_check_refuses_what_is_not_a_release(repo):
    """Dirty always, an override always, untagged unless RELEASE_DEV=1."""
    sha = git(repo, "rev-parse", "HEAD")[:12]

    def check(setup, env, want):
        setup()
        try:
            got = ib.release_version(repo, env).version
        except ib.ReleaseError as e:
            got = f"refused: {e}"
        assert re.search(want, got), f"{got!r} !~ {want!r}"

    def nothing():
        pass

    def tag():
        git(repo, "tag", "-f", "indium-v1.2.0")

    def dirty():
        (repo / "f").write_text("edited\n")

    assert_rows(check, [
        ("untagged", (nothing, {}, r"refused: HEAD has no indium-v\* tag \(indium-vX\.Y\.Z")),
        ("untagged-dev", (nothing, DEV, rf"^1\.0\.0-dev\+{sha}$")),
        ("override", (nothing, {**DEV, "INDIUM_VERSION": "9.9.9"}, r"refused: INDIUM_VERSION")),
        ("tagged", (tag, {}, r"^1\.2\.0$")),
        ("dirty-tagged", (dirty, {}, r"refused: the tree is dirty")),
        ("dirty-dev", (nothing, DEV, r"refused: the tree is dirty")),
    ])


@pytest.mark.integration
def test_release_dev_pack_twice_gives_the_same_sha256sums(repo, tmp_path):
    """Two packs of one commit into clean dists: identical files, and
    exactly release_artifacts in the dist."""
    inputs = _inputs(tmp_path, repo)
    a = ib.pack_release(repo, tmp_path / "a", inputs, DEV)
    b = ib.pack_release(repo, tmp_path / "b", inputs, DEV)
    version = iv.compute(repo, {}).version
    assert a.name == b.name == f"indium-{version}"
    assert sorted(p.name for p in a.iterdir()) == sorted(ib.release_artifacts(version))
    assert (a / "SHA256SUMS").read_text() == (b / "SHA256SUMS").read_text()
    for name in ib.release_artifacts(version):
        assert (a / name).read_bytes() == (b / name).read_bytes(), name
    sums = dict(reversed(line.split("  ")) for line in (a / "SHA256SUMS").read_text().splitlines())
    assert list(sums) == list(ib.release_artifacts(version)[:-1])
    assert all(sums[n] == ib.sha256_file(a / n) for n in sums)


@pytest.mark.integration
def test_release_disk_holds_exactly_the_four_boot_files(repo, tmp_path):
    """The ESP: loader, kernel, initramfs, the default command line, and
    nothing else; the loose files are the same bytes; the zstd unpacks to
    the image."""
    inputs = _inputs(tmp_path, repo)
    out = ib.pack_release(repo, tmp_path / "dist", inputs, DEV)
    img = out / ib.release_artifacts(iv.compute(repo, {}).version)[0]
    files = {k.lower(): v for k, v in esp_image.read_files(img).items()}
    assert set(files) == BOOT_FILES
    assert files["harland/cmdline"] == (CMDLINE + "\n").encode()
    assert files["efi/boot/bootx64.efi"] == (out / "BOOTX64.EFI").read_bytes() == \
        inputs.efi.read_bytes()
    assert files["harland/kernel.elf"] == (out / "kernel.elf").read_bytes()
    assert files["harland/initramfs.tar"] == (out / "initramfs.tar").read_bytes()
    unz = subprocess.run(["zstd", "-dc", str(img) + ".zst"], capture_output=True, check=True)
    assert unz.stdout == img.read_bytes()


def test_release_disk_ids_follow_the_version(tmp_path):
    """GUIDs and the FAT volume id come from the version: the same version
    packs the same ids, another version other ids."""
    efi, kernel, tar = (tmp_path / n for n in ("e", "k", "t"))
    for f in (efi, kernel, tar):
        f.write_bytes(b"x")

    def ids(version, name):
        out = tmp_path / name
        mkec2disk.build_release(out, efi, kernel, tar, CMDLINE, version)
        got = esp_image.read_ids(out)
        return (got.disk_guid, got.part_guid, got.volume_id)

    one, again, two = ids("1.0.0", "a"), ids("1.0.0", "b"), ids("1.0.1", "c")
    assert one == again
    assert all(x != y for x, y in zip(one, two))
    assert one[0] != esp_image.DISK_GUID


@pytest.mark.integration
def test_release_pack_refuses_a_bad_initramfs(repo, tmp_path):
    """The test layer, the development signing chain, another version's
    os-release, a layer over budget: each refused, and no dist left
    behind."""

    def check(extra, budgets, want):
        inputs = _inputs(tmp_path, repo, extra)
        dist = tmp_path / "dist"
        saved = dict(ib.LAYER_BUDGETS)
        ib.LAYER_BUDGETS.update(budgets)
        try:
            with pytest.raises(ib.ReleaseError, match=want):
                ib.pack_release(repo, dist, inputs, DEV)
        finally:
            ib.LAYER_BUDGETS.clear()
            ib.LAYER_BUDGETS.update(saved)
        assert not dist.exists() or not any(dist.iterdir()), list(dist.iterdir())

    other = iv.os_release(iv.Version("0.1.0", "0.1.0", "000000000000")).encode()
    assert_rows(check, [
        ("test-layer", ({"./test/hello": b"t"}, {}, r"test layer")),
        ("test-dir", ({"./test/": b""}, {}, r"test layer")),
        ("dev-root", ({"./etc/keys/dev/root.pub": b"r"}, {}, r"development signing chain")),
        ("dev-signer", ({"./etc/keys/dev-signer/release.key": b"k"}, {},
                        r"development signing chain")),
        ("os-release", ({"./etc/os-release": other}, {}, r"os-release is not version")),
        ("budget", ({}, {"src": 512}, r"layer src: 1024 bytes, budget 512")),
    ])


@pytest.mark.integration
def test_release_manifest_schema(repo, tmp_path):
    """manifest.json: the version and commit, the compiler and toolchain,
    every file's sha256 and size, each layer, the budgets and the plan."""
    git(repo, "tag", "indium-v1.0.0")
    commit = git(repo, "rev-parse", "HEAD")
    inputs = _inputs(tmp_path, repo)
    seeds = tmp_path / "seeds"
    seeds.write_text(f"default auto\nrelease ritz1-v1 abc123 {'0' * 64} {commit}\n")
    inputs = ib.ReleaseInputs(**{**inputs.__dict__, "seeds": seeds})
    out = ib.pack_release(repo, tmp_path / "dist", inputs, {})
    m = json.loads((out / "manifest.json").read_text())
    assert out.name == "indium-1.0.0"
    assert set(m) == {"schema", "version", "version_id", "build_id", "commit", "arch",
                      "compiler", "toolchain_key", "ritz1_release", "cmdline", "files",
                      "layers", "budgets", "plan"}
    assert (m["schema"], m["version"], m["version_id"]) == (1, "1.0.0", "1.0.0")
    assert (m["commit"], m["build_id"], m["arch"]) == (commit, commit[:12], "x86_64")
    assert m["compiler"] == {"name": "ritz1", "sha256": ib.sha256_file(inputs.compiler_bin)}
    assert (m["toolchain_key"], m["ritz1_release"]) == ("abc123", "ritz1-v1")
    assert m["cmdline"] == CMDLINE
    assert [f["name"] for f in m["files"]] == list(ib.release_artifacts("1.0.0")[:5])
    for f in m["files"]:
        assert set(f) == {"name", "sha256", "size"}
        assert (f["sha256"], f["size"]) == (ib.sha256_file(out / f["name"]),
                                            (out / f["name"]).stat().st_size)
    assert set(m["layers"]) == {"base", "bin", "devbox", "src"}
    assert sum(layer["bytes"] for layer in m["layers"].values()) == \
        4 * 2 * tarfile.BLOCKSIZE
    assert all(set(layer) == {"entries", "bytes", "sha256"} for layer in m["layers"].values())
    assert m["budgets"] == {"layers": ib.LAYER_BUDGETS, "image": ib.IMAGE_BUDGET}
    assert m["plan"] == json.loads(inputs.plan.read_text())


@pytest.mark.integration
def test_mkinitramfs_packs_test_only_with_the_test_layer(tmp_path):
    """No --test-dir, no /test entry at all: the shipped image's layers are
    base, bin and what the caller adds; with it, /test and its fixtures."""
    sys.path.insert(0, str(ROOT / "projects" / "harland" / "tools"))
    import mkinitramfs

    bins, tests = tmp_path / "bin", tmp_path / "test"
    for d, name in ((bins, "init"), (tests, "hello")):
        d.mkdir()
        (d / f"{name}.elf").write_bytes(b"\x7fELF")
    v = iv.Version("1.0.0", "1.0.0", "0123456789ab")

    def check(test_dir, want):
        out = tmp_path / "out.tar"
        mkinitramfs.create_initramfs(bins, out, test_dir=test_dir, version=v)
        with tarfile.open(out) as tar:
            got = sorted(m.name for m in tar if ib.layer_of(m.name) == "test")
        assert got == want

    assert_rows(check, [
        ("shipped", (None, [])),
        ("test", (tests, ["./test", "./test/hello"])),
    ])


def test_release_budgets_are_the_documented_ones():
    """docs/IMAGE_SIZE.md's Budgets table is LAYER_BUDGETS and IMAGE_BUDGET."""
    text = (INDIUM / "docs" / "IMAGE_SIZE.md").read_text()
    section = text.split("\n## Budgets\n", 1)[1].split("\n## ", 1)[0]
    rows = dict(re.findall(r"^\| `(\w+)` \| ([\d,]+) \|", section, re.M))
    want = {**ib.LAYER_BUDGETS, "image": ib.IMAGE_BUDGET}
    assert {k: int(v.replace(",", "")) for k, v in rows.items()} == want


def _recipe(text: str, target: str) -> str:
    m = re.search(rf"^{re.escape(target)}:.*\n((?:\t.*\n)+)", text, re.M)
    assert m, f"no recipe for {target}"
    return m.group(1)


def test_release_make_wiring():
    """`make release` checks the tree before building, builds the shipped
    tar (no test layer, no steven account) with ritz1, and packs it; the EC2
    disk packs the same tar; dist/ is ignored."""
    text = (INDIUM / "Makefile").read_text()
    release = _recipe(text, "release")
    assert release.index("$(RELEASE) check") < release.index("$(MAKE)")
    assert "COMPILER=ritz1" in release and "STEVEN_PACK_ACCOUNT=0" in release
    assert "$(RELEASE) pack" in release and "--cmdline '$(CMDLINE_release)'" in release
    assert "CMDLINE_release ?= quiet -- mode=prism-v2" in text
    pack = text.split("\ndefine PACK_IMAGE\n", 1)[1].split("\nendef\n", 1)[0]
    assert "$(DEVBOX_INITRAMFS)" in pack and "--test-dir" not in pack
    assert _recipe(text, "$(RELEASE_TAR)") == "\t$(call PACK_IMAGE,)\n"
    # The test tar adds the test layer and the image viewer gate's fixture
    # pictures; the shipped tar carries neither.
    # The developer image also ships the development signing chain.
    assert _recipe(text, "$(INDIUM_TAR)") == (
        "\t$(call PACK_IMAGE,--test-dir $(INITRAMFS_TEST) $(IMGVIEW_GATE_FILES) "
        "--dev-keys $(DEV_KEYS_DIR) $(SSH_SEED_FILES))\n"
    )
    assert "DEV_KEYS" not in pack
    assert "IMGVIEW_GATE" not in pack
    assert "IMGVIEW_GATE" not in text.split("\n$(RELEASE_TAR):", 1)[1].split("\n\n", 1)[0]
    assert "$(RELEASE_TAR)" in _recipe(text, "$(EC2_DISK)")
    assert "EC2_INITRAMFS" not in text
    assert "dist/" in (ROOT / ".gitignore").read_text().splitlines()


def _loader(root: Path, limit: str) -> Path:
    """A workspace holding only the loader source that sets the file limit."""
    src = root / ib.LOADER_SRC
    src.parent.mkdir(parents=True)
    src.write_text(f"const KERNEL_HEADER_MAX: u64 = 4096\nconst BOOT_FILE_MAX: u64 = {limit}\n")
    return root


def test_image_size_prints_each_layer_and_the_headroom(tmp_path, capsys):
    """`indium_build.py size` accounts for every byte of the tar by layer,
    the largest first, and says how far the loader's limit is."""
    mib = 1024 * 1024
    tar = _tar(tmp_path / "image.tar", {"./bin/init": bytes(3 * mib), "./test/hello": bytes(mib),
                                        "./src/rz/README": bytes(2 * mib)})
    root = _loader(tmp_path / "ws", "0x1000000")
    assert ib.cmd_size(root, [str(tar)]) == 0
    out = capsys.readouterr().out
    assert re.search(r"image\.tar: 6\.0 MiB \(bin 3\.0, src 2\.0, test 1\.0\)", out), out
    assert f"headroom {16 * mib - tar.stat().st_size} bytes (10.0 MiB)" in out, out
    assert "16.0 MiB" in out, out


def test_image_size_refuses_an_image_the_loader_would_not_read(tmp_path, capsys):
    """The loader reads a file of exactly BOOT_FILE_MAX bytes and none over."""
    tar = _tar(tmp_path / "image.tar", {"./bin/init": b"init"})
    size = tar.stat().st_size

    def check(limit, rc, err):
        root = _loader(tmp_path / f"ws{limit}", hex(limit))
        assert ib.cmd_size(root, [str(tar)]) == rc
        assert err in capsys.readouterr().err

    assert_rows(check, [
        ("at the limit", (size, 0, "")),
        ("over it", (size - 1, 1, "1 bytes over")),
    ])


def test_image_size_reads_the_limit_from_the_loader():
    assert ib.loader_file_limit(ROOT) > 0


def test_every_packed_image_is_measured_before_it_replaces_the_last():
    text = (INDIUM / "Makefile").read_text()
    pack = text.split("\ndefine PACK_IMAGE\n", 1)[1].split("\nendef\n", 1)[0]
    size = "python3 ./tools/indium_build.py size $@.new"
    assert pack.index("--output $@.new") < pack.index(size) < pack.index("mv ")
