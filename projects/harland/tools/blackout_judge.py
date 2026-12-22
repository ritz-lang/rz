#!/usr/bin/env python3
"""blackout_judge.py LOG BUDGET_US: hold netd's live swaps to the blackout budget.

A loaded host can stop a vCPU in the middle of a swap, so one blackout does
not tell netd's work from the host's. A blackout over the budget passes only
when both hold:

- the median blackout of the boot is under the budget: more work in netd
  slows every swap, the host slows some;
- the host took at least the excess from CPU 0 during that swap, by the
  steal time swap_check read before and after it. On a quiet host nothing is
  excused.

Prints a FAIL line for each blackout that does not pass and a note for each
one excused; exits 1 on any FAIL, or when LOG has no swap.
"""

import re
import sys
from dataclasses import dataclass
from pathlib import Path

LINE = re.compile(
    r"^\[swap_check\] cpu 0 steal (?P<before>\d+) ns before swap \S+"
    r"|^\[svcd\] swapped netd pid \d+ for pid \d+: blackout (?P<blackout>\d+) us"
    r"|^\[swap_check\] cpu 0 steal (?P<after>\d+) ns after swap \S+",
    re.M,
)


@dataclass
class Swap:
    blackout_us: int
    stolen_us: float = 0.0  # from CPU 0, over the whole swap


def swaps_in(text: str) -> list[Swap]:
    swaps: list[Swap] = []
    before = None
    pending = None  # the swap whose closing reading has not come yet
    for m in LINE.finditer(text):
        if m["before"]:
            before, pending = int(m["before"]), None
        elif m["blackout"]:
            pending = Swap(int(m["blackout"]))
            swaps.append(pending)
        elif pending is not None and before is not None:
            pending.stolen_us = (int(m["after"]) - before) / 1000
    return swaps


def main(log: str, budget_us: int) -> int:
    swaps = swaps_in(Path(log).read_text(errors="replace"))
    if not swaps:
        print("FAIL: no blackout to judge")
        return 1
    # The upper middle of an even count.
    median = sorted(s.blackout_us for s in swaps)[len(swaps) // 2]
    ok = True
    if median >= budget_us:
        print(f"FAIL: the median blackout, {median} us, is over the {budget_us} us budget")
        ok = False
    for s in swaps:
        excess = s.blackout_us - budget_us
        if excess < 0:
            continue
        seen = f"a blackout of {s.blackout_us} us is over the {budget_us} us budget"
        took = f"the host took {s.stolen_us:.0f} us from CPU 0 during the swap"
        if s.stolen_us >= max(excess, 1):
            print(f"  {seen}; {took}")
        else:
            print(f"FAIL: {seen}, and {took}")
            ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1], int(sys.argv[2])))
