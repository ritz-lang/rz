#!/usr/bin/env python3
"""The boot's pointer trail check (AGAST #6140): tools/prism_session.py finds
what a pointer move changed by diffing screendumps against the empty
desktop, and passes only a frame that differs by one arrow."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import prism_session

W, H = 64, 48


def frame(marks: dict[tuple[int, int], bytes] | None = None) -> bytes:
    rgb = bytearray(b"\x10\x18\x28" * (W * H))
    for (x, y), px in (marks or {}).items():
        rgb[(y * W + x) * 3 : (y * W + x) * 3 + 3] = px
    return bytes(rgb)


def test_changed_box_is_none_for_the_same_frame():
    assert prism_session.changed_box(W, frame(), frame()) is None


def test_changed_box_bounds_every_changed_pixel_exclusively():
    after = frame({(5, 7): b"\x00\x00\x00", (9, 20): b"\xff\xff\xff"})
    assert prism_session.changed_box(W, frame(), after) == (5, 7, 10, 21)


def test_one_arrow_passes_and_an_arrow_with_its_trail_does_not():
    arrow = frame({(30, 20): b"\x00\x00\x00", (41, 38): b"\xff\xff\xff"})
    box = prism_session.changed_box(W, frame(), arrow)
    assert prism_session.arrow_sized(box)
    trail = frame({(2, 2): b"\xff\xff\xff", (30, 20): b"\x00\x00\x00"})
    assert not prism_session.arrow_sized(prism_session.changed_box(W, frame(), trail))
