"""prism_session.py reads a terminal cell back as the glyph painted in it,
whatever the wallpaper behind the glass does to the cell's paper."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import prism_session  # noqa: E402

WIDTH, HEIGHT = 4, 4
LEVELS = 15
# Darkest level 14, two pixels at exactly half of it.
GLYPH = [0, 0, 0, 0,
         14, 7, 0, 0,
         0, 7, 14, 0,
         0, 0, 0, 0]
INK, PAPER = 204, 33


def face():
    line = "".join(f"{level:x}" for level in GLYPH)
    return prism_session.load_face(f"{WIDTH} {HEIGHT} {line}", [ord(">")])


def painted(ink: int, papers: list[int]) -> list[int]:
    return [paper + (ink - paper) * level // LEVELS for level, paper in zip(GLYPH, papers)]


def read(samples: list[int]) -> str:
    return prism_session.cell_glyph(samples, WIDTH * HEIGHT, face()[2])


@pytest.mark.unit
@pytest.mark.parametrize("corner", [-2, -1, 0, 1, 2])
def test_a_half_inked_pixel_reads_on_any_paper(corner):
    papers = [PAPER] * (WIDTH * HEIGHT)
    papers[0] += corner
    assert read(painted(INK, papers)) == ">"


@pytest.mark.unit
def test_a_half_inked_pixel_reads_in_reverse_video():
    assert read(painted(PAPER, [INK] * (WIDTH * HEIGHT))) == ">"


@pytest.mark.unit
def test_the_threshold_is_clear_of_every_ratio_of_two_levels():
    nearest = min(abs(level / darkest - prism_session.INK_FROM)
                  for darkest in range(1, LEVELS + 1) for level in range(darkest + 1))
    assert nearest > 1 / 61


@pytest.mark.unit
def test_another_glyph_is_not_taken_for_it():
    other = painted(INK, [PAPER] * (WIDTH * HEIGHT))
    other[1 * WIDTH + 1] = PAPER
    assert read(other) == "?"
