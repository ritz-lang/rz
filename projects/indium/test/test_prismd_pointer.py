#!/usr/bin/env python3
"""The mode=prismd boot's pointer walk check (AGAST #5892):
tools/prismd_pointer.py passes a serial log only when each surface is entered
and left in the walk's order, in its own coordinates, with the drag held by
the checker until the release."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import prismd_pointer

GOOD = """prismd: 1600x900 at 60 Hz
prism_client: ready for the pointer
prism_client: enter 2
prism_client: pointer 40,96 buttons 0
prism_client: leave 2
prism_client: enter 1
prism_client: pointer 32,24 buttons 0
prism_client: pointer 32,24 buttons 1
prism_client: pointer -88,24 buttons 1
prism_client: pointer -88,24 buttons 0
prism_client: leave 1
prism_client: enter 2
prism_client: pointer 40,96 buttons 0
prism_client: leave 2
"""


def test_the_walk_as_prismd_routes_it_passes():
    assert prismd_pointer.problem(GOOD) is None


def test_a_missing_leave_fails():
    assert "crossings" in prismd_pointer.problem(GOOD.replace("prism_client: leave 1\n", ""))


def test_screen_coordinates_on_the_checker_fail():
    bad = GOOD.replace("pointer 32,24 buttons 0", "pointer 800,450 buttons 0")
    assert "own coordinates" in prismd_pointer.problem(bad)


def test_a_drag_that_left_the_checker_fails():
    bad = GOOD.replace("prism_client: pointer -88,24 buttons 1\n", "")
    assert "drag" in prismd_pointer.problem(bad)


def test_a_release_sent_elsewhere_fails():
    bad = GOOD.replace("prism_client: pointer -88,24 buttons 0\n", "")
    assert "release" in prismd_pointer.problem(bad)


def test_the_walk_goes_corner_beside_centre_and_back():
    points = prismd_pointer.walk_points((1600, 900))
    assert [p for p, _ in points] == [(8, 8), (680, 450), (800, 450), (800, 450),
                                       (680, 450), (680, 450), (8, 8)]
    assert [b for _, b in points] == [None, None, None, True, None, False, None]
