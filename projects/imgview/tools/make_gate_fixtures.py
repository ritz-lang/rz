#!/usr/bin/env python3
"""Writes the two pictures the open gate shows (indium/tools/prism_session.py counts their pixels).

Both are 160x120, so the viewer shows them 1:1 with room to zoom in a tile:
  imgview-gatea.png   #E0307A, solid; PNG, so exact
  imgview-gateb.jpg   #30B050, solid; JPEG, so within a few levels of it
They sit in one folder of the image, /share/imgview, and sort in that order.
Needs Pillow (the imaging fixtures' generator does too).

Usage: make_gate_fixtures.py [OUT_DIR]   (default: projects/indium/assets)
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

SIZE = (160, 120)
PNG_RGB = (0xE0, 0x30, 0x7A)
JPEG_RGB = (0x30, 0xB0, 0x50)


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2] / "indium" / "assets"
    Image.new("RGB", SIZE, PNG_RGB).save(out / "imgview-gatea.png", optimize=True)
    Image.new("RGB", SIZE, JPEG_RGB).save(out / "imgview-gateb.jpg", quality=90, subsampling=0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
