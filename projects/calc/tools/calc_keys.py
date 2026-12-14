#!/usr/bin/env python3
"""The calc boot's keyboard (tools/test_calc_boot.sh).

Waits for calc's first report in the serial log, `calc: shows 0` (its
window is up and drawn), types 12*3 and Enter over QMP send-key, waits for
`calc: shows 36`, and then quits QEMU over QMP. test_view.ritz's
test_view_typing_12_times_3_enter_reads_36 is the same keys on the host.

Usage: calc_keys.py --serial LOG --qmp SOCK [--timeout S]
Exit: 0 calc showed 36; 1 it never came up, or never showed 36.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "harland" / "tools"))

import fbcon_screen  # noqa: E402

READY = "calc: shows 0"
SUM = "1 2 shift-8 3 ret"
ANSWER = "calc: shows 36"
SETTLE_S = 1.0        # after the ready line, for the first frame to map


def wait_for(serial: Path, line: str, deadline: float) -> bool:
    while time.monotonic() < deadline:
        if serial.exists() and line in serial.read_text(errors="replace"):
            return True
        time.sleep(0.2)
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--serial", type=Path, required=True)
    ap.add_argument("--qmp", required=True)
    ap.add_argument("--timeout", type=float, default=120.0)
    args = ap.parse_args()
    deadline = time.monotonic() + args.timeout
    if not wait_for(args.serial, READY, deadline):
        print(f"calc_keys: no '{READY}' in {args.serial}", file=sys.stderr)
        return 1
    time.sleep(SETTLE_S)
    qmp = fbcon_screen.Qmp(args.qmp, deadline)
    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(SUM))
    shown = wait_for(args.serial, ANSWER, deadline)
    if not shown:
        print(f"calc_keys: typed '{SUM}' and saw no '{ANSWER}'", file=sys.stderr)
    try:
        qmp.call("quit")
    except (OSError, ConnectionError, ValueError):
        pass        # QEMU may close the socket before it answers a quit
    return 0 if shown else 1


if __name__ == "__main__":
    sys.exit(main())
