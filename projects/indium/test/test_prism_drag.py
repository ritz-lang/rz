#!/usr/bin/env python3
"""The boot's border drag: tools/prism_session.py grips the gap between
desktop 1's first two rows, expects the up-down resize arrow there, and
reads the rows a drag must leave off the frame."""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import prism_session

W, H = 1600, 900
CURSOR_SRC = prism_session.ROOT / "projects" / "prism" / "src" / "compositor" / "cursor.ritz"


def test_the_resize_arrow_is_as_long_as_the_sessions():
    text = CURSOR_SRC.read_text()
    match = re.search(r"pub const RESIZE_LONG: i64 = (\d+)", text)
    assert match is not None
    assert int(match.group(1)) == prism_session.RESIZE_LONG


def test_the_grip_is_in_the_gap_between_the_first_two_rows():
    first, second, _ = prism_session.tiled_rects("rows", 3, W, H)
    x, y = prism_session.row_gap_grip(W, H)
    assert first[1] + first[3] <= y < second[1]
    assert first[0] < x < first[0] + first[2] // 2


def test_a_drag_of_nothing_leaves_three_equal_rows():
    assert prism_session.dragged_rows(W, H, 0) == prism_session.tiled_rects("rows", 3, W, H)


def test_a_drag_down_moves_length_from_the_second_row_to_the_first():
    was = prism_session.tiled_rects("rows", 3, W, H)
    now = prism_session.dragged_rows(W, H, prism_session.DRAG_PX)
    assert now[0][3] == was[0][3] + prism_session.DRAG_PX
    assert now[1][3] == was[1][3] - prism_session.DRAG_PX
    assert now[1][1] == was[1][1] + prism_session.DRAG_PX
    assert now[2] == was[2]


def frame(marks: dict[tuple[int, int], tuple[int, int, int]]) -> bytes:
    w, h = 40, 40
    rgb = bytearray(b"\x20\x30\x40" * (w * h))
    for (x, y), px in marks.items():
        rgb[(y * w + x) * 3:(y * w + x) * 3 + 3] = bytes(px)
    return bytes(rgb)


def test_the_resize_arrow_is_white_at_its_hotspot_under_a_black_tip():
    tip = 20 - prism_session.RESIZE_LONG // 2
    arrow = frame({(10, 20): (255, 255, 255), (10, tip): (0, 0, 0)})
    assert prism_session.resize_arrow_at(arrow, 40, 10, 20)
    plain = frame({(10, 20): (0, 0, 0)})
    assert not prism_session.resize_arrow_at(plain, 40, 10, 20), "the plain arrow's tip is black"
