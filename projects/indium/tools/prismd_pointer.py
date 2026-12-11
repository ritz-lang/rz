#!/usr/bin/env python3
"""The `-- mode=prismd` boot's pointer walk (AGAST #5892).

prism_client creates a 320x192 backdrop and a 64x48 checker that prismd
centres over it, then prints `prism_client: ready for the pointer`. `walk`
waits for that line in the serial log and moves the virtio tablet over QMP:
onto the bare background, onto the backdrop beside the checker, onto the
checker, presses there, drags back onto the backdrop, releases, and returns to
the background. `check` reads the log afterwards: each surface must be
entered and left in that order, the checker's samples must be in its own
coordinates, and the drag must stay with the checker (an implicit grab, so a
negative x) until the release hands the pointer to the backdrop.

Usage: prismd_pointer.py walk --serial LOG --qmp SOCK [--timeout S]
       prismd_pointer.py check --serial LOG
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "harland" / "tools"))

import fbcon_screen  # noqa: E402

READY = "prism_client: ready for the pointer"
MODE = re.compile(r"prismd: (\d+)x(\d+) at 60 Hz")
EVENT = re.compile(r"prism_client: (enter|leave) (\d+)|prism_client: pointer (-?\d+),(-?\d+) buttons (\d+)")
TABLET_MAX = 32767
STEP_S = 0.4          # between samples, so prismd routes each on its own
BACKDROP, CHECKER = 2, 1
CHECKER_W, CHECKER_H = 64, 48
BESIDE = 120          # px left of centre: on the backdrop, off the checker
SLACK = 2             # px of tablet rounding either way


def tablet_event(axis: str, pixel_at: int, extent: int) -> dict:
    value = round(pixel_at * TABLET_MAX / max(extent - 1, 1))
    return {"type": "abs", "data": {"axis": axis, "value": value}}


def pointer(qmp: fbcon_screen.Qmp, size: tuple[int, int], at: tuple[int, int],
            button: bool | None = None) -> None:
    """Move the tablet to `at`, then press or release the left button."""
    qmp.call("input-send-event", events=[
        tablet_event("x", at[0], size[0]), tablet_event("y", at[1], size[1]),
    ])
    if button is not None:
        time.sleep(STEP_S)
        qmp.call("input-send-event", events=[
            {"type": "btn", "data": {"down": button, "button": "left"}},
        ])
    time.sleep(STEP_S)


def walk_points(size: tuple[int, int]) -> list[tuple[tuple[int, int], bool | None]]:
    """The walk: each point and the button change made there."""
    cx, cy = size[0] // 2, size[1] // 2
    corner = (8, 8)
    beside = (cx - BESIDE, cy)
    centre = (cx, cy)
    return [(corner, None), (beside, None), (centre, None), (centre, True),
            (beside, None), (beside, False), (corner, None)]


def wait_for_ready(serial: Path, deadline: float) -> tuple[int, int] | None:
    while time.monotonic() < deadline:
        text = serial.read_text(errors="replace") if serial.exists() else ""
        mode = MODE.search(text)
        if READY in text and mode:
            return int(mode.group(1)), int(mode.group(2))
        time.sleep(0.2)
    return None


def walk(serial: Path, qmp_path: str, timeout: float) -> int:
    deadline = time.monotonic() + timeout
    size = wait_for_ready(serial, deadline)
    if size is None:
        print(f"prismd_pointer: no '{READY}' in {serial}", file=sys.stderr)
        return 1
    qmp = fbcon_screen.Qmp(qmp_path, deadline)
    for at, button in walk_points(size):
        pointer(qmp, size, at, button)
    return 0


def events(text: str) -> list[tuple]:
    """('enter', n), ('leave', n) and ('pointer', x, y, buttons), in order."""
    out: list[tuple] = []
    for m in EVENT.finditer(text):
        if m.group(1):
            out.append((m.group(1), int(m.group(2))))
        else:
            out.append(("pointer", int(m.group(3)), int(m.group(4)), int(m.group(5))))
    return out


def problem(text: str) -> str | None:
    """Why the log's walk is wrong, or None when it is right."""
    seen = events(text)
    crossings = [e for e in seen if e[0] != "pointer"]
    want = [("enter", BACKDROP), ("leave", BACKDROP), ("enter", CHECKER),
            ("leave", CHECKER), ("enter", BACKDROP), ("leave", BACKDROP)]
    if crossings != want:
        return f"crossings {crossings}, not {want}"
    # The samples between entering and leaving the checker are its own.
    first = seen.index(("enter", CHECKER))
    last = seen.index(("leave", CHECKER))
    held = [e for e in seen[first:last] if e[0] == "pointer"]
    centred = [e for e in held if e[3] == 0 and abs(e[1] - CHECKER_W // 2) <= SLACK
               and abs(e[2] - CHECKER_H // 2) <= SLACK]
    if not centred:
        return f"no sample at the checker's centre in its own coordinates: {held}"
    dragged = [e for e in held if e[3] == 1 and e[1] < 0]
    if not dragged:
        return f"the drag off the checker did not stay with it: {held}"
    released = [e for e in held if e[3] == 0 and e[1] < 0]
    if not released:
        return f"the release off the checker did not go to it: {held}"
    return None


def check(serial: Path) -> int:
    why = problem(serial.read_text(errors="replace") if serial.exists() else "")
    if why:
        print(f"prismd_pointer: {why}", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("walk")
    w.add_argument("--serial", type=Path, required=True)
    w.add_argument("--qmp", required=True)
    w.add_argument("--timeout", type=float, default=300)
    c = sub.add_parser("check")
    c.add_argument("--serial", type=Path, required=True)
    args = ap.parse_args()
    if args.cmd == "walk":
        return walk(args.serial, args.qmp, args.timeout)
    return check(args.serial)


if __name__ == "__main__":
    sys.exit(main())
