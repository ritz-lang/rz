#!/usr/bin/env python3
"""blackout_judge.py LOG BUDGET_US [HOST_TICKS [HOST_NOTE]]: hold netd's live swaps to the blackout budget.

svcd logs two readings beside each blackout (svc/src/svcd_blackout.ritz):

- CPU 0's steal inside it. CPU 0 runs every syscall the swap makes, so that
  steal is the host's share of the blackout; the rest is netd's.
- Whether the swap's CPUs ran at speed: a fixed workload (ritzlib.speed)
  timed on the live netd's CPU just before the Freeze and on the
  successor's just after its answer, against the boot's fastest reading.
  A host that slows a vCPU without taking it shows no steal, so a swap is
  judged only when both readings are within SLOW_FACTOR of the fastest
  reading of the whole boot. svcd judges each swap as it happens, against
  the fastest so far, to decide whether to repeat it; this judge has the
  whole boot, so a slow first swap is not judged against itself.

HOST_TICKS, the host's floor (host_speed.py: the median of its CPUs, the
quietest its cache agrees on), lowers the fastest when the whole boot ran
slow, which the boot's readings alone cannot show. A floor too fast for
the guest leaves real failures unjudged, so INCONCLUSIVE, never passed.
HOST_NOTE, where the floor came from, is printed with the fastest so a
verdict can be explained from its log.

Each judged swap's blackout less its steal must be under the budget. An
unjudged swap is named and left out. When no swap is judged, the budget is
neither met nor missed: one `blackout INCONCLUSIVE:` line gives the numbers,
which the gate's summary lists, and the exit is EXIT_INCONCLUSIVE. A line
without the readings is judged, and excused nothing it does not show.

Exits 0 when every judged swap is under the budget, 1 on a FAIL or when LOG
has no swap, EXIT_INCONCLUSIVE when no swap was judged.
"""

import re
import sys
from dataclasses import dataclass
from pathlib import Path

EXIT_INCONCLUSIVE = 4
# A reading over this many times the fastest is slow. On a 13th-gen Core
# host a guest at speed reads in two states, about 1.1 and 2.1 times the
# host's quiet floor; a boot slowed by a loaded host reads 3.5 times it and
# more. svcd repeats a swap at twice its own fastest, which errs toward an
# extra swap.
SLOW_FACTOR = 2.5

SWAPPED = re.compile(
    r"\[svcd\] swapped netd pid \d+ for pid \d+: blackout (?P<blackout>\d+) us \("
    r"(?:cpu 0 steal (?P<steal>\d+) us; )?"
    r"(?:reference (?P<before>\w+) and (?P<after>\w+) ticks, fastest (?P<fastest>\w+): "
    r"(?P<budget>judged|inconclusive); )?",
)


@dataclass
class Swap:
    blackout_us: int
    stolen_us: int  # from CPU 0, inside the blackout
    # The speed readings before and after, None for one svcd could not take;
    # no list at all for a line without them.
    readings: list[int | None] | None

    @property
    def netd_us(self) -> int:
        return self.blackout_us - self.stolen_us

    def at_speed(self, fastest: int | None) -> bool:
        """Whether both readings are within SLOW_FACTOR of the fastest."""
        if self.readings is None:
            return True
        if fastest is None or None in self.readings:
            return False
        return all(r <= SLOW_FACTOR * fastest for r in self.readings)

    def numbers(self) -> str:
        if self.readings is None:
            reference = "no reference"
        else:
            before, after = (str(r) if r is not None else "none" for r in self.readings)
            reference = f"reference {before} and {after} ticks"
        return f"{self.blackout_us} us, steal {self.stolen_us} us, {reference}"


def ticks(word: str) -> int | None:
    return int(word) if word.isdigit() else None


def swaps_in(text: str) -> list[Swap]:
    found = []
    for m in SWAPPED.finditer(text):
        readings = None
        if m["budget"]:
            readings = [ticks(m["before"]), ticks(m["after"])]
        found.append(Swap(int(m["blackout"]), int(m["steal"] or 0), readings))
    return found


def fastest_of(swaps: list[Swap], host_ticks: int | None = None) -> int | None:
    """The fastest of the boot's speed readings and the host's, None when there is none."""
    seen = [r for s in swaps for r in (s.readings or []) if r is not None]
    if host_ticks is not None:
        seen.append(host_ticks)
    return min(seen, default=None)


def main(
    log: str, budget_us: int, host_ticks: int | None = None, host_note: str = ""
) -> int:
    swaps = swaps_in(Path(log).read_text(errors="replace"))
    if not swaps:
        print("FAIL: no blackout to judge")
        return 1
    fastest = fastest_of(swaps, host_ticks)
    boot = fastest_of(swaps)
    host = "no host reading" if host_ticks is None else f"{host_note or host_ticks}"
    print(f"  speed: fastest {fastest} ticks; the boot's {boot}, {host}")
    judged = [s for s in swaps if s.at_speed(fastest)]
    for s in swaps:
        if not s.at_speed(fastest):
            print(
                f"  a blackout of {s.numbers()}: unjudged, a CPU ran over"
                f" {SLOW_FACTOR} times the fastest, {fastest} ticks"
            )
    if not judged:
        print(
            f"blackout INCONCLUSIVE: no swap ran at speed (fastest {fastest} ticks):"
            f" {'; '.join(s.numbers() for s in swaps)}"
        )
        return EXIT_INCONCLUSIVE
    ok = True
    for s in judged:
        if s.blackout_us < budget_us:
            continue
        seen = f"a blackout of {s.blackout_us} us, {s.stolen_us} us of it CPU 0's steal"
        if s.netd_us < budget_us:
            print(f"  {seen}: {s.netd_us} us is under the {budget_us} us budget")
        else:
            print(f"FAIL: {seen}: {s.netd_us} us is over the {budget_us} us budget")
            ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4, 5):
        sys.exit(__doc__)
    host = int(sys.argv[3]) if len(sys.argv) >= 4 else None
    note = sys.argv[4] if len(sys.argv) == 5 else ""
    sys.exit(main(sys.argv[1], int(sys.argv[2]), host, note))
