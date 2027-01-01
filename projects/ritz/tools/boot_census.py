#!/usr/bin/env python3
"""boot_census.py -- run the train gate's boot steps many times on one tree
and rank them by how often they fail.

A gate runs each boot once, so a boot that fails one run in ten turns one
train in ten red and looks like that train's fault.  The steps are
ci_local.py's, read from main.yml: a boot added there is in the census.

    python3 projects/ritz/tools/boot_census.py run --out DIR --cpus 144-191
    python3 projects/ritz/tools/boot_census.py run --out DIR --cpus 144-191 \\
        --label 'less loaded' --width 1 --step 'limits on jobs'
    python3 projects/ritz/tools/boot_census.py report DIR

`run` needs the gate's build, the OS image and the workspace, and a tree that
stays as it was built: an edit or a commit makes the image stale, so give a
long census a worktree of its own.  It brings every
chosen step to --runs attempts under --label, --width boots at a time, and
appends a row per attempt to DIR/results.jsonl, so a second `run` resumes.  An
attempt has its own TMPDIR and log directory; a failed one's stay in
DIR/fail/, a passed one's go.  Once DIR/stop exists nothing more starts and
`run` ends with its last boot.  Setup errors (exit 3) are kept but are not runs,
and a step that passes without starting a guest is reported as skipped.

What it does differently from a gate: a step runs beside up to --self copies
of itself, the Prism lane is --lane wide, and a boot that asks for a
quiet host (GATE_QUIET) gets one only under `--width 1`.

Inside a cgroup with a memory limit a boot waits until the group has
--boot-gib free: past memory.high the kernel slows every guest in the group,
which reads as flaky boots.  An attempt the group still spent over STARVED of
its time waiting for memory is not a run: the next `run` makes it up.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boot_costs
import ci_local
import qemu_log

EXIT_SETUP = ci_local.EXIT_SETUP
RESULTS = "results.jsonl"
STOP = "stop"
CGROUP = Path("/sys/fs/cgroup")
STARVED = 0.02


@dataclass(frozen=True)
class Row:
    step: str
    label: str
    rc: int
    secs: float
    load: float  # the host's 1-minute load average when it started
    checks: list[str]
    start: str
    log: str
    guests: int  # the QEMU guests it started
    stalled: float = 0.0  # seconds this cgroup's tasks all waited for memory during it

    @property
    def starved(self) -> bool:
        """Whether the census, not the boot, is to blame for its result."""
        return self.stalled > STARVED * self.secs

    @property
    def skipped(self) -> bool:
        """Whether it passed by booting nothing: the host cannot run it, as
        an AMD one cannot run a VMX boot."""
        return self.rc == 0 and self.guests == 0


def boot_steps() -> dict[str, ci_local.Step]:
    """The train tier's boot steps by name, in main.yml's order."""
    return {s.name: s for s in ci_local.load_steps()
            if s.job == ci_local.BOOT_STAGE_JOB and ci_local.is_boot_step(s.name)
            and not ci_local.tier_skips(s, "train")}


def self_limits(steps: dict[str, ci_local.Step], most: int) -> dict[str, int]:
    """How many copies of each step may run at once: one for a step that
    builds in the tree, since two would write the same files."""
    in_tree = re.compile(r"^\s*(?:\w+=\S+ )*make |home-rebuild", re.M)
    return {n: 1 if in_tree.search(s.run) else most for n, s in steps.items()}


def owed(steps, rows: list[Row], label: str, runs: int) -> dict[str, int]:
    """How many runs each step still needs under `label`: none for one this
    host skips."""
    done = Counter(r.step for r in rows if r.label == label and r.rc != EXIT_SETUP and not r.starved)
    skipped = {r.step for r in rows if r.skipped}
    return {n: 0 if n in skipped else max(0, runs - done[n]) for n in steps}


def next_step(owed: dict[str, int], running: list[str], limits: dict[str, int],
              costs: dict[str, float] | None = None,
              lanes: dict[str, str | None] | None = None, lane_width: int = 2) -> str | None:
    """The step to start: of those with runs left, room beside their own
    copies and room in their lane (ci_local.BOOT_LANES), the one with the
    most seconds still to run."""
    lanes = lanes or {}
    in_flight = Counter(running)
    in_lane = Counter(lanes.get(n) for n in running)
    ready = [n for n, left in owed.items() if left > 0 and in_flight[n] < limits[n]
             and (lanes.get(n) is None or in_lane[lanes[n]] < lane_width)]
    return max(ready, key=lambda n: owed[n] * (costs or {}).get(n, 60.0), default=None)


def failing_checks(output: str, suite_failures: list[str], rc: int) -> list[str]:
    """What failed: the boot suite's bad tests, then each `FAIL:` line; the
    last line printed when there is neither."""
    found = suite_failures + [line.strip() for line in output.splitlines()
                              if line.strip().startswith("FAIL:")]
    if found:
        return found
    said = [line.strip() for line in output.splitlines() if line.strip()]
    return [f"no FAIL line, exit {rc}: {said[-1] if said else ''}"]


def check_key(check: str) -> str:
    """`check` with its numbers blanked, so runs of one check count together."""
    return re.sub(r"0x[0-9a-fA-F]+|\d+", "N", check)


def report(rows: list[Row]) -> str:
    """The census as a Markdown table, the most often failing first."""
    groups: dict[tuple[str, str], list[Row]] = defaultdict(list)
    for r in rows:
        if r.rc != EXIT_SETUP and not r.skipped and not r.starved:
            groups[r.step, r.label].append(r)

    def rate(rs: list[Row]) -> float:
        return sum(r.rc != 0 for r in rs) / len(rs)

    out = ["| step | how | runs | failed | rate | secs p50 / max | load | first failing check |",
           "|---|---|---|---|---|---|---|---|"]
    for (step, label), rs in sorted(groups.items(), key=lambda g: (-rate(g[1]), g[0])):
        bad = [r for r in rs if r.rc != 0]
        firsts = [r.checks[0] for r in bad]
        example = {check_key(c): c for c in reversed(firsts)}
        checks = "; ".join(f"{n}x {example[k][:160]}" for k, n in
                           Counter(map(check_key, firsts)).most_common(3)).replace("|", "/")
        secs = [r.secs for r in rs]
        out.append(f"| {step} | {label} | {len(rs)} | {len(bad)} | {rate(rs):.0%} "
                   f"| {statistics.median(secs):.0f} / {max(secs):.0f} "
                   f"| {statistics.mean(r.load for r in rs):.0f} | {checks} |")
    out += [f"| {n} | skipped on this host: no guest started | | | | | | |"
            for n in dict.fromkeys(r.step for r in rows if r.skipped)]
    if starved := sum(r.starved for r in rows):
        out += ["", f"{starved} attempt{'s' if starved > 1 else ''} short of memory left out."]
    return "\n".join(out)


def read_rows(out: Path) -> list[Row]:
    path = out / RESULTS
    return [Row(**json.loads(line)) for line in path.read_text().splitlines()] if path.exists() else []


def own_group() -> Path:
    """This process's cgroup directory."""
    own = Path("/proc/self/cgroup").read_text().strip().rsplit("::", 1)[-1]
    return CGROUP / own.lstrip("/")


def memory_stall() -> float:
    """The seconds every running task of this cgroup has waited for memory,
    so far; 0 where the kernel keeps no count."""
    try:
        text = (own_group() / "memory.pressure").read_text()
    except OSError:
        return 0.0
    full = re.search(r"^full .*total=(\d+)", text, re.M)
    return int(full[1]) / 1e6 if full else 0.0


def memory_free() -> float:
    """GiB this process's cgroup may still use before the kernel slows it,
    not counting page cache it could drop; infinite without a limit."""
    group = own_group()
    try:
        limits = [(group / f).read_text().strip() for f in ("memory.high", "memory.max")]
        stat = dict(line.split() for line in (group / "memory.stat").read_text().splitlines())
    except OSError:
        return float("inf")
    limit = min((int(x) for x in limits if x != "max"), default=None)
    if limit is None:
        return float("inf")
    used = sum(int(stat[k]) for k in ("anon", "shmem", "kernel"))
    return (limit - used) / 2**30


def image_is_current() -> bool:
    """Whether the OS image is this tree's.  Every boot refuses a stale one
    at once, which would fill the census with failures that booted nothing."""
    return subprocess.run(["bash", "-c", ". projects/harland/tools/os_out.sh && os_out_require"],
                          cwd=ci_local.REPO_ROOT).returncode == 0


def attempt(name: str, index: int, log_dir_file: Path) -> int:
    """One run of the step `name`, in a process of its own so its output is
    its own: ci_local's private log directory, timeout and environment."""
    step, log_dir = ci_local.private_keep_work(boot_steps()[name], index)
    log_dir_file.write_text(str(log_dir or ""))
    return ci_local.timed_step(step, timeout_s=step.timeout_s)[0]


class Census:
    def __init__(self, args, steps: dict[str, ci_local.Step]):
        self.args = args
        self.steps = steps
        self.out = args.out.resolve()
        self.owed = owed(steps, read_rows(self.out), args.label, args.runs)
        self.limits = self_limits(steps, args.self)
        self.lanes = {n: ci_local.boot_lane(s) for n, s in steps.items()}
        self.costs = boot_costs.load()
        self.running: list[str] = []
        self.ready = threading.Condition()
        self.last_start = 0.0

    def take(self) -> str | None:
        """The next step, once there is memory for its guest; None when
        nothing is left to start or the time is up."""
        with self.ready:
            while any(self.owed.values()) and not self.over():
                # A guest takes seconds to touch its memory, so starts are
                # spaced for the last one to show in the group's use.
                spaced = time.monotonic() - self.last_start >= self.args.space
                name = next_step(self.owed, self.running, self.limits, self.costs,
                                 self.lanes, self.args.lane)
                if name and spaced and (not self.running or memory_free() >= self.args.boot_gib):
                    self.owed[name] -= 1
                    self.running.append(name)
                    self.last_start = time.monotonic()
                    return name
                self.ready.wait(timeout=1)
            return None

    def over(self) -> bool:
        return ((self.out / STOP).exists()
                or self.args.until is not None and time.time() >= self.args.until)

    def worker(self) -> None:
        while (name := self.take()) is not None:
            try:
                self.run_one(name)
            finally:
                with self.ready:
                    self.running.remove(name)
                    self.ready.notify_all()

    def run_one(self, name: str) -> None:
        index = time.monotonic_ns() // 1000
        work = self.out / "work" / str(index)
        work.mkdir(parents=True)
        # Short: a boot makes unix sockets in it, and their paths end at 107 bytes.
        tmp = Path(tempfile.mkdtemp(prefix="c", dir=self.args.tmp))
        load = os.getloadavg()[0]
        start = ci_local._now()
        t0, stall0 = time.monotonic(), memory_stall()
        with open(work / "output.txt", "wb") as f:
            rc = subprocess.run(
                [sys.executable, __file__, "attempt", name, str(index), str(work / "log-dir")],
                stdout=f, stderr=subprocess.STDOUT,
                env={**os.environ, "TMPDIR": str(tmp),
                     qemu_log.LOG_ENV: str(work / "guests")}).returncode
        secs, stalled = time.monotonic() - t0, memory_stall() - stall0
        logs = (work / "log-dir").read_text() if (work / "log-dir").exists() else ""
        checks = []
        if rc != 0:
            output = (work / "output.txt").read_text(errors="replace")
            checks = failing_checks(output, ci_local.suite_results(self.steps[name], logs or None)[1], rc)
        guests = len(qemu_log.read(work / "guests"))
        shutil.rmtree(tmp, ignore_errors=True)
        kept = ""
        if rc != 0:
            dest = self.out / "fail" / f"{ci_local._slug(name, 0)[3:]}-{index}"
            dest.parent.mkdir(exist_ok=True)
            if logs:
                shutil.move(logs, work / "logs")
            shutil.move(work, dest)
            kept = str(dest.relative_to(self.out))
        else:
            shutil.rmtree(work, ignore_errors=True)
            if logs:
                shutil.rmtree(logs, ignore_errors=True)
        row = Row(name, self.args.label, rc, round(secs, 1), round(load, 1), checks[:20], start, kept,
                  guests, round(stalled, 1))
        with self.ready:
            with open(self.out / RESULTS, "a") as f:
                f.write(json.dumps(asdict(row)) + "\n")
            if row.skipped:
                self.owed[name] = 0
            print(f"{start} {'SKIPPED' if row.skipped else f'rc={rc}'} {secs:.0f}s load={load:.0f} [{self.args.label}] {name}"
                  + (f": {checks[0]}" if checks else ""), flush=True)


def cpu_set(text: str) -> set[int]:
    cpus: set[int] = set()
    for part in text.split(","):
        first, _, last = part.partition("-")
        cpus.update(range(int(first), int(last or first) + 1))
    return cpus


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--runs", type=int, default=20)
    r.add_argument("--width", type=int, default=9)
    r.add_argument("--self", type=int, default=3)
    r.add_argument("--lane", type=int, default=2)
    r.add_argument("--label", default="beside")
    r.add_argument("--cpus", type=cpu_set, help="the CPUs every boot is pinned to, as 0-7,12")
    r.add_argument("--step", action="append", default=[], help="only steps whose name holds this")
    r.add_argument("--tmp", type=Path, help="where each boot's TMPDIR goes (default: this TMPDIR); keep it short")
    r.add_argument("--until", type=float, help="start nothing after this Unix time")
    r.add_argument("--boot-gib", type=float, default=2.0)
    r.add_argument("--space", type=float, default=3.0, help="seconds between two starts")
    sub.add_parser("report").add_argument("out", type=Path)
    a = sub.add_parser("attempt")
    a.add_argument("name")
    a.add_argument("index", type=int)
    a.add_argument("log_dir_file", type=Path)
    args = p.parse_args(argv)
    if args.cmd == "report":
        print(report(read_rows(args.out)))
        return 0
    if args.cmd == "attempt":
        return attempt(args.name, args.index, args.log_dir_file)
    steps = {n: s for n, s in boot_steps().items()
             if not args.step or any(want in n for want in args.step)}
    unused = [want for want in args.step if not any(want in n for n in steps)]
    if unused or not steps:
        print(f"no boot step's name holds: {', '.join(unused)}", file=sys.stderr)
        return 2
    if not image_is_current():
        return EXIT_SETUP
    if args.cpus:
        os.sched_setaffinity(0, args.cpus)
    args.out.mkdir(parents=True, exist_ok=True)
    census = Census(args, steps)
    workers = [threading.Thread(target=census.worker) for _ in range(args.width)]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
