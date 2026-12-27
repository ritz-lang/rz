#!/usr/bin/env python3
"""Judge a storage disk that `goliath2 check` calls damaged after a power cut.

A commit writes its uberblock to the ring as one copy per label, between two
flushes (goliath uberblock_ring.ritz, `ring_commit_on`), and the next mount
rewrites the ring when a copy is missing (pool_mount.ritz, `ring_rewrite_on`).
A cut that falls between the copy writes therefore leaves the newest txg in
some labels and the slot's older txg in the rest, and `check` reports exactly
one finding: `uberblock: F of W copies verify`. The slots are 4 KiB-aligned
pages, so no copy can be half written.

`judge` accepts exactly that, for one torn copy, and nothing more:

  - the only finding is the copies line, and it counts one copy short;
  - in every label, the newest txg's slot holds that txg, or (in the one label
    short of it) an older txg that verifies, or zeroes when the ring has not
    yet wrapped to that slot;
  - no slot holds bytes that do not verify;
  - a scrub of a copy of the disk succeeds, and `check` then finds the copy
    clean.

The original disk is never written: it stays as evidence. Every verdict
prints the per-label txgs, so a gate log settles the case by itself.

Usage: powercut_ring.py judge GOLIATH2 DISK    exit 0 accepted, 1 refused
       powercut_ring.py txgs GOLIATH2 DISK     the per-label txgs only
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from typing import Callable

# goliath format.ritz: the ring starts one block into a label, one block a slot.
RING_IN_LABEL = 4096
UBERBLOCK_SIZE = 4096
UBERBLOCK_SLOTS = 32

LABEL_LINE = re.compile(r"^\s*device (\d+) label (\d+) at (\d+):")
SLOT_LINE = re.compile(r"^\s*device (\d+) label (\d+) slot (\d+): txg (\d+) ")
COPIES_LINE = re.compile(r"^uberblock: (\d+) of (\d+) copies verify$")

Label = tuple[int, int]  # (device, label)


@dataclass
class Ring:
    """What `goliath2 dump --labels --uberblocks` shows of a disk."""

    labels: dict[Label, int]  # label -> its byte offset on its device
    slots: dict[Label, dict[int, int]]  # label -> slot -> txg, verifying slots only

    def newest(self) -> int | None:
        txgs = [t for held in self.slots.values() for t in held.values()]
        return max(txgs) if txgs else None


def parse_ring(labels_text: str, uberblocks_text: str) -> Ring:
    labels: dict[Label, int] = {}
    for line in labels_text.splitlines():
        m = LABEL_LINE.match(line)
        if m:
            labels[(int(m[1]), int(m[2]))] = int(m[3])
    slots: dict[Label, dict[int, int]] = {}
    for line in uberblocks_text.splitlines():
        m = SLOT_LINE.match(line)
        if m:
            slots.setdefault((int(m[1]), int(m[2])), {})[int(m[3])] = int(m[4])
    return Ring(labels, slots)


def slot_byte(label_at: int, slot: int) -> int:
    return label_at + RING_IN_LABEL + slot * UBERBLOCK_SIZE


@dataclass
class Verdict:
    accepted: bool
    why: list[str] = field(default_factory=list)


# read_slot(label, slot) -> the slot's raw bytes.
SlotReader = Callable[[Label, int], bytes]


def judge_ring(check_lines: list[str], ring: Ring, read_slot: SlotReader) -> Verdict:
    """The verdict on the disk before any scrub; see the module comment."""
    why: list[str] = []
    findings = [line for line in check_lines if line.strip()]
    copies = [m for m in map(COPIES_LINE.match, findings) if m]
    beside = [line for line in findings if not COPIES_LINE.match(line)]
    if beside:
        why.append(f"check finds more than torn copies: {beside}")
    if len(copies) != 1:
        why.append(f"check prints {len(copies)} copies lines, want 1")
    if why:
        return Verdict(False, why)
    verify, written = int(copies[0][1]), int(copies[0][2])
    if verify != written - 1:
        why.append(
            f"{verify} of {written} copies verify: more than one copy is missing"
        )
    newest = ring.newest()
    if newest is None:
        why.append("no uberblock verifies")
        return Verdict(False, why)
    slot = newest % UBERBLOCK_SLOTS
    for label in sorted(ring.labels):
        held = ring.slots.get(label, {})
        for s in held:
            if not any(read_slot(label, s)):
                why.append(
                    f"{name(label)} slot {s} reads as zeroes but verifies: the slot layout is not this one"
                )
        for s in range(UBERBLOCK_SLOTS):
            if s not in held and any(read_slot(label, s)):
                why.append(f"{name(label)} slot {s} holds bytes that do not verify")
        if (
            slot not in held
            and newest >= UBERBLOCK_SLOTS
            and not any(read_slot(label, slot))
        ):
            why.append(
                f"{name(label)} slot {slot} is empty, but the ring wrapped past it"
            )
    return Verdict(not why, why)


def name(label: Label) -> str:
    return f"device {label[0]} label {label[1]}"


def txg_table(ring: Ring) -> list[str]:
    """One line a label: the txg in the newest txg's slot, and its newest."""
    newest = ring.newest()
    if newest is None:
        return ["  no uberblock verifies"]
    slot = newest % UBERBLOCK_SLOTS
    lines = [f"  newest txg {newest}, slot {slot}:"]
    for label in sorted(set(ring.labels) | set(ring.slots)):
        held = ring.slots.get(label, {})
        here = held.get(slot)
        top = max(held.values()) if held else None
        shown = "nothing that verifies" if here is None else f"txg {here}"
        mark = "" if here == newest else "   <- not the newest"
        lines.append(
            f"    {name(label)} slot {slot}: {shown} (the label's newest: {top}){mark}"
        )
    return lines


def run(goliath2: str, *args: str) -> tuple[int, str]:
    done = subprocess.run(
        [goliath2, *args], capture_output=True, text=True, check=False
    )
    return done.returncode, done.stdout + done.stderr


def read_ring(goliath2: str, disk: str) -> Ring:
    _, labels = run(goliath2, "dump", disk, "--labels")
    _, uberblocks = run(goliath2, "dump", disk, "--uberblocks")
    return parse_ring(labels, uberblocks)


def disk_reader(disk: str, ring: Ring) -> SlotReader:
    def read_slot(label: Label, slot: int) -> bytes:
        with open(disk, "rb") as f:
            f.seek(slot_byte(ring.labels[label], slot))
            return f.read(UBERBLOCK_SIZE)

    return read_slot


def scrubbed_clean(goliath2: str, disk: str) -> list[str]:
    """Why a scrubbed copy of `disk` is not clean; empty when it is."""
    with tempfile.TemporaryDirectory(prefix="powercut-ring-") as scratch:
        copy = f"{scratch}/storage.raw"
        shutil.copyfile(disk, copy)
        rc, out = run(goliath2, "scrub", copy)
        if rc != 0:
            return [f"the scrub of a copy fails ({rc}): {out.strip()}"]
        rc, out = run(goliath2, "check", copy)
        if rc != 0:
            return [f"check after the scrub is not clean: {out.strip()}"]
    return []


def judge(goliath2: str, disk: str) -> Verdict:
    rc, out = run(goliath2, "check", disk)
    if rc == 0:
        return Verdict(True, ["check finds the disk clean"])
    ring = read_ring(goliath2, disk)
    verdict = judge_ring(out.splitlines(), ring, disk_reader(disk, ring))
    if verdict.accepted:
        verdict.why = scrubbed_clean(goliath2, disk)
        verdict.accepted = not verdict.why
    if verdict.accepted:
        verdict.why = [
            f"one uberblock copy short of the newest commit ({out.strip()}); "
            "a scrubbed copy of the disk checks clean"
        ]
    return verdict


def main(argv: list[str]) -> int:
    if len(argv) != 4 or argv[1] not in ("judge", "txgs"):
        print(__doc__.split("Usage:")[1].strip(), file=sys.stderr)
        return 2
    _, mode, goliath2, disk = argv
    for line in txg_table(read_ring(goliath2, disk)):
        print(line)
    if mode == "txgs":
        return 0
    verdict = judge(goliath2, disk)
    for line in verdict.why:
        print(f"  {'accepted' if verdict.accepted else 'refused'}: {line}")
    return 0 if verdict.accepted else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
