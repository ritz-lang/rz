#!/usr/bin/env python3
"""Judge storeprobe's marked-service rows (tools/test_service_sched_boot.sh).

Reads a serial log, prints each figure beside the row it is held against and
exits 1 when a row is missing, when a loaded call's wakes missed their kick,
or, with --hold 1, when a figure is over its limit.

A call under load is a round trip whose request wakes a pong on a CPU that
runs a busy loop: the wake takes that CPU by a kick (proc/table.ritz
wake_word) and pays for the kick's interrupt there. Two rows of it:

- service-call-idle: a marked service over unmarked loops, #7155's kick;
- unmarked-call-idle: an unmarked pong over batch loops, the kick an
  unmarked wake already sent a CPU running batch work. The control: the same
  load and the same path, without the mark.

Each row carries the wakes on pong's CPU during the rally by the path each
took (/sys/cpu/<n>/wakes). A wake that sent no kick to a busy CPU waits for
its tick, milliseconds later, so more than one in a hundred of them is a
missed path: a FAIL on any host, timed or not.

The call is held to twice the bare round trip (shm-pingpong-park-idle, two
CPUs, no load), which pays no kick: a polling CPU sees the request. Over
that, a call within twice the control's took no slower a path than the
control did: the host makes the kick cost that much (AGAST #7511: 35.7 us
against 8.5 us bare under nested KVM on a GitHub runner, every call kicked).
That is INCONCLUSIVE, one `call under load INCONCLUSIVE:` line printed last,
which the gate's summary lists, and the exit is EXIT_INCONCLUSIVE. Over twice
the control as well is a FAIL.
"""

import argparse
import re
import sys
from dataclasses import dataclass, field

ROW = re.compile(r"^storeprobe: (\S+) iters (\d+) median_ns (\d+) p99_ns (\d+) (.*)$")
SHORT_QUIET_NS = "100000"
LONG_QUIET_NS = "2000000"
LOADED_FACTOR = 2
# Wakes on a loaded pong's CPU, in a hundred, that may send no kick: a wake
# that raced the pong's own way to sleep, or one of the kernel's.
UNKICKED_PER_HUNDRED = 1
EXIT_INCONCLUSIVE = 4
PATHS = ("switch", "kick", "wait")


class Row:
    def __init__(self, name, iters, median, p99, extra):
        self.name = name
        self.iters = int(iters)
        self.median = int(median)
        self.p99 = int(p99)
        self.extra = dict(w.split("=", 1) for w in extra.split() if "=" in w)

    def shares_a_cpu(self):
        return self.extra.get("ping_home") == self.extra.get("pong_home")

    def wakes(self):
        """{path: count} of the wakes on pong's CPU; None when unread."""
        counts = {p: self.extra.get(f"pong_wakes_{p}", "") for p in PATHS}
        if not all(v.isdigit() for v in counts.values()):
            return None
        return {p: int(v) for p, v in counts.items()}

    def paths(self):
        w = self.wakes()
        steal = f"{self.extra.get('ping_steal_ns', '?')}/{self.extra.get('pong_steal_ns', '?')}"
        if w is None:
            return f"{self.name}: unread, steal {steal} ns"
        return (f"{self.name}: switch {w['switch']}, kick {w['kick']}, wait {w['wait']}, "
                f"steal {steal} ns")

    def __str__(self):
        return (f"{self.name} median {self.median} ns, p10 {self.extra.get('p10_ns', '?')} ns, "
                f"p90 {self.extra.get('p90_ns', '?')} ns, p99 {self.p99} ns")


@dataclass
class Verdict:
    report: list = field(default_factory=list)          # lines printed whatever the verdict
    over: list = field(default_factory=list)            # figures over a limit (held with --hold 1)
    wrong: list = field(default_factory=list)           # always failures: a missed path
    missing: list = field(default_factory=list)         # rows or readings not measured
    inconclusive: list = field(default_factory=list)    # the host too slow to judge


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


def check_kicked(v, row):
    """A loaded call's wakes on pong's busy CPU each sent a kick."""
    w = row.wakes()
    if w is None:
        v.missing.append(f"wake paths of {row.name}")
        return
    woken = sum(w.values())
    if w["wait"] * 100 > UNKICKED_PER_HUNDRED * max(woken, row.iters):
        v.wrong.append(f"{row.name}: {w['wait']} of {woken} wakes on pong's CPU sent no kick")


def judge_loaded(v, called, bare, control):
    v.report.append(f"under load, after 100 us: {called}; bare: {bare}; control: {control}")
    v.report.append(f"wake paths on pong's CPU, steal ping/pong: {called.paths()}; {control.paths()}")
    check_kicked(v, called)
    check_kicked(v, control)
    if called.median <= LOADED_FACTOR * bare.median:
        return
    if called.median <= LOADED_FACTOR * control.median:
        v.inconclusive.append(
            f"call under load INCONCLUSIVE: a call took {called.median} ns, over {LOADED_FACTOR} x "
            f"{bare.median} ns bare, and an unmarked call over batch loops took {control.median} ns: "
            f"the kick to a busy CPU costs this host that much")
        return
    v.over.append(f"a call under load took {called.median} ns, over {LOADED_FACTOR} x {bare.median} ns "
                  f"bare and {LOADED_FACTOR} x {control.median} ns for an unmarked call over batch loops")


def judge(rows):
    v = Verdict()

    def need(label, row):
        if row is None:
            v.missing.append(label)
        return row

    called = need("service-call-idle after 100 us",
                  best(rows, "service-call-idle", think_ns=SHORT_QUIET_NS))
    bare = need("shm-pingpong-park-idle on two CPUs",
                best(rows, "shm-pingpong-park-idle", together=False, think_ns=SHORT_QUIET_NS))
    control = need("unmarked-call-idle after 100 us",
                   best(rows, "unmarked-call-idle", think_ns=SHORT_QUIET_NS))
    if called and bare and control:
        judge_loaded(v, called, bare, control)

    late = need("service-call-idle after 2 ms",
                best(rows, "service-call-idle", think_ns=LONG_QUIET_NS))
    forwarded = need("syscall-forwarded-idle", best(rows, "syscall-forwarded-idle"))
    if late and forwarded:
        v.report.append(f"under load, after 2 ms: {late}; {forwarded}")

    lent = need("service-park", best(rows, "service-park", together=True))
    plain = need("unmarked-park", best(rows, "unmarked-park", together=True))
    if lent and plain:
        v.report.append(f"on one CPU: {lent}; unmarked: {plain}")
        if lent.median >= plain.median:
            v.over.append(f"a lent CPU took {lent.median} ns, not under {plain.median} ns")
    return v


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--hold", type=int, choices=(0, 1), default=1)
    ap.add_argument("log")
    args = ap.parse_args(argv)
    with open(args.log, errors="replace") as f:
        text = f.read()
    v = judge(parse(text))
    for line in v.report:
        print(line)
    for name in v.missing:
        print(f"FAIL: not measured: {name}")
    if v.missing:
        for line in text.splitlines():
            if "not measured" in line or line.startswith("storeprobe: process"):
                print("  " + line.strip())
    for line in v.wrong:
        print(f"FAIL: {line}")
    for line in v.over:
        print(f"{'FAIL' if args.hold else 'not held on this host'}: {line}")
    if not args.hold:
        for line in v.inconclusive:
            print(f"not held on this host: {line}")
    if v.missing or v.wrong or (v.over and args.hold):
        return 1
    if v.inconclusive and args.hold:
        for line in v.inconclusive:
            print(line)
        return EXIT_INCONCLUSIVE
    return 0


if __name__ == "__main__":
    sys.exit(main())
