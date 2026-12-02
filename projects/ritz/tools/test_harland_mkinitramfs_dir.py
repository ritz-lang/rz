"""mkinitramfs.py --dir: a host source tree packed into the image.

The dev-box image packs ritzlib's sources with `--dir`. A host that has
built ritzlib in place also has its build/ output there (a 9.7 MB
libritzlib.a), which is not source and overflowed the fixed 64 MiB disk;
--dir leaves every build/ directory below the tree's root out.
"""

from __future__ import annotations

import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
MKINITRAMFS = REPO / "projects" / "harland" / "tools" / "mkinitramfs.py"


def _pack_dir(tmp_path: Path, tree: Path, dest: str) -> list[str]:
    """Pack `tree` at image path `dest`; return the archive's member names."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "init.elf").write_bytes(b"INIT")
    out = tmp_path / "initramfs.tar"
    r = subprocess.run(
        [sys.executable, str(MKINITRAMFS), "--bin-dir", str(bin_dir),
         "--output", str(out), "--dir", f"{tree}:{dest}"],
        capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    with tarfile.open(out) as tar:
        return tar.getnames()


@pytest.mark.integration
def test_mkinitramfs_dir_packs_sources_without_build_output(tmp_path):
    tree = tmp_path / "lib"
    (tree / "tests" / "build").mkdir(parents=True)
    (tree / "build" / "debug").mkdir(parents=True)
    (tree / "io.ritz").write_text("# io\n")
    (tree / "tests" / "test_io.ritz").write_text("# test\n")
    (tree / "build" / "debug" / "libritzlib.a").write_bytes(b"!<arch>\n")
    (tree / "tests" / "build" / "t.o").write_bytes(b"\x7fELF")

    names = _pack_dir(tmp_path, tree, "/share/lib")

    assert "./share/lib/io.ritz" in names
    assert "./share/lib/tests/test_io.ritz" in names
    assert [n for n in names if "/build" in n] == []


@pytest.mark.integration
def test_mkinitramfs_dir_keeps_a_tree_whose_destination_is_named_build(tmp_path):
    tree = tmp_path / "src"
    tree.mkdir()
    (tree / "main.ritz").write_text("# main\n")

    names = _pack_dir(tmp_path, tree, "/home/build")

    assert "./home/build/main.ritz" in names
