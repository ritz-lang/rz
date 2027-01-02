"""What the host reads in a boot suite's serial log beyond the exit codes.

init passes a test when its program exits with the status its manifest
names. Some of what a test proves never reaches that status: which vCPUs a
guest's threads ran on, that a refused read printed nothing secret, that no
Linux call was answered ENOSYS. boot_suite.py hands such a test's log to its
check here, keyed `suite/test`; a check returns what is wrong, one line a
problem, and any problem fails the test.

A check in BOOT_CHECKS, keyed by suite, reads what the kernel printed
before the suite began: its boot self-tests, which run when the boot has the
kernel word `vm-test`.
"""

from __future__ import annotations

import os
import re
import statistics
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import lx_hosted
import vcpu_steal


@dataclass(frozen=True)
class Skip:
    """A check a test's log shows cannot apply on this host, and why: the
    host prints it and ends the test's log with it, and the test passes."""
    what: str
    why: str

    def __str__(self) -> str:
        return f"skipped {self.what}: {self.why}"


@dataclass(frozen=True)
class Inconclusive:
    """A check the host was too slow to judge either way, and its numbers:
    the host prints it under the test's key, ends the test's log with it and
    the test passes, but the gate's summary lists it by name, never as a
    plain pass (projects/ritz/tools/ci_local.py)."""
    what: str
    why: str

    def __str__(self) -> str:
        return f"INCONCLUSIVE {self.what}: {self.why}"


@dataclass(frozen=True)
class Figure:
    """A measurement a passing check reports: the host prints it under the
    test's key and ends the test's log with it, and it fails nothing."""
    what: str
    value: str

    def __str__(self) -> str:
        return f"{self.what}: {self.value}"


# A test's log to what the host finds wrong with it, and what it skipped or
# could not judge.
Check = Callable[[list[str]], list["str | Skip | Inconclusive | Figure"]]

# smptest: four CPU-bound workers on four vCPUs take under this per mille of
# their time on one. 250 is a perfect quarter and vCPUs that took turns
# measure 1000. Each vCPU is a QEMU thread, and one of them can run ~1.7x
# slower than the rest on a loaded or hybrid host.
SCALE_LIMIT = 500
# Over SCALE_LIMIT, the guest is judged against the host's control
# (host_four_cpus): within CONTROL_FACTOR times what four busy host processes
# took, the limit's own slack over a perfect 250, the host was too slow to
# judge it. GitHub's runners, four CPUs on two cores, measure 440 to 520 there.
CONTROL_FACTOR = 2
# Four workers at or over this per mille fail whatever the host: vCPUs that
# took turns, as one vCPU running all four does, measure 1000.
TURNS_LIMIT = 850
# A worker on four vCPUs does a quarter of the one-vCPU run's work. One that
# took under a third of its share, 3x for the host's core speeds, was timed by
# a guest clock running at another rate.
CLOCK_FACTOR = 3
# How lx drove the vCPUs (libvm Drive.name), from its exit report. The lx
# suite's machine (-smp 6) gives each of the four vCPUs a runner CPU of its
# own, so on SVM the drive is at-once and the speed-up is held to its limit.
# On VMX, VcpuStart is not there and the vCPUs take turns on lx's own thread
# (here), so the speed-up is skipped. in-turn, runners with fewer CPUs than
# vCPUs, means runner placement regressed on that machine: a problem.
AT_ONCE = "at-once"
HERE = "here"
IN_TURN = "in-turn"
# The four-vCPU run's report: its `smp: work 4 4`, smptest's last lines, then lx's.
_FOUR_DRIVE = re.compile(r"^smp: work 4 4 \d+\n(?:smp: .*\n)*lx: vm exits \d+ net \w+ drive (\S+)$", re.M)
# host_four_cpus: each busy process counts to this, about half a second on
# one CPU of a runner, and the figure is the median of this many runs.
_CONTROL_COUNT = 8_000_000
_CONTROL_RUNS = 3
# One busy process: sleeps until the start time in argv[1], counts to argv[2],
# prints how long the count took.
_BUSY = """import sys, time
time.sleep(max(0.0, float(sys.argv[1]) - time.time()))
t = time.perf_counter()
n = 0
for i in range(int(sys.argv[2])):
    n += i
print(time.perf_counter() - t)
"""


def _busy_secs(processes: int) -> float:
    """The longest any of `processes` busy processes, started together, took."""
    start = repr(time.time() + 0.3)
    procs = [subprocess.Popen([sys.executable, "-I", "-c", _BUSY, start, str(_CONTROL_COUNT)],
                              stdout=subprocess.PIPE, text=True) for _ in range(processes)]
    return max(float(p.communicate()[0]) for p in procs)


def host_four_cpus() -> int:
    """What four busy processes beside each other on this host take, per
    mille of their time one after another, as smptest's figure is: 250 is
    four CPUs of their own, 1000 is one. The median of _CONTROL_RUNS runs."""
    runs = []
    for _ in range(_CONTROL_RUNS):
        alone = _busy_secs(1)
        runs.append(round(_busy_secs(4) * 1000 / (4 * alone)))
    return int(statistics.median(runs))


# VM exits of `smptest idle`, all vCPUs together. A vCPU asleep makes none, so
# the count is the test's own calls and IPIs, ~950 whatever the host's load;
# one vCPU kept awake by an IPI it never takes makes over ten thousand.
IDLE_EXITS_MAX = 3000
# Fewer checks than this and ptracetest, or gdbtest, stopped short of its
# list.
PTRACE_CHECKS_MIN = 53
GDBTEST_CHECKS_MIN = 66
# The same for avxtest on a CPU with AVX; without, it has one check.
AVX_CHECKS_MIN = 23
# Fewer checks than this and c6test stopped short of its list.
CALLS_MIN = 50
# The same for c6test's root pass (`c6test root`, run by c6init as root).
ROOT_CALLS_MIN = 10
# The same for c6test's bound pass (`c6test bound`, run in a root with /tmp
# bound at /bound).
BOUND_CALLS_MIN = 2
# The same for its exec pass on four vCPUs (`c6test exec-smp`).
SMP_CALLS_MIN = 17
# c6test's root pass times the slowest short and long path walks, each a
# stall of every vCPU as a walk holds the kernel lock. A run without them
# skipped the long paths.
_WORST_WALKS = ("short", "long")


def in_order(log: Sequence[str], marks: Sequence[str]) -> list[str]:
    """The first of `marks`, regexes that each match one whole line, that
    is not in `log` after the one before it; [] when all are, in order."""
    at = 0
    for mark in marks:
        found = next((i for i in range(at, len(log)) if re.fullmatch(mark, log[i])), None)
        if found is None:
            return [f"no line {mark!r}" + (" after the marks before it" if at else "")]
        at = found + 1
    return []


def absent(log: Sequence[str], words: Sequence[str]) -> list[str]:
    """A problem for each line of `log` that holds one of `words`."""
    return [f"found {line!r}" for line in log if any(w in line for w in words)]


# What no lx test may print: each backend's report of a VM it ended (svm's
# end_vm; vmx's vmx_end and program_vcpu), and lx's of a guest that halted
# for good: the cause lxk left (libvm error.ritz describe_stop) and libvm's
# own halt paths (guest.ritz SPUN, NO_RESUME, NO_SUCH_VCPU).
_LX_BAD = (
    "[vm] exit",
    "[vm] vmx exit ",
    "[vm] vmx program failed: ",
    "lx: the guest kernel stopped: ",
    "lx: the guest kept parking with nothing to serve",
    "lx: the guest parked without a resume address",
    "lx: the host named a vCPU the guest does not have",
)


def _lx(marks: Sequence[str], bad: Sequence[str] = ()) -> Check:
    return lambda log: absent(log, [*_LX_BAD, *bad]) + in_order(log, marks)


def _lx_calls(log: list[str]) -> list[str]:
    problems = absent(log, [*_LX_BAD, "enosys ", " FAIL "])
    for walk in _WORST_WALKS:
        if not any(re.fullmatch(rf"c6: {walk} paths: worst walk took \d+ us", line) for line in log):
            problems.append(f"no `c6: {walk} paths: worst walk took N us` line: c6test skipped the long paths")
    done = next((m for line in log if (m := re.fullmatch(r"c6: done (\d+)/(\d+)", line))), None)
    if done is None:
        return [*problems, "c6test did not finish"]
    if done[1] != done[2] or int(done[2]) < CALLS_MIN:
        problems.append(f"c6test passed {done[1]} of {done[2]}, of at least {CALLS_MIN}")
    root = next((m for line in log if (m := re.fullmatch(r"c6: root done (\d+)/(\d+)", line))), None)
    if root is None:
        return [*problems, "c6test's root pass did not finish"]
    if root[1] != root[2] or int(root[2]) < ROOT_CALLS_MIN:
        problems.append(f"c6test's root pass passed {root[1]} of {root[2]}, of at least {ROOT_CALLS_MIN}")
    bound = next((m for line in log if (m := re.fullmatch(r"c6: bound done (\d+)/(\d+)", line))), None)
    if bound is None:
        return [*problems, "c6test's bound pass did not finish"]
    if bound[1] != bound[2] or int(bound[2]) < BOUND_CALLS_MIN:
        problems.append(f"c6test's bound pass passed {bound[1]} of {bound[2]}, of at least {BOUND_CALLS_MIN}")
    smp = next((m for line in log if (m := re.fullmatch(r"c6: exec-smp done (\d+)/(\d+)", line))), None)
    if smp is None:
        return [*problems, "c6test's exec-smp pass did not finish"]
    if smp[1] != smp[2] or int(smp[2]) < SMP_CALLS_MIN:
        problems.append(f"c6test's exec-smp pass passed {smp[1]} of {smp[2]}, of at least {SMP_CALLS_MIN}")
    return problems + _skips_never_run(log)


def _lx_checklist(program: str, tag: str, least: int) -> Check:
    """The check of a guest program that prints `<tag>: <name> ok` per check
    and `<tag>: done <passed>/<checks>` last: all of at least `least`
    passed, and no FAIL."""
    def check(log: list[str]) -> list[str]:
        problems = absent(log, [*_LX_BAD, "enosys ", " FAIL "])
        done = next((m for line in log if (m := re.fullmatch(rf"{tag}: done (\d+)/(\d+)", line))), None)
        if done is None:
            return [*problems, f"{program} did not finish"]
        if done[1] != done[2] or int(done[2]) < least:
            problems.append(f"{program} passed {done[1]} of {done[2]}, of at least {least}")
        return problems
    return check


def lx_avx(log: list[str]) -> list[str]:
    """avxtest's list, as long as the guest's CPU calls for, then the two
    guests that held different registers at once."""
    bare = "avx: no AVX, and CPUID says so ok" in log
    problems = _lx_checklist("avxtest", "avx", 1 if bare else AVX_CHECKS_MIN)(log)
    return problems + in_order(log, [
        r"avx: done \d+/\d+", r"smpinit: lx exited 0", r"smpinit: lx exited 0",
        r"smpinit: the guest beside it exited 0"])


# What lx_fixtures.py's GDB_RUN prints on Linux: gdbprog's own run, then
# gdb's session with the committed gdbprog, its addresses fixed.
_GDB_SESSION = [
    r"x=3", r"prog-exit 3",
    r"Breakpoint 1 at 0x4011a7: file gdbprog\.c, line 11\.",
    r"Breakpoint 1, add \(a=1, b=2\) at gdbprog\.c:11",
    r"11\s+int add\(int a, int b\) \{ return a \+ b; \}",
    r"#0  add \(a=1, b=2\) at gdbprog\.c:11",
    r"#1  0x00000000004011cb in main \(\) at gdbprog\.c:14",
    r"0x00000000004011aa\s+11\s+int add.*",
    r"\$1 = \(void \(\*\)\(\)\) 0x4011aa <add\+13>",
    r"\$2 = 40",
    r"0x00000000004011cb in main \(\) at gdbprog\.c:14",
    r"Value returned is \$3 = 3",
    r"x=7",
    r"\[Inferior 1 \(process \d+\) exited with code 07\]",
    r"gdb-exit 0",
]
# Then the same session with gdbprog-pie, the same source as a static PIE.
# Before the run gdb names the breakpoint's offset in the file; once it runs,
# the addresses are where the kernel loaded the program, which lx chooses
# apart from Linux.
_RELOCATED = r"0x[0-9a-f]+"
_GDB_PIE_SESSION = [
    r"x=3", r"pie-prog-exit 3",
    r"Breakpoint 1 at 0x143f: file gdbprog\.c, line 11\.",
    r"Breakpoint 1, add \(a=1, b=2\) at gdbprog\.c:11",
    r"11\s+int add\(int a, int b\) \{ return a \+ b; \}",
    r"#0  add \(a=1, b=2\) at gdbprog\.c:11",
    rf"#1  {_RELOCATED} in main \(\) at gdbprog\.c:14",
    rf"{_RELOCATED}\s+11\s+int add.*",
    rf"\$1 = \(void \(\*\)\(\)\) {_RELOCATED} <add\+13>",
    r"\$2 = 40",
    rf"{_RELOCATED} in main \(\) at gdbprog\.c:14",
    r"Value returned is \$3 = 3",
    r"x=7",
    r"\[Inferior 1 \(process \d+\) exited with code 07\]",
    r"pie-gdb-exit 0", r"gdb-complete",
]


def _lx_gdb(log: list[str]) -> list[str]:
    """Both sessions as on Linux, in order, and no warning, no call gdb says
    failed and none it cannot make."""
    return (absent(log, [*_LX_BAD, "enosys ", "Cannot "])
            + [f"found {line!r}" for line in log if "warning" in line.lower() or "failed" in line]
            + in_order(log, [*_GDB_SESSION, *_GDB_PIE_SESSION]))


def _skips_never_run(log: Sequence[str]) -> list[str]:
    """A problem for each row c6test's user pass skipped for its uid that
    its root pass did not run, so a skip can't pass for a pass."""
    ran = {m[1] for line in log if (m := re.fullmatch(r"c6: ran (\S+) as root", line))}
    skipped = [m[1] for line in log if (m := re.fullmatch(r"c6: skipped (\S+): needs root", line))]
    return [f"{name!r} skipped for its uid and never run as root" for name in skipped if name not in ran]


def lx_smp(control: Callable[[], int]) -> Check:
    """lx/smp's check, with `control` the host's figure for four busy
    processes (host_four_cpus), taken only to judge a speed-up over the limit."""
    return lambda log: _lx_smp(log, control)


def _lx_smp(log: list[str], control: Callable[[], int]) -> list[str | Skip | Inconclusive | Figure]:
    problems: list[str | Skip | Inconclusive | Figure] = absent(log, [*_LX_BAD, "enosys ", "smp: FAIL"])
    problems += in_order(log, [r"smp: spread .*"]) + in_order(log, [r"smp: futex 10000 \d+ \d+.*"])
    problems += in_order(log, [r"smp: shootdown ok", r"smp: truncate ok", r"smp: fork ok", r"smp: touch ok",
                               r"smp: done"])
    problems += in_order(log, [r"smp: slice 100"])
    text = "\n".join(log)
    if m := re.search(r"^smp: spread ([\d ]+)$", text, re.M):
        cpus = m[1].split()
        if len(cpus) != 4 or len(set(cpus)) != 4:
            problems.append(f"the workers did not run on four vCPUs: {m[1]}")
    problems += _smp_idle(text) + _smp_times(text, control)
    problems += in_order(log, [r"l4: host call us \d+", r"smpinit: stall ok"])
    if [text.count(line) for line in ("smp: done", "smpinit: lx exited 0")] != [4, 4]:
        problems.append("smptest did not finish, or lx did not exit 0, in all four runs")
    return problems


def _smp_idle(text: str) -> list[str]:
    """What is wrong with the idle run's VM exits, which lx prints as the
    guest ends."""
    m = re.search(r"^smp: idle \d+\nsmp: done\nlx: vm exits (\d+) ", text, re.M)
    if m is None:
        return ["no VM exit count from the idle run"]
    if int(m[1]) > IDLE_EXITS_MAX:
        return [f"idle vCPUs did not sleep: {m[1]} VM exits, of at most {IDLE_EXITS_MAX}"]
    return []


def _smp_times(text: str, control: Callable[[], int]) -> list[str | Skip | Inconclusive | Figure]:
    """What is wrong with the workers' times, on one vCPU and then on four:
    each run's `smp: workers` lines come before its `smp: work`, and the
    four-vCPU run ends with lx's report of how it drove them: at-once is
    judged by _speed_up, here (VMX) skips it, in-turn is a problem."""
    total: dict[int, int] = {}          # vCPUs: the four workers' time, us
    fastest: dict[int, int] = {}        # vCPUs: the least time one took, ms
    each: list[int] = []
    for line in text.splitlines():
        if m := re.match(r"smp: workers((?: \d+:\d+)+)", line):
            each += [int(w.split(":")[1]) for w in m[1].split()]
        elif m := re.match(r"smp: work (\d+) 4 (\d+)", line):
            total[int(m[1])] = int(m[2])
            fastest[int(m[1])] = min(each, default=0)
            each = []
    if not {1, 4} <= total.keys():
        return [f"no work time from both the one-vCPU and the four-vCPU run: {total}"]
    if fastest[4] * 1000 * 4 * CLOCK_FACTOR < total[1]:
        return [f"the guest clock disagrees with itself: a worker on four vCPUs took {fastest[4]} ms, "
                f"four on one vCPU {total[1] // 1000} ms"]
    drive = _FOUR_DRIVE.search(text)
    if drive is None:
        return ["no word of how lx drove the four vCPUs: no 'lx: vm exits ... drive' after their run"]
    if drive[1] == HERE:
        return [Skip("the four-worker speed-up",
                     f"lx drove the four vCPUs one at a time (drive {HERE}), so four take as long as one")]
    if drive[1] == IN_TURN:
        return ["lx drove the four vCPUs in turn: the runners had fewer CPUs than the four vCPUs, "
                "on a machine sized to give each its own"]
    if drive[1] != AT_ONCE:
        return [f"lx drove the four vCPUs by a drive the check does not know: drive {drive[1]!r}"]
    return [_speed_up(total[4] * 1000 // total[1], control)]


def _speed_up(guest: int, control: Callable[[], int]) -> str | Inconclusive | Figure:
    """The four-worker speed-up, `guest` per mille: under SCALE_LIMIT a
    figure; at TURNS_LIMIT or over a problem; between them judged against
    `control`, the host's four busy processes timed now, and INCONCLUSIVE
    when within CONTROL_FACTOR of it."""
    took = f"four workers on four vCPUs took {guest} per mille of their time on one"
    load = f"host load {os.getloadavg()[0]:.1f}"
    if guest < SCALE_LIMIT:
        return Figure("the four-worker speed-up", f"{took}, under {SCALE_LIMIT} per mille ({load})")
    if guest >= TURNS_LIMIT:
        return (f"{took}, as vCPUs that took turns do; the limit is {SCALE_LIMIT} per mille "
                f"and {TURNS_LIMIT} whatever the host ({load})")
    host = control()
    against = (f"{took}, over {SCALE_LIMIT}; four busy processes on the host took {host}, "
               f"{guest / host:.2f}x that, limit {CONTROL_FACTOR}x ({load})")
    if guest < CONTROL_FACTOR * host:
        return Inconclusive("the four-worker speed-up", f"{against}, so the host was too slow to judge it")
    return against


# Kernel lines no passing boot prints: a program built for another syscall
# table, and children dying until the process table is full.
_COMPLAINTS = ("[syscall] unknown:", "No child process slot")


def _client(*marks: str) -> Check:
    """A prismd client that printed `marks`, then left its server to stop."""
    return lambda log: absent(log, _COMPLAINTS) + in_order(
        log, [*marks, r"\[init_prismd\] client exited 0", r"\[init_prismd\] prismd exited 0"])


def _player(*paths: str) -> Check:
    """jamz named each of `paths` as it played it, then said it had."""
    names = [p.rsplit("/", 1)[1].split(".")[0] for p in paths]
    status = [rf"\[{i}/{len(paths)}\] {name}  " for i, name in enumerate(names, 1)]
    return lambda log: (absent(log, _COMPLAINTS)
                        + [f"no status line {s!r}" for s in status if not re.search(s, "\n".join(log))]
                        + in_order(log, [re.escape(f"jamz: played {p}") for p in paths]))


# l4test disk's loops beside each kind of disk call, the computing loop and
# the calling loop (a host call a turn): late percent in slices with the io
# thread working and, its control, in slices with it idle, at the same load.
_BESIDE = re.compile(r"l4: beside (\w+) (computing|calling) late (\d+)% with I/O, (\d+)% without, limit (\d+)%")
# The host's steal of a busy vCPU thread over a disk call's window, percent
# (vcpu_steal.py), at which a loop late with I/O alone is not judged. Each
# disk call takes lx's one vCPU out of the guest, to the BSP and back, for
# about half of l4test's 20 ms gap at speed: a host that takes 27% or more
# of either thread makes those trips gaps, while the control, which makes no
# trip, sees its CPU shared in turns too short to be one. On a 1-vCPU guest
# at 10% steal the loops measured 1% late, at 18-20% up to 15%.
STEAL_MAX = 15


def beside_loops(log: Sequence[str]) -> list[str | Inconclusive]:
    """Each loop beside each disk call: late with I/O and on time without is
    the disk call holding the guest's other threads, a problem, unless the
    host's steal line for that call (suite_drivers.py) has STEAL_MAX or more:
    then INCONCLUSIVE with both numbers. Late without I/O too is the host's
    load, which the control cannot tell from the disk's, so INCONCLUSIVE
    with both numbers. A log without the host's line is judged without it."""
    found: list[str | Inconclusive] = []
    steals = vcpu_steal.read_steal(log)
    for m in filter(None, map(_BESIDE.fullmatch, log)):
        kind, loop, with_io, without, limit = m[1], m[2], int(m[3]), int(m[4]), int(m[5])
        if with_io <= limit:
            continue
        late = f"late {with_io}% with I/O and {without}% without, over {limit}%"
        steal = steals.get(kind)
        beside = f"beside {steal}% steal of a busy vCPU thread"
        if without <= limit and steal is not None and steal >= STEAL_MAX:
            found.append(Inconclusive(f"the {loop} loop beside {kind}",
                                      f"{late}, {beside}, at least {STEAL_MAX}%, "
                                      "so the host was too slow to judge it"))
        elif without <= limit:
            measured = f", {beside}" if steal is not None else ""
            found.append(f"the {loop} loop beside {kind} was late {with_io}% of its time with I/O "
                         f"and {without}% without, over {limit}%{measured}")
        else:
            found.append(Inconclusive(f"the {loop} loop beside {kind}",
                                      f"late {with_io}% with I/O and {without}% without, over {limit}% "
                                      "both ways, so the host was too slow to judge it"))
    return found


def _lx_disk(log: list[str]) -> list[str | Inconclusive]:
    marks = [r"l4: beside fsync ops .*", r"l4: beside fsync computing late .*",
             r"l4: beside fsync calling late .*",
             r"l4: beside read ops .*", r"l4: beside read computing late .*",
             r"l4: beside read calling late .*",
             r"l4: disk whole", r"l4: disk ok"]
    return [*absent(log, _LX_BAD), *in_order(log, marks), *beside_loops(log)]


def _lx_faults(log: list[str]) -> list[str | Inconclusive]:
    marks = [r"l4: faults refused, \d+ us from the disk, \d+ us in memory",
             r"l4: beside fault ops .*", r"l4: beside fault computing late .*",
             r"l4: beside fault calling late .*",
             r"l4: faults together, [1-9]\d* signals", r"l4: faults beside uncached ok",
             r"l4: faults whole", r"l4: faults ok"]
    return [*absent(log, _LX_BAD), *in_order(log, marks), *beside_loops(log)]


_WC = r" *1 +1 +6"
# `docker --version` of alpine_tree.py's pinned static CLI.
_DOCKER_VERSION = r"Docker version 29\.10\.2, build 57d3ebd"
# What busybox sha256sum and `terraform version` print of alpine_tree.py's
# pinned terraform (TERRAFORM_BINARY_SHA256).
_TERRAFORM_SUM = r"1adb12a74e822f9e41db5716c1b07e361bd488aaf984d5bb6b315ec07b2b7525  /usr/bin/terraform"
_TERRAFORM_VERSION = [r"Terraform v1\.17\.3", r"on linux_amd64"]

# How l4test says the vCPUs run on each backend, and what its rows say of
# waits that end by an IPI to a vCPU that runs beside the caller's: one that
# takes turns gets none, so there l4test prints those figures unjudged.
_VCPUS_RUN = {
    "svm": (r"l4: vcpus run at once", r"waited out [0-2] of 6, [01] of 3 munmaps",
            r"fails at 3 of 6, 2 of 3 munmaps or \d+ us", r"limit \d+%"),
    "vmx": (r"l4: vcpus take turns", r"waited out [0-6] of 6, [0-3] of 3 munmaps", r"fails at \d+ us", r"no limit"),
}


def _backend(name: str | None) -> str:
    """The harland backend, svm or vmx, that LX_BACKEND `name` runs guests
    on: accel.sh's svm-kvm is svm on a real CPU."""
    return (name or os.environ.get("LX_BACKEND", "svm")).removesuffix("-kvm")


# The gaps of l4test that the host judges, and whose each is.
_GAPS = {"ready beside a long call": "the thread ready beside a long call",
         "alone after the sibling left": "the thread alone after its sibling left"}
_GAP = re.compile(rf"l4: ({'|'.join(_GAPS)}) gap (\d+) us to clock \d+ us, "
                  r"(?:(\d+) us from a call's end, )?.*, limit (\d+) us")
# A gap that ends this near the end of a call that held lxk's kernel lock, as
# l4test's threads see both, ended with it: the reader waited for the call.
CALL_END_US = 1000


def threads_gaps(log: Sequence[str]) -> list[str | Inconclusive]:
    """Each of _GAPS: a gap of its limit or more is a problem, unless less
    than that is left without the host's steal at the gap (suite_drivers.py):
    then INCONCLUSIVE with both numbers. The other threads' calls excuse
    nothing: waiting for one is what the cases look for, so a gap over its
    limit that ended as one of them did is a problem beside any steal. A gap
    without the host's line is judged whole."""
    found: list[str | Inconclusive] = []
    steals = vcpu_steal.read_gaps(log)
    for m in filter(None, map(_GAP.fullmatch, log)):
        what, gap, limit, steal = _GAPS[m[1]], int(m[2]), int(m[4]), steals.get(m[1])
        if gap < limit:
            continue
        if m[3] is not None and int(m[3]) < CALL_END_US:
            found.append(f"{what} waited {gap} us, until {m[3]} us from the end of a call that holds "
                         f"the kernel lock, limit {limit} us")
        elif steal is None:
            found.append(f"{what} waited {gap} us, limit {limit} us")
        elif gap - steal >= limit:
            found.append(f"{what} waited {gap} us, {gap - steal} us of it "
                         f"not the host's steal, limit {limit} us")
        else:
            found.append(Inconclusive(what,
                                      f"waited {gap} us, over {limit} us, but the host kept a vCPU thread "
                                      f"waiting {steal} us then, so the host was too slow to judge it"))
    return found


def lx_threads(log: list[str], backend: str | None = None) -> list[str | Inconclusive]:
    """Suite lx's threads on `backend`, suite_machine.sh's LX_BACKEND when
    not given: l4test's lines in order, its vCPUs run as that backend runs
    them. l4test judges its own limits but threads_gaps'; a log that names
    the other way to run them was judged by the wrong ones."""
    vcpus, waited_out, fails, naps = _VCPUS_RUN[_backend(backend)]
    return _lx([
        r"l4: child SIGILL ok", r"l4: child SIGALRM ok", r"l4: child SIGSEGV ok",
        r"l4: munmap isolated", r"l4: preempted ok", r"l4: signal return ok",
        r"l4: handler context ok", r"l4: cancelled ok", r"l4: four vcpus ok",
        r"l4: stress 4000 ok", r"l4: sync ok", r"l4: futex 1000 [1-9]\d*", r"l4: resumed ok", vcpus,
        r"l4: clock beside lock gap \d+ us, [1-9]\d* calls held up to \d+ us, limit \d+ us",
        rf"l4: ring 3 beside munmap {waited_out}, largest gap \d+ us over [a-z ]+, mmap up to \d+ us, "
        r"mprotect up to \d+ us, munmap up to \d+ us, largest outside the ops \d+ us, vcpus \d+ and \d+, "
        + fails,
        r"l4: ready beside a long call from clock \d+ us",
        r"l4: ready beside a long call gap \d+ us to clock \d+ us, [1-9]\d* calls up to \d+ us, "
        r"vcpu \d+ then \d+, limit \d+ us",
        r"l4: alone after the sibling left from clock \d+ us",
        r"l4: alone after the sibling left gap \d+ us to clock \d+ us, \d+ us from a call's end, "
        r"\d+ calls beside up to \d+ us, vcpu \d+, limit \d+ us",
        r"l4: calls beside path walks gap \d+ us, [1-9]\d* walks up to \d+ us, limit \d+ us",
        rf"l4: naps beside calls [1-9]\d*, [1-9]\d* without, [1-9]\d* calls, {naps}",
        *(rf"l4: ends beside threads by {how} ok" for how in ("kill", "kill in walks", "exit_group")),
        r"l4: ends beside a sharer of its memory ok",
        r"l4: other", r"l4: got abcd", r"l4: busy sibling ok",
        r"l4: stall 1 ok", r"l4: stall 4 ok", r"l4: done"])(log) + threads_gaps(log)


CHECKS: dict[str, Check] = {
    "lx/hello": _lx([r"enosys 999", r"hello"]),
    # `ls` prints the image's /test in columns; msg is six bytes, one word.
    "lx/busybox": _lx([r"(.*\s)?busybox(\s.*)?", r"alpha", _WC + r" /test/msg", r"a", r"b",
                       r"cat: can't open '/no/such/outside': No such file or directory",
                       r"Pid:\s+1", r"lx: done"]),
    "lx/shell": _lx([r"l3: ash", _WC, r"\[1\]\+ +Running +sleep 10", r"alive", r"l3: pipe",
                     _WC, r"l3: done"], bad=["can't access tty"]),
    "lx/threads": lx_threads,
    "lx/disk1": _lx_disk,
    "lx/disk4": _lx_disk,
    "lx/faults1": _lx_faults,
    "lx/faults4": _lx_faults,
    # Two steps fill a process's share of the calls under way.
    "lx/filecalls": lambda log: absent(log, [*_COMPLAINTS, "[file_start_test] FAIL"]) + in_order(
        log, [r"\[file_start_test\] 32 calls under way at once"] * 2 + [r"\[file_start_test\] PASS"]),
    "lx/calls": _lx_calls,
    "lx/caps": _lx([
        r"cap: start", r"cap: fds 1024 then EMFILE", r"cap: tasks 1024 then EAGAIN",
        r"cap: memory 762 MiB held", r"cap: done", r"cap: zombies hold no memory",
        r"cap: memory refused ENOMEM",
        r"cap: memory toucher killed", r"lxk: out of memory: killed a task",
        r"cap: copy-on-write breaker killed", r"cap: done", r"cap: all done"], bad=["cap: FAIL"]),
    # A check prints the secret when a path reached it.
    "lx/island": _lx([
        r'PRETTY_NAME="island rootfs"', r"island: dotdot refused", r"island: link refused",
        r"island: relative link refused", r"island-bound", r"island: bind written",
        r"island: guest done", r"island: host sees the bind's write", r"island: all done"],
        bad=["island: FAIL", "island-secret"]),
    "lx/smp": lx_smp(host_four_cpus),
    "lx/ptrace": _lx_checklist("ptracetest", "pt", PTRACE_CHECKS_MIN),
    "lx/debug": _lx_checklist("gdbtest", "gt", GDBTEST_CHECKS_MIN),
    "lx/avx": lx_avx,
    "lx/hosted": lambda log: absent(log, _LX_BAD) + lx_hosted.gate_problems("\n".join(log)),
    "lx-alpine/python": _lx([r"l5-busybox", r"l5: busybox ok", r"1",
                             r"l5-mmap eacces keep", r"l5: python ok"]),
    "lx-alpine/apk": _lx([r"\(1/1\) Installing l6hello \(1\.0\.0-r0\)", r"l6: apk ok",
                          r"hello", r"l6: hello ok"]),
    "lx-alpine/tcc": _lx([r"l8: tcc ok", r"l8-hello", r"l8: hello ok"]),
    # lx_fixtures.py's STRACE_RUN. Of the pipeline, sh, echo and wc exec,
    # each named by its path: three execve lines, as on Linux. alpine_tree.py
    # pins the Docker CLI.
    "lx-alpine/strace": _lx([r" *10", r"pipe-exit 0", r" *10", r"traced-pipe-exit 0", r"three-exit 3",
                             r"traced-three-exit 3", _DOCKER_VERSION, r"go-exit 0",
                             _DOCKER_VERSION, r"traced-go-exit 0", _TERRAFORM_SUM,
                             *_TERRAFORM_VERSION, r"tf-exit 0", *_TERRAFORM_VERSION, r"traced-tf-exit 0",
                             r"3", r"strace-saw-exit", r"strace-saw-three",
                             r"clock-calls 0", r"strace-complete"],
                       bad=["enosys ", "PTRACE_", "strace: "]),
    "lx-alpine/gdb": _lx_gdb,
    # lx_fixtures.py's UBUNTU_RUN; gnuls lists /usr/bin, where ls is.
    "lx-alpine/ubuntu": _lx([r"(.*\s)?lib64(\s.*)?", r"ls-exit 0", r"lrwxrwxrwx .* bin -> usr/bin",
                             r"ls-la-exit 0", r"ID=ubuntu", r"cat-exit 0", r"ID=ubuntu", r"cp-exit 0",
                             r"(.*\s)?ls(\s.*)?", r"gnuls-exit 0", r"ubuntu-complete"],
                            bad=["enosys ", "Segmentation fault"]),
}
CHECKS |= {
    "prismd/jamz-mp3": _player("/test/jamz/song.mp3"),
    "prismd/jamz-playlist": _player("/test/jamz/short/one.wav", "/test/jamz/two.flac"),
    "prismd/imgview": _client(),
    "prismd/richtext": _client(r"richtext_boot: ready"),
    "prismd/vidz": _client(r"vidz: playing /test/vidz/clip\.avi, 160x120.*", r"vidz: done, .*"),
    "prismd/jamz-window": _client(r"jamz: play 0 one", r"jamz: play 1 two", r"jamz: end"),
}

# The vm boot self-tests the kernel runs on both backends
# (postinit.ritz's vm_process_tests), then those it runs on SVM only.
_VM_TESTS_BOTH = ("vm", "vm-grant", "vm-exit", "vm-rdtscp", "vm-contain")
_VM_TESTS_SVM = ("vm-smp", "vm-masked", "vm-hlt-iret", "vm-smp-intr", "vm-ap-timer", "vm-runner-stop",
                 "vm-runner-wake", "vm-runner", "vm-runner-clock", "vm-runner-lock")
_VM_TESTS = _VM_TESTS_BOTH + _VM_TESTS_SVM


# vm-contain's line for the guest it does not run on QEMU's TCG, whose #DB
# delivery can abort QEMU (kernel/src/vm/loop_guest.ritz).
DB_LOOP_SKIPPED = "[vm-contain] #DB loop: skipped"


def vm_self_tests(log: list[str], backend: str | None = None) -> list[str]:
    """The kernel's vm self-tests on `log`: each one `backend` runs passed,
    the guest's own two lines reached the console, vm-contain skipped its
    #DB loop on TCG (backend svm) and only there, and none of the kernel's
    self-tests failed. `backend` is suite_machine.sh's LX_BACKEND, the
    machine's own when not given."""
    wanted = _VM_TESTS if _backend(backend) == "svm" else _VM_TESTS_BOTH
    text = "\n".join(log)
    problems = [f"no [boot-test] PASS {t}" for t in wanted
                if re.search(rf"\[boot-test\] PASS {t}$", text, re.M) is None]
    problems += [f"no {w!r}" for w in ("vm-guest", "vm-woke", "[vm] owner survived")
                 if w not in text]
    if (backend or os.environ.get("LX_BACKEND", "svm")) != "svm":
        return problems + absent(log, ["[boot-test] FAIL", DB_LOOP_SKIPPED])
    if DB_LOOP_SKIPPED not in text:
        problems.append(f"no {DB_LOOP_SKIPPED!r}")
    return problems + absent(log, ["[boot-test] FAIL"])


BOOT_CHECKS: dict[str, Check] = {"lx": vm_self_tests}
