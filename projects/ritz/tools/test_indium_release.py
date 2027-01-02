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
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import shellcheck_tool  # noqa: E402
from case_table import assert_rows  # noqa: E402

ROOT = HERE.parents[2]
INDIUM = ROOT / "projects" / "indium"
sys.path.insert(0, str(INDIUM / "tools"))
sys.path.insert(0, str(ROOT / "projects" / "harland" / "inventory"))

import esp_image  # noqa: E402
import indium_build as ib  # noqa: E402
import indium_version as iv  # noqa: E402
import mkec2disk  # noqa: E402

BUILDER = INDIUM / "dist" / "indium-builder"
CMDLINE = "quiet first-boot -- mode=prism-v2"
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


def _inputs(tmp: Path, root: Path, extra: dict[str, bytes] | None = None,
            image: str = "release") -> ib.ReleaseInputs:
    """Stand-in boot files, and an initramfs carrying the version's
    os-release, for the tree at `root`."""
    v = iv.compute(root, {})
    stand = tmp / "inputs"
    stand.mkdir(exist_ok=True)
    (stand / "BOOTX64.EFI").write_bytes(b"MZ" + b"e" * 3000)
    (stand / "kernel.elf").write_bytes(b"\x7fELF" + b"k" * 70000)
    (stand / "ritz1").write_bytes(b"\x7fELF ritz1")
    (stand / "plan.json").write_text(json.dumps({"packages": [], "units": [], "skipped": []}))
    (stand / "indium-run").write_text("#!/bin/sh\necho launcher\n")
    (stand / "INSTALL.md").write_text("# Installing Indium\n")
    entries = {"./bin/init": b"init", "./etc/os-release": iv.os_release(v).encode(),
               "./src/rz/README": b"src", "./lib/ritz_start.o": b"o"}
    entries.update(extra or {})
    _tar(stand / "initramfs.tar", entries)
    return ib.ReleaseInputs(stand / "BOOTX64.EFI", stand / "kernel.elf",
                            stand / "initramfs.tar", CMDLINE, stand / "plan.json",
                            "ritz1", stand / "ritz1", "abc123", stand / "no-seeds",
                            stand / "indium-run", stand / "INSTALL.md", image,
                            BUILDER if image == "builder" else None)


DEV = {ib.RELEASE_DEV_ENV: "1"}


@pytest.mark.integration
def test_release_check_refuses_what_is_not_a_release(repo):
    """Dirty always, an override always, untagged unless RELEASE_DEV=1."""
    sha = git(repo, "rev-parse", "HEAD")[:12]

    def check(setup, env, want, image="release"):
        setup()
        try:
            got = ib.release_version(repo, env, image).version
        except ib.ReleaseError as e:
            got = f"refused: {e}"
        assert re.search(want, got), f"{got!r} !~ {want!r}"

    def nothing():
        pass

    def tag(name="indium-v1.2.0"):
        for old in git(repo, "tag", "--list").split():
            git(repo, "tag", "-d", old)
        git(repo, "tag", name)

    def gold():
        tag("indium-v1.2.0-builder.3")

    def dirty():
        (repo / "f").write_text("edited\n")

    assert_rows(check, [
        ("untagged", (nothing, {}, r"refused: HEAD has no indium-v\* tag \(indium-vX\.Y\.Z")),
        ("untagged-dev", (nothing, DEV, rf"^1\.0\.0-dev\+{sha}$")),
        ("override", (nothing, {**DEV, "INDIUM_VERSION": "9.9.9"}, r"refused: INDIUM_VERSION")),
        ("builder-untagged-dev", (nothing, DEV, rf"^1\.0\.0-dev\+{sha}$", "builder")),
        ("builder-tagged", (gold, {}, r"^1\.2\.0-builder\.3$", "builder")),
        ("release-on-a-builder-tag", (gold, DEV, r"refused: 1\.2\.0-builder\.3 names a builder")),
        ("builder-on-a-release-tag", (tag, DEV, r"refused: 1\.2\.0 names a release", "builder")),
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
    # The launcher and its instructions ship as they are, and the launcher runs.
    for name, src in (("indium-run", inputs.launcher), ("INSTALL.md", inputs.install)):
        assert (a / name).read_bytes() == src.read_bytes(), name
    assert os.access(a / "indium-run", os.X_OK)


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
    os-release: each refused, and no dist left behind."""

    def check(extra, want):
        inputs = _inputs(tmp_path, repo, extra)
        dist = tmp_path / "dist"
        with pytest.raises(ib.ReleaseError, match=want):
            ib.pack_release(repo, dist, inputs, DEV)
        assert not dist.exists() or not any(dist.iterdir()), list(dist.iterdir())

    other = iv.os_release(iv.Version("0.1.0", "0.1.0", "000000000000")).encode()
    assert_rows(check, [
        ("test-layer", ({"./test/hello": b"t"}, r"test layer")),
        ("test-dir", ({"./test/": b""}, r"test layer")),
        ("dev-root", ({"./etc/keys/dev/root.pub": b"r"}, r"development signing chain")),
        ("dev-signer", ({"./etc/keys/dev-signer/release.key": b"k"},
                        r"development signing chain")),
        ("account", ({"./etc/authd/accounts": b"a"}, r"account store")),
        ("skel", ({"./etc/skel/harland/.steven/account.env": b"t"}, r"home's starter files")),
        ("os-release", ({"./etc/os-release": other}, r"os-release is not version")),
    ])


@pytest.mark.integration
def test_release_manifest_schema(repo, tmp_path):
    """manifest.json: the version and commit, the compiler and toolchain,
    every file's sha256 and size, each layer and the plan."""
    git(repo, "tag", "indium-v1.0.0")
    commit = git(repo, "rev-parse", "HEAD")
    inputs = _inputs(tmp_path, repo)
    seeds = tmp_path / "seeds"
    seeds.write_text(f"default auto\nrelease ritz1-v1 abc123 {'0' * 64} {commit}\n")
    inputs = ib.ReleaseInputs(**{**inputs.__dict__, "seeds": seeds})
    out = ib.pack_release(repo, tmp_path / "dist", inputs, {})
    m = json.loads((out / "manifest.json").read_text())
    assert out.name == "indium-1.0.0"
    assert set(m) == {"schema", "version", "version_id", "build_id", "build_time", "commit", "arch",
                      "compiler", "toolchain_key", "ritz1_release", "cmdline", "files",
                      "image", "layers", "plan"}
    assert m["image"] == "release"
    assert (m["schema"], m["version"], m["version_id"]) == (1, "1.0.0", "1.0.0")
    assert (m["commit"], m["build_id"], m["arch"]) == (commit, commit[:12], "x86_64")
    assert m["compiler"] == {"name": "ritz1", "sha256": ib.sha256_file(inputs.compiler_bin)}
    assert (m["toolchain_key"], m["ritz1_release"]) == ("abc123", "ritz1-v1")
    # A tag on the commit names the pair before its registry line can.
    for tag in ("ritz1-v2", "ritz1-v10", "ritz1-v11"):
        git(repo, "tag", tag)
    out = ib.pack_release(repo, tmp_path / "dist", inputs, {})
    assert json.loads((out / "manifest.json").read_text())["ritz1_release"] == "ritz1-v11"
    assert m["cmdline"] == CMDLINE
    assert [f["name"] for f in m["files"]] == list(ib.release_artifacts("1.0.0")[:-2])
    for f in m["files"]:
        assert set(f) == {"name", "sha256", "size"}
        assert (f["sha256"], f["size"]) == (ib.sha256_file(out / f["name"]),
                                            (out / f["name"]).stat().st_size)
    assert set(m["layers"]) == {"base", "bin", "devbox", "src"}
    assert sum(layer["bytes"] for layer in m["layers"].values()) == \
        4 * 2 * tarfile.BLOCKSIZE
    assert all(set(layer) == {"entries", "bytes", "sha256"} for layer in m["layers"].values())
    assert m["plan"] == json.loads(inputs.plan.read_text())


# --- .github/scripts/publish_indium_release.sh, against a fake `gh` ----------

PUBLISHER = ROOT / ".github" / "scripts" / "publish_indium_release.sh"
# Logs each call; keeps the releases it lists in $GH_STATE, one
# "<tag> <isDraft>" per line, as the script's --jq prints them.
FAKE_GH = """#!/bin/bash
printf '%s\\n' "$*" >> "$GH_LOG"
[[ "$2" != "${GH_FAIL:-}" ]] || exit 1
case "$2" in
    list) cat "$GH_STATE" ;;
    create) echo "$3 true" >> "$GH_STATE" ;;
esac
"""


class Release:
    """A tagged commit, its packed dist and the accepted build's SHA256SUMS."""

    def __init__(self, tmp: Path, repo: Path, tags=("indium-v1.0.0", "ritz1-v1"), env=None,
                 image: str = "release"):
        self.tmp, self.repo = tmp, repo
        notes = repo / "projects/indium/release-notes/v1.0.0.md"
        notes.parent.mkdir(parents=True, exist_ok=True)
        notes.write_text("# Indium 1.0.0\n")
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "notes")
        for tag in tags:
            git(repo, "tag", "-a", tag, "-m", tag)
        self.commit = git(repo, "rev-parse", "HEAD")
        self.dist = ib.pack_release(repo, tmp / "dist", _inputs(tmp, repo, image=image), env or {})
        self.accepted = tmp / "accepted"
        self.accepted.write_bytes((self.dist / "SHA256SUMS").read_bytes())
        self.register("ritz1-v1", "abc123", self.commit)
        (tmp / "bin").mkdir()
        (tmp / "bin/gh").write_text(FAKE_GH)
        (tmp / "bin/gh").chmod(0o755)
        (tmp / "state").write_text("indium-v0.9.0 false\n")

    def register(self, name: str, key: str, commit: str) -> None:
        """Main's registry, on a commit after the release's."""
        seeds = self.repo / "projects/ritz/release/seeds"
        seeds.parent.mkdir(parents=True, exist_ok=True)
        git(self.repo, "checkout", "-q", "--detach", self.commit)
        seeds.write_text(f"default auto\nrelease {name} {key} {'0' * 64} {commit}\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "registry")
        git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(self.repo, "checkout", "-q", "--detach", self.commit)

    def run(self, *args: str, **env: str) -> tuple[int, str, list[str]]:
        """(exit, output, the `gh` calls)."""
        log = self.tmp / "gh.log"
        log.write_text("")
        r = subprocess.run(
            ["bash", str(PUBLISHER), *args, str(self.dist), str(self.accepted)],
            cwd=self.repo, capture_output=True, text=True,
            env={**os.environ, "PATH": f"{self.tmp / 'bin'}:{os.environ['PATH']}",
                 "GH_LOG": str(log), "GH_STATE": str(self.tmp / "state"), **env})
        return r.returncode, r.stdout + r.stderr, log.read_text().splitlines()

    def reseal(self) -> None:
        """SHA256SUMS, and the accepted copy, over the dist as it is now."""
        names = [n for n in ib.release_artifacts("1.0.0")
                 if n != "SHA256SUMS" and (self.dist / n).exists()]
        sums = "".join(f"{ib.sha256_file(self.dist / n)}  {n}\n" for n in names)
        (self.dist / "SHA256SUMS").write_text(sums)
        self.accepted.write_text(sums)


@pytest.mark.integration
def test_publish_makes_one_draft_and_a_rerun_replaces_its_assets(repo, tmp_path):
    """The full image's release names its compiler and takes its committed
    notes. A builder image's is a pre-release, so never `latest`, with the
    fetch script among its assets, its own page as the body and no compiler to
    pair with."""
    notes = "projects/indium/release-notes/v1.0.0.md"
    paired = "paired with ritz1-v1, toolchain key abc123"

    def check(image, tags, names, about, said):
        tmp = tmp_path / image
        tmp.mkdir()
        release = Release(tmp, shutil.copytree(repo, tmp / "repo"), tags=tags, image=image)
        tag = tags[0]
        assets = " ".join(str(release.dist / n) for n in names)
        about = about.format(repo=release.repo, dist=release.dist)
        code, out, calls = release.run("publish", tag)
        assert code == 0 and said in out and "::warning::" not in out, out
        assert [c.split()[1] for c in calls] == ["list", "create"]
        assert calls[1] == f"release create {tag} {assets} --draft --verify-tag {about}"
        code, out, calls = release.run("publish", tag)
        assert code == 0, out
        assert calls[1:] == [f"release upload {tag} {assets} --clobber",
                             f"release edit {tag} --draft {about}"]

    assert_rows(check, [
        ("full", ("release", ("indium-v1.0.0", "ritz1-v1"),
                  ("indium-1.0.0-x86_64.img.zst", "indium-run", "INSTALL.md", "manifest.json",
                   "SHA256SUMS"),
                  f"--title Indium 1.0.0 --notes-file {{repo}}/{notes}", paired)),
        ("builder", ("builder", ("indium-v1.0.0-builder.1",),
                     ("indium-1.0.0-builder.1-x86_64.img.zst", "indium-run", "INSTALL.md",
                      "indium-builder", "manifest.json", "SHA256SUMS"),
                     "--prerelease --title Indium builder image 1.0.0-builder.1 "
                     "--notes-file {dist}/INSTALL.md", "")),
    ])


# --- dist/indium-builder, against a release served from a directory ----------

def _served(tmp: Path, repo: Path):
    """A builder release where `indium-builder` fetches from, with an
    indium-run that prints its arguments; and a run of the script alone in an
    empty home."""
    git(repo, "tag", "indium-v1.0.0-builder.1")
    inputs = _inputs(tmp, repo, image="builder")
    inputs.launcher.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    dist = ib.pack_release(repo, tmp / "dist", inputs, {})
    served = tmp / "served"
    served.mkdir()
    (served / "indium-v1.0.0-builder.1").symlink_to(dist)
    home, alone = tmp / "home", tmp / "alone"
    home.mkdir()
    alone.mkdir()
    script = alone / "indium-builder"
    script.write_bytes(BUILDER.read_bytes())

    def run(*args: str) -> tuple[int, list[str], str]:
        r = subprocess.run(["sh", str(script), *args], cwd=alone, capture_output=True, text=True,
                           env={"PATH": os.environ["PATH"], "HOME": str(home),
                                "INDIUM_RELEASES": served.as_uri()})
        return r.returncode, r.stdout.splitlines(), r.stderr

    return dist, home, run


@pytest.mark.integration
def test_indium_builder_boots_only_what_it_checked_and_fetches_it_once(repo, tmp_path):
    """Nothing is cached or booted from a release that does not check. A good
    one is fetched once, checked on every run, and boots a fresh disk."""
    dist, home, run = _served(tmp_path, repo)
    version = "1.0.0-builder.1"
    sums = dist / "SHA256SUMS"

    def check(break_it, args, want_code, want):
        kept = {p: p.read_bytes() for p in dist.iterdir()}
        try:
            break_it()
            code, argv, err = run(*args)
        finally:
            for p, data in kept.items():
                p.write_bytes(data)
        assert (code, argv) == (want_code, []) and want in err, (code, argv, err)
        assert not list(home.rglob("*.zst")), "an unchecked image was kept"

    def nothing():
        pass

    def unlist(name):
        sums.write_text("".join(ln for ln in sums.read_text().splitlines(True) if name not in ln))

    assert_rows(check, [
        ("no version", (nothing, [], 2, "usage: indium-builder VERSION")),
        ("a path", (nothing, ["../1.0.0-builder.1"], 2, "is not a builder image's version")),
        ("a full release", (nothing, ["1.0.0"], 2, "is not a builder image's version")),
        ("not published", (nothing, ["1.0.0-builder.9"], 1, "could not fetch")),
        ("corrupt image", (lambda: (dist / f"indium-{version}-x86_64.img.zst").write_text("x"),
                           [version], 1, "do not match SHA256SUMS")),
        ("corrupt launcher", (lambda: (dist / "indium-run").write_text("x"), [version], 1,
                              "do not match SHA256SUMS")),
        ("image not in the sums", (lambda: unlist(".img.zst"), [version], 1, "does not list")),
    ])

    cache = home / ".cache/indium/builder" / version
    disk = home / ".local/share/indium/builder.qcow2"
    image = cache / f"indium-{version}-x86_64.img.zst"
    code, argv, err = run(version, "--mem", "8G")
    assert (code, argv) == (0, ["--serial", "--data", str(disk), "--mem", "8G", str(image)]), err
    assert image.read_bytes() == (dist / image.name).read_bytes()
    assert git(repo, "rev-parse", "HEAD") in err and "abc123" in err

    # From here nothing is served: the second run has only the cache.
    (tmp_path / "served/indium-v1.0.0-builder.1").unlink()
    code, argv, err = run(version)
    assert code == 0 and argv[-1] == str(image), err

    # A disk someone worked on is booted again or deleted only when asked.
    disk.parent.mkdir(parents=True)
    disk.write_text("work\n")

    def with_a_disk(args, want_code, want):
        code, argv, err = run(version, *args)
        assert code == want_code and want in (argv if code == 0 else err), (argv, err)
        assert disk.read_text() == "work\n"

    other = str(tmp_path / "other.qcow2")
    assert_rows(with_a_disk, [
        ("unasked", ([], 1, f"indium-builder: {disk} exists: --keep boots it again, "
                            "--reset deletes it first, --data PATH uses another\n")),
        ("keep", (["--keep"], 0, str(disk))),
        ("reset", (["--reset"], 0, "--reset")),
        ("another", (["--data", other], 0, other)),
    ])

    image.write_bytes(b"rot")
    code, argv, err = run(version, "--keep")
    assert (code, argv) == (1, []) and "SHA256SUMS" in err, err

    r = subprocess.run([shellcheck_tool.shellcheck(), "-s", "sh", str(BUILDER)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.integration
def test_publish_refuses_and_changes_no_release(repo, tmp_path):
    """Each row breaks one thing about a good release, then mends it."""
    release = Release(tmp_path, repo)
    dist, accepted, state = release.dist, release.accepted, tmp_path / "state"
    notes = repo / "projects/indium/release-notes/v1.0.0.md"
    git(repo, "tag", "indium-v1.0.1")

    def manifest(**change):
        m = json.loads((dist / "manifest.json").read_text())
        (dist / "manifest.json").write_text(json.dumps({**m, **change}))
        release.reseal()

    def unlist(name):
        kept = [ln for ln in accepted.read_text().splitlines(True) if name not in ln]
        for sums in (accepted, dist / "SHA256SUMS"):
            sums.write_text("".join(kept))

    def check(break_it, tag, env, want_code, want):
        kept = {p: p.read_bytes() for p in (*dist.iterdir(), accepted, state, notes)}
        try:
            break_it()
            code, out, calls = release.run("publish", tag, **env)
        finally:
            for p, data in kept.items():
                p.write_bytes(data)
        assert (code, bool(re.search(want, out))) == (want_code, True), out
        assert [c for c in calls if not c.startswith("release list")] == [], calls

    def nothing():
        pass

    v1 = "indium-v1.0.0"
    assert_rows(check, [
        ("other build", (lambda: accepted.write_text("0  x\n"), v1, {}, 2,
                         "not the accepted one")),
        ("no accepted build", (accepted.unlink, v1, {}, 2, "no accepted build")),
        ("corrupt asset", (lambda: (dist / "indium-run").write_text("x"), v1, {}, 2,
                           "does not match its own SHA256SUMS")),
        ("missing asset", (lambda: ((dist / "INSTALL.md").unlink(), release.reseal()), v1, {}, 2,
                           "has no INSTALL.md")),
        ("asset not in the sums", (lambda: unlist("indium-run"), v1, {}, 2,
                                   "does not list indium-run")),
        ("asset over GitHub's limit", (lambda: os.truncate(dist / "INSTALL.md", 2 << 30), v1, {},
                                       2, "INSTALL.md is 2147483648 bytes")),
        ("tag of another version", (nothing, "indium-v1.0.1", {}, 2,
                                    "not the manifest's version, indium-v1.0.0")),
        ("another commit's build", (lambda: manifest(commit="0" * 40), v1, {}, 2,
                                    "not the checkout's")),
        ("no notes", (lambda: notes.write_text(""), v1, {}, 2, "no release notes")),
        ("published", (lambda: state.write_text(f"{v1} false\n"), v1, {}, 2,
                       "already published")),
        ("two drafts", (lambda: state.write_text(f"{v1} true\n" * 2), v1, {}, 2,
                        "several releases")),
        ("GitHub does not answer", (nothing, v1, {"GH_FAIL": "list"}, 1, "list failed")),
    ])
    # The tag moved off the built commit after the build.
    git(repo, "tag", "-f", v1, "HEAD~1")
    code, out, calls = release.run("publish", v1)
    assert (code, calls) == (2, []) and "not the built commit" in out, out


@pytest.mark.integration
def test_publish_check_never_calls_gh_and_a_dev_build_never_publishes(repo, tmp_path):
    release = Release(tmp_path, repo, tags=(), env=DEV)
    code, out, calls = release.run("check")
    assert (code, calls) == (0, []), out
    assert "checked; nothing published" in out and "no ritz1-v* tag" in out
    assert f"indium-1.0.0-dev+{release.commit[:12]}-x86_64.img.zst (" in out
    assert "no release notes" not in out
    code, out, calls = release.run("publish", "indium-v1.0.0")
    assert (code, calls) == (2, []) and "not the manifest's version" in out, out


@pytest.mark.integration
def test_publish_warns_when_the_paired_compiler_is_not_this_images(repo, tmp_path):
    release = Release(tmp_path, repo)

    def check(name, key, commit, want):
        release.register(name, key, commit)
        code, out, _ = release.run("check")
        assert code == 0 and re.search(f"::warning::.*{want}", out), out

    assert_rows(check, [
        ("not recorded", ("ritz1-v0", "abc123", release.commit, "ritz1-v1 is not in main's")),
        ("another key", ("ritz1-v1", "def456", release.commit, "registered with toolchain key def456")),
        ("another commit", ("ritz1-v1", "abc123", "0" * 40, "registered with toolchain key abc123 at 0")),
    ])


@pytest.mark.integration
def test_publish_indium_release_is_shellcheck_clean():
    r = subprocess.run([shellcheck_tool.shellcheck(), str(PUBLISHER)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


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
    assert "--launcher dist/indium-run --install docs/INSTALL.md" in release
    assert "CMDLINE_release ?= quiet first-boot -- mode=prism-v2" in text
    pack = text.split("\ndefine PACK_IMAGE\n", 1)[1].split("\nendef\n", 1)[0]
    assert "$(DEVBOX_INITRAMFS)" in pack and "--test-dir" not in pack
    assert _recipe(text, "$(RELEASE_TAR)") == "\t$(call PACK_IMAGE,)\n"
    # The test tar adds the test layer and the image viewer gate's fixture
    # pictures; the shipped tar carries neither.
    # The developer image also ships the development signing chain and the
    # accessibility endpoint's asker, without which init leaves it off.
    assert _recipe(text, "$(INDIUM_TAR)") == (
        "\t$(call PACK_IMAGE,--test-dir $(INITRAMFS_TEST) $(IMGVIEW_GATE_FILES) "
        "$(A11Y_ASKER) --dev-keys $(DEV_KEYS_DIR) $(SSH_SEED_FILES))\n"
    )
    assert "DEV_KEYS" not in pack and "A11Y_ASKER" not in pack
    assert "IMGVIEW_GATE" not in pack
    assert "IMGVIEW_GATE" not in text.split("\n$(RELEASE_TAR):", 1)[1].split("\n\n", 1)[0]
    assert "$(RELEASE_TAR)" in _recipe(text, "$(EC2_DISK)")
    assert "EC2_INITRAMFS" not in text
    assert "dist/" in (ROOT / ".gitignore").read_text().splitlines()
    # The builder image's release: the base tier with no account store, booted
    # on the serial line indium-run gives a disk, which makes the account.
    builder = _recipe(text, "builder-release")
    assert builder.index("$(RELEASE) check --image builder") < builder.index("$(MAKE)")
    assert "COMPILER=ritz1" in builder and "builder-kernel $(BUILDER_RELEASE_TAR)" in builder
    assert "--image builder --cmdline '$(CMDLINE_release_serial)'" in builder
    assert "plan --tier base --json" in builder
    assert _recipe(text, "$(BUILDER_RELEASE_TAR)") == "\t$(call PACK_BUILDER,)\n"
    assert _recipe(text, "$(BUILDER_TAR)") == "\t$(call PACK_BUILDER,--dir $(BUILDER_AUTH):/etc/authd)\n"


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


SOURCE = ("rz.toml", "projects/ritz/ritzlib/io.ritz", "projects/rllvm/tests/corpus/hello.ll")
RECIPE = ("--file", "build/start.o:/lib/start.o", "--dir", "build/share:/share/steven",
          "--layer", "build/src/src.tar")
SHIPPED = ("./etc/os-release", "./bin/init", "./tmp", "./share/zoneinfo/UTC", "./lib/start.o",
           "./share/steven/skills/ritz.md", "./src/rz/MANIFEST.sha256", "./src/rz/SOURCE_COMMIT",
           "./share/ritzlib/io.ritz", *(f"./src/rz/{rel}" for rel in SOURCE))


@pytest.fixture
def source_repo(repo):
    for rel in SOURCE:
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text("x\n")
    git(repo, "add", "-f", ".")
    git(repo, "commit", "-qm", "source")
    return repo


@pytest.mark.integration
def test_image_contents_refuses_what_the_recipe_did_not_ask_for(source_repo, tmp_path, capsys):
    """Each stray is named by the topmost path that does not belong, with
    why; what the recipe names ships, an object file included."""

    def check(strays, args, refused):
        tar = _tar(tmp_path / "image.tar", dict.fromkeys((*SHIPPED, *strays), b"x"))
        rc = ib.cmd_contents(source_repo, [str(tar), *args])
        err = capsys.readouterr().err
        named = dict(re.findall(r"^  (/\S+): (.*)$", err, re.M))
        assert set(named) == set(refused), err
        assert all(why in named[path] for path, why in refused.items()), err
        assert rc == (1 if refused else 0)

    output, source, outside = "build output", "not a file the source layer ships", "outside"
    assert_rows(check, [
        ("clean", ((), RECIPE, {})),
        ("object", (("./etc/foo.o",), RECIPE, {"/etc/foo.o": output})),
        ("ir", (("./share/steven/m.ll", "./share/steven/m.bc"), RECIPE,
                {"/share/steven/m.ll": output, "/share/steven/m.bc": output})),
        ("object-beside-a-named-one", (("./lib/other.o",), RECIPE, {"/lib/other.o": output})),
        ("build-dir", (("./share/steven/build/debug/a", "./share/steven/build/debug/b"), RECIPE,
                       {"/share/steven/build": output})),
        ("cache-dir", (("./share/steven/.ritz-cache-ritz1/a",), RECIPE,
                       {"/share/steven/.ritz-cache-ritz1": output})),
        ("git-dir", (("./etc/.git/HEAD",), RECIPE, {"/etc/.git": output})),
        ("untracked-source", (("./src/rz/projects/rllvm/x.o", "./src/rz/build/a"), RECIPE,
                              {"/src/rz/projects/rllvm/x.o": source, "/src/rz/build": source})),
        ("worktree", (("./src/rz/.claude/worktrees/a/rz.toml",), RECIPE,
                      {"/src/rz/.claude": source})),
        ("ritzlib-view", (("./share/ritzlib/io.o",), RECIPE, {"/share/ritzlib/io.o": source})),
        ("second-tree", (("./src/copy/rz.toml", "./home/me/f"), RECIPE,
                         {"/src/copy": outside, "/home": outside})),
        ("test-layer-unasked", (("./test/hello",), RECIPE, {"/test": outside})),
        ("test-layer", (("./test/hello",), ("--test-dir", "build/t", *RECIPE), {})),
        ("no-source-layer", ((), RECIPE[:4], {"/src": outside, "/share/ritzlib": outside})),
    ])


@pytest.mark.integration
def test_image_contents_caps_a_long_list_and_counts_the_rest(source_repo, tmp_path, capsys):
    strays = [f"./etc/{i:03}.o" for i in range(ib.REFUSED_SHOWN + 7)]
    tar = _tar(tmp_path / "image.tar", dict.fromkeys(strays, b"x"))
    assert ib.cmd_contents(source_repo, [str(tar), *RECIPE]) == 1
    err = capsys.readouterr().err
    assert err.count(".o: ") == ib.REFUSED_SHOWN and "and 7 more" in err, err


@pytest.mark.integration
def test_the_shipped_recipe_passes_its_own_contents_check():
    """The Makefile's real recipe: every file the source layer ships from
    this tree, each --file, and each --dir tree that is in the tree."""
    out = subprocess.run(
        ["make", "-n", "--no-print-directory", "-C", str(INDIUM), "--eval",
         "print-recipe: ; echo $(DEVBOX_INITRAMFS)", "print-recipe"],
        capture_output=True, text=True, check=True).stdout.split()[1:]
    recipe = ib.image_recipe(ROOT, out)
    names = [f"src/rz/{f.rel}" for f in ib.shipped_source(ROOT)] + sorted(recipe.files)
    for flag, spec in zip(out[::2], out[1::2]):
        src, _, dest = spec.partition(":")
        if flag == "--dir":
            names += [f"{dest.strip('/')}/{p.relative_to(INDIUM / src)}"
                      for p in (INDIUM / src).rglob("*")]
    assert "lib/ritz_start.o" in names and len(names) > 1000
    assert ib.refused_entries(names, recipe) == {}


def test_every_packed_image_has_its_contents_checked_against_its_recipe():
    """The check reads the arguments the packer was given, before the image
    replaces the last one."""
    text = (INDIUM / "Makefile").read_text()
    pack = text.split("\ndefine PACK_IMAGE\n", 1)[1].split("\nendef\n", 1)[0]
    contents = ("python3 ./tools/indium_build.py contents $@.new "
                "$(1) $(DEVBOX_INITRAMFS)")
    assert pack.index("--output $@.new") < pack.index(contents) < pack.index("mv ")


def test_image_size_lists_the_largest_directories_and_files(tmp_path, capsys):
    """A report, not a limit: the largest first, REPORT_TOP of each."""
    kib = 1024
    entries = {f"./etc/d{i:02}/f": bytes(kib * (i + 1)) for i in range(ib.REPORT_TOP + 2)}
    entries["./src/rz/projects/doom/a/b/c"] = bytes(300 * kib)
    entries["./src/rz/projects/doom/d"] = bytes(200 * kib)
    tar = _tar(tmp_path / "image.tar", entries)
    assert ib.cmd_size(_loader(tmp_path / "ws", "0x1000000"), [str(tar)]) == 0
    out = capsys.readouterr().out
    dirs, files = out.split("largest directories:\n", 1)[1].split("largest files:\n", 1)
    files = files.splitlines()[:ib.REPORT_TOP]
    assert re.fullmatch(r"\s+0\.5 MiB  /src/rz/projects/doom", dirs.splitlines()[0]), out
    assert files[0].endswith("0.3 MiB  /src/rz/projects/doom/a/b/c"), out
    assert files[1].endswith("0.2 MiB  /src/rz/projects/doom/d"), out
    assert len([ln for ln in dirs.splitlines() if " MiB  /" in ln]) == ib.REPORT_TOP, out
    assert "/etc/d00" not in out, out
