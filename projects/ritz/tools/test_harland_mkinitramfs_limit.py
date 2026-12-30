"""mkinitramfs.py refuses a file the kernel would not load.

The kernel's initramfs loader skips a file over its MAX_FILE_SIZE and boots
on, so a program staged in the image is only found missing when something
runs it. mkinitramfs reads that limit from the loader's source and refuses,
naming it, a --file, a --dir member or a --layer member over it. The files
here are sparse: a refusal reads no file's bytes.
"""

from __future__ import annotations

import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
TOOLS = REPO / "projects" / "harland" / "tools"
MKINITRAMFS = TOOLS / "mkinitramfs.py"
sys.path.insert(0, str(TOOLS))

import mkinitramfs

OVER = mkinitramfs.FILE_LIMIT + 1


def _pack(tmp_path: Path, *args: str) -> subprocess.CompletedProcess:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "init.elf").write_bytes(b"INIT")
    return subprocess.run(
        [
            sys.executable,
            str(MKINITRAMFS),
            "--bin-dir",
            str(bin_dir),
            "--output",
            str(tmp_path / "initramfs.tar"),
            *args,
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _sparse(path: Path, size: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.truncate(size)
    return path


@pytest.mark.unit
def test_the_limit_is_the_kernels():
    text = mkinitramfs.KERNEL_LOADER.read_text()
    assert f"const MAX_FILE_SIZE: u64 = {mkinitramfs.FILE_LIMIT}" in text
    assert mkinitramfs.FILE_LIMIT >= 130 * 1000 * 1000, "terraform (130 MB) fits"


@pytest.mark.unit
def test_a_loader_without_the_limit_is_an_error(tmp_path):
    loader = tmp_path / "initramfs.ritz"
    loader.write_text("const OTHER: u64 = 1\n")
    with pytest.raises(SystemExit, match="no `const MAX_FILE_SIZE"):
        mkinitramfs.kernel_file_limit(loader)


@pytest.mark.integration
def test_a_file_over_the_limit_is_refused_by_name(tmp_path):
    big = _sparse(tmp_path / "big", OVER)
    r = _pack(tmp_path, "--file", f"{big}:/usr/bin/terraform")
    assert r.returncode != 0
    assert (
        f"./usr/bin/terraform: {OVER} bytes, over the {mkinitramfs.FILE_LIMIT}"
        in r.stderr
    )
    assert not (tmp_path / "initramfs.tar").exists()


@pytest.mark.integration
def test_a_tree_member_over_the_limit_is_refused_by_name(tmp_path):
    tree = tmp_path / "alpine"
    (tree / "etc").mkdir(parents=True)
    (tree / "etc" / "hostname").write_text("h\n")
    _sparse(tree / "usr" / "bin" / "big", OVER)
    r = _pack(tmp_path, "--dir", f"{tree}:/")
    assert r.returncode != 0
    assert "usr/bin/big: " in r.stderr and "over the" in r.stderr


@pytest.mark.integration
def test_a_layer_member_over_the_limit_is_refused_by_name(tmp_path):
    layer = tmp_path / "layer.tar"
    info = tarfile.TarInfo("./src/big")
    info.size = OVER
    header = info.tobuf(format=tarfile.USTAR_FORMAT)
    data_blocks = -(-OVER // tarfile.BLOCKSIZE) * tarfile.BLOCKSIZE
    with open(layer, "wb") as f:
        f.write(header)
        f.truncate(len(header) + data_blocks + 2 * tarfile.BLOCKSIZE)
    r = _pack(tmp_path, "--layer", str(layer))
    assert r.returncode != 0
    assert f"--layer {layer}: ./src/big: {OVER} bytes" in r.stderr
