#!/usr/bin/env python3
"""native_build_check.py - after the bootstrap, the Indium build runs only
the native toolchain.

Once ritz0 has built ritz1_bootstrap, and ritz0 with clang has built the
toolchain (rz, rllvm, razm, rld), the image builds with ritz1 for Ritz,
rllvm and razm for objects, and rld to link. This check proves it:

  native_build_check.py run [WORKSPACE] [--target T]
      bootstrap the toolchain in WORKSPACE (default: the repository holding
      this file), then build `make -C projects/indium T` (default
      prism-image) under `strace -f`, with an empty object cache so every
      module compiles, and check the trace
  native_build_check.py check TRACE
      check a trace `strace -f -e trace=execve,clone,clone3,fork,vfork`
      wrote

A violation is any program the traced build runs that is not the native
toolchain's:

  clang       clang, at all: a compile, a link or `--version`
  ritz0       Python running anything in projects/ritz/ritz0, rz0, or a
              build.py build with `--compiler ritz0`
  hosted      a hosted (Linux) link: `rld --hosted`, `ld`, `gcc`, `cc`.
              The image ships Harland bins; the only Linux binaries are the
              toolchain's and goliath2, which packs the root pool: the
              bootstrap built them

Bringing ritz1_bootstrap up to date (`make ... ritz1_bootstrap`) is the
bootstrap, so that process and everything under it are not checked.

Exit: 0 clean; 1 a violation (each printed); 2 usage, or the build or the
bootstrap failed; 3 strace is missing (a SETUP ERROR).

Standard library only.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

EXIT_CLEAN = 0
EXIT_VIOLATION = 1
EXIT_USAGE = 2
EXIT_SETUP = 3

# `PID execve("PATH", ["argv0", ...], ...`: the argv is the bracketed list.
_EXECVE = re.compile(r'^(\d+) +execve\("([^"]*)", \[(.*?)\](?:, 0x[0-9a-f]+| \.\.\.)')
_EXECVE_RESUMED = re.compile(r'^(\d+) +<\.\.\. execve resumed>.*= (-?\d+)')
_SPAWN = re.compile(r'^(\d+) +.*\b(?:clone3?|v?fork)\b.*= (\d+)$')
_ARG = re.compile(r'"((?:[^"\\]|\\.)*)"')
_RESULT = re.compile(r'= (-?\d+)(?: [A-Z]+ .*)?$')

HOSTED_LINKERS = ("ld", "ld.bfd", "ld.gold", "gcc", "cc", "g++", "c++")


@dataclass
class Exec:
    pid: int
    path: str
    argv: list[str]


@dataclass
class Trace:
    execs: list[Exec] = field(default_factory=list)
    parent: dict[int, int] = field(default_factory=dict)


def parse_trace(text: str) -> Trace:
    """Every execve that succeeded, and each process's parent."""
    trace = Trace()
    pending: dict[int, Exec] = {}
    for line in text.splitlines():
        spawn = _SPAWN.match(line)
        if spawn:
            trace.parent[int(spawn.group(2))] = int(spawn.group(1))
            continue
        resumed = _EXECVE_RESUMED.match(line)
        if resumed:
            done = pending.pop(int(resumed.group(1)), None)
            if done is not None and resumed.group(2) == "0":
                trace.execs.append(done)
            continue
        call = _EXECVE.match(line)
        if not call:
            continue
        pid = int(call.group(1))
        argv = [bytes(a, "utf-8").decode("unicode_escape") for a in _ARG.findall(call.group(3))]
        ran = Exec(pid, call.group(2), argv)
        if line.endswith("<unfinished ...>"):
            pending[pid] = ran
            continue
        result = _RESULT.search(line)
        if result and result.group(1) == "0":
            trace.execs.append(ran)
    return trace


def is_bootstrap(e: Exec) -> bool:
    """`make ... ritz1_bootstrap`: ritz0 building ritz1, the bootstrap."""
    return Path(e.path).name == "make" and "ritz1_bootstrap" in e.argv[1:]


def violation(e: Exec) -> str | None:
    """What `e` is, when it is not the native toolchain's, else None."""
    name = Path(e.path).name
    args = e.argv[1:]
    if name.startswith("clang"):
        return "clang"
    if name.startswith("python"):
        script = args[0] if args else ""
        if "/ritz0/" in script or Path(script).name == "rz0":
            return "ritz0"
        if Path(script).name == "build.py" and "ritz0" in args:
            return "ritz0"
        if script == "-c" and len(args) > 1 and "ritz0" in args[1]:
            return "ritz0"
    if name == "rld" and "--hosted" in args:
        return "hosted"
    if name in HOSTED_LINKERS:
        return "hosted"
    return None


def violations(trace: Trace) -> list[tuple[str, Exec]]:
    """Each violating exec outside the bootstrap's process trees, in order."""
    boot: set[int] = {e.pid for e in trace.execs if is_bootstrap(e)}

    def under_bootstrap(pid: int) -> bool:
        seen: set[int] = set()
        while pid not in seen:
            if pid in boot:
                return True
            seen.add(pid)
            parent = trace.parent.get(pid)
            if parent is None:
                return False
            pid = parent
        return False

    found = []
    for e in trace.execs:
        kind = violation(e)
        if kind is not None and not under_bootstrap(e.pid):
            found.append((kind, e))
    return found


def report(found: list[tuple[str, Exec]]) -> int:
    if not found:
        print("native build: no clang, no ritz0, no hosted link")
        return EXIT_CLEAN
    counts: dict[str, int] = {}
    for kind, e in found:
        counts[kind] = counts.get(kind, 0) + 1
        print(f"VIOLATION {kind}: {' '.join(e.argv)[:300]}")
    summary = ", ".join(f"{n} {k}" for k, n in sorted(counts.items()))
    print(f"native build: {len(found)} violation(s): {summary}")
    return EXIT_VIOLATION


def bootstrap(root: Path, env: dict) -> bool:
    """ritz1_bootstrap, rz, the three producers and the pool packer: what
    the traced build may then only run."""
    steps = [
        ["make", "-C", str(root / "projects" / "ritz"), "ritz1_bootstrap"],
        [str(root / "rz"), "--version"],
    ] + [[sys.executable, str(root / "projects" / "ritz" / "producers.py"), "path", tool]
         for tool in ("rllvm", "razm", "rld")] + [
        [str(root / "rz"), "build", "goliath", "--compiler", "ritz1"]]
    for cmd in steps:
        print(f"=== bootstrap: {' '.join(cmd)}", flush=True)
        if subprocess.run(cmd, cwd=root, env=env).returncode != 0:
            print(f"FAIL: bootstrap step failed: {' '.join(cmd)}", flush=True)
            return False
    return True


def cmd_run(args: list[str]) -> int:
    target = "prism-image"
    if "--target" in args:
        at = args.index("--target")
        if at + 1 >= len(args):
            return usage()
        target = args[at + 1]
        del args[at:at + 2]
    if len(args) > 1:
        return usage()
    root = Path(args[0]).resolve() if args else Path(__file__).resolve().parents[3]
    if shutil.which("strace") is None:
        print("SETUP ERROR: strace is not installed", file=sys.stderr)
        return EXIT_SETUP
    env = dict(os.environ)
    if not bootstrap(root, env):
        return EXIT_USAGE
    with tempfile.TemporaryDirectory(prefix="native-build-check-") as scratch:
        log = Path(scratch) / "trace.txt"
        env["RITZ_CACHE_DIR"] = str(Path(scratch) / "cas")
        cmd = ["strace", "-f", "-qq", "-s", "4096",
               "-e", "trace=execve,clone,clone3,fork,vfork", "-e", "signal=none",
               "-o", str(log), "make", "-C", str(root / "projects" / "indium"), target]
        print(f"=== traced: make -C projects/indium {target}", flush=True)
        if subprocess.run(cmd, cwd=root, env=env).returncode != 0:
            print(f"FAIL: make {target} failed", flush=True)
            return EXIT_USAGE
        return report(violations(parse_trace(log.read_text(errors="replace"))))


def usage() -> int:
    print("usage: native_build_check.py run [WORKSPACE] [--target T] | check TRACE",
          file=sys.stderr)
    return EXIT_USAGE


def main(argv: list[str]) -> int:
    if not argv:
        return usage()
    if argv[0] == "run":
        return cmd_run(argv[1:])
    if argv[0] == "check" and len(argv) == 2:
        return report(violations(parse_trace(Path(argv[1]).read_text(errors="replace"))))
    return usage()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
