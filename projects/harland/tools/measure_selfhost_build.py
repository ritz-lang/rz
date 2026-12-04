#!/usr/bin/env python3
"""Measure one full ritz1 -> rllvm -> rld build on Linux (AGAST #5233).

M1.6b has to know whether a full compiler build fits on the Harland guest.
The guest reports its own free RAM and /tmp space (harland/tier1/src/src_check.ritz);
this measures the other half on the Linux host, where the build is the same
pipeline: ritz1_bootstrap compiles the modules, rllvm turns each .ll into an
object, rld links them.

    tools/measure_selfhost_build.py [--compiler ritz1_bootstrap]

It clears the package's build/debug (a build output, never a source), runs
`rz build ritz/ritz1 --compiler <compiler> -g --no-cache`, and records:

  peak_rss_kb   the largest resident set of any process in the build
                (getrusage(RUSAGE_CHILDREN), which folds in descendants)
  temp_bytes    the .ll/.o/.d/.s intermediates the build wrote
  temp_files    how many there were
  wall_s        the build's wall time
  elf_bytes     the linked ritz1.harland.elf

Exit: 0 measured; 1 the build failed; 3 the compiler is not built.
"""

from __future__ import annotations

import argparse
import resource
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PACKAGE = "ritz/ritz1"
PROFILE_DIR = ROOT / "projects/ritz/ritz1/build/debug"
ELF = PROFILE_DIR / "ritz1.harland.elf"
INTERMEDIATE = {".ll", ".o", ".d", ".s"}
EXIT_SETUP = 3


def intermediate_bytes(directory: Path) -> tuple[int, int]:
    """(bytes, files) of the build's intermediate files under `directory`."""
    total = count = 0
    for path in directory.rglob("*"):
        if path.is_file() and path.suffix in INTERMEDIATE:
            total += path.stat().st_size
            count += 1
    return total, count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--compiler", default="ritz1_bootstrap",
                        choices=("ritz0", "ritz1_bootstrap", "ritz1"))
    args = parser.parse_args(argv)

    compiler = ROOT / f"projects/ritz/ritz1/build/{args.compiler}"
    if args.compiler != "ritz0" and not compiler.is_file():
        hint = "ritz1-bootstrap" if args.compiler == "ritz1" else args.compiler
        print(f"measure_selfhost_build: {args.compiler} is not built: run "
              f"`make -C projects/ritz {hint}`", file=sys.stderr)
        return EXIT_SETUP

    # The artifacts are outputs; clearing them makes this one whole build.
    shutil.rmtree(PROFILE_DIR, ignore_errors=True)

    cmd = [str(ROOT / "rz"), "build", PACKAGE, "--compiler", args.compiler,
           "-g", "--no-cache"]
    start = time.monotonic()
    result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    wall = time.monotonic() - start
    if result.returncode != 0:
        sys.stderr.write(result.stdout[-4000:])
        sys.stderr.write(result.stderr[-4000:])
        print(f"measure_selfhost_build: the build failed (exit "
              f"{result.returncode})", file=sys.stderr)
        return 1

    peak_kb = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    temp_bytes, temp_files = intermediate_bytes(PROFILE_DIR)
    elf_bytes = ELF.stat().st_size if ELF.is_file() else 0
    print(f"measure_selfhost_build: peak_rss_kb={peak_kb} temp_bytes={temp_bytes} "
          f"temp_files={temp_files} wall_s={wall:.1f} elf_bytes={elf_bytes} "
          f"compiler={args.compiler}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
