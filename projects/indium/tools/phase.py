#!/usr/bin/env python3
"""phase.py - the build timeline's stamp for make and the stager.

`rz build` starts each line with `[+S.mmms] `, the time since the build's
origin. This helper gives the Makefile's `===` phase lines and
indium_build.py's the same stamp against the same origin:

  phase.py origin        print the origin to export as RZ_TIMING_ORIGIN:
                         the inherited one, else CLOCK_MONOTONIC now (ns)
  phase.py say TEXT...   print TEXT, stamped
  phase.py now           print CLOCK_MONOTONIC now (ns): a phase's start
  phase.py took NAME START_NS
                         print `NAME S.mmms`, the time since START_NS: one
                         line of the times file `summary` reads
  phase.py summary NAME TIMES LOG
                         print the stamped run summary: the package and
                         target counts with reused/rebuilt from rz's `⏱`
                         lines in LOG, the ten slowest targets, and the ten
                         slowest packages from TIMES

CLOCK_MONOTONIC is one clock for the whole machine, so make, the stager and
every `rz build` share the timeline. RZ_TIMING=0 prints the text unstamped.
"""

import os
import re
import sys
import time

NANOS_PER_MILLI = 1_000_000
SLOWEST_SHOWN = 10

STAMP_RE = re.compile(r"^\[\+\d+\.\d{3}s\] ")
COUNTS_RE = re.compile(
    r"⏱ (\S+): (\d+) targets?, (\d+) reused, (\d+) rebuilt in ([\d.]+)s$")
SLOWEST_RE = re.compile(r"⏱ slowest: (.*)$")


def timing_on(env: dict) -> bool:
    return env.get("RZ_TIMING", "1") != "0"


def origin(env: dict, now: int) -> int:
    """The exported origin when it is an earlier reading of this clock."""
    text = env.get("RZ_TIMING_ORIGIN", "")
    try:
        value = int(text)
    except ValueError:
        return now
    return value if 0 <= value <= now else now


def seconds(nanos: int) -> str:
    """`nanos` as seconds to the millisecond, truncated, as rz prints it."""
    millis = max(nanos, 0) // NANOS_PER_MILLI
    return f"{millis // 1000}.{millis % 1000:03d}"


def stamp(env: dict, now: int) -> str:
    if not timing_on(env):
        return ""
    return f"[+{seconds(now - origin(env, now))}s] "


def slowest(pairs: list[tuple[str, float]]) -> str:
    """The SLOWEST_SHOWN slowest `name seconds` pairs, slowest first."""
    top = sorted(pairs, key=lambda p: -p[1])[:SLOWEST_SHOWN]
    return ", ".join(f"{name} {secs:.3f}s" for name, secs in top)


def summary(name: str, times: list[str], log: list[str],
            wall: int | None = None) -> list[str]:
    """The run summary from the times file and the build log, unstamped. It
    took `wall` nanoseconds; None when its packages ran one after another,
    so their times add up to it."""
    packages = []
    for line in times:
        parts = line.split()
        if len(parts) == 2:
            packages.append((parts[0], float(parts[1])))
    targets = reused = rebuilt = 0
    slow: list[tuple[str, float]] = []
    for raw in log:
        line = STAMP_RE.sub("", raw.rstrip("\n"))
        m = COUNTS_RE.match(line)
        if m:
            targets += int(m.group(2))
            reused += int(m.group(3))
            rebuilt += int(m.group(4))
            continue
        m = SLOWEST_RE.match(line)
        if m:
            for item in m.group(1).split(", "):
                target, _, secs = item.rpartition(" ")
                if target and secs.endswith("s"):
                    slow.append((target, float(secs[:-1])))
    total = f"{sum(secs for _, secs in packages):.3f}" if wall is None else seconds(wall)
    out = [f"⏱ {name}: {len(packages)} packages, {targets} targets, "
           f"{reused} reused, {rebuilt} rebuilt in {total}s"]
    if slow:
        out.append(f"⏱ slowest targets: {slowest(slow)}")
    if packages:
        out.append(f"⏱ slowest packages: {slowest(packages)}")
    return out


def read_lines(path: str) -> list[str]:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.readlines()
    except OSError:
        return []


def main(argv: list[str]) -> int:
    env = dict(os.environ)
    now = time.monotonic_ns()
    if len(argv) >= 2 and argv[1] == "origin":
        print(origin(env, now))
        return 0
    if len(argv) == 2 and argv[1] == "now":
        print(now)
        return 0
    if len(argv) == 5 and argv[1] == "summary":
        if not timing_on(env):
            return 0
        for line in summary(argv[2], read_lines(argv[3]), read_lines(argv[4])):
            print(stamp(env, time.monotonic_ns()) + line, flush=True)
        return 0
    if len(argv) >= 2 and argv[1] == "say":
        print(stamp(env, now) + " ".join(argv[2:]), flush=True)
        return 0
    if len(argv) == 4 and argv[1] == "took":
        try:
            start = int(argv[3])
        except ValueError:
            print(f"phase.py: not a clock reading: {argv[3]}", file=sys.stderr)
            return 2
        print(f"{argv[2]} {seconds(now - start)}")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
