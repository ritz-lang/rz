#!/usr/bin/env python3
"""The boot's M3 chord gate (AGAST #5571): tools/prism_session.py reads every
Alt+Space layout, both focus directions and a held chord off the screen, and
test_prism_boot.sh fails a boot that does not print each of them."""

import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent / "tools"
sys.path.insert(0, str(TOOLS))

import prism_session

W, H = 1280, 800


def test_weighted_rects_of_equal_weights_are_split_rects():
    area = (10, 20, 600, 400)
    for axis in ("columns", "rows"):
        assert prism_session.weighted_rects(axis, [1.0, 1.0, 1.0], area) \
            == prism_session.split_rects(axis, 3, area)


def test_weighted_rects_give_the_heavier_child_its_share():
    first, second = prism_session.weighted_rects("columns", [2.0, 1.0], (0, 0, 300 + prism_session.GAP, 50))
    assert (first[2], second[2]) == (200, 100)
    assert second[0] == first[0] + first[2] + prism_session.GAP


def test_bento_is_a_two_thirds_master_beside_two_rows():
    master, top, bottom = prism_session.bento_rects(W, H)
    area = prism_session.tiled_rects("columns", 1, W, H)[0]
    assert master[1] == area[1] and master[3] == area[3]
    assert abs(master[2] - 2 * top[2]) <= 2
    assert top[0] == bottom[0] and top[2] == bottom[2]
    assert top[1] == area[1] and bottom[1] + bottom[3] == area[1] + area[3]
    assert bottom[1] > top[1] + top[3]


def test_full_is_one_tile_over_the_whole_area():
    assert prism_session.full_rects(W, H) == prism_session.tiled_rects("columns", 1, W, H)


def test_a_held_chord_makes_its_key_again_before_any_break():
    edges = prism_session.held_chord_edges("alt-spc")
    assert edges == [("alt", True), ("spc", True), ("spc", True), ("spc", False), ("alt", False)]


def test_the_boot_fails_without_each_new_chord_marker():
    script = (TOOLS / "test_prism_boot.sh").read_text()
    markers = script.split("CHORD_MARKERS=(", 1)[1].split(")", 1)[0]
    source = (TOOLS / "prism_session.py").read_text()
    for marker in (
        "CHORD Alt+Space bento",
        "CHORD Alt+Space full",
        "CHORD Alt+Space back to tiled",
        "CHORD held Alt+Space fired once",
        "CHORD Alt+Tab moved the focus",
        "CHORD Alt+Shift+Tab moved the focus back",
    ):
        assert f'"{marker}"' in markers, marker
        assert f'print(f"{marker}' in source or f'print("{marker}' in source, marker
