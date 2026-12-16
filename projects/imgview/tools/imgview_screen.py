#!/usr/bin/env python3
"""The imgview boot's eyes (tools/test_imgview_boot.sh).

Waits for imgview's first status line in the serial log, `imgview:
imgview-sample.png  1/1  100%` (the picture loaded, shown 1:1), then takes
QMP screendumps until one shows the picture: at least its 64x48 pixels in
its one colour, #E0307A, which nothing else on the desktop is. Then quits
QEMU over QMP.

Usage: imgview_screen.py --serial LOG --qmp SOCK --shot PPM [--timeout S]
Exit: 0 the picture is on screen; 1 imgview never said it showed it, or it
      never appeared.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "harland" / "tools"))

import fbcon_screen  # noqa: E402

READY = "imgview: imgview-sample.png  1/1  100%"
SAMPLE_RGB = bytes((0xE0, 0x30, 0x7A))   # projects/indium/assets/imgview-sample.png
SAMPLE_PIXELS = 64 * 48
SHOT_EVERY_S = 0.5


def wait_for(serial: Path, line: str, deadline: float) -> bool:
    while time.monotonic() < deadline:
        if serial.exists() and line in serial.read_text(errors="replace"):
            return True
        time.sleep(0.2)
    return False


def sample_pixels(rgb: bytes) -> int:
    """How many pixels of a screendump's RGB rows are the sample's colour."""
    return sum(1 for i in range(0, len(rgb) - 2, 3) if rgb[i:i + 3] == SAMPLE_RGB)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--serial", type=Path, required=True)
    ap.add_argument("--qmp", required=True)
    ap.add_argument("--shot", type=Path, required=True)
    ap.add_argument("--timeout", type=float, default=120.0)
    args = ap.parse_args()
    deadline = time.monotonic() + args.timeout
    if not wait_for(args.serial, READY, deadline):
        print(f"imgview_screen: no '{READY}' in {args.serial}", file=sys.stderr)
        return 1
    qmp = fbcon_screen.Qmp(args.qmp, deadline)
    best = 0
    while time.monotonic() < deadline:
        qmp.call("screendump", filename=str(args.shot))
        _width, _height, rgb = fbcon_screen.read_ppm(args.shot.read_bytes())
        best = max(best, sample_pixels(rgb))
        if best >= SAMPLE_PIXELS:
            break
        time.sleep(SHOT_EVERY_S)
    shown = best >= SAMPLE_PIXELS
    print(f"imgview_screen: {best} of {SAMPLE_PIXELS} sample pixels on screen")
    try:
        qmp.call("quit")
    except (OSError, ConnectionError, ValueError):
        pass        # QEMU may close the socket before it answers a quit
    return 0 if shown else 1


if __name__ == "__main__":
    sys.exit(main())
