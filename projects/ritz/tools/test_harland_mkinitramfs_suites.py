"""mkinitramfs.py ships indium's boot-suite manifests at /etc/suites.

`mode=test suite=NAME` makes init run /etc/suites/NAME.suite (indium's
src/boot_suite.ritz), so every image carries each manifest in
projects/indium/suites, byte for byte, and nothing else in that directory;
--suites-dir ships another directory's instead (boot_suite.sh's shard).
"""

from __future__ import annotations

import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
MKINITRAMFS = REPO / "projects" / "harland" / "tools" / "mkinitramfs.py"
SUITES = REPO / "projects" / "indium" / "suites"


@pytest.mark.integration
def test_mkinitramfs_ships_every_suite_manifest(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "init.elf").write_bytes(b"INIT")
    out = tmp_path / "initramfs.tar"
    r = subprocess.run(
        [sys.executable, str(MKINITRAMFS), "--bin-dir", str(bin_dir), "--output", str(out)],
        capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    manifests = sorted(SUITES.glob("*.suite"))
    assert [m.stem for m in manifests] == ["core", "crash", "lx-alpine", "lx", "prismd", "smoke"]
    with tarfile.open(out) as tar:
        names = tar.getnames()
        for m in manifests:
            arcname = f"./etc/suites/{m.name}"
            assert tar.extractfile(arcname).read() == m.read_bytes()
            assert tar.getmember(arcname).mode == 0o644
    shipped = [n for n in names if n.startswith("./etc/suites/")]
    assert shipped == [f"./etc/suites/{m.name}" for m in manifests]


@pytest.mark.integration
def test_mkinitramfs_ships_the_suites_dir_it_is_given(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "init.elf").write_bytes(b"INIT")
    shard = tmp_path / "shard"
    shard.mkdir()
    (shard / "core.suite").write_text("hello 10 0 /test/hello\n")
    out = tmp_path / "initramfs.tar"
    r = subprocess.run(
        [sys.executable, str(MKINITRAMFS), "--bin-dir", str(bin_dir), "--output", str(out),
         "--suites-dir", str(shard)],
        capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    with tarfile.open(out) as tar:
        shipped = [n for n in tar.getnames() if n.startswith("./etc/suites/")]
        assert shipped == ["./etc/suites/core.suite"]
        assert tar.extractfile("./etc/suites/core.suite").read() == b"hello 10 0 /test/hello\n"
