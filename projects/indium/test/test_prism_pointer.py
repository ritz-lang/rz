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


# The flick: the pointer thrown between two panes, and the
# session's report of how long the arrow trailed it.

def test_flick_alternates_the_two_ends_and_ends_on_the_last():
    rects = [(0, 0, 100, 40), (0, 50, 100, 40), (0, 100, 100, 40)]
    targets = prism_session.flick_targets(rects, 4)
    assert targets == [(50, 20), (50, 120), (50, 20), (50, 120)]
    assert prism_session.flick_targets(rects, prism_session.FLICK_HZ * prism_session.FLICK_S)[-1] \
        == (50, 120)


def test_flick_report_reads_the_first_long_flick():
    lines = [
        "prism: pointer flick 1 moves, 1 frames, mean 900us, slowest 900us, 0 over 16667us",
        "prism: desktop 1, 3 panes, rows",
        "prism: pointer flick 100 moves, 97 frames, mean 4000us, slowest 15000us, 0 over 16667us",
        "prism: pointer flick 120 moves, 1 frames, mean 1us, slowest 1us, 0 over 16667us",
    ]
    assert prism_session.flick_report(lines) == (100, 97, 4000, 15000, 0, 16667)
    assert prism_session.flick_report(lines[:2]) is None


def test_flick_verdict_allows_a_few_late_placements_however_late():
    allowed = prism_session.FLICK_OVER_ALLOWED
    assert prism_session.flick_verdict((100, 100, 2400, 13000, 0, 16667)) is None
    assert prism_session.flick_verdict((100, 100, 9100, 80000, allowed, 16667)) is None
    held = prism_session.flick_verdict((100, 100, 9000, 19600, 35, 16667))
    assert held is not None and "35 of 100" in held
    assert prism_session.flick_verdict((100, 100, 9000, 19600, allowed + 1, 16667)) is not None
    assert "never moved" in prism_session.flick_verdict((100, 0, 0, 0, 0, 16667))
