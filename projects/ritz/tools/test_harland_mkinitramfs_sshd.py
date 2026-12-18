"""mkinitramfs.py ships sshd's service manifest at /etc/sshd/sshd.toml.

The boot word sshd=on makes init start a svcd on /etc/sshd (indium's
src/init_modes.ritz), so every image carries the manifest, byte for byte
the one in projects/ssh/etc, and nothing else in that directory.
"""

from __future__ import annotations

import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
MKINITRAMFS = REPO / "projects" / "harland" / "tools" / "mkinitramfs.py"
MANIFEST = REPO / "projects" / "ssh" / "etc" / "sshd.toml"


@pytest.mark.integration
def test_mkinitramfs_ships_the_sshd_manifest(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "init.elf").write_bytes(b"INIT")
    out = tmp_path / "initramfs.tar"
    r = subprocess.run(
        [sys.executable, str(MKINITRAMFS), "--bin-dir", str(bin_dir), "--output", str(out)],
        capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    with tarfile.open(out) as tar:
        names = tar.getnames()
        shipped = tar.extractfile("./etc/sshd/sshd.toml").read()
        mode = tar.getmember("./etc/sshd/sshd.toml").mode
    assert shipped == MANIFEST.read_bytes()
    assert mode == 0o644
    assert [n for n in names if n.startswith("./etc/sshd/")] == ["./etc/sshd/sshd.toml"]
    assert "./etc/services/sshd.toml" not in names, "sshd runs under its own svcd"
