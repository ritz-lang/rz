#!/usr/bin/env python3
"""The DOOM boot's status bar probe: tools/prism_session.py passes a
screendump only when the bottom of DOOM's scaled view shows STBAR from
the wad DOOM was given."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import prism_session

W, H = 700, 420                         # scale 2, a 30 by 10 letterbox


def screen(bar_rows: bool) -> bytes:
    """A screendump of DOOM's 320 by 200 view at scale 2: STBAR under a
    grey view when `bar_rows`, grey all the way down otherwise."""
    lumps = prism_session.wad_lumps(prism_session.DOOM_WAD)
    texels = prism_session.patch_texels(lumps["STBAR"])
    palette = lumps["PLAYPAL"]
    rgb = bytearray(b"\x40\x40\x40" * (W * H))
    if bar_rows:
        for (x, y), index in texels.items():
            px = palette[index * 3:index * 3 + 3]
            for dy in range(2):
                for dx in range(2):
                    at = ((10 + (168 + y) * 2 + dy) * W + 30 + x * 2 + dx) * 3
                    rgb[at:at + 3] = px
    return bytes(rgb)


def test_stbar_decodes_from_the_wad_doom_boots():
    lumps = prism_session.wad_lumps(prism_session.DOOM_WAD)
    texels = prism_session.patch_texels(lumps["STBAR"])
    assert len(texels) == 320 * 32
    assert texels[(0, 0)] == 103


def test_the_bar_under_the_view_passes():
    assert prism_session.doom_bar_shown(W, H, screen(True))


def test_a_view_to_the_bottom_does_not():
    assert not prism_session.doom_bar_shown(W, H, screen(False))


def test_a_screen_smaller_than_the_view_does_not():
    assert not prism_session.doom_bar_shown(300, 150, b"\x00" * (300 * 150 * 3))
