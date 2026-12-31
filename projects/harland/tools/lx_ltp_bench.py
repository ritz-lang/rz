"""The Linux side of ltpbench: record LTP's build and syscalls run on Linux.

ltpbench (projects/lx) runs the phases of projects/lx/bench/ltpbench.sh
under `linux` on Indium and sets them beside ltp_linux.tsv, the same phases
run here, on this host's own kernel, in a container of the same Alpine with
the same CPU count and memory.

  lx_ltp_bench.py linux WORK [--cpus N] [--memory-mib M] [--jobs J] [--out TSV]
      run every phase in one container, WORK bound at its own path, and
      write the table (default projects/lx/bench/ltp_linux.tsv)
  lx_ltp_bench.py known OUT
      write known.tsv: the known-failures/ entries that excuse an lx test
      ending otherwise than in the table, `test<TAB>status<TAB>agast`

Syscalls are counted with perf on the container's cgroup when perf may
trace the whole system, else the table has `-` for them."""
import argparse
import datetime
import json
import os
import platform
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import alpine_tree
import lx_gate
import known_failures

TOOLS = Path(__file__).resolve().parent
REPO = TOOLS.parents[2]
SCRIPT = lx_gate.PROJECTS / lx_gate.LTPBENCH
TABLE = lx_gate.LTPBENCH_LINUX
RUNNER = lx_gate.LTPBENCH
SUITE = "ltpbench"
# Where the image carries the script, and so the path both runs give it.
GUEST_SCRIPT = "/share/linux/ltpbench/ltpbench.sh"
LTP_VERSION = "20260930"
LTP_SHA256 = "b9837481134fa6eabce91c2fba57d96695f81360468f83e11e6982584ad4d29d"
PHASES = ("setup", "configure", "make-j1", "clean", "make-jN", "install", "run")
META_KEYS = ("host", "cpu", "kernel", "date", "commit", "ltp", "cpus", "memory_mib", "jobs", "vm")
# kirk's statuses for a test (libkirk/export.py).
STATUSES = ("pass", "fail", "brok", "conf", "warn")
IMAGE = "ritz-ltpbench-alpine:" + alpine_tree.MINIROOTFS_VERSION
SYSCALL_EVENT = "raw_syscalls:sys_enter"


@dataclass
class Reference:
    """ltp_linux.tsv: meta {key: text}, speed {phase: (seconds, syscalls or
    None)}, tests {test: status}."""
    meta: dict
    speed: dict
    tests: dict


def results(text):
    """{test: status} from a kirk JSON report; ValueError for a report that
    is not one, a status kirk does not give or a test listed twice."""
    try:
        rows = json.loads(text)["results"]
        found = {}
        for row in rows:
            name, status = row["test_fqn"], row["status"]
            if not isinstance(name, str) or not name or name in found:
                raise ValueError(f"test {name!r} is not a new name")
            if status not in STATUSES:
                raise ValueError(f"{name}: status {status!r} is not one of {', '.join(STATUSES)}")
            found[name] = status
    except (TypeError, KeyError, json.JSONDecodeError) as error:
        raise ValueError(f"not a kirk report: {error!r}") from None
    return found


def write_table(ref):
    if tuple(ref.meta) != META_KEYS or tuple(ref.speed) != PHASES:
        raise ValueError("a table needs every meta key and every phase, in order")
    lines = [f"meta\t{key}\t{ref.meta[key]}" for key in META_KEYS]
    for phase, (seconds, calls) in ref.speed.items():
        lines.append(f"speed\t{phase}\t{seconds:.1f}\t{'-' if calls is None else calls}")
    lines += [f"test\t{name}\t{status}" for name, status in sorted(ref.tests.items())]
    return "".join(line + "\n" for line in lines)


def read_table(text):
    """The Reference in ltp_linux.tsv's text; ValueError for anything but
    one row of each meta key and phase, and tests with kirk's statuses."""
    meta, speed, tests = {}, {}, {}
    for line in text.splitlines():
        row = line.split("\t")
        kind = row[0]
        if kind == "meta" and len(row) == 3 and row[1] in META_KEYS and row[1] not in meta and row[2]:
            meta[row[1]] = row[2]
        elif kind == "speed" and len(row) == 4 and row[1] in PHASES and row[1] not in speed:
            try:
                seconds = float(row[2])
                calls = None if row[3] == "-" else int(row[3])
            except ValueError:
                raise ValueError(f"bad row: {line}") from None
            speed[row[1]] = (seconds, calls)
        elif kind == "test" and len(row) == 3 and row[1] and row[1] not in tests and row[2] in STATUSES:
            tests[row[1]] = row[2]
        else:
            raise ValueError(f"bad row: {line}")
    missing = [key for key in META_KEYS if key not in meta] + [p for p in PHASES if p not in speed]
    if missing:
        raise ValueError(f"no row for {', '.join(missing)}")
    if meta["ltp"] != LTP_VERSION:
        raise ValueError(f"a run of LTP {meta['ltp']}, not {LTP_VERSION}")
    return Reference({key: meta[key] for key in META_KEYS}, {p: speed[p] for p in PHASES}, tests)


def reference_tests():
    """{test: status} of the checked-in table; none before it is recorded."""
    return read_table(TABLE.read_text()).tests if TABLE.exists() else {}


def unit(test, status):
    """The boot unit of a known-failures entry excusing `test` ending as
    `status` under lx."""
    return f"{lx_gate.key(SUITE, test, runner=RUNNER)}-{status}"


def known(entries, tests):
    """[(test, status, agast)] for each boot entry under ritz1 that names
    one of `tests`, by test; ValueError for an ltpbench entry naming none."""
    names = {lx_gate.key(SUITE, test, runner=RUNNER): test for test in tests}
    rows = []
    for name, entry in known_failures.entries_for("boot", "ritz1", entries).items():
        if not name.startswith(RUNNER + " "):
            continue
        case, _, status = name.rpartition("-")
        if case not in names or status not in STATUSES:
            raise ValueError(f"{entry.path.name}: {name} is no test of {TABLE.name} and a kirk status")
        rows.append((names[case], status, entry.agast))
    return sorted(rows)


def write_known(rows):
    return "".join(f"{test}\t{status}\t{agast}\n" for test, status, agast in rows)


def replace(path, text):
    """Write `path` whole or not at all, readable by all: the image keeps
    its mode."""
    path = Path(path)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as out:
        out.write(text)
    os.chmod(out.name, 0o644)
    os.replace(out.name, path)


def cpu_model():
    for line in Path("/proc/cpuinfo").read_text().splitlines():
        name, _, value = line.partition(":")
        if name.strip() == "model name":
            return value.strip()
    raise SystemExit("lx_ltp_bench: /proc/cpuinfo names no CPU model")


def virtual_machine(tool="systemd-detect-virt"):
    """The hypervisor this host runs under, or "none" on bare metal."""
    try:
        # It exits 1 for "none".
        said = subprocess.run([tool, "--vm"], capture_output=True, text=True).stdout.strip()
    except OSError as error:
        raise SystemExit(f"lx_ltp_bench: {error}") from None
    if not said:
        raise SystemExit(f"lx_ltp_bench: {tool} --vm said nothing")
    return said


def docker(*args, **kwargs):
    return subprocess.run(["docker", *args], check=True, **kwargs)


def image():
    """The pinned minirootfs as a docker image, imported once."""
    found = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True)
    if found.returncode:
        rootfs = alpine_tree.fetch_pinned(alpine_tree.MINIROOTFS_URL, alpine_tree.MINIROOTFS_NAME,
                                          alpine_tree.MINIROOTFS_SHA256)
        docker("import", "--change", "CMD [\"/bin/sh\"]", str(rootfs), IMAGE, stdout=subprocess.DEVNULL)
    return IMAGE


def cpuset(count):
    allowed = sorted(os.sched_getaffinity(0))
    if not 0 < count <= len(allowed):
        raise SystemExit(f"lx_ltp_bench: --cpus {count}: this process may use {len(allowed)}")
    return ",".join(map(str, allowed[:count]))


def container_cgroup(name):
    """The container's cgroup, as perf's -G names it."""
    pid = docker("inspect", "-f", "{{.State.Pid}}", name, capture_output=True, text=True).stdout.strip()
    for line in Path(f"/proc/{pid}/cgroup").read_text().splitlines():
        if line.startswith("0::"):
            return line[3:].lstrip("/")
    raise SystemExit(f"lx_ltp_bench: container {name} is in no cgroup v2 group")


def counted(command, cgroup):
    """Run `command` under perf counting the cgroup's syscalls: (exit
    status, syscalls or None when perf counted none)."""
    with tempfile.NamedTemporaryFile("r", suffix=".perf") as report:
        ran = subprocess.run(["perf", "stat", "-x", ",", "-o", report.name, "-a",
                              "-e", SYSCALL_EVENT, "-G", cgroup, "--", *command])
        for line in report.read().splitlines():
            fields = line.split(",")
            if len(fields) > 2 and fields[2] == SYSCALL_EVENT:
                return ran.returncode, int(fields[0]) if fields[0].isdigit() else None
    return ran.returncode, None


def perf_usable(cgroup):
    """Whether perf may count the cgroup's syscalls, as this user."""
    try:
        status, calls = counted(["true"], cgroup)
    except FileNotFoundError:
        return False
    return status == 0 and calls is not None


def linux(work, cpus, memory_mib, jobs):
    """Run the phases in order in one new container: the Reference."""
    vm = virtual_machine()
    work = Path(work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    name = f"ltpbench-{os.getpid()}"
    # Default capabilities and seccomp: tests that would set the clock or
    # load a module get EPERM rather than change the shared host.
    docker("run", "-d", "--init", "--name", name, "--cpuset-cpus", cpuset(cpus),
           "--memory", f"{memory_mib}m", "--memory-swap", f"{memory_mib}m",
           "-v", f"{work}:{work}", "-v", f"{SCRIPT}:{GUEST_SCRIPT}:ro",
           image(), "tail", "-f", "/dev/null", stdout=subprocess.DEVNULL)
    try:
        cgroup = container_cgroup(name)
        perf = perf_usable(cgroup)
        if not perf:
            print("lx_ltp_bench: perf may not count the container's syscalls; writing -", file=sys.stderr)
        speed = {}
        for phase in PHASES:
            command = ["docker", "exec", name, "sh", GUEST_SCRIPT, phase, str(work), str(jobs)]
            start = time.monotonic()
            if perf:
                status, calls = counted(command, cgroup)
            else:
                status, calls = subprocess.run(command).returncode, None
            seconds = time.monotonic() - start
            if status:
                raise SystemExit(f"lx_ltp_bench: phase {phase} failed ({status}); WORK is {work}")
            speed[phase] = (seconds, calls)
            print(f"lx_ltp_bench: {phase} {seconds:.1f} s", file=sys.stderr)
    finally:
        # WORK is the container's root's: give it back to this user.
        subprocess.run(["docker", "exec", name, "chown", "-R", f"{os.getuid()}:{os.getgid()}", str(work)])
        subprocess.run(["docker", "rm", "-f", name], stdout=subprocess.DEVNULL)
    commit = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--short=12", "HEAD"],
                            check=True, capture_output=True, text=True).stdout.strip()
    meta = {"host": socket.gethostname(), "cpu": cpu_model(), "kernel": platform.release(),
            "date": datetime.date.today().isoformat(), "commit": commit, "ltp": LTP_VERSION,
            "cpus": str(cpus), "memory_mib": str(memory_mib), "jobs": str(jobs), "vm": vm}
    return Reference(meta, speed, results((work / "results.json").read_text()))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("linux", help="record the Linux run")
    run.add_argument("work", type=Path, help="the run's directory, bound at its own path")
    run.add_argument("--cpus", type=int, default=2, help="CPUs, as LX_CPUS gives the guest")
    run.add_argument("--memory-mib", type=int, default=2048, help="memory, as LX_MEMORY_MIB gives the guest")
    run.add_argument("--jobs", type=int, help="make's jobs for make-jN and install (default: --cpus)")
    run.add_argument("--out", type=Path, default=TABLE)
    out = commands.add_parser("known", help="write known.tsv")
    out.add_argument("out", type=Path)
    args = parser.parse_args()
    if args.command == "linux":
        if args.memory_mib < 1 or (args.jobs is not None and args.jobs < 1):
            parser.error("--memory-mib and --jobs are positive")
        ref = linux(args.work, args.cpus, args.memory_mib, args.jobs or args.cpus)
        replace(args.out, write_table(ref))
        print(f"lx_ltp_bench: {len(ref.tests)} tests in {args.out}")
    else:
        try:
            rows = known(known_failures.load(), reference_tests())
        except (ValueError, known_failures.KnownFailuresError) as error:
            raise SystemExit(f"lx_ltp_bench: {error}")
        replace(args.out, write_known(rows))


if __name__ == "__main__":
    main()
