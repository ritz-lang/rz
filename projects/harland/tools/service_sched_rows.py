#!/usr/bin/env python3
"""Judge storeprobe's marked-service rows (tools/test_service_sched_boot.sh).

Reads a serial log, prints each figure beside the row it is held against and
exits 1 when a row is missing, when the loaded call's wakes missed their
kick, or, with --hold 1, when a figure is over its limit.

The call under load (service-call-idle) is a round trip whose request wakes
a marked service on a CPU that runs a busy loop: the wake takes that CPU by
#7155's kick (proc/table.ritz wake_word), an IPI. The row carries the wakes
on the service's CPU during the rally by path (/sys/cpu/<n>/wakes) and the
kick IPIs it took, timed from the sender's TSC just before the ICR write to
the handler's entry, by where each landed (/sys/cpu/<n>/kicks).

- A wake that sent no kick to a busy CPU waits for its tick, milliseconds
  later, so more than one in a hundred of them is a missed path: a FAIL on
  any host, timed or not.
- The call is held to twice the bare round trip (shm-pingpong-park-idle, two
  CPUs, no load), which pays no IPI: the polling pong sees the request.
- Over that, the host is the cause only when the kick's delivery accounts
  for the excess: call - 2 x bare within KICK_FACTOR x the rally's mean kick
  into user code (interrupts were on there, so that time is the host's
  delivery of an IPI to a running vCPU, none of this kernel's). That is
  INCONCLUSIVE, one `call under load INCONCLUSIVE:` line printed last, which
  the gate's summary lists, and the exit is EXIT_INCONCLUSIVE. Otherwise a
  FAIL. AGAST #7511: on a GitHub runner's nested KVM a call took 25 us
  against 5.8 us bare, every call kicked, each kick 14 us to deliver.

What this cannot tell: a delay this kernel adds to every kick before the
TSC is read slows the bare round trip too, which then raises its own limit,
and a delay between the ICR write and the read counts as the host's.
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
# How many times its mean kick delivery the call's excess over its limit may
# be and still be the host's, as a fraction. Each kick also costs the target
# its interrupt's entry and EOI, which the delivery time does not show; on
# GitHub's nested KVM (run 52288777475) the excess was 0.89 to 1.01 times
# the delivery.
KICK_FACTOR = (3, 2)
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

    def kicks(self, landing):
        """(taken, ns in all) of the kicks into `landing` on pong's CPU; None when unread."""
        taken = self.extra.get(f"pong_kicks_{landing}", "")
        ns = self.extra.get(f"pong_kicks_{landing}_ns", "")
        if not (taken.isdigit() and ns.isdigit()):
            return None
        return int(taken), int(ns)

    def kick_mean(self):
        """The mean ns of a kick into user code on pong's CPU; None when none was."""
        user = self.kicks("user")
        if user is None or user[0] == 0:
            return None
        return user[1] // user[0]

    def paths(self):
        w = self.wakes()
        wakes = "unread" if w is None else f"switch {w['switch']}, kick {w['kick']}, wait {w['wait']}"
        landed = []
        for landing, words in (("user", "into user code"), ("kernel", "into the kernel")):
            k = self.kicks(landing)
            landed.append(f"{words} ?" if k is None else
                          f"{words} {k[0]} x {k[1] // k[0] if k[0] else 0} ns")
        steal = f"{self.extra.get('ping_steal_ns', '?')}/{self.extra.get('pong_steal_ns', '?')}"
        return f"wake paths on pong's CPU: {wakes}; kicks {', '.join(landed)}; steal ping/pong {steal} ns"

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


def judge_loaded(v, called, bare):
    v.report.append(f"under load, after 100 us: {called}; bare: {bare}")
    v.report.append(called.paths())
    check_kicked(v, called)
    if called.kicks("user") is None:
        v.missing.append(f"kick times of {called.name}")
        return
    limit = LOADED_FACTOR * bare.median
    excess = called.median - limit
    kick = called.kick_mean()
    num, den = KICK_FACTOR
    if kick is None:
        ratio = "no kick into user code"
    else:
        ratio = f"excess/kick {excess / kick:.2f}" if kick else "excess/kick -"
    shown = "?" if kick is None else kick
    v.report.append(f"call {called.median} ns, bare {bare.median} ns, kick {shown} ns, {ratio}")
    if excess <= 0:
        return
    over = f"a call under load took {called.median} ns, {excess} ns over {LOADED_FACTOR} x {bare.median} ns bare"
    if kick is None:
        v.over.append(f"{over}, and no kick into user code timed the host's delivery")
    elif excess * den <= num * kick:
        v.inconclusive.append(
            f"call under load INCONCLUSIVE: a call took {called.median} ns, {excess} ns over "
            f"{LOADED_FACTOR} x {bare.median} ns bare, within {num / den:g} x the {kick} ns this host "
            f"took to deliver each kick to a busy CPU")
    else:
        v.over.append(f"{over}, more than {num / den:g} x the {kick} ns each kick took to reach a busy CPU")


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
    if called and bare:
        judge_loaded(v, called, bare)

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
