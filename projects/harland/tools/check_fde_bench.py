#!/usr/bin/env python3
"""Enforce the FDE crypt layer's performance floor (AGAST #5612).

Runs `harland`'s `bench/fde.ritz` -- the sequential workloads with a budget
that moves at least 1 GiB through the crypt layer, the 4 KiB random ones with
a short budget -- and checks the two budgets docs/FULL_DISK_ENCRYPTION.md
states for the laptop CPU:

  * sequential read and write through the crypt layer: at least 300 MB/s
  * added latency of one 4 KiB random I/O through the crypt layer: at most
    20 microseconds

Both are checked at 512 B and 4 KiB device sectors. Throughput is the median
sample; added latency is the crypt median less the plain RAM device's median,
so a slower cipher path or a per-sector overhead fails the check rather than
passing as noise. Every bench the check needs must report, so a bench that
stops building or is dropped fails it too.

The benches are timed on the bench thread's CPU time (`rz bench --clock
cpu`), not the monotonic clock. A sequential call moves 64 MiB and spans many
scheduler slices; on a shared runner every slice another process takes would
be counted against the cipher, and the floor would measure the runner's load
rather than the crypt layer.

Run from the workspace root, or from anywhere: the script finds it from its
own path and invokes `./rz` there.
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, Optional

# The sequential workload's transfer, and the 4 KiB random I/O's size. They
# mirror DISK_BYTES and RANDOM_IO_BYTES in bench/fde.ritz.
SEQ_BYTES = 64 * 1024 * 1024
RANDOM_BYTES = 4096

SEQ_MBPS_FLOOR = 300.0
RANDOM_ADDED_US_CEILING = 20.0

SECTORS = (512, 4096)
RESULTS = re.compile(
    r"^bench (fde/\S+): (\d+) ns/op "
    r"\(p95 (\d+), min (\d+), mad (\d+)\), \d+ ops/s$",
    re.MULTILINE,
)


def workspace_root() -> Path:
    """The repository root: this file is projects/harland/tools/<name>."""
    return Path(__file__).resolve().parents[3]


def run_benches(root: Path, bench_filter: str, budget_ms: int) -> Dict[str, int]:
    """Run one bench filter and return each bench's median nanoseconds."""
    command = ["./rz", "bench", "harland", bench_filter,
               "--time", str(budget_ms), "--clock", "cpu"]
    print(f"$ {' '.join(command)}", flush=True)
    result = subprocess.run(command, cwd=root, capture_output=True, text=True)
    if result.stdout:
        print(result.stdout, end="", flush=True)
    if result.returncode != 0:
        if result.stderr:
            print(result.stderr, end="", file=sys.stderr)
        raise SystemExit(f"rz bench exited {result.returncode}")

    medians: Dict[str, int] = {}
    for match in RESULTS.finditer(result.stdout):
        medians[match.group(1)] = int(match.group(2))
    if not medians:
        raise SystemExit("rz bench reported no results")
    return medians


def median(medians: Dict[str, int], name: str) -> Optional[int]:
    return medians.get(f"fde/{name}")


def mb_per_second(bytes_moved: int, median_ns: int) -> float:
    """Decimal megabytes per CPU second for a median timed call."""
    return bytes_moved * 1000.0 / median_ns


def report(medians: Dict[str, int]) -> bool:
    """Print the measured figures and their verdict; True if all pass."""
    passed = True
    for sector in SECTORS:
        print(f"\n{sector}-byte sectors")
        for operation in ("read", "write"):
            name = f"seq_{operation}_{sector}_crypt"
            ns = median(medians, name)
            if ns is None or ns <= 0:
                # A bench whose state failed to attach reports 0 ns/op with
                # no samples; it has measured nothing, not run infinitely fast.
                print(f"  {name:24} MISSING")
                passed = False
                continue
            mbps = mb_per_second(SEQ_BYTES, ns)
            ok = mbps >= SEQ_MBPS_FLOOR
            passed = passed and ok
            plain = median(medians, f"seq_{operation}_{sector}_plain")
            baseline = (f", plain {mb_per_second(SEQ_BYTES, plain):7.1f} MB/s"
                        if plain else "")
            verdict = "ok" if ok else "FAIL"
            print(f"  {name:24} {mbps:7.1f} MB/s (floor "
                  f"{SEQ_MBPS_FLOOR:.0f}){baseline}  {verdict}")

        for operation in ("read", "write"):
            name = f"rand_{operation}_{sector}_crypt"
            crypt_ns = median(medians, name)
            plain_ns = median(medians, f"rand_{operation}_{sector}_plain")
            if (crypt_ns is None or crypt_ns <= 0
                    or plain_ns is None or plain_ns <= 0):
                print(f"  {name:24} MISSING")
                passed = False
                continue
            added_us = (crypt_ns - plain_ns) / 1000.0
            ok = added_us <= RANDOM_ADDED_US_CEILING
            passed = passed and ok
            verdict = "ok" if ok else "FAIL"
            print(f"  {name:24} {added_us:7.1f} us added per 4 KiB I/O "
                  f"(ceiling {RANDOM_ADDED_US_CEILING:.0f})  {verdict}")
    return passed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--time-seq", type=int, default=4000, metavar="MS",
                        help="sequential budget in ms of CPU time (default: "
                             "4000; >= 1 GiB even at the 300 MB/s floor)")
    parser.add_argument("--time-rand", type=int, default=200, metavar="MS",
                        help="random budget in ms of CPU time (default: 200)")
    args = parser.parse_args()

    root = workspace_root()
    medians = run_benches(root, "seq", args.time_seq)
    medians.update(run_benches(root, "rand", args.time_rand))

    print()
    if report(medians):
        print(f"\nfde bench: performance floor met")
        return 0
    print(f"\nfde bench: performance floor MISSED", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
