"""The live-swap boots' blackout judge (projects/harland/tools/blackout_judge.py):
the host's steal inside a blackout is excused, a swap whose CPUs ran too slow
is left unjudged, and a slow netd is never excused."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "harland" / "tools"))
import blackout_judge  # noqa: E402

BUDGET_US = 20_000
STEP = "/test/netd_signed"
JUDGED = "judged"
SLOW = "inconclusive"


def swapped(
    blackout_us: int,
    steal_us: int | None,
    budget: str | None = JUDGED,
    readings: tuple[str, str] | None = None,
) -> str:
    """svcd's line for one swap; None leaves the reading out of the line."""
    steal = "" if steal_us is None else f"cpu 0 steal {steal_us} us; "
    before, after = readings or ("4100", "11000" if budget == SLOW else "4200")
    reference = (
        ""
        if budget is None
        else f"reference {before} and {after} ticks, fastest 4000: {budget}; "
    )
    return (
        f"[svcd] swapped netd pid 4 for pid 9: blackout {blackout_us} us "
        f"({steal}{reference}freeze 184 us: map 65, write 110, freeze 8; adopt 9 us: assign 1)\n"
    )


@pytest.fixture
def verdict(tmp_path, capsys):
    def run(text: str, host_ticks: int | None = None) -> tuple[int, str]:
        log = tmp_path / "serial.log"
        log.write_text(text)
        status = blackout_judge.main(str(log), BUDGET_US, host_ticks)
        return status, capsys.readouterr().out

    return run


@pytest.mark.unit
@pytest.mark.parametrize(
    "swaps, passes",
    [
        ([(4000, 0), (4100, 0), (3900, 0)], True),
        # One slow swap, the host's steal inside it covering the excess.
        ([(4000, 0), (28_600, 8_601), (4100, 0)], True),
        # One slow swap on a quiet host: netd's own.
        ([(4000, 0), (28_600, 0), (4100, 0)], False),
        # The steal leaves the swap at the budget.
        ([(4000, 0), (28_600, 8_600), (4100, 0)], False),
        # Every swap slowed by the host, each by what it stole: a loaded host.
        ([(24_491, 9_000), (25_859, 10_000), (20_751, 2_000)], True),
        # A slow netd at full speed: what is left after the steal is over.
        ([(31_000, 9_000), (32_000, 9_000), (30_500, 9_000)], False),
        # The budget itself is over.
        ([(4000, 0), (20_000, 0), (4100, 0)], False),
        # The edit-swap boot's one swap.
        ([(27_346, 12_000)], True),
        ([(27_346, 0)], False),
    ],
)
def test_judge(verdict, swaps, passes):
    status, said = verdict("".join(swapped(*s) for s in swaps))
    assert status == (0 if passes else 1), said
    assert ("FAIL:" in said) != passes
    assert "INCONCLUSIVE" not in said


@pytest.mark.unit
def test_an_excused_swap_is_named(verdict):
    status, said = verdict(swapped(4000, 0) + swapped(28_600, 9_000) + swapped(4100, 0))
    assert status == 0, said
    assert "28600 us" in said and "9000 us" in said, said


@pytest.mark.unit
def test_a_swap_on_a_slow_cpu_is_left_unjudged(verdict):
    status, said = verdict(
        swapped(4000, 0) + swapped(48_000, 0, SLOW) + swapped(4100, 0)
    )
    assert status == 0, said
    assert "48000 us" in said and "unjudged" in said, said
    assert "INCONCLUSIVE" not in said


@pytest.mark.unit
def test_a_judged_swap_still_fails_beside_unjudged_ones(verdict):
    status, said = verdict(
        swapped(48_000, 0, SLOW) + swapped(31_000, 0) + swapped(47_000, 0, SLOW)
    )
    assert status == 1, said


@pytest.mark.unit
def test_no_judged_swap_is_inconclusive_not_a_pass(verdict):
    # A slow netd on a slow host: neither passed nor failed.
    slow = [swapped(b, 2_000, SLOW) for b in (46_870, 31_956, 43_586)]
    status, said = verdict("".join(slow))
    assert status == blackout_judge.EXIT_INCONCLUSIVE, said
    loud = [
        line for line in said.splitlines() if line.startswith("blackout INCONCLUSIVE: ")
    ]
    assert len(loud) == 1, said
    assert "46870" in loud[0] and "11000" in loud[0] and "4100" in loud[0], loud
    assert "FAIL:" not in said


@pytest.mark.unit
def test_a_slow_first_swap_is_judged_against_the_whole_boot(verdict):
    # svcd had no faster reading yet and judged the first swap; the later
    # ones show its CPUs ran three times slower than they could.
    status, said = verdict(
        swapped(29_000, 0, JUDGED, ("115048", "122954"))
        + swapped(9000, 0, JUDGED, ("35856", "37010"))
        + swapped(8800, 0, JUDGED, ("36120", "35990"))
    )
    assert status == 0, said
    assert "29000 us" in said and "unjudged" in said, said


@pytest.mark.unit
def test_a_swap_missing_a_reading_is_left_unjudged(verdict):
    status, said = verdict(
        swapped(4000, 0) + swapped(48_000, 0, SLOW, ("none", "4200")) + swapped(4100, 0)
    )
    assert status == 0, said
    assert "reference none and 4200" in said and "unjudged" in said, said


@pytest.mark.unit
def test_a_boot_slow_throughout_is_judged_against_the_host(verdict):
    # Every reading over four times the host's quiet floor: the boot alone
    # cannot tell.
    boot = [swapped(23_000, 0, JUDGED, ("76000", "82000")) for _ in range(3)]
    assert verdict("".join(boot))[0] == 1
    status, said = verdict("".join(boot), host_ticks=18_000)
    assert status == blackout_judge.EXIT_INCONCLUSIVE, said
    assert "18000" in said, said


@pytest.mark.unit
def test_a_guest_in_its_slower_state_is_judged(verdict):
    # A guest at speed also reads about twice the host's floor.
    status, said = verdict(
        swapped(9000, 0, JUDGED, ("37900", "38200")), host_ticks=18_000
    )
    assert status == 0 and "unjudged" not in said, said


@pytest.mark.unit
def test_the_verdict_says_where_the_fastest_came_from(tmp_path, capsys):
    log = tmp_path / "serial.log"
    log.write_text(swapped(9000, 0, JUDGED, ("30500", "31200")))
    note = "host floor 18300 ticks from the cache, reached by 3 of its 4 runs, this run 46000"
    assert blackout_judge.main(str(log), BUDGET_US, 18_300, note) == 0
    said = capsys.readouterr().out
    assert "fastest 18300 ticks; the boot's 30500, " + note in said, said


@pytest.mark.unit
def test_a_slow_netd_at_speed_fails_beside_the_host_reading(verdict):
    boot = [swapped(31_000, 0, JUDGED, ("36500", "37200")) for _ in range(3)]
    status, said = verdict("".join(boot), host_ticks=36_000)
    assert status == 1, said


@pytest.mark.unit
def test_a_slower_host_reading_changes_nothing(verdict):
    # The host busier than the guest: the boot's own fastest stands.
    text = swapped(29_000, 0, JUDGED, ("115048", "122954")) + swapped(
        9000, 0, JUDGED, ("35856", "37010")
    )
    status, said = verdict(text, host_ticks=90_000)
    assert status == 0, said
    assert "35856 ticks" in said, said


@pytest.mark.unit
def test_a_line_without_a_reference_is_judged(verdict):
    status, said = verdict(
        swapped(4000, 0, None) + swapped(28_600, 0, None) + swapped(4100, 0, None)
    )
    assert status == 1, said


@pytest.mark.unit
def test_steal_outside_the_blackout_excuses_nothing(verdict):
    # swap_check's readings span the whole `svc swap`, not the blackout.
    around = (
        f"[swap_check] cpu 0 steal 5000000000 ns before swap {STEP}\n"
        + swapped(28_600, 0)
        + f"[swap_check] cpu 0 steal 5090000000 ns after swap {STEP}\n"
    )
    status, said = verdict(swapped(4000, 0) + around + swapped(4100, 0))
    assert status == 1, said


@pytest.mark.unit
def test_a_blackout_without_a_steal_reading_is_not_excused(verdict):
    status, said = verdict(swapped(4000, 0) + swapped(28_600, None) + swapped(4100, 0))
    assert status == 1, said


@pytest.mark.unit
def test_a_line_from_the_shell_console_is_judged(verdict):
    # The edit-swap boot's console: CRLF, and the shell's prompt before it.
    line = "indium$ " + swapped(28_600, 0).replace("\n", "\r\n")
    status, said = verdict(line)
    assert status == 1 and "28600 us" in said, said


@pytest.mark.unit
def test_no_blackout_is_a_failure(verdict):
    assert verdict("[svcd] ready\n")[0] == 1
