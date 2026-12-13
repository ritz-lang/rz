#!/usr/bin/env python3
"""Benchmark ritzgrep and optional comparison binaries on one generated log."""

import argparse
import os
import pathlib
import random
import statistics
import subprocess
import tempfile
import time


MESSAGE = b"disk quota exceeded while writing ledger"
LINE = b"2026-12-12 job=settle-batch result=ok node=worker-42 ledger checkpoint complete\n"
CASES = (
    ("one-byte miss", ["-F", "Q"], 1),
    ("short literal", ["-F", "quota"], 0),
    ("long literal", ["-F", MESSAGE.decode()], 0),
    ("long literal / numbered", ["-Fn", MESSAGE.decode()], 0),
    ("long literal / mmap", ["--mmap", "-F", MESSAGE.decode()], 0),
    ("long literal / count", ["-Fc", MESSAGE.decode()], 0),
    ("regex with required text", [r"disk [a-z]+ exceeded"], 0),
    ("dense only-matching", ["-Fo", "worker"], 0),
)


def make_log(path, size, seed):
    rng = random.Random(seed)
    chunks = max(2, size // (len(LINE) * 1024))
    hit = rng.randrange(chunks // 2, chunks)
    block = LINE * 1024
    with path.open("wb") as log:
        for index in range(chunks):
            log.write(block)
            if index == hit:
                log.write(MESSAGE + b"\n")
        log.flush()
        os.fsync(log.fileno())


def evict_log(path):
    with path.open("rb") as log:
        os.posix_fadvise(log.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)


def measure(executable, flags, path, expected, repeats, cold):
    samples = []
    for _ in range(repeats + 1):
        if cold:
            evict_log(path)
        started = time.perf_counter()
        run = subprocess.run(
            [executable, *flags, str(path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            check=False,
        )
        samples.append(time.perf_counter() - started)
        if run.returncode != expected or run.stderr:
            raise SystemExit(
                f"{executable} {flags}: status {run.returncode}, {run.stderr.decode(errors='replace')}"
            )
    return statistics.median(samples[1:])


def first_output(executable, flags, path):
    started = time.perf_counter()
    with subprocess.Popen([executable, *flags, str(path)], stdout=subprocess.PIPE) as child:
        first = child.stdout.read(1)
        elapsed = time.perf_counter() - started
        while child.stdout.read(64 * 1024):
            pass
    return elapsed if first else None


def peak_rss(executable, flags, path):
    timing = path.with_suffix(".rss")
    subprocess.run(
        ["/usr/bin/time", "-f", "%M", "-o", str(timing), executable, *flags, str(path)],
        stdout=subprocess.DEVNULL,
        check=False,
    )
    return int(timing.read_text().splitlines()[-1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binaries", nargs="+", help="paths to release binaries, or executable names on PATH")
    parser.add_argument("--mib", type=int, default=128, help="approximate size of the generated log")
    parser.add_argument("--repeats", type=int, default=5, help="timed runs per case, after one warm-up")
    parser.add_argument("--seed", type=int, default=0, help="placement of the matching line")
    parser.add_argument("--details", action="store_true", help="also measure first output and Linux peak RSS")
    parser.add_argument("--cold", action="store_true", help="request eviction of this log before each run")
    args = parser.parse_args()
    if args.cold and not hasattr(os, "posix_fadvise"):
        parser.error("--cold requires posix_fadvise")
    if args.details and not pathlib.Path("/usr/bin/time").exists():
        parser.error("--details requires GNU /usr/bin/time")
    if args.mib < 1 or args.repeats < 1:
        parser.error("--mib and --repeats must be positive")
    with tempfile.TemporaryDirectory(prefix="ritzgrep-bench-") as scratch:
        path = pathlib.Path(scratch) / "search.log"
        make_log(path, args.mib * 1024**2, args.seed)
        mib = path.stat().st_size / 1024**2
        cache = "eviction-advised" if args.cold else "warm"
        print(f"{mib:.1f} MiB, median of {args.repeats} {cache} runs. Output sent to /dev/null.")
        header = f"{'case':30} {'binary':20} {'seconds':>10} {'MiB/s':>10}"
        if args.details:
            header += f" {'first ms':>10} {'RSS KiB':>10}"
        print(header)
        for name, flags, expected in CASES:
            for executable in args.binaries:
                elapsed = measure(executable, flags, path, expected, args.repeats, args.cold)
                row = f"{name:30} {pathlib.Path(executable).name:20} {elapsed:10.4f} {mib / elapsed:10.1f}"
                if args.details:
                    if args.cold:
                        evict_log(path)
                    first = first_output(executable, flags, path)
                    latency = "-" if first is None else f"{first * 1000:.1f}"
                    if args.cold:
                        evict_log(path)
                    row += f" {latency:>10} {peak_rss(executable, flags, path):10}"
                print(row)


if __name__ == "__main__":
    main()
