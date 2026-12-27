"""The edit-and-swap boot's ssh gap check (projects/harland/tools/netd_edit_session.py):
the gap is held to its limit around each swap whose CPUs ran at speed, by
blackout_judge.py's rule; a swap at speed that is over is swapped once more,
and only a repeat at speed that is over again fails. The numbers are
recorded boots': train 13 (5f10a97853cd), and ritz-task-7245's es-A-2,
es-B-6 and rt-15."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "harland" / "tools"))
from blackout_judge import Swap  # noqa: E402
from netd_edit_session import (  # noqa: E402
    GapOutcome,
    SwapWindow,
    fastest,
    gap_outcome,
    judge_gap,
    longest_gap_ms,
    needs_repeat,
    swap_windows,
)

TICK = 0.1


def answers(*gaps_at: tuple[float, float]) -> list[float]:
    """Answer times every TICK from 0 to 40 s, with a gap of `ms` at `at` s."""
    times, t = [], 0.0
    stalls = dict(gaps_at)
    while t < 40.0:
        times.append(t)
        stall = next((ms for at, ms in stalls.items() if t <= at < t + TICK), None)
        t += stall / 1000 if stall else TICK
    return times


def window(
    began: float, ended: float, blackout_us: int, readings: tuple[int, int]
) -> SwapWindow:
    return SwapWindow(began, ended, Swap(blackout_us, 0, list(readings)))


def judged(windows: list[SwapWindow], times: list[float], host: int | None):
    return judge_gap(windows, times, fastest(windows, host))


# Train 13: one swap at 1.74 and 1.80 times the host's floor, 227 ms over 216.8.
TRAIN_13 = window(5.0, 9.0, 16800, (37066, 38328))
TRAIN_13_HOST = 21262


def test_longest_gap_counts_only_gaps_touching_the_window():
    times = answers((5.0, 300), (12.0, 250))
    assert round(longest_gap_ms(times, 11.0, 13.0)) == 250
    assert round(longest_gap_ms(times, 4.0, 6.0)) == 300


def test_a_swap_at_speed_over_its_limit_is_swapped_once_more():
    first = judged([TRAIN_13], answers((6.0, 227)), TRAIN_13_HOST)
    assert first.judged and not first.passed
    assert round(first.gap_ms) == 227
    assert round(first.limit_ms, 1) == 216.8
    assert needs_repeat(first)


def test_over_again_on_a_repeat_at_speed_fails():
    # The repeat's gap is es-B-6's 225 ms, at speed.
    times = answers((6.0, 227), (21.0, 225))
    first = judged([TRAIN_13], times, TRAIN_13_HOST)
    windows = [TRAIN_13, window(20.0, 24.0, 3475, (22000, 23000))]
    repeat = judge_gap(windows[-1:], times, fastest(windows, TRAIN_13_HOST))
    assert repeat.judged and not repeat.passed
    assert gap_outcome(first, repeat) is GapOutcome.FAILED


def test_within_on_a_repeat_at_speed_passes_and_is_listed():
    times = answers((6.0, 227), (21.0, 117))
    first = judged([TRAIN_13], times, TRAIN_13_HOST)
    windows = [TRAIN_13, window(20.0, 24.0, 5334, (22000, 23000))]
    repeat = judge_gap(windows[-1:], times, fastest(windows, TRAIN_13_HOST))
    assert gap_outcome(first, repeat) is GapOutcome.PASSED_ON_REPEAT


def test_a_repeat_that_ran_slow_is_inconclusive():
    # The repeat is rt-15's: 882 ms at 3.9 and 3.6 times the floor.
    times = answers((6.0, 227), (21.0, 882))
    first = judged([TRAIN_13], times, TRAIN_13_HOST)
    windows = [TRAIN_13, window(20.0, 24.0, 13777, (72214, 66174))]
    repeat = judge_gap(windows[-1:], times, fastest(windows, 18371))
    assert not repeat.judged
    assert round(repeat.gap_ms) == 882
    assert gap_outcome(first, repeat) is GapOutcome.INCONCLUSIVE_ON_REPEAT


def test_no_swap_at_speed_is_inconclusive_without_a_repeat():
    # es-A-2: 3.4 and 3.3 times the host's floor; the judge said INCONCLUSIVE.
    first = judged([window(5.0, 9.0, 6864, (68678, 65442))], answers((6.0, 208)), 19984)
    assert not first.judged and not needs_repeat(first)
    assert round(first.gap_ms) == 208
    assert gap_outcome(first, None) is GapOutcome.INCONCLUSIVE


def test_a_slow_swaps_gap_does_not_count_against_the_swap_at_speed():
    # es-B-6's shape: svcd repeated a slow swap; the repeat ran at speed.
    times = answers((6.0, 225))
    slow = window(5.0, 7.0, 3755, (74834, 19368))
    again = window(10.0, 14.0, 3475, (19354, 19238))
    first = judged([slow, again], times, 18843)
    assert first.passed
    assert round(first.limit_ms, 1) == 203.5
    assert gap_outcome(first, None) is GapOutcome.PASSED


def test_without_a_host_floor_the_boots_fastest_reading_judges():
    first = judged([window(5.0, 9.0, 4000, (20000, 21000))], answers((6.0, 150)), None)
    assert first.judged and first.passed


def test_a_swap_line_without_readings_is_judged():
    first = judged(
        [SwapWindow(5.0, 9.0, Swap(4000, 0, None))], answers((6.0, 260)), 19000
    )
    assert first.judged and not first.passed


def test_a_swap_svcd_never_logged_leaves_nothing_to_judge():
    assert not judged([SwapWindow(5.0, 9.0, None)], answers(), 19000).judged


def test_each_window_takes_the_first_swap_line_after_it_was_typed():
    line = (
        "[svcd] swapped netd pid 4 for pid {pid}: blackout {us} us (cpu 0 steal 0 us; "
        "reference 20000 and 20000 ticks, fastest 20000: judged; freeze 1 us)\n"
    )
    seen = (
        line.format(pid=9, us=5000) + "> svc swap\n" + line.format(pid=10, us=7000)
    ).encode()
    second = seen.index(b"> svc swap")
    windows = swap_windows(seen, [(0, 1.0, 2.0), (second, 3.0, 4.0)])
    assert [w.swap.blackout_us for w in windows] == [5000, 7000]
