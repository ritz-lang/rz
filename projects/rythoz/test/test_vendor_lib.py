"""Tests for tools/vendor_lib.py, the offline Lib/ vendoring tool.

Every tool invocation is a `python3 -I` subprocess, the contract the room and
CI run it under. Isolation is not incidental: the fixture directory must never
be importable, which `test_isolated_mode_never_imports_fixture` pins down with
stdlib-named poison modules.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import os
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
TOOL = PROJECT / "tools" / "vendor_lib.py"
REPO_PIN = PROJECT / "vendor" / "cpython" / "PIN"
FIXTURE_LIB = HERE / "vendor_fixture" / "Lib"

PREFIX = "fixture-1.0"
FIXTURE_VERSION = "0.0.1"


def run_tool(
    *args: str,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", str(TOOL), *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


def _lib_files() -> dict[str, bytes]:
    """The fixture's Lib/ payload, keyed by path relative to Lib/."""
    return {
        path.relative_to(FIXTURE_LIB).as_posix(): path.read_bytes()
        for path in sorted(FIXTURE_LIB.rglob("*"))
        if path.is_file()
    }


def _tarinfo(name: str, size: int) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.size = size
    info.mode = 0o644
    info.mtime = 0
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    return info


def make_tarball(path: Path, extra: dict[str, bytes] | None = None) -> str:
    """Write a deterministic fixture tarball and return its SHA-256.

    Members carry explicit metadata rather than filesystem stats and gzip's
    mtime is zero, so the digest is stable and no binary fixture is checked in.
    Non-Lib members are included to prove only Lib/ is extracted.
    """
    members = {f"{PREFIX}/Lib/{rel}": data for rel, data in _lib_files().items()}
    members[f"{PREFIX}/README"] = b"not part of Lib; must not be extracted\n"
    members[f"{PREFIX}/Modules/fixture.c"] = b"/* not part of Lib */\n"
    members.update(extra or {})
    with path.open("wb") as raw:
        with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode="w", format=tarfile.USTAR_FORMAT) as tar:
                for name in sorted(members):
                    data = members[name]
                    tar.addfile(_tarinfo(name, len(data)), io.BytesIO(data))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_pin(path: Path, sha: str) -> Path:
    path.write_text(
        f'version = "{FIXTURE_VERSION}"\n'
        'url = "file://fixture"\n'
        f'sha256 = "{sha}"\n'
        f'source_dir = "{PREFIX}"\n'
        f'lib_subdir = "{PREFIX}/Lib"\n',
        encoding="utf-8",
        newline="\n",
    )
    return path


def expected_manifest() -> str:
    rows = [
        (rel, hashlib.sha256(data).hexdigest(), len(data))
        for rel, data in _lib_files().items()
    ]
    rows.sort(key=lambda row: row[0])
    return "".join(f"{sha}\t{size}\t{rel}\n" for rel, sha, size in rows)


def tree(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


@pytest.fixture()
def vendored(tmp_path: Path) -> tuple[Path, Path, Path, Path, str]:
    """The fixture extracted once: tarball, PIN, dest, manifest, tarball sha."""
    tarball = tmp_path / f"fixture-{FIXTURE_VERSION}.tgz"
    sha = make_tarball(tarball)
    pin = write_pin(tmp_path / "PIN", sha)
    dest = tmp_path / "out" / "Lib"
    manifest = tmp_path / "out" / "MANIFEST"
    result = run_tool(
        "extract",
        "--tarball", str(tarball),
        "--dest", str(dest),
        "--manifest", str(manifest),
        "--pin", str(pin),
    )
    assert result.returncode == 0, result.stderr
    return tarball, pin, dest, manifest, sha


def test_pin_names_python_315_2() -> None:
    version = run_tool("pin", "--pin", str(REPO_PIN), "--format", "version")
    assert version.returncode == 0, version.stderr
    assert version.stdout.strip() == "3.15.2"

    digest = run_tool("pin", "--pin", str(REPO_PIN), "--format", "sha256")
    assert digest.returncode == 0, digest.stderr
    assert len(digest.stdout.strip()) == 64


def test_extract_round_trips_to_identical_tree_and_manifest(
    vendored: tuple[Path, Path, Path, Path, str], tmp_path: Path
) -> None:
    tarball, pin, dest, manifest, _ = vendored
    second = tmp_path / "second" / "Lib"
    second_manifest = tmp_path / "second" / "MANIFEST"
    again = run_tool(
        "extract",
        "--tarball", str(tarball),
        "--dest", str(second),
        "--manifest", str(second_manifest),
        "--pin", str(pin),
    )
    assert again.returncode == 0, again.stderr
    assert tree(dest) == tree(second) == _lib_files()
    assert manifest.read_text() == second_manifest.read_text() == expected_manifest()


def test_check_accepts_pristine_tree(
    vendored: tuple[Path, Path, Path, Path, str],
) -> None:
    _, _, dest, manifest, _ = vendored
    result = run_tool("check", "--dest", str(dest), "--manifest", str(manifest))
    assert result.returncode == 0, result.stderr


def test_check_flag_is_the_same_mode(
    vendored: tuple[Path, Path, Path, Path, str],
) -> None:
    _, _, dest, manifest, _ = vendored
    pristine = run_tool("--check", "--dest", str(dest), "--manifest", str(manifest))
    assert pristine.returncode == 0, pristine.stderr
    (dest / "alpha.py").write_bytes(b"tampered\n")
    drifted = run_tool("--check", "--dest", str(dest), "--manifest", str(manifest))
    assert drifted.returncode == 1
    assert "DriftError" in drifted.stderr


def test_check_fails_on_tampered_file(
    vendored: tuple[Path, Path, Path, Path, str],
) -> None:
    _, _, dest, manifest, _ = vendored
    target = dest / "alpha.py"
    target.write_bytes(target.read_bytes() + b"# tampered\n")
    result = run_tool("check", "--dest", str(dest), "--manifest", str(manifest))
    assert result.returncode == 1
    assert "DriftError" in result.stderr
    assert "alpha.py" in result.stderr
    assert "sha256" in result.stderr


def test_check_fails_on_extra_file(
    vendored: tuple[Path, Path, Path, Path, str],
) -> None:
    _, _, dest, manifest, _ = vendored
    (dest / "intruder.py").write_text("SURPRISE = True\n", encoding="utf-8")
    result = run_tool("check", "--dest", str(dest), "--manifest", str(manifest))
    assert result.returncode == 1
    assert "DriftError" in result.stderr
    assert "intruder.py" in result.stderr
    assert "unexpected" in result.stderr


def test_path_traversal_entry_refused(tmp_path: Path) -> None:
    tarball = tmp_path / "evil.tgz"
    sha = make_tarball(tarball, {f"{PREFIX}/Lib/../escaped.py": b"escape\n"})
    pin = write_pin(tmp_path / "PIN", sha)
    dest = tmp_path / "out" / "Lib"
    result = run_tool(
        "extract",
        "--tarball", str(tarball),
        "--dest", str(dest),
        "--manifest", str(tmp_path / "out" / "MANIFEST"),
        "--pin", str(pin),
    )
    assert result.returncode == 2
    assert "UnsafeArchiveError" in result.stderr
    assert "path traversal" in result.stderr
    assert not (tmp_path / "out" / "escaped.py").exists()
    assert not (tmp_path / "escaped.py").exists()


def test_absolute_entry_refused(tmp_path: Path) -> None:
    tarball = tmp_path / "abs.tgz"
    sha = make_tarball(tarball, {"/absolute.py": b"escape\n"})
    pin = write_pin(tmp_path / "PIN", sha)
    result = run_tool(
        "extract",
        "--tarball", str(tarball),
        "--dest", str(tmp_path / "out" / "Lib"),
        "--manifest", str(tmp_path / "out" / "MANIFEST"),
        "--pin", str(pin),
    )
    assert result.returncode == 2
    assert "UnsafeArchiveError" in result.stderr
    assert "absolute" in result.stderr


def test_pin_sha_mismatch_refused(
    vendored: tuple[Path, Path, Path, Path, str], tmp_path: Path
) -> None:
    tarball, pin, _, _, _ = vendored
    result = run_tool(
        "extract",
        "--tarball", str(tarball),
        "--dest", str(tmp_path / "out" / "Lib"),
        "--manifest", str(tmp_path / "out" / "MANIFEST"),
        "--pin", str(pin),
        "--sha256", "0" * 64,
    )
    assert result.returncode == 2
    assert "PinError" in result.stderr
    assert "SHA-256" in result.stderr


def test_manifest_rejects_unsafe_path(
    vendored: tuple[Path, Path, Path, Path, str],
) -> None:
    _, _, dest, manifest, _ = vendored
    manifest.write_text(f"{'0' * 64}\t1\t../evil.py\n", encoding="utf-8")
    result = run_tool("check", "--dest", str(dest), "--manifest", str(manifest))
    assert result.returncode == 2
    assert "ManifestError" in result.stderr
    assert ".." in result.stderr


def test_isolated_mode_never_imports_fixture(
    vendored: tuple[Path, Path, Path, Path, str], tmp_path: Path
) -> None:
    tarball, pin, dest, _, _ = vendored
    poison = tmp_path / "poison"
    poison.mkdir()
    for name in ("tarfile.py", "hashlib.py", "gzip.py", "json.py"):
        (poison / name).write_text(
            "raise RuntimeError('imported from the fixture directory')\n",
            encoding="utf-8",
        )
    expected = tree(dest)
    isolated = tmp_path / "isolated" / "Lib"
    env = {**os.environ, "PYTHONPATH": str(poison)}
    result = run_tool(
        "extract",
        "--tarball", str(tarball),
        "--dest", str(isolated),
        "--manifest", str(tmp_path / "isolated" / "MANIFEST"),
        "--pin", str(pin),
        cwd=poison,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    assert tree(isolated) == expected
