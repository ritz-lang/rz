#!/usr/bin/env python3
"""Render a Harland sampling profile as flat and per-process hot lists.

The kernel samples on the scheduler tick (projects/harland/docs/PROFILING.md)
and writes the capture either to the serial log (`prof_dump`) or to a
profiling tool through the Prof syscall, which writes the same text:

    [prof] status enabled=0 every=1 tick_hz=100 capacity=256 produced=37 ...
    [prof] sample rip=0xFFFFFFFF80123456 rbp=0x0 pid=7 cpu=0 flags=1

Resolve the addresses with one or more ELF images:

    prof_report.py boot.log --elf projects/harland/build/debug/harland.elf
    prof_report.py profile.txt --pid-elf 7=build/init.elf --json

A sample's pid selects its `--pid-elf` image when it has one, else the
shared `--elf` images are searched for the address. Without a symbol the address is
printed as is. `--callers` is accepted and reported as unavailable: a call
graph would need a validated frame-pointer walk of the sampled stack, which
this dump does not carry (PROFILING.md, "What it cannot do").
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

SAMPLE_RE = re.compile(
    r"(?:\[prof\]\s+sample|PROF)\s+"
    r"rip=(?P<rip>0x[0-9A-Fa-f]+|\d+)\s+"
    r"(?:rbp=(?P<rbp>0x[0-9A-Fa-f]+|\d+)\s+)?"
    r"pid=(?P<pid>\d+)\s+"
    r"cpu=(?P<cpu>\d+)\s+"
    r"flags=(?P<flags>\d+)"
)

STATUS_RE = re.compile(r"\[prof\]\s+status\s+(?P<body>.+)")

STATUS_FIELDS = (
    "enabled", "every", "tick_hz", "capacity", "produced", "consumed",
    "dropped",
)


@dataclass(frozen=True)
class Sample:
    rip: int
    rbp: int
    pid: int
    cpu: int
    flags: int

    @property
    def user(self) -> bool:
        return (self.flags & 1) != 0


@dataclass(frozen=True)
class Symbol:
    start: int
    size: int
    name: str


def parse_profile(text: str) -> tuple[dict[str, int], list[Sample]]:
    """(status, samples) from a serial log or a Prof read transcript.

    Lines that are not ours are ignored, so a whole boot log can be passed.
    A status line starts a dump (`prof_dump` writes it first), and the last
    dump wins: a boot's klog-dump repeats the log, and a restart is two
    captures. Dropping the earlier samples is what keeps a repeated dump
    from counting its records twice.
    """
    status: dict[str, int] = {}
    samples: list[Sample] = []
    for line in text.splitlines():
        m = SAMPLE_RE.search(line)
        if m:
            samples.append(
                Sample(
                    rip=int(m.group("rip"), 0),
                    rbp=int(m.group("rbp"), 0) if m.group("rbp") else 0,
                    pid=int(m.group("pid")),
                    cpu=int(m.group("cpu")),
                    flags=int(m.group("flags")),
                )
            )
            continue
        m = STATUS_RE.search(line)
        if not m:
            continue
        status = {}
        samples = []
        fields = dict(
            pair.split("=", 1)
            for pair in m.group("body").split()
            if "=" in pair
        )
        for key in STATUS_FIELDS:
            if key in fields:
                try:
                    status[key] = int(fields[key], 0)
                except ValueError:
                    pass
    return status, samples


def parse_nm(text: str) -> list[Symbol]:
    """Symbols from `nm -n -S --defined-only` or `nm -n --defined-only`.

    Sorted by address. A symbol without a size is bounded by the next one;
    the last zero-size symbol ends at the highest address it can own.
    """
    symbols: list[Symbol] = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 4 and re.fullmatch(r"[0-9A-Fa-f]+", parts[0]) and re.fullmatch(r"[0-9A-Fa-f]+", parts[1]):
            addr, size, _kind, name = parts
            symbols.append(Symbol(int(addr, 16), int(size, 16), name))
        elif len(parts) == 3 and re.fullmatch(r"[0-9A-Fa-f]+", parts[0]):
            addr, _kind, name = parts
            symbols.append(Symbol(int(addr, 16), 0, name))
    symbols.sort(key=lambda s: s.start)
    bounded: list[Symbol] = []
    for i, sym in enumerate(symbols):
        size = sym.size
        if size == 0:
            nxt = symbols[i + 1].start if i + 1 < len(symbols) else sym.start + 1
            size = max(1, nxt - sym.start)
        bounded.append(Symbol(sym.start, size, sym.name))
    return bounded


def load_symbols(elf: Path) -> list[Symbol]:
    """Symbols of an ELF, through nm (with sizes when it has them)."""
    for args in (
        ["nm", "-n", "-S", "--defined-only", str(elf)],
        ["nm", "-n", "--defined-only", str(elf)],
        ["nm", "-n", str(elf)],
    ):
        try:
            out = subprocess.run(args, capture_output=True, text=True, check=True).stdout
        except (OSError, subprocess.CalledProcessError):
            continue
        symbols = parse_nm(out)
        if symbols:
            return symbols
    return []


def find_symbol(addr: int, symbols: list[Symbol]) -> Symbol | None:
    """The symbol whose [start, start + size) holds `addr`, or None."""
    lo, hi = 0, len(symbols)
    while lo < hi:
        mid = (lo + hi) // 2
        if symbols[mid].start <= addr:
            lo = mid + 1
        else:
            hi = mid
    if lo == 0:
        return None
    sym = symbols[lo - 1]
    return sym if addr < sym.start + sym.size else None


class Resolver:
    """Name an address with the image its pid selects, else any image."""

    def __init__(self, shared: list[Symbol], by_pid: dict[int, list[Symbol]]):
        self.shared = shared
        self.by_pid = by_pid

    def resolve(self, addr: int, pid: int) -> str:
        images = [self.shared]
        if pid in self.by_pid:
            images.insert(0, self.by_pid[pid])
        for symbols in images:
            sym = find_symbol(addr, symbols)
            if sym is not None:
                return f"{sym.name}+0x{addr - sym.start:x}"
        return f"0x{addr:x}"


def flat_counts(samples: list[Sample], resolver: Resolver) -> list[tuple[str, int]]:
    """(name, samples) most sampled first."""
    counts: dict[str, int] = {}
    for sample in samples:
        name = resolver.resolve(sample.rip, sample.pid)
        counts[name] = counts.get(name, 0) + 1
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))


def per_pid_counts(samples: list[Sample], resolver: Resolver) -> dict[int, list[tuple[str, int]]]:
    """Each pid's (name, samples), most sampled first."""
    by_pid: dict[int, list[Sample]] = {}
    for sample in samples:
        by_pid.setdefault(sample.pid, []).append(sample)
    return {
        pid: flat_counts(rows, resolver)
        for pid, rows in sorted(by_pid.items())
    }


def render_text(status: dict[str, int], samples: list[Sample], resolver: Resolver, top: int) -> str:
    lines: list[str] = []
    produced = status.get("produced", len(samples))
    dropped = status.get("dropped", 0)
    lines.append(f"Profile: {len(samples)} samples ({produced} produced, {dropped} dropped)")
    if status.get("tick_hz"):
        every = status.get("every", 1)
        lines.append(f"  tick {status['tick_hz']} Hz, every {every} ticks")
    lines.append("")
    lines.append("Flat (hot functions):")
    flat = flat_counts(samples, resolver)
    total = len(samples) or 1
    for name, count in flat[:top] if top else flat:
        lines.append(f"  {100.0 * count / total:6.2f}% {count:6d}  {name}")
    lines.append("")
    lines.append("Per process:")
    for pid, rows in per_pid_counts(samples, resolver).items():
        user = sum(1 for s in samples if s.pid == pid and s.user)
        lines.append(f"  pid {pid}: {sum(c for _, c in rows)} samples ({user} in ring 3)")
        for name, count in rows[:top] if top else rows:
            lines.append(f"    {100.0 * count / total:6.2f}% {count:6d}  {name}")
    return "\n".join(lines)


def render_json(status: dict[str, int], samples: list[Sample], resolver: Resolver, top: int) -> str:
    flat = flat_counts(samples, resolver)
    if top:
        flat = flat[:top]

    def include(rows: list[tuple[str, int]]) -> list[dict[str, object]]:
        return [{"symbol": name, "samples": count} for name, count in rows]

    return json.dumps(
        {
            "status": status,
            "samples": len(samples),
            "flat": include(flat),
            "per_pid": {
                str(pid): include(rows if not top else rows[:top])
                for pid, rows in per_pid_counts(samples, resolver).items()
            },
        },
        indent=2,
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Render a Harland sampling profile.")
    ap.add_argument("profile", type=Path, help="a serial log or a Prof read transcript")
    ap.add_argument("--elf", action="append", default=[], type=Path, metavar="PATH",
                    help="an ELF to symbolize with (repeatable)")
    ap.add_argument("--pid-elf", action="append", default=[], metavar="PID=PATH",
                    help="the ELF a process's samples resolve against (repeatable)")
    ap.add_argument("--top", type=int, default=0, help="show at most N rows per list")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument("--callers", action="store_true",
                    help="call attribution (unavailable in this format)")
    args = ap.parse_args(argv)

    text = args.profile.read_text(errors="replace")
    status, samples = parse_profile(text)
    if not samples and not status:
        print(f"No profile records in {args.profile}", file=sys.stderr)
        return 1
    shared: list[Symbol] = []
    for elf in args.elf:
        shared.extend(load_symbols(elf))
    by_pid: dict[int, list[Symbol]] = {}
    for spec in args.pid_elf:
        pid_text, _, path_text = spec.partition("=")
        if not path_text:
            ap.error(f"--pid-elf wants PID=PATH, got {spec!r}")
            continue
        by_pid.setdefault(int(pid_text, 0), []).extend(load_symbols(Path(path_text)))
    resolver = Resolver(shared, by_pid)
    if args.callers:
        print("call attribution unavailable: the dump carries no validated stack chain",
              file=sys.stderr)
    if args.json:
        print(render_json(status, samples, resolver, args.top))
    else:
        print(render_text(status, samples, resolver, args.top))
    return 0


if __name__ == "__main__":
    sys.exit(main())
