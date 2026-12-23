#!/usr/bin/env python3
"""The launch boot's RESIDENT check: tools/prism_m1.py times several shows of
the kept launcher on prism-wm's CPU clock, which a busy host does not
stretch, and holds their median to one frame. A launcher that works too long
on most shows fails; a host that stalls the guest does not, however long the
shows take on the wall clock."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import prism_m1
from prism_m1 import LauncherFrame

FRAME = prism_m1.FRAME_US


def shows(*cpu_us: int, wall_us: int = 10_000) -> list[LauncherFrame]:
    return [LauncherFrame(wall_us=max(wall_us, cpu), cpu_us=cpu) for cpu in cpu_us]


@pytest.mark.unit
def test_shows_within_a_frame_of_cpu_pass():
    ok, why = prism_m1.resident_verdict(shows(9_000, 11_000, 14_000, 8_000, 12_000))
    assert ok, why
    assert "median 11000 us" in why


@pytest.mark.unit
def test_a_loaded_host_stretching_every_show_on_the_wall_clock_passes():
    # The soak's loaded boots: every show 30-130 ms on the wall clock.
    ok, why = prism_m1.resident_verdict(shows(9_000, 11_000, 12_000, 8_000, 10_000, wall_us=80_000))
    assert ok, why


@pytest.mark.unit
def test_a_launcher_working_past_a_frame_on_most_shows_fails():
    ok, why = prism_m1.resident_verdict(shows(9_000, FRAME + 1, 40_000, 11_000, 25_000))
    assert not ok
    assert f"median {FRAME + 1} us" in why
    assert f"over one frame ({FRAME} us)" in why


@pytest.mark.unit
def test_one_or_two_slow_shows_do_not_fail_a_fast_launcher():
    ok, why = prism_m1.resident_verdict(shows(9_000, 33_378, 11_000, 66_339, 12_000))
    assert ok, why


@pytest.mark.unit
def test_the_median_of_one_frame_exactly_passes():
    ok, why = prism_m1.resident_verdict(shows(*[FRAME] * prism_m1.RESIDENT_SHOWS))
    assert ok, why


@pytest.mark.unit
def test_the_shows_are_an_odd_count_so_the_median_is_one_of_them():
    assert prism_m1.RESIDENT_SHOWS % 2 == 1
    assert prism_m1.RESIDENT_SHOWS >= 5


@pytest.mark.unit
def test_every_show_is_named_on_both_clocks():
    timed = [LauncherFrame(wall_us=31_000, cpu_us=9_000), LauncherFrame(wall_us=72_000, cpu_us=12_000),
             LauncherFrame(wall_us=13_000, cpu_us=11_000)]
    _ok, why = prism_m1.resident_verdict(timed)
    for show in timed:
        assert str(show.cpu_us) in why
        assert str(show.wall_us) in why


@pytest.mark.unit
def test_no_shows_is_not_a_pass():
    ok, _why = prism_m1.resident_verdict([])
    assert not ok


@pytest.mark.unit
def test_launcher_frame_reads_the_last_line_with_both_clocks():
    text = ("prism-wm: the launcher's frame committed 9 us after Alt+`, 7 us of them on a CPU\n"
            "prism-wm: the launcher's frame committed 20000 us after Alt+`, 8123 us of them on a CPU\n")
    assert prism_m1.launcher_frame(text) == LauncherFrame(wall_us=20000, cpu_us=8123)


@pytest.mark.unit
def test_launcher_frame_needs_the_cpu_clock():
    assert prism_m1.launcher_frame("prism-wm: the launcher's frame committed 812 us after Alt+`\n") is None
    assert prism_m1.launcher_frame("prism-wm: the launcher is up\n") is None
