#!/usr/bin/env python3
"""Soak goliath on random histories cut at random places.

    python3 projects/goliath/tools/crash_seeds.py --seeds 1:500 --cuts 30 --jobs 16

Builds test/test_crash_seeds.ritz once, then runs it once a seed: the
history of that seed, on one device and on a mirror with each side at
fault, `--cuts` cuts of each. A failing seed is printed with the cut that
failed; `G2_CRASH_SEED=<n> G2_CRASH_CUTS=<cuts> ./rz test goliath
test_crash_seeds` runs it again. Exits 1 when any seed fails.
"""

import argparse
import concurrent.futures
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "projects/goliath/test/test_crash_seeds.ritz"
CASE_TIMEOUT_MS = 1800000
TESTS = 3


def built(tmp: str, compiler: str) -> str:
    os.environ.setdefault("RITZ_PATH", str(ROOT / "projects/ritz"))
    sys.path[:0] = [str(ROOT / "projects/ritz/ritz0"), str(ROOT / "projects/ritz")]
    import test_runner
    exe, error = test_runner.build_test_binary(str(SOURCE), tmp, compiler)
    if error:
        sys.exit(f"crash_seeds: {error}")
    return exe


def run_seed(exe: str, seed: int, cuts: int) -> list:
    """The failing tests of `seed`, as (test, what it printed)."""
    env = dict(os.environ, G2_CRASH_SEED=str(seed), G2_CRASH_CUTS=str(cuts))
    ran = subprocess.run([exe, "--json", "--no-color", "-t", str(CASE_TIMEOUT_MS)],
                         env=env, capture_output=True, text=True, errors="replace",
                         cwd=ROOT / "projects/goliath")
    try:
        tests = json.loads(ran.stdout)["tests"]
    except (ValueError, KeyError):
        return [("the test binary", f"exit {ran.returncode}: {ran.stderr[-2000:]}")]
    return [(t["name"], json.dumps(t)) for t in tests if t.get("status") != "pass"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", default="1:100", help="FIRST:COUNT (default 1:100)")
    ap.add_argument("--cuts", type=int, default=30, help="cuts per history and side (default 30)")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--seconds", type=float, help="start no seed after this long")
    ap.add_argument("--compiler", default="ritz1")
    args = ap.parse_args()
    first, count = (int(n) for n in args.seeds.split(":"))
    began = time.monotonic()
    ran = failed = 0

    def one(seed: int):
        if args.seconds and time.monotonic() - began > args.seconds:
            return None
        return run_seed(exe, seed, args.cuts)

    with tempfile.TemporaryDirectory(prefix="crash-seeds-") as tmp:
        exe = built(tmp, args.compiler)
        with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
            seeds = range(first, first + count)
            for seed, failures in zip(seeds, pool.map(one, seeds)):
                if failures is None:
                    continue
                ran += 1
                failed += bool(failures)
                for name, said in failures:
                    print(f"seed {seed}: {name}: {said}", flush=True)
    print(f"{ran} seeds, {ran * TESTS * args.cuts} cuts, {failed} seeds failed, "
          f"{time.monotonic() - began:.0f} s")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
