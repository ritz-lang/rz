#!/usr/bin/env python3
"""Enforce the FDE crypt layer's performance floor (AGAST #5612).

Runs `harland`'s `bench/fde.ritz` -- the sequential workloads with a budget
that moves at least 1 GiB through the crypt layer, the 4 KiB random ones with
a short budget -- and checks the two budgets docs/FULL_DISK_ENCRYPTION.md
states for the laptop CPU:

  * sequential read and write through the crypt layer: at least 300 MB/s
  * added latency of one 4 KiB random I/O through the crypt layer: at most
    20 microseconds

Both budgets are the laptop CPU's, and the runner is rarely that CPU: GitHub
hands out EPYC 7763, 9V74 and 9V45 and Xeon 6975P runners, and one crypt
path measured 266 to 486 MB/s across them (AGAST #6100). So the check first
times cpu_calibrate.py's fixed workload on one copy, as the bench runs, and
translates the budgets to this host by its speed against the laptop's
(`HostScale`). That workload is general-purpose, not a SIMD cipher: across
those four runners and the laptop it tracked the crypt layer's throughput to
within 16%, so the budgets are given TOLERANCE of slack, and a crypt path
some 20-35% slower than this one fails on any of them.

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

CPU time is not immune to load, though: a busy hyperthread sibling and a
contended cache and memory bus make every instruction cost more of it. That
slows the calibration as much as the cipher -- 16 busy processes took this
crypt layer from 408 to 270 MB/s and the reading from 0.35 to 0.56 CPU-s --
so a reading taken under the same load as the bench cancels it out. A reading
taken before the load arrived does not: one quiet 0.46 CPU-s reading, then a
test-all and a Prism boot pool starting beside the bench, failed a gate at
235 MB/s against a 297 floor. So each run is calibrated before and after and
judged against the slower reading, and a run whose figure misses is measured
again with fresh readings, up to ATTEMPTS times. A row passes if any attempt
meets its bound; a crypt path that is really slower misses on every one.

Run from the workspace root, or from anywhere: the script finds it from its
own path and invokes `./rz` there.
"""

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ritz" / "tools"))
import cpu_calibrate  # the fixed workload the test budget uses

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

# cpu_calibrate.py's workload on one copy, in CPU-s, on the laptop CPU (a
# Ryzen 5 7520U, chungus, idle): 0.57 in fifteen rounds, beside 345 MB/s
# through the crypt layer at 512 B sectors.
REFERENCE_CPU_S = 0.57

# The slack between the calibration and the crypt layer's throughput from
# one CPU design to the next: MB/s x CPU-s ran 165-197 over the hosts above.
TOLERANCE = 0.20

# Calibration rounds, after the warm-up: about half a second each.
CALIBRATION_ROUNDS = 5

# Runs of a bench filter, each between two fresh calibrations, before a
# figure that misses its bound fails the check.
ATTEMPTS = 3

OPERATIONS = ("read", "write")


@dataclass(frozen=True)
class HostScale:
    """This host's speed against the laptop the budgets are written for."""

    cpu_s: float

    @classmethod
    def from_cpu_s(cls, cpu_s: float) -> "HostScale":
        if not cpu_s > 0:
            raise SystemExit(f"cpu calibration must be > 0 CPU-s, got {cpu_s}")
        return cls(cpu_s)

    @property
    def speed(self) -> float:
        """How many times faster than the laptop: 2.0 is twice as fast."""
        return REFERENCE_CPU_S / self.cpu_s

    @property
    def seq_floor(self) -> float:
        return SEQ_MBPS_FLOOR * self.speed * (1.0 - TOLERANCE)

    @property
    def random_ceiling(self) -> float:
        return RANDOM_ADDED_US_CEILING / self.speed / (1.0 - TOLERANCE)


def calibrate() -> HostScale:
    """Time the calibration workload on one copy, as the bench runs."""
    measured = cpu_calibrate.measure(1, CALIBRATION_ROUNDS)
    return HostScale.from_cpu_s(measured["cpu_s"])


@dataclass(frozen=True)
class Verdict:
    """One crypt bench's figure against its bound on one attempt."""

    line: str
    ok: bool
    measured: bool


def workspace_root() -> Path:
    """The repository root: this file is projects/harland/tools/<name>."""
    return Path(__file__).resolve().parents[3]


def run_benches(root: Path, bench_filter: str, budget_ms: int) -> dict[str, int]:
    """Run one bench filter and return each bench's median nanoseconds."""
    command = ["./rz", "bench", "harland", bench_filter,
               "--time", str(budget_ms), "--clock", "cpu"]
    print(f"$ {' '.join(command)}", flush=True)
    result = subprocess.run(command, cwd=root, capture_output=True, text=True,
                            check=False)
    if result.stdout:
        print(result.stdout, end="", flush=True)
    if result.returncode != 0:
        if result.stderr:
            print(result.stderr, end="", file=sys.stderr)
        raise SystemExit(f"rz bench exited {result.returncode}")

    medians: dict[str, int] = {}
    for match in RESULTS.finditer(result.stdout):
        medians[match.group(1)] = int(match.group(2))
    if not medians:
        raise SystemExit("rz bench reported no results")
    return medians


def median(medians: dict[str, int], name: str) -> int | None:
    return medians.get(f"fde/{name}")


def mb_per_second(bytes_moved: int, median_ns: int) -> float:
    """Decimal megabytes per CPU second for a median timed call."""
    return bytes_moved * 1000.0 / median_ns


def seq_verdict(medians: dict[str, int], host: HostScale, name: str,
                plain_name: str) -> Verdict:
    ns = median(medians, name)
    if ns is None or ns <= 0:
        # A bench whose state failed to attach reports 0 ns/op with no
        # samples; it has measured nothing, not run infinitely fast.
        return Verdict(f"  {name:24} MISSING", ok=False, measured=False)
    mbps = mb_per_second(SEQ_BYTES, ns)
    ok = mbps >= host.seq_floor
    plain = median(medians, plain_name)
    baseline = (f", plain {mb_per_second(SEQ_BYTES, plain):7.1f} MB/s"
                if plain else "")
    return Verdict(f"  {name:24} {mbps:7.1f} MB/s (floor "
                   f"{host.seq_floor:.0f}){baseline}  "
                   f"{'ok' if ok else 'FAIL'}", ok=ok, measured=True)


def rand_verdict(medians: dict[str, int], host: HostScale, name: str,
                 plain_name: str) -> Verdict:
    crypt_ns = median(medians, name)
    plain_ns = median(medians, plain_name)
    if (crypt_ns is None or crypt_ns <= 0
            or plain_ns is None or plain_ns <= 0):
        return Verdict(f"  {name:24} MISSING", ok=False, measured=False)
    added_us = (crypt_ns - plain_ns) / 1000.0
    ok = added_us <= host.random_ceiling
    return Verdict(f"  {name:24} {added_us:7.1f} us added per 4 KiB I/O "
                   f"(ceiling {host.random_ceiling:.1f})  "
                   f"{'ok' if ok else 'FAIL'}", ok=ok, measured=True)


JUDGES = {"seq": seq_verdict, "rand": rand_verdict}


def judge(kind: str, medians: dict[str, int],
          host: HostScale) -> dict[str, Verdict]:
    """Every `kind` crypt bench's verdict against `host`'s bounds."""
    verdicts = {}
    for sector in SECTORS:
        for operation in OPERATIONS:
            name = f"{kind}_{operation}_{sector}_crypt"
            verdicts[name] = JUDGES[kind](
                medians, host, name, f"{kind}_{operation}_{sector}_plain")
    return verdicts


def describe(host: HostScale) -> str:
    return (f"host: {host.cpu_s:.3f} CPU-s calibration, {host.speed:.2f}x the "
            f"laptop's speed; floor {host.seq_floor:.0f} MB/s, ceiling "
            f"{host.random_ceiling:.1f} us (laptop budgets "
            f"{SEQ_MBPS_FLOOR:.0f} MB/s, {RANDOM_ADDED_US_CEILING:.0f} us, "
            f"less {TOLERANCE:.0%})")


def print_verdicts(verdicts: dict[str, Verdict]) -> bool:
    """Print the verdicts sector by sector; True if all pass."""
    for sector in SECTORS:
        print(f"\n{sector}-byte sectors")
        for name, verdict in verdicts.items():
            if f"_{sector}_" in name:
                print(verdict.line)
    return all(verdict.ok for verdict in verdicts.values())


def report(medians: dict[str, int], host: HostScale) -> bool:
    """Print one run's figures and their verdict against the budgets
    translated to `host`; True if all pass."""
    print(describe(host))
    verdicts = {}
    for kind in JUDGES:
        verdicts.update(judge(kind, medians, host))
    return print_verdicts(verdicts)


def calibrated_run(root: Path, kind: str, budget_ms: int,
                   fixed: HostScale | None) -> tuple[dict[str, int], HostScale]:
    """Run one bench filter between two calibrations, and judge it against
    the slower: a reading the load arrived after is not this run's host."""
    if fixed is not None:
        return run_benches(root, kind, budget_ms), fixed
    before = calibrate()
    medians = run_benches(root, kind, budget_ms)
    after = calibrate()
    return medians, HostScale.from_cpu_s(max(before.cpu_s, after.cpu_s))


def measure(root: Path, kind: str, budget_ms: int,
            fixed: HostScale | None) -> dict[str, Verdict]:
    """Every `kind` crypt bench's best verdict over up to ATTEMPTS runs."""
    best: dict[str, Verdict] = {}
    for attempt in range(1, ATTEMPTS + 1):
        medians, host = calibrated_run(root, kind, budget_ms, fixed)
        print(f"{kind} attempt {attempt}: {describe(host)}", flush=True)
        for name, verdict in judge(kind, medians, host).items():
            if name not in best or not best[name].ok:
                best[name] = verdict
        missed = [name for name, verdict in best.items()
                  if verdict.measured and not verdict.ok]
        if not missed or attempt == ATTEMPTS:
            break
        for name in missed:
            print(best[name].line)
        print(f"{kind}: {len(missed)} missed; measuring again with a fresh "
              f"calibration", flush=True)
    return best


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--time-seq", type=int, default=4000, metavar="MS",
                        help="sequential budget in ms of CPU time (default: "
                             "4000; >= 1 GiB even at the 300 MB/s floor)")
    parser.add_argument("--time-rand", type=int, default=200, metavar="MS",
                        help="random budget in ms of CPU time (default: 200)")
    parser.add_argument("--cpu-s", type=cpu_calibrate.positive_factor,
                        default=None, metavar="S",
                        help="this host's one-copy calibration in CPU-s, "
                             "instead of measuring it")
    args = parser.parse_args()

    fixed = (HostScale.from_cpu_s(args.cpu_s) if args.cpu_s is not None
             else None)
    root = workspace_root()
    verdicts = measure(root, "seq", args.time_seq, fixed)
    verdicts.update(measure(root, "rand", args.time_rand, fixed))

    if print_verdicts(verdicts):
        print("\nfde bench: performance floor met")
        return 0
    print("\nfde bench: performance floor MISSED", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
