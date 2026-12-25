#!/usr/bin/env python3
"""Judge storeprobe's marked-service rows (tools/test_service_sched_boot.sh).

Reads a serial log, prints each figure beside the row it is held against and
exits 1 when a row is missing or, with --hold 1, over its limit.
"""

import argparse
import re
import sys

ROW = re.compile(r"^storeprobe: (\S+) iters \d+ median_ns (\d+) p99_ns (\d+) (.*)$")
SHORT_QUIET_NS = "100000"
LONG_QUIET_NS = "2000000"
LOADED_FACTOR = 2


class Row:
    def __init__(self, name, median, p99, extra):
        self.name = name
        self.median = int(median)
        self.p99 = int(p99)
        self.extra = dict(w.split("=", 1) for w in extra.split() if "=" in w)

    def shares_a_cpu(self):
        return self.extra.get("ping_home") == self.extra.get("pong_home")

    def __str__(self):
        return (f"{self.name} median {self.median} ns, p10 {self.extra.get('p10_ns', '?')} ns, "
                f"p90 {self.extra.get('p90_ns', '?')} ns, p99 {self.p99} ns")


def parse(log):
    lines = (line.strip() for line in log.splitlines())
    return [Row(*m.groups()) for m in map(ROW.match, lines) if m]


def best(rows, name, **want):
    """The row of `name` with the least median: a busy host only adds to one."""
    together = want.pop("together", None)
    found = [r for r in rows if r.name == name
             and (together is None or r.shares_a_cpu() == together)
             and all(r.extra.get(k) == v for k, v in want.items())]
    return min(found, key=lambda r: r.median, default=None)


def judge(rows):
    """(report lines, failures over a limit, rows not measured)."""
    report, over, missing = [], [], []

    def need(label, row):
        if row is None:
            missing.append(label)
        return row

    called = need("service-call-idle after 100 us",
                  best(rows, "service-call-idle", think_ns=SHORT_QUIET_NS))
    bare = need("shm-pingpong-park-idle on two CPUs",
                best(rows, "shm-pingpong-park-idle", together=False, think_ns=SHORT_QUIET_NS))
    if called and bare:
        report.append(f"under load, after 100 us: {called}; bare: {bare}")
        if called.median > LOADED_FACTOR * bare.median:
            over.append(f"a call under load took {called.median} ns, "
                        f"over {LOADED_FACTOR} x {bare.median} ns")

    late = need("service-call-idle after 2 ms",
                best(rows, "service-call-idle", think_ns=LONG_QUIET_NS))
    forwarded = need("syscall-forwarded-idle", best(rows, "syscall-forwarded-idle"))
    if late and forwarded:
        report.append(f"under load, after 2 ms: {late}; {forwarded}")

    lent = need("service-park", best(rows, "service-park", together=True))
    plain = need("unmarked-park", best(rows, "unmarked-park", together=True))
    if lent and plain:
        report.append(f"on one CPU: {lent}; unmarked: {plain}")
        if lent.median >= plain.median:
            over.append(f"a lent CPU took {lent.median} ns, not under {plain.median} ns")
    return report, over, missing


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--hold", type=int, choices=(0, 1), default=1)
    ap.add_argument("log")
    args = ap.parse_args()
    with open(args.log, errors="replace") as f:
        text = f.read()
    report, over, missing = judge(parse(text))
    for line in report:
        print(line)
    for name in missing:
        print(f"FAIL: not measured: {name}")
    if missing:
        for line in text.splitlines():
            if "not measured" in line or line.startswith("storeprobe: process"):
                print("  " + line.strip())
    for line in over:
        print(f"{'FAIL' if args.hold else 'not held on this host'}: {line}")
    return 1 if missing or (over and args.hold) else 0


if __name__ == "__main__":
    sys.exit(main())
