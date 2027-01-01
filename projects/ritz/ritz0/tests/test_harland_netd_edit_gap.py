"""The edit-and-swap boot's ssh gap check (projects/harland/tools/netd_edit_session.py):
the gap is held to its limit around each swap whose CPUs ran at speed, by
blackout_judge.py's rule; a swap at speed that is over is swapped once more,
and only a repeat at speed that is over again fails. The numbers are
recorded boots': train 13 (5f10a97853cd), and ritz-task-7245's es-A-2,
es-B-6 and rt-15.

The cases are table rows, not one test each, to keep the suite under its
collected-test cap; each row's name is in its assertion message."""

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
    succeeded,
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
    for began, ended, want in [(11.0, 13.0, 250), (4.0, 6.0, 300)]:
        assert round(longest_gap_ms(times, began, ended)) == want, (began, ended)


# First judgments: (row, windows, answer times, host floor, expected), where
# expected names only the fields the row checks. `outcome` is gap_outcome
# with no repeat, for a row that needs none.
FIRST = [
    (
        "train 13: a swap at speed over its limit is swapped once more",
        [TRAIN_13],
        answers((6.0, 227)),
        TRAIN_13_HOST,
        dict(judged=True, passed=False, gap=227, limit=216.8, repeat=True),
    ),
    (
        "es-A-2: no swap at speed (3.4 and 3.3 times the floor) is inconclusive"
        " without a repeat",
        [window(5.0, 9.0, 6864, (68678, 65442))],
        answers((6.0, 208)),
        19984,
        dict(judged=False, gap=208, repeat=False, outcome=GapOutcome.INCONCLUSIVE),
    ),
    (
        "es-B-6: a slow swap's gap does not count against the swap at speed"
        " svcd repeated it with",
        [
            window(5.0, 7.0, 3755, (74834, 19368)),
            window(10.0, 14.0, 3475, (19354, 19238)),
        ],
        answers((6.0, 225)),
        18843,
        dict(passed=True, limit=203.5, outcome=GapOutcome.PASSED),
    ),
    (
        "without a host floor the boot's fastest reading judges",
        [window(5.0, 9.0, 4000, (20000, 21000))],
        answers((6.0, 150)),
        None,
        dict(judged=True, passed=True),
    ),
    (
        "a swap line without readings is judged",
        [SwapWindow(5.0, 9.0, Swap(4000, 0, None))],
        answers((6.0, 260)),
        19000,
        dict(judged=True, passed=False),
    ),
    (
        "a swap svcd never logged leaves nothing to judge",
        [SwapWindow(5.0, 9.0, None)],
        answers(),
        19000,
        dict(judged=False),
    ),
]


def test_first_judgments():
    for row, windows, times, host, want in FIRST:
        got = judged(windows, times, host)
        if "judged" in want:
            assert got.judged is want["judged"], row
        if "passed" in want:
            assert got.passed is want["passed"], row
        if "gap" in want:
            assert round(got.gap_ms) == want["gap"], row
        if "limit" in want:
            assert round(got.limit_ms, 1) == want["limit"], row
        if "repeat" in want:
            assert needs_repeat(got) is want["repeat"], row
        if "outcome" in want:
            assert gap_outcome(got, None) is want["outcome"], row


# Repeats after train 13's first swap: (row, the repeat's gap ms, its window,
# the host floor, its outcome, whether the repeat itself was judged).
REPEATS = [
    (
        "es-B-6's 225 ms, at speed: over again on a repeat at speed fails",
        225,
        window(20.0, 24.0, 3475, (22000, 23000)),
        TRAIN_13_HOST,
        GapOutcome.FAILED,
        True,
    ),
    (
        "117 ms at speed: within on a repeat at speed passes and is listed",
        117,
        window(20.0, 24.0, 5334, (22000, 23000)),
        TRAIN_13_HOST,
        GapOutcome.PASSED_ON_REPEAT,
        True,
    ),
    (
        "rt-15's 882 ms at 3.9 and 3.6 times the floor: a repeat that ran slow"
        " is inconclusive",
        882,
        window(20.0, 24.0, 13777, (72214, 66174)),
        18371,
        GapOutcome.INCONCLUSIVE_ON_REPEAT,
        False,
    ),
]


def test_repeats():
    for row, gap_ms, again, host, outcome, was_judged in REPEATS:
        times = answers((6.0, 227), (21.0, gap_ms))
        first = judged([TRAIN_13], times, TRAIN_13_HOST)
        repeat = judge_gap([again], times, fastest([TRAIN_13, again], host))
        assert repeat.judged is was_judged, row
        assert round(repeat.gap_ms) == gap_ms, row
        if was_judged and outcome is GapOutcome.FAILED:
            assert not repeat.passed, row
        assert gap_outcome(first, repeat) is outcome, row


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


SWAPPED = "[svcd] swap of netd from /bin/netd to /run/svcd/bin/1/netd, asked by pid 518: swapped"

# (the lines a command and its `echo status=$?` left, whether it succeeded)
STATUSES = [
    (["status=0"], True),
    ([SWAPPED, "status=0", ""], True),
    ([f"status=0{SWAPPED}", ""], True),
    (["status=0[   12.345678] kfs: group commit"], True),
    (["status=1"], False),
    ([f"status=1{SWAPPED}"], False),
    ([f"status=10{SWAPPED}"], False),
    (["status=01"], False),
    (["status=0 of 3"], False),
    ([f"{SWAPPED} status=0"], False),
    ([SWAPPED], False),
    ([], False),
]


def test_a_status_is_read_with_a_logged_line_glued_to_it():
    for lines, want in STATUSES:
        assert succeeded(lines) is want, lines
