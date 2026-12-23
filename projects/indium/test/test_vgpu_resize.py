#!/usr/bin/env python3
"""The resize boot's greeter check: tools/vgpu_resize.py --greeter takes a
screendump for the greeter only when its splash covers the whole new frame,
not when the greeter is left at the old size in the frame's top-left.

Integration: the splash is drawn in the face angelo's mono-face tool prints,
which prism_session.py builds."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import prism_m1
import prism_session
import vgpu_resize

OLD = (480, 270)
NEW = (640, 400)


def splash(width: int, height: int) -> bytearray:
    """The greeter's splash at width x height: the art covering it, the bar
    an empty track, as the boot's first frame draws it."""
    art = prism_m1._art()
    face = prism_m1._frame_face(prism_m1.Frame(width, height, b""))
    stage = art.stage(width, height, face)
    k = art.k
    rgb = bytearray(width * height * 3)
    bx, by, bw, bh = stage.bar
    for y in range(height):
        for x in range(width):
            px = stage.cover.sample(art.splash, x, y)
            if bx <= x < bx + bw and by <= y < by + bh:
                px = art.blend(px, k.track, k.track_alpha)
            at = (y * width + x) * 3
            rgb[at:at + 3] = bytes(px)
    return rgb


@pytest.mark.integration
def test_the_greeter_at_the_whole_frame_is_the_greeter():
    width, height = NEW
    assert vgpu_resize.shows_greeter((width, height, bytes(splash(width, height))))


@pytest.mark.integration
def test_the_greeter_left_at_the_old_size_is_not():
    width, height = NEW
    old_w, old_h = OLD
    small = splash(old_w, old_h)
    rgb = bytearray(bytes(prism_session.FBCON_BG) * (width * height))
    for y in range(old_h):
        rgb[y * width * 3:(y * width + old_w) * 3] = small[y * old_w * 3:(y + 1) * old_w * 3]
    assert not vgpu_resize.shows_greeter((width, height, bytes(rgb)))
