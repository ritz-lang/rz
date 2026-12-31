"""mkinitramfs.py ships authd's service manifest at /etc/logins/authd.toml.

init runs the logins under a svcd of their own on /etc/logins (indium's
src/init_logins.ritz), so every image carries the manifest, byte for byte
the one in projects/authd/etc, and nothing else in that directory.
"""

from __future__ import annotations

import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
MKINITRAMFS = REPO / "projects" / "harland" / "tools" / "mkinitramfs.py"
MANIFEST = REPO / "projects" / "authd" / "etc" / "authd.toml"


@pytest.mark.integration
def test_mkinitramfs_ships_the_authd_manifest(tmp_path):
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
        shipped = tar.extractfile("./etc/logins/authd.toml").read()
        mode = tar.getmember("./etc/logins/authd.toml").mode
    assert shipped == MANIFEST.read_bytes()
    assert mode == 0o644
    assert [n for n in names if n.startswith("./etc/logins/")] == ["./etc/logins/authd.toml"]
    assert "./etc/services/authd.toml" not in names, "authd runs under the logins' svcd"
