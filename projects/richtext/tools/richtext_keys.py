#!/usr/bin/env python3
"""The richtext boot's keyboard (tools/test_richtext_boot.sh).

`type` waits for richtext_boot's ready line in the serial log, then types
the gate's edit over QMP send-key: down to the paragraph, End, " Bold me",
Left into "me", Ctrl+B; Home, Ctrl+I on "Plain"; six Rights, Ctrl+U on
"text"; down to "Section", Ctrl+2; down to the bullet item, End, Enter,
"two", Ctrl+B, Ctrl+Z; Ctrl+S, Escape. test_app.ritz's
test_the_boot_gate_edit_saves_the_expected_markdown is the same edit on the
host. `saved` prints the text richtext_boot printed between its markers.

Usage: richtext_keys.py type --serial LOG --qmp SOCK [--timeout S]
       richtext_keys.py saved --serial LOG
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "harland" / "tools"))

import fbcon_screen  # noqa: E402

READY = "richtext_boot: ready"
BEGIN = "richtext_boot: saved file begins\n"
END = "richtext_boot: saved file ends"
EDIT = " ".join([
    "down end spc shift-b o l d spc m e left ctrl-b",   # bold "me"
    "home ctrl-i",                                      # italic "Plain"
    "right right right right right right ctrl-u",       # underline "text"
    "down ctrl-2",                                      # "Section" as H2
    "down end ret t w o",                               # the list goes on
    "ctrl-b ctrl-z",                                    # an edit undone
    "ctrl-s esc",
])
SETTLE_S = 1.0        # after the ready line, for the first frame to map


def wait_for(serial: Path, line: str, deadline: float) -> bool:
    while time.monotonic() < deadline:
        if serial.exists() and line in serial.read_text(errors="replace"):
            return True
        time.sleep(0.2)
    return False


def type_edit(serial: Path, qmp_path: str, timeout: float) -> int:
    deadline = time.monotonic() + timeout
    if not wait_for(serial, READY, deadline):
        print(f"richtext_keys: no '{READY}' in {serial}", file=sys.stderr)
        return 1
    time.sleep(SETTLE_S)
    qmp = fbcon_screen.Qmp(qmp_path, deadline)
    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(EDIT))
    return 0


def saved(serial: Path) -> int:
    text = serial.read_text(errors="replace").replace("\r\n", "\n")
    start = text.find(BEGIN)
    end = text.find(END, start + len(BEGIN)) if start >= 0 else -1
    if start < 0 or end < 0:
        print("richtext_keys: the serial log holds no saved file", file=sys.stderr)
        return 1
    sys.stdout.write(text[start + len(BEGIN):end])
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("type")
    t.add_argument("--serial", type=Path, required=True)
    t.add_argument("--qmp", required=True)
    t.add_argument("--timeout", type=float, default=120.0)
    s = sub.add_parser("saved")
    s.add_argument("--serial", type=Path, required=True)
    args = ap.parse_args()
    if args.cmd == "type":
        return type_edit(args.serial, args.qmp, args.timeout)
    return saved(args.serial)


if __name__ == "__main__":
    sys.exit(main())
