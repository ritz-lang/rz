#!/usr/bin/env python3
"""The vkcube-gpu boot's sharpness check: tools/prism_session.py passes a
guest tile only when the GPU's cube is drawn at the tile's own resolution,
and refuses a smaller frame scaled up to the tile (nearest neighbour)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import prism_session

CLEAR = bytes(prism_session.VKGPU_CLEAR)


def shaded(side: int) -> list[list[bytes]]:
    """A `side`-pixel square: the clear colour around a disc whose shade
    changes at every pixel, as a lit cube's does, and a frame stamp in two
    corners."""
    rows = []
    r = side * 0.35
    c = (side - 1) / 2
    for y in range(side):
        row = []
        for x in range(side):
            if (x - c) ** 2 + (y - c) ** 2 <= r * r:
                row.append(bytes([(x * 7 + y * 3) % 200 + 40, (x * 5 + y * 11) % 200 + 40, 90]))
            else:
                row.append(CLEAR)
        rows.append(row)
    stamp = bytes(prism_session.VKGPU_CLEAR[:2] + (prism_session.VKGPU_STAMPS[2],))
    rows[0][0] = rows[side - 1][side - 1] = stamp
    return rows


def scaled(square: list[list[bytes]], side: int) -> list[list[bytes]]:
    """`square` scaled to `side` pixels, nearest neighbour, as the session's
    square_paint draws a frame smaller than its tile."""
    n = len(square)
    return [[square[y * n // side][x * n // side] for x in range(side)] for y in range(side)]


def screen(square: list[list[bytes]], width: int, at: tuple[int, int]) -> bytes:
    """A `width`-wide RGB screen of black with `square` at `at`."""
    side = len(square)
    height = at[1] + side + 3
    rgb = bytearray(b"\x00\x00\x00" * (width * height))
    for y, row in enumerate(square):
        for x, px in enumerate(row):
            i = ((at[1] + y) * width + at[0] + x) * 3
            rgb[i:i + 3] = px
    return bytes(rgb)


def test_a_frame_at_the_tile_side_is_sharp():
    side = 120
    rgb = screen(shaded(side), 140, (10, 5))
    sharp = prism_session.gpu_sharpness(rgb, 140, (10, 5, side, side))
    assert sharp is not None
    assert prism_session.gpu_sharp(sharp)


def test_a_frame_scaled_up_to_the_tile_is_not_sharp():
    # 512 to an 868-pixel tile, in small.
    side = 120
    rgb = screen(scaled(shaded(70), side), 140, (10, 5))
    sharp = prism_session.gpu_sharpness(rgb, 140, (10, 5, side, side))
    assert sharp is not None
    assert not prism_session.gpu_sharp(sharp)


def test_a_frame_stretched_only_across_is_not_sharp():
    side = 120
    narrow = shaded(side)
    wide = [[row[x * 70 // side] for x in range(side)] for row in scaled(narrow, side)]
    rgb = screen(wide, 140, (10, 5))
    sharp = prism_session.gpu_sharpness(rgb, 140, (10, 5, side, side))
    assert sharp is not None
    assert sharp[1] >= prism_session.VKGPU_SHARP_SHARE * (sharp[3] - 1), "every row is its own"
    assert not prism_session.gpu_sharp(sharp)


def test_the_cube_box_leaves_out_the_clear_colour_and_the_stamps():
    side = 100
    rgb = screen(shaded(side), 100, (0, 0))
    box = prism_session.cube_box(rgb, 100, (0, 0, side, side))
    assert box is not None
    x, y, w, h = box
    assert 10 <= x and x + w <= 90 and 10 <= y and y + h <= 90


def test_a_tile_of_only_the_clear_colour_has_no_sharpness():
    rgb = CLEAR * (20 * 20)
    assert prism_session.cube_box(rgb, 20, (0, 0, 20, 20)) is None
    assert prism_session.gpu_sharpness(rgb, 20, (0, 0, 20, 20)) is None
