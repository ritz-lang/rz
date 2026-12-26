#!/usr/bin/env python3
"""The OVERLAY check after a layout chord: tools/prism_m1.py waits for the
layout's name to leave the screen with the tiles under it whole. A frame shot
before a just-opened terminal has committed its first frame shows the name
gone and the wallpaper across that terminal's tile; the check waits for a
frame that is both, and fails with the pixel only when none comes.

The unit tests read frames with a fixed face, so nothing they reach runs
`rz build angelo` (on a clean checkout that builds ritz1 first, well past the
indium unit suite's limit). Only the integration test uses the face prism
paints."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import prism_m1
import prism_session
from prism_m1 import Frame, NameGoes

WIDTH, HEIGHT = 1600, 900
NAME = "columns"
# A face with a made-up cell and no glyphs: enough to place the overlay's
# panel, and no frame here decodes as a name.
FIXED_FACE = (10, 18, {})


@pytest.fixture(autouse=True)
def fixed_face(request, monkeypatch):
    """Unit tests see FIXED_FACE at both sizes, and fail at once if anything
    still reaches for angelo's real face."""
    if request.node.get_closest_marker("integration") is not None:
        return

    def no_build(px: int) -> str:
        raise AssertionError(f"a unit test asked angelo for the {px} px face")

    monkeypatch.setattr(prism_session, "mono_face_dump", no_build)
    monkeypatch.setattr(
        prism_m1, "_faces", lambda: (0, {"SMALL": FIXED_FACE, "LARGE": FIXED_FACE})
    )


def whole() -> Frame:
    """The glass over the wallpaper everywhere: blank tiles, no name."""
    return Frame(WIDTH, HEIGHT, prism_m1.glass_paper(WIDTH, HEIGHT))


def with_pixel(frame: Frame, at: tuple[int, int], rgb: tuple[int, int, int]) -> Frame:
    out = bytearray(frame.rgb)
    i = 3 * (at[1] * WIDTH + at[0])
    out[i : i + 3] = bytes(rgb)
    return Frame(WIDTH, HEIGHT, bytes(out))


def name_rect() -> tuple[int, int, int, int]:
    return prism_session.osd_rect(NAME, prism_m1._frame_face(whole()), WIDTH, HEIGHT)


def partial() -> Frame:
    """The gate's red frame: the name gone, the bare wallpaper at the
    panel's top-left corner, where a pane had not drawn its glass yet."""
    x, y, _, _ = name_rect()
    wall = prism_m1.wallpaper_at(WIDTH, HEIGHT, x, y)
    return with_pixel(whole(), (x, y), wall)


@pytest.mark.unit
def test_a_whole_frame_without_the_name_is_the_one():
    goes = NameGoes(NAME)
    assert goes.see(whole())
    assert goes.first_partial is None


@pytest.mark.unit
def test_a_partial_frame_then_a_whole_one_passes_on_the_whole_one():
    goes = NameGoes(NAME)
    assert not goes.see(partial())
    assert goes.see(whole())
    assert goes.partials == 1
    x, y, _, _ = name_rect()
    assert goes.first_partial is not None
    assert goes.first_partial.why.startswith(f"({x}, {y}) is ")


@pytest.mark.unit
def test_a_frame_that_stays_partial_never_passes_and_names_the_pixel():
    goes = NameGoes(NAME)
    for _ in range(5):
        assert not goes.see(partial())
    assert goes.partials == 5
    x, y, _, _ = name_rect()
    wall = prism_m1.wallpaper_at(WIDTH, HEIGHT, x, y)
    glass = prism_m1.glass_over(wall)
    assert goes.last_why == f"({x}, {y}) is {wall}, want the glass {glass}"


@pytest.mark.unit
def test_a_frame_still_naming_the_layout_is_neither_gone_nor_partial(monkeypatch):
    monkeypatch.setattr(prism_m1, "layout_named", lambda _frame: NAME)
    goes = NameGoes(NAME)
    assert not goes.see(partial())
    assert goes.partials == 0
    assert goes.first_partial is None


@pytest.mark.unit
def test_the_gate_pixel_was_the_bare_wallpaper():
    # train-2-1c36272c6652's red pixel: (744, 421) read (27, 34, 56), the
    # wallpaper there with no glass on it.
    assert prism_m1.wallpaper_at(WIDTH, HEIGHT, 744, 421) == (27, 34, 56)


@pytest.mark.integration
def test_the_gate_pixel_is_the_panel_corner_in_the_face_prism_paints():
    # Builds angelo for its face: the panel's place depends on the real cell.
    assert name_rect()[:2] == (744, 421)
