#!/usr/bin/env python3
"""Every Harland image carries the terminal's face for prism to rasterize.

Prism's session, terminal and unlock prompt rasterize JetBrains Mono NL
(projects/angelo/fonts, SIL OFL) at run time through angelo's MonoFont, which
reads the TrueType file at /usr/share/fonts (prism's term/font.ritz
MONO_FONT_PATH). tools/mkinitramfs.py installs it into every image, as it
does the CA bundle, so no boot script can forget it.
Mutation check: drop the font from mkinitramfs and this fails.

Run with:
    python3 -m pytest projects/ritz/tools/test_harland_mono_font.py -q
"""

from __future__ import annotations

import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[3]
MKINITRAMFS = REPO / "projects" / "harland" / "tools" / "mkinitramfs.py"
FONT = REPO / "projects" / "angelo" / "fonts" / "JetBrainsMonoNL-Regular.ttf"
FONT_IN_IMAGE = "./usr/share/fonts/JetBrainsMonoNL-Regular.ttf"
# The path prism opens, which must name the file the image carries.
PRISM_FONT_SRC = REPO / "projects" / "prism" / "src" / "term" / "font.ritz"


def test_every_image_carries_the_mono_face(tmp_path: Path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "init.elf").write_bytes(b"INIT")
    out = tmp_path / "initramfs.tar"
    r = subprocess.run(
        [sys.executable, str(MKINITRAMFS), "--bin-dir", str(bin_dir),
         "--output", str(out)],
        capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    with tarfile.open(out) as tar:
        member = tar.getmember(FONT_IN_IMAGE)
        assert member.mode & 0o444 == 0o444, oct(member.mode)
        assert tar.extractfile(member).read() == FONT.read_bytes()
    assert f'"{FONT_IN_IMAGE[1:]}"' in PRISM_FONT_SRC.read_text(), (
        "prism's MONO_FONT_PATH names another file")
