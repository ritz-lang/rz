"""The live-swap boot's blackout judge (projects/harland/tools/blackout_judge.py):
the host's load may excuse one slow swap, never a slow netd."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "harland" / "tools"))
import blackout_judge  # noqa: E402

BUDGET_US = 20_000
STEP = "/test/netd_signed"


def swap(k: int, blackout_us: int, stolen_us: int) -> str:
    start = k * 5_000_000_000
    return (
        f"[swap_check] cpu 0 steal {start} ns before swap {STEP}\n"
        f"[svcd] swapped netd pid 4 for pid 9: blackout {blackout_us} us (freeze 184 us; adopt 9 us)\n"
        f"[swap_check] cpu 0 steal {start + stolen_us * 1000} ns after swap {STEP}\n"
    )


@pytest.fixture
def verdict(tmp_path, capsys):
    def run(text: str) -> tuple[int, str]:
        log = tmp_path / "serial.log"
        log.write_text(text)
        return blackout_judge.main(str(log), BUDGET_US), capsys.readouterr().out

    return run


@pytest.mark.unit
@pytest.mark.parametrize(
    "swaps, passes",
    [
        ([(4000, 0), (4100, 0), (3900, 0)], True),
        # One slow swap, and the host took what it is over by.
        ([(8000, 90_000), (28_600, 90_000), (9000, 90_000)], True),
        # One slow swap on a quiet host: netd's own.
        ([(4000, 0), (28_600, 0), (4100, 0)], False),
        # The host took less than the excess.
        ([(4000, 0), (28_600, 8_599), (4100, 0)], False),
        ([(4000, 0), (28_600, 8_600), (4100, 0)], True),
        # Two of three slow: the median is over, whatever the host took.
        ([(4000, 90_000), (21_000, 90_000), (22_000, 90_000)], False),
        # The budget itself is over.
        ([(4000, 0), (20_000, 0), (4100, 0)], False),
        # The middle of two is the slower one.
        ([(4000, 90_000), (21_000, 90_000)], False),
    ],
)
def test_judge(verdict, swaps, passes):
    status, said = verdict("".join(swap(k, *s) for k, s in enumerate(swaps, 1)))
    assert (status == 0) == passes, said
    assert ("FAIL:" in said) != passes


@pytest.mark.unit
def test_steal_between_swaps_excuses_nothing(verdict):
    status, said = verdict(swap(1, 4000, 0) + swap(2, 28_600, 0) + swap(3, 4000, 0))
    assert status == 1, said


@pytest.mark.unit
def test_steal_during_a_refused_swap_excuses_nothing(verdict):
    refused = (
        "[swap_check] cpu 0 steal 6000000000 ns before swap refused:/test/netd_strict\n"
        "[swap_check] cpu 0 steal 7000000000 ns after swap refused:/test/netd_strict\n"
    )
    status, said = verdict(swap(1, 28_600, 0) + refused + swap(2, 4000, 0) + swap(3, 4000, 0))
    assert status == 1, said


@pytest.mark.unit
def test_a_blackout_without_steal_readings_is_not_excused(verdict):
    slow = "[svcd] swapped netd pid 4 for pid 9: blackout 28600 us (freeze 1 us)\n"
    status, said = verdict(swap(1, 4000, 90_000) + slow + swap(3, 4000, 90_000))
    assert status == 1, said


@pytest.mark.unit
def test_no_blackout_is_a_failure(verdict):
    assert verdict("[svcd] ready\n")[0] == 1
