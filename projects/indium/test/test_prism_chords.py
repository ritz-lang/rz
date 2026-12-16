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


# The M9 gate: a tree you shape with the keyboard.


def test_the_shaped_tree_is_one_pane_over_two_columns():
    top, left, right = prism_session.shaped_rects(W, H)
    upper, lower = prism_session.tiled_rects("rows", 2, W, H)
    assert top == upper
    assert [left, right] == prism_session.split_rects("columns", 2, lower)


def test_a_nudge_hands_its_pixels_from_one_child_to_the_other():
    lengths = (300, 300)
    weights = prism_session.nudged((1.0, 1.0), lengths, -8)
    assert abs(sum(weights) - 2.0) < 1e-9
    area = (0, 0, 100, sum(lengths) + prism_session.GAP)
    first, second = prism_session.weighted_rects("rows", list(weights), area)
    assert (first[3], second[3]) == (292, 308)


def test_a_resized_tree_moves_only_the_border_it_names():
    before = prism_session.shaped_rects(W, H)
    after = prism_session.shaped_rects(W, H, row_by=-prism_session.RESIZE_STEP)
    assert after[0][3] == before[0][3] - prism_session.RESIZE_STEP
    assert after[1][1] == before[1][1] - prism_session.RESIZE_STEP
    assert after[1][2] == before[1][2] and after[2][0] == before[2][0]
    wider = prism_session.shaped_rects(
        W, H, row_by=-prism_session.RESIZE_STEP, column_by=prism_session.RESIZE_STEP)
    assert wider[0] == after[0]
    assert wider[1][2] == after[1][2] + prism_session.RESIZE_STEP
    assert wider[2][0] + wider[2][2] == after[2][0] + after[2][2]


def test_the_resize_step_is_the_theme_medium_space():
    assert prism_session.RESIZE_STEP == 8


def test_the_layout_overlay_is_centred_and_sized_to_the_name():
    face = (10, 20, {})
    x, y, w, h = prism_session.osd_rect("columns", face, W, H)
    inset = prism_session.OSD_INSET
    assert (w, h) == (7 * 10 + 2 * inset, 20 + 2 * inset)
    assert (x, y) == ((W - w) // 2, (H - h) // 2)


def _frame(colour):
    return bytes(colour) * (W * H)


def _paint(rgb, rect, colour):
    x, y, w, h = rect
    stride = W * 3
    for row in range(y, y + h):
        rgb[row * stride + x * 3:row * stride + (x + w) * 3] = bytes(colour) * w


def test_a_tree_frame_reads_only_with_its_rims_and_gaps():
    wall = (1, 2, 3)
    rects = prism_session.shaped_rects(W, H)
    rgb = bytearray(_frame(wall))
    for i, r in enumerate(rects):
        _paint(rgb, r, prism_session.TILE_BG)
        _paint(rgb, (r[0], r[1], r[2], 1), prism_session.ACCENT if i == 2 else prism_session.TILE_BORDER)
    frame = bytes(rgb)
    assert prism_session.tree_problem(W, H, frame, rects, 2) is None
    assert prism_session.tree_problem(W, H, frame, rects, 1) is not None
    moved = prism_session.shaped_rects(W, H, row_by=-prism_session.RESIZE_STEP)
    assert prism_session.tree_problem(W, H, frame, moved, 2) is not None
    # The selected border is the accent in the gap above both lower tiles.
    lit = bytearray(frame)
    top = rects[0]
    _paint(lit, (top[0], top[1] + top[3] + 2, top[2], 4), prism_session.ACCENT)
    assert prism_session.tree_problem(W, H, bytes(lit), rects, 2) is not None
    assert prism_session.tree_problem(W, H, bytes(lit), rects, 2, lit={("above", 1), ("above", 2)}) is None
    assert prism_session.tree_problem(W, H, frame, rects, 2, lit={("above", 1)}) is not None


def test_the_boot_fails_without_each_m9_chord_marker():
    script = (TOOLS / "test_prism_boot.sh").read_text()
    markers = script.split("CHORD_MARKERS=(", 1)[1].split(")", 1)[0]
    source = (TOOLS / "prism_session.py").read_text()
    tabled = {step[1] for step in prism_session.M9_SELECTS.values()} \
        | {step[3] for step in prism_session.M9_RESIZES.values()}
    for name, marker in vars(prism_session).items():
        if marker not in prism_session.M9_MARKERS:
            continue
        assert f'"{marker}"' in markers, marker
        assert marker in tabled or f'print(f"{{{name}}}' in source or f"print({name})" in source, name


def test_each_m9_step_hands_on_to_a_phase_the_gate_runs():
    source = (TOOLS / "prism_session.py").read_text()
    for step in list(prism_session.M9_SELECTS.values()) + list(prism_session.M9_RESIZES.values()):
        after = step[-1]
        assert after in prism_session.M9_SELECTS or after in prism_session.M9_RESIZES \
            or f'phase == "{after}"' in source, after
