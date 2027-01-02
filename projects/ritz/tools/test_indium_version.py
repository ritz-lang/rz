#!/usr/bin/env python3
"""The Indium image's one version: projects/indium/tools/indium_version.py.

R-D1 (#6473): one SemVer for the whole image, from the `indium-v*` tag on
the commit; `<next>-dev+<sha12>` between tags, `.dirty` build metadata on a
tree with tracked edits, and INDIUM_VERSION overriding all of it. No
timestamps: the same commit gives the same bytes. These tests pin the
version rules on a fixture repository, the /etc/os-release and motd text,
that every image mkinitramfs.py packs carries them, and the kernel stamp
(the slot harland.elf carries, filled in after link).

Each test runs its cases as table rows (case_table.py): the tools/ suite's
collected count is capped (tools_budget.toml).

Run with:
    python3 -m pytest projects/ritz/tools/test_indium_version.py -q
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from case_table import assert_rows  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
TOOL = ROOT / "projects" / "indium" / "tools" / "indium_version.py"
MKINITRAMFS = ROOT / "projects" / "harland" / "tools" / "mkinitramfs.py"

_spec = importlib.util.spec_from_file_location("indium_version", TOOL)
iv = importlib.util.module_from_spec(_spec)
sys.modules["indium_version"] = iv
_spec.loader.exec_module(iv)


def git(repo: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
    return subprocess.run(["git", "-C", str(repo), *args], env=env, check=True,
                          capture_output=True, text=True).stdout.strip()


def new_repo(path: Path) -> Path:
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    (path / "f").write_text("one\n")
    git(path, "add", "f")
    git(path, "commit", "-qm", "one")
    return path


def sha12(repo: Path) -> str:
    return git(repo, "rev-parse", "HEAD")[:12]


def run_tool(*args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    full = {k: v for k, v in os.environ.items() if k != iv.VERSION_ENV}
    full.update(env or {})
    return subprocess.run([sys.executable, str(TOOL), *args], env=full,
                          capture_output=True, text=True, timeout=60)


# --- the version rules ---------------------------------------------------------


def _tag(r):
    git(r, "tag", "indium-v1.0.0")


def _annotated_and_foreign(r):
    git(r, "tag", "-a", "-m", "v1", "indium-v1.2.0")
    git(r, "tag", "ritz1-v9")


def _commit_after_tag(r):
    _tag(r)
    (r / "f").write_text("two\n")
    git(r, "commit", "-qam", "two")


def _edit(r):
    (r / "f").write_text("edited\n")


def _tag_then_edit(r):
    _tag(r)
    _edit(r)


def _untracked(r):
    (r / "build-output").write_text("x\n")


# name: (set the repository up, {} or an override, the version with {sha}
# for the commit's sha12, VERSION_ID)
RULES = {
    "untagged": (lambda r: None, {}, "1.0.0-dev+{sha}", "1.0.0"),
    "tagged": (_tag, {}, "1.0.0", "1.0.0"),
    "annotated tag, other namespaces ignored": (_annotated_and_foreign, {}, "1.2.0", "1.2.0"),
    "a commit after a tag": (_commit_after_tag, {}, "1.0.1-dev+{sha}", "1.0.1"),
    "a tracked edit": (_edit, {}, "1.0.0-dev+{sha}.dirty", "1.0.0"),
    "a tracked edit on a tag": (_tag_then_edit, {}, "1.0.0+{sha}.dirty", "1.0.0"),
    "an untracked file is not dirty": (_untracked, {}, "1.0.0-dev+{sha}", "1.0.0"),
    "the override wins": (lambda r: None, {iv.VERSION_ENV: "2.3.4"}, "2.3.4", "2.3.4"),
}


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("git") is None, reason="no git")
def test_the_version_rules(tmp_path: Path):
    def check(name, setup, env, want, want_id):
        repo = new_repo(tmp_path / name.replace(" ", "-").replace(",", ""))
        setup(repo)
        v = iv.compute(repo, env=env)
        assert (v.version, v.version_id, v.build_id) == (
            want.format(sha=sha12(repo)), want_id, sha12(repo))

    assert_rows(check, [(n, (n, *row)) for n, row in RULES.items()])

    repo = new_repo(tmp_path / "cli")
    r = run_tool("version", "--root", str(repo))
    assert (r.returncode, r.stdout) == (0, f"1.0.0-dev+{sha12(repo)}\n"), r.stderr
    v = iv.compute(repo, env={iv.VERSION_ENV: "2.3.4-dev+0123456789ab"})
    assert v.build_id == "0123456789ab", "the override's metadata names the commit"


@pytest.mark.integration
def test_the_override_without_git(tmp_path: Path):
    v = iv.compute(tmp_path, env={iv.VERSION_ENV: "1.0.0-dev+0123456789ab"})
    assert (v.version, v.version_id, v.build_id) == (
        "1.0.0-dev+0123456789ab", "1.0.0", "0123456789ab")
    with pytest.raises(iv.VersionError, match=iv.VERSION_ENV):
        iv.compute(tmp_path, env={})

    def refused(bad):
        with pytest.raises(iv.VersionError, match="not a SemVer"):
            iv.compute(tmp_path, env={iv.VERSION_ENV: bad})

    assert_rows(refused, [(repr(b), (b,)) for b in
                          ["", "1.0", "v1.0.0", "1.0.0 x", "1.0.0\n", "1.0.0+"]])


# --- what the image carries ---------------------------------------------------


@pytest.mark.integration
def test_os_release_says_when_the_commit_was_made(tmp_path: Path):
    """`updated` checks no date against an earlier time. An override names
    another version of the same commit, and no git means no line."""
    repo = new_repo(tmp_path / "r")
    line = f"BUILD_TIME={git(repo, 'log', '-1', '--format=%ct')}"
    for env in ({}, {iv.VERSION_ENV: "2.3.4-dev+0123456789ab"}):
        assert line in iv.os_release(iv.compute(repo, env=env)).splitlines()
    bare = iv.compute(tmp_path, env={iv.VERSION_ENV: "1.0.0-dev+0123456789ab"})
    assert "BUILD_TIME" not in iv.os_release(bare)


V = iv.Version("1.0.0-dev+0123456789ab", "1.0.0", "0123456789ab", "1800000000")


@pytest.mark.integration
def test_the_image_names_the_version(tmp_path: Path):
    """The os-release(5) fields, the motd, the kernel line, and every image
    mkinitramfs.py packs: the same bytes for one version, new ones for the
    next, and no image for a malformed one."""
    fields = dict(line.split("=", 1) for line in iv.os_release(V).splitlines())
    assert fields == {
        "NAME": '"Indium"', "ID": "indium", "VERSION_ID": "1.0.0",
        "VERSION": '"1.0.0-dev+0123456789ab"',
        "PRETTY_NAME": '"Indium 1.0.0-dev+0123456789ab"',
        "BUILD_ID": "0123456789ab", "HOME_URL": f'"{iv.HOME_URL}"', "BUILD_TIME": "1800000000",
    }
    assert iv.kernel_line(V) == "Harland 1.0.0-dev+0123456789ab (0123456789ab)"
    assert iv.motd(V) == "Welcome to Harland!\nIndium 1.0.0-dev+0123456789ab (0123456789ab)\n"

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "init.elf").write_bytes(b"INIT")

    def pack(name: str, version: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(MKINITRAMFS), "--bin-dir", str(bin_dir),
             "--output", str(tmp_path / name)],
            capture_output=True, text=True, timeout=120,
            env={**os.environ, iv.VERSION_ENV: version})

    for name in ("a.tar", "b.tar"):
        r = pack(name, "2.3.4-dev+0123456789ab")
        assert r.returncode == 0, r.stdout + r.stderr
    with tarfile.open(tmp_path / "a.tar") as tar:
        text = tar.extractfile("./etc/os-release").read().decode()
        assert tar.getmember("./etc/os-release").mode == 0o644
        assert not [n for n in tar.getnames() if n.startswith("./usr")]
        motd = tar.extractfile("./etc/motd").read().decode()
        assert tar.extractfile("./etc/hostname").read() == b"harland\n"
    assert 'VERSION="2.3.4-dev+0123456789ab"' in text and "BUILD_ID=0123456789ab" in text
    assert "Indium 2.3.4-dev+0123456789ab (0123456789ab)" in motd
    a, b = (tmp_path / "a.tar").read_bytes(), (tmp_path / "b.tar").read_bytes()
    assert a == b, "one version packs the same bytes"
    assert pack("c.tar", "2.3.5").returncode == 0
    assert (tmp_path / "c.tar").read_bytes() != a, "a new version is a new image"
    r = pack("x.tar", "nope")
    assert r.returncode != 0 and "not a SemVer" in r.stdout + r.stderr


# --- the kernel stamp ----------------------------------------------------------


SLOT_C = f"""
unsigned char {iv.SLOT_SYMBOL}[{iv.SLOT_SIZE}] = {{ {", ".join(["0xff"] * iv.SLOT_SIZE)} }};
unsigned char other[4] = {{ 1, 2, 3, 4 }};
int main(void) {{ return {iv.SLOT_SYMBOL}[0]; }}
"""


def read_slot(elf: Path) -> bytes:
    data = elf.read_bytes()
    off = iv.slot_offset(data)
    return data[off:off + iv.SLOT_SIZE]


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("cc") is None or shutil.which("git") is None,
                    reason="no cc or git")
def test_the_kernel_stamp(tmp_path: Path):
    src = tmp_path / "slot.c"
    src.write_text(SLOT_C)
    elf = tmp_path / "slot.elf"
    subprocess.run(["cc", "-O0", "-o", str(elf), str(src)], check=True)

    # The slot holds the line's length, the line and zeros; nothing else moves.
    out = tmp_path / "stamped.elf"
    iv.stamp_kernel(elf, out, iv.kernel_line(V))
    before, after = elf.read_bytes(), out.read_bytes()
    off = iv.slot_offset(before)
    text = iv.kernel_line(V).encode()
    assert after[off:off + iv.SLOT_SIZE] == (
        bytes([len(text)]) + text + bytes(iv.SLOT_SIZE - 1 - len(text)))
    assert before[:off] == after[:off]
    assert before[off + iv.SLOT_SIZE:] == after[off + iv.SLOT_SIZE:]
    assert read_slot(elf) == b"\xff" * iv.SLOT_SIZE, "the input is left alone"

    again = tmp_path / "again.elf"
    iv.stamp_kernel(out, again, iv.kernel_line(V))
    assert again.read_bytes() == after, "stamping twice gives the same bytes"

    with pytest.raises(iv.VersionError, match="does not fit"):
        iv.stamp_kernel(elf, tmp_path / "x.elf", "x" * iv.SLOT_SIZE)
    with pytest.raises(iv.VersionError, match=iv.SLOT_SYMBOL):
        iv.stamp_kernel(src, tmp_path / "x.elf", "Harland 1 (x)")

    repo = new_repo(tmp_path / "repo")
    r = run_tool("stamp-kernel", str(elf), str(tmp_path / "k.elf"), "--root", str(repo))
    assert r.returncode == 0, r.stderr
    line = f"Harland 1.0.0-dev+{sha12(repo)} ({sha12(repo)})".encode()
    assert read_slot(tmp_path / "k.elf")[:1 + len(line)] == bytes([len(line)]) + line


def test_the_kernel_slot_matches_the_tool():
    """The kernel's slot is the symbol and size the tool stamps, and its
    unstamped fill is 0xFF, so the slot lands in .data with file bytes."""
    src = (ROOT / "projects" / "harland" / "kernel" / "src" / "build_version.ritz").read_text()
    assert f"pub var {iv.SLOT_SYMBOL}: [{iv.SLOT_SIZE}]u8 = [0xFF; {iv.SLOT_SIZE}]" in src
