#!/usr/bin/env python3
"""The self-host image's source staging and manifest (AGAST #5233).

`projects/harland/tools/selfhost_src.py` stages the compiler source tree a
build on Harland reads under `/src/rz`, with a `sha256sum`-format
MANIFEST.sha256.  These tests run it against a small fake workspace (fast,
and independent of the real tree) and, once, against the real one.

Run with:
    python3 -m pytest projects/ritz/tools/test_selfhost_src.py -q
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
TOOL = REPO / "projects/harland/tools/selfhost_src.py"
LINE = re.compile(r"^([0-9a-f]{64})  (\S.*)$")

pytestmark = pytest.mark.integration


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(TOOL), *args],
                          capture_output=True, text=True)


def make_workspace(root: Path) -> None:
    """A fake workspace with the build inputs, and files staging must skip."""
    files = {
        "projects/ritz/ritz1/ritz.toml": "[package]\nname = \"ritz1\"\n",
        "projects/ritz/ritz1/src/main.ritz": "fn main() -> i32\n    0\n",
        "projects/ritz/ritz1/src/emitter/core.ritz": "# a nested module\n",
        "projects/ritz/ritz1/test/test_main.ritz": "# not a build input\n",
        "projects/ritz/ritz1/build/debug/main.ll": "# build output\n",
        "projects/ritz/ritzlib/ritz.toml": "sources = [\".\", \"!tests\"]\n",
        "projects/ritz/ritzlib/sys.ritz": "# the syscall wrappers\n",
        "projects/ritz/ritzlib/fmt/digits.ritz": "# nested module\n",
        "projects/ritz/ritzlib/tests/test_sys.ritz": "# not a module\n",
        "projects/ritz/ritzlib/build/sys.o": "# build output\n",
        "projects/ritz/runtime/ritz_start.harland.x86_64.ll": "# the _start shim\n",
        "projects/ritz/runtime/ritz_start.harland.x86_64.o": "# build output\n",
        "projects/ritz/runtime/harland/linker_pie.ld": "ENTRY(_start)\n",
    }
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def staged_names(staged: Path) -> set[str]:
    return {p.relative_to(staged).as_posix()
            for p in staged.rglob("*") if p.is_file()}


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    make_workspace(root)
    return root


def test_stage_writes_the_build_inputs_at_their_workspace_paths(workspace, tmp_path):
    """The tree mirrors projects/ so `../../ritz/runtime/harland/linker_pie.ld` and
    RITZ_PATH resolve as they do in the checkout."""
    out = tmp_path / "image"
    result = run("stage", "--root", str(workspace), "--out", str(out))
    assert result.returncode == 0, result.stderr
    staged = out / "rz"
    assert staged_names(staged) == {
        "MANIFEST.sha256",
        "rz.toml",
        "projects/ritz/ritz1/ritz.toml",
        "projects/ritz/ritz1/src/main.ritz",
        "projects/ritz/ritz1/src/emitter/core.ritz",
        "projects/ritz/ritzlib/ritz.toml",
        "projects/ritz/ritzlib/sys.ritz",
        "projects/ritz/ritzlib/fmt/digits.ritz",
        "projects/ritz/runtime/ritz_start.harland.x86_64.ll",
        "projects/ritz/runtime/harland/linker_pie.ld",
    }


def test_manifest_is_sorted_sha256sum_lines_and_does_not_hash_itself(workspace, tmp_path):
    out = tmp_path / "image"
    assert run("stage", "--root", str(workspace), "--out", str(out)).returncode == 0
    lines = (out / "rz/MANIFEST.sha256").read_text().splitlines()
    assert len(lines) == 9
    assert lines == sorted(lines, key=lambda line: line.split("  ", 1)[1])
    for line in lines:
        assert LINE.fullmatch(line), line
    assert not any(LINE.fullmatch(line).group(2) == "MANIFEST.sha256" for line in lines)


def test_manifest_digests_match_the_staged_bytes(workspace, tmp_path):
    out = tmp_path / "image"
    assert run("stage", "--root", str(workspace), "--out", str(out)).returncode == 0
    staged = out / "rz"
    for line in (staged / "MANIFEST.sha256").read_text().splitlines():
        want, rel = LINE.fullmatch(line).groups()
        assert hashlib.sha256((staged / rel).read_bytes()).hexdigest() == want


def test_workspace_header_names_the_staged_packages(workspace, tmp_path):
    """`rz` on the guest reads a root rz.toml; it must name exactly the two
    packages the image holds, at paths RITZ_PATH resolves from."""
    out = tmp_path / "image"
    assert run("stage", "--root", str(workspace), "--out", str(out)).returncode == 0
    doc = tomllib.loads((out / "rz/rz.toml").read_text())
    assert doc["workspace"]["members"] == [
        "projects/ritz/ritzlib", "projects/ritz/ritz1"]


def test_manifest_names_every_staged_file(workspace, tmp_path):
    """The guest checks the files the manifest names; a file it omits would
    ship unverified. The manifest lists every staged file, itself aside."""
    out = tmp_path / "image"
    assert run("stage", "--root", str(workspace), "--out", str(out)).returncode == 0
    staged = out / "rz"
    listed = {LINE.fullmatch(line).group(2)
              for line in (staged / "MANIFEST.sha256").read_text().splitlines()}
    assert listed == staged_names(staged) - {"MANIFEST.sha256"}


def test_check_passes_after_stage(workspace, tmp_path):
    out = tmp_path / "image"
    assert run("stage", "--root", str(workspace), "--out", str(out)).returncode == 0
    result = run("check", str(out / "rz"))
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "OK 9 files"


def test_check_names_the_first_tampered_file(workspace, tmp_path):
    out = tmp_path / "image"
    assert run("stage", "--root", str(workspace), "--out", str(out)).returncode == 0
    (out / "rz/projects/ritz/ritzlib/sys.ritz").write_text("# edited\n")
    result = run("check", str(out / "rz"))
    assert result.returncode == 1
    assert "projects/ritz/ritzlib/sys.ritz" in result.stderr


def test_check_refuses_a_path_that_escapes_the_image(workspace, tmp_path):
    """A verifier must not follow a manifest line out of the staged tree."""
    out = tmp_path / "image"
    assert run("stage", "--root", str(workspace), "--out", str(out)).returncode == 0
    manifest = out / "rz/MANIFEST.sha256"
    manifest.write_text(manifest.read_text() + "0" * 64 + "  ../../etc/hostname\n")
    result = run("check", str(out / "rz"))
    assert result.returncode == 1
    assert "escapes" in result.stderr


def test_staging_is_deterministic(workspace, tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    assert run("stage", "--root", str(workspace), "--out", str(a)).returncode == 0
    assert run("stage", "--root", str(workspace), "--out", str(b)).returncode == 0
    assert (a / "rz/MANIFEST.sha256").read_bytes() == (b / "rz/MANIFEST.sha256").read_bytes()


def test_a_missing_input_is_a_setup_error(workspace, tmp_path):
    (workspace / "projects/ritz/runtime/harland/linker_pie.ld").unlink()
    result = run("stage", "--root", str(workspace), "--out", str(tmp_path / "image"))
    assert result.returncode == 3
    assert "projects/ritz/runtime/harland/linker_pie.ld" in result.stderr


def test_the_staged_tree_resolves_the_ritz1_linker_script(tmp_path):
    """ritz1/ritz.toml names `../../ritz/runtime/harland/linker_pie.ld`; the tree keeps
    the projects/ depth so that relative path lands inside /src/rz."""
    out = tmp_path / "image"
    assert run("stage", "--root", str(REPO), "--out", str(out)).returncode == 0
    staged = out / "rz"
    manifest = tomllib.loads(
        (staged / "projects/ritz/ritz1/ritz.toml").read_text())
    (bin_entry,) = [b for b in manifest["bin"] if b["name"] == "ritz1.harland"]
    script = Path("projects/ritz/ritz1") / bin_entry["ritz1.harland"]["linker"]["script"]
    assert (staged / script).resolve().is_file(), script
    assert "projects/ritz/runtime/harland/linker_pie.ld" in staged_names(staged)


def test_the_real_tree_stages_and_verifies(tmp_path):
    """The inputs the ticket names exist in the checkout, and their manifest
    verifies: main.ritz, ritzlib's modules, the shim and the linker script."""
    out = tmp_path / "image"
    result = run("stage", "--root", str(REPO), "--out", str(out))
    assert result.returncode == 0, result.stderr
    staged = out / "rz"
    names = staged_names(staged)
    assert "projects/ritz/ritz1/src/main.ritz" in names
    assert "projects/ritz/ritzlib/sys.ritz" in names
    assert "projects/ritz/runtime/ritz_start.harland.x86_64.ll" in names
    assert "projects/ritz/runtime/harland/linker_pie.ld" in names
    assert not any("/tests/" in n or "/build/" in n or n.endswith(".o") for n in names)
    check = run("check", str(staged))
    assert check.returncode == 0, check.stderr
    assert len(names) > 100
