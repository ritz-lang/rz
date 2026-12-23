"""package_pool.py - build packages side by side within one share of the host.

`run` starts each task's command once every task it needs has ended. The
share is a set of slots: a running build has one, and takes another out of
the FIFO $RZ_JOB_SLOTS names for each module it compiles beside its first
(projects/rz/lib/job_slots.ritz), so slots no package needs speed up the
ones still running, and the share is never passed. A dependent still builds after a dependency failed: one run names every broken package. Each
task's output, stderr included, is printed whole and in task order; the
first unfinished task's is printed line by line as it arrives, so a CI log
never falls silent behind a long build.

The share is the count in $RZ_GATE_JOBS_FILE, which the gate rewrites as its
other jobs start and exit, else $RZ_GATE_JOBS, else the CPUs, capped by what
this process's memory limit holds.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ritz" / "tools"))
import job_sizing  # noqa: E402

SHARE_ENV = "RZ_GATE_JOBS"
SHARE_FILE_ENV = "RZ_GATE_JOBS_FILE"
SLOTS_ENV = "RZ_JOB_SLOTS"
SLOT = b"+"
# How often a run looks at the share, and for a slot while a task waits for
# one: more often than a build does, which pauses 2 ms before it takes back a
# slot it returned.
SHARE_POLL_SECONDS = 1.0
SLOT_POLL_SECONDS = 0.001


class CycleError(Exception):
    """Tasks that need each other; the message names them."""


@dataclass(frozen=True)
class Task:
    name: str
    argv: tuple[str, ...]
    needs: frozenset[str] = frozenset()     # tasks that must end first
    cost: int = 0                   # its expected work, in any one unit


@dataclass
class Build:
    """A started task."""
    task: Task
    header: str
    began: int
    lines: list[str] = field(default_factory=list)
    printed: int = 0
    nanos: int = 0
    rc: int | None = None


def _count(text: str) -> int:
    """A positive decimal count, else 0."""
    text = text.strip()
    return int(text) if text.isascii() and text.isdigit() else 0


def share(env: dict) -> int:
    """How many compiles this run may have going at once, now."""
    try:
        live = _count(Path(env[SHARE_FILE_ENV]).read_text())
    except (KeyError, OSError):
        live = 0
    return live or _count(env.get(SHARE_ENV, "")) or job_sizing.sized(job_sizing.nproc())


def ranks(tasks: list[Task]) -> dict[str, int]:
    """Each task's cost plus the costliest chain of tasks waiting on it: the
    run is as long as its longest chain, so that chain starts first."""
    waiting_on: dict[str, list[Task]] = {t.name: [] for t in tasks}
    for t in tasks:
        for need in t.needs:
            waiting_on[need].append(t)
    unmet = {t.name: len(waiting_on[t.name]) for t in tasks}
    by_name = {t.name: t for t in tasks}
    rank: dict[str, int] = {}
    free = [name for name, n in unmet.items() if n == 0]
    while free:
        t = by_name[free.pop()]
        rank[t.name] = t.cost + max((rank[d.name] for d in waiting_on[t.name]), default=0)
        for need in t.needs:
            unmet[need] -= 1
            if unmet[need] == 0:
                free.append(need)
    if len(rank) != len(tasks):
        raise CycleError(", ".join(t.name for t in tasks if t.name not in rank))
    return rank


class Slots:
    """The share as a FIFO of its unused slots, one byte each."""

    def __init__(self, path: Path, env: dict):
        self.env = env
        self.want = 0           # the share, when last read
        self.total = 0          # every slot: in use, in the FIFO or held
        self.held = 0           # kept back for a task that waits for one
        self.looked = float("-inf")     # when the share was last read
        os.mkfifo(path, 0o600)
        self.fifo = os.open(path, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)

    def resize(self) -> None:
        """Follow the share. Slots in use when it shrinks go as they free."""
        now = time.monotonic()
        if now - self.looked < SHARE_POLL_SECONDS and self.total == self.want:
            return
        self.looked = now
        self.want = want = share(self.env)
        while self.total < want:
            self.total += 1
            self.held += 1
        while self.total > want and self.take():
            self.total -= 1

    def take(self) -> bool:
        if self.held > 0:
            self.held -= 1
            return True
        try:
            return os.read(self.fifo, 1) == SLOT
        except BlockingIOError:
            return False

    def hold(self) -> None:
        """Keep back the slot of a build that ended: the builds still running
        would take it from the FIFO before a waiting task could."""
        self.held += 1

    def release(self) -> None:
        """Offer the slots held to the builds that are running."""
        os.write(self.fifo, SLOT * self.held)
        self.held = 0

    def close(self) -> None:
        os.close(self.fifo)


class _Run:
    def __init__(self, tasks: list[Task], slots: Slots, env: dict,
                 header: Callable[[Task], str], ended: Callable[[Build], None]):
        rank = ranks(tasks)
        self.tasks = tasks
        self.waiting = sorted(tasks, key=lambda t: -rank[t.name])
        self.slots = slots
        self.env = env
        self.header = header
        self.ended = ended
        self.builds: dict[str, Build] = {}
        self.changed = threading.Condition()

    def _finished(self, name: str) -> bool:
        return name in self.builds and self.builds[name].rc is not None

    def _start_ready(self) -> bool:
        """Start what may start; False when a task still waits for a slot."""
        self.slots.resize()
        ready = [t for t in self.waiting if all(self._finished(n) for n in t.needs)]
        for task in ready:
            if not self.slots.take():
                return False
            self.waiting.remove(task)
            build = Build(task, self.header(task), time.monotonic_ns())
            self.builds[task.name] = build
            threading.Thread(target=self._read, args=(build,), daemon=True).start()
        self.slots.release()
        return True

    def _read(self, build: Build) -> None:
        """Run one build to its end, on its own thread."""
        rc = 1
        try:
            proc = subprocess.Popen(build.task.argv, env=self.env, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, errors="replace")
            for line in proc.stdout:
                with self.changed:
                    build.lines.append(line)
                    self.changed.notify()
            rc = proc.wait()
        except OSError as e:
            build.lines.append(f"{build.task.argv[0]}: {e.strerror}\n")
        finally:
            with self.changed:
                build.nanos = time.monotonic_ns() - build.began
                build.rc = rc
                self.slots.hold()
                self.changed.notify()

    def _print_from(self, at: int) -> int:
        """Print what has arrived from task `at` on; the first task whose
        output is not all printed."""
        while at < len(self.tasks) and self.tasks[at].name in self.builds:
            build = self.builds[self.tasks[at].name]
            if build.printed == 0 and build.header:
                print(build.header)
                build.header = ""
            sys.stdout.writelines(build.lines[build.printed:])
            sys.stdout.flush()
            build.printed = len(build.lines)
            if build.rc is None:
                break
            self.ended(build)
            at += 1
        return at

    def run(self) -> list[Build]:
        at = 0
        with self.changed:
            while at < len(self.tasks):
                started = self._start_ready()
                at = self._print_from(at)
                if at < len(self.tasks):
                    self.changed.wait(SHARE_POLL_SECONDS if started else SLOT_POLL_SECONDS)
        return [self.builds[t.name] for t in self.tasks]


def run(tasks: list[Task], env: dict, header: Callable[[Task], str],
        ended: Callable[[Build], None]) -> list[Build]:
    """Run every task; the builds in task order. `header` names a task as it
    starts and is printed above its output; `ended` runs once that output is
    printed. CycleError, before anything starts, when tasks need each other."""
    with tempfile.TemporaryDirectory(prefix="package-pool-") as d:
        fifo = Path(d) / "slots"
        slots = Slots(fifo, env)
        try:
            return _Run(tasks, slots, {**env, SLOTS_ENV: str(fifo)}, header, ended).run()
        finally:
            slots.close()
