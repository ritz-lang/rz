#!/usr/bin/env python3
"""Find Prism's first frame in QMP screendumps (AGAST #5115).

`make -C projects/indium prism` opens a real QEMU display on Prism's first
frame with no shell and no serial console. The gate has no display, so
projects/indium/tools/test_prism_boot.sh boots the same image with
`-display none -serial none` and this tool watches the guest through QMP.

What "Prism's first frame" is today: projects/prism's prism_demo clears the
GOP framebuffer to grey (0x80,0x80,0x80) and draws a white triangle
(0xFF,0xFF,0xFF). Harland's framebuffer console draws its own text cells on
top, so the frame is a majority-grey screen with a large white region. Those
two colours are channel-order independent, so the check does not care
whether QEMU reports the framebuffer as BGRX or RGBX.

  prism_frame.py watch --qmp SOCK --shots DIR --timeout S [--absent RE] -- QEMU ARGV...
      start QEMU (it gets -qmp ... appended), poll screendumps, and on the
      first Prism frame decode the screen with harland's fbcon_screen.py
      (the kernel's own font) and print:
          FRAME <seconds>
      <seconds> is from QEMU start to the first frame. --absent RE fails if
      RE decodes on the frame's screen (a shell prompt such as `~>` or
      `/>` there means a shell came up where none should).
      DIR/frame.ppm is the screenshot and DIR/screen.txt its decoded text.
      Exit 0 frame seen; 1 timeout, an absent match, or QEMU exited; 3 QEMU
      could not be started (a SETUP ERROR, as the boot scripts' exit 3).
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
FBCON_TOOLS = HERE.parents[1] / "harland" / "tools"
sys.path.insert(0, str(FBCON_TOOLS))

import fbcon_screen  # noqa: E402  (the QMP client and the font decoder)

GREY = (0x80, 0x80, 0x80)   # prism_demo's background, pack_pixel_bgrx(0x80,..)
WHITE = (0xFF, 0xFF, 0xFF)  # prism_demo's triangle
SAMPLE_STEP = 2             # scan every other pixel in each axis
GREY_MIN_PERCENT = 40       # most of the screen after clear_screen
WHITE_MIN_PERCENT = 1       # a 300x300 triangle is ~45k white pixels

EXIT_FAIL = 1
EXIT_SETUP = 3


def prism_frame(width: int, height: int, rgb: bytes) -> bool:
    """Whether this PPM is prism_demo's grey background with its white
    triangle (as a fraction of the sampled pixels)."""
    total = grey = white = 0
    for y in range(0, height, SAMPLE_STEP):
        row = y * width * 3
        for x in range(0, width, SAMPLE_STEP):
            i = row + x * 3
            r, g, b = rgb[i], rgb[i + 1], rgb[i + 2]
            total += 1
            if (r, g, b) == GREY:
                grey += 1
            elif (r, g, b) == WHITE:
                white += 1
    if total == 0:
        return False
    return (grey * 100 >= total * GREY_MIN_PERCENT
            and white * 100 >= total * WHITE_MIN_PERCENT)


def watch(args: argparse.Namespace) -> int:
    shots = Path(args.shots)
    shots.mkdir(parents=True, exist_ok=True)
    glyphs = fbcon_screen.load_font()
    absent = [re.compile(a) for a in args.absent]
    argv = args.qemu + ["-qmp", f"unix:{args.qmp},server=on,wait=off"]
    start = time.monotonic()
    try:
        with open(shots / "qemu.out", "wb") as qemu_out:
            qemu = subprocess.Popen(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=qemu_out,
                stderr=subprocess.STDOUT,
            )
    except OSError as e:
        print(f"SETUP ERROR: QEMU could not be started: {e}", file=sys.stderr)
        return EXIT_SETUP

    deadline = start + args.timeout
    why = "timeout"
    rc = EXIT_FAIL
    try:
        qmp = fbcon_screen.Qmp(args.qmp, deadline)
        while time.monotonic() < deadline:
            if qemu.poll() is not None:
                why = f"QEMU exited ({qemu.returncode})"
                break
            shot = shots / "shot.ppm"
            shot.unlink(missing_ok=True)
            reply = qmp.call("screendump", filename=str(shot))
            if "error" in reply or not shot.exists():
                time.sleep(0.2)
                continue
            width, height, rgb = fbcon_screen.read_ppm(shot.read_bytes())
            if prism_frame(width, height, rgb):
                # Decode once, at the frame: the kernel's font reads the
                # console text the demo printed, and --absent proves no shell.
                text = "\n".join(fbcon_screen.decode(width, height, rgb, glyphs))
                (shots / "screen.txt").write_text(text + "\n")
                shutil.copyfile(shot, shots / "frame.ppm")
                bad = [a.pattern for a in absent if a.search(text)]
                if bad:
                    why = f"on screen, must not be: {bad}"
                    break
                print(f"FRAME {time.monotonic() - start:.2f}")
                rc = 0
                why = "pass"
                break
            time.sleep(0.1)
    except (OSError, ConnectionError) as e:
        why = f"QMP: {e}"
    finally:
        qemu.kill()
        qemu.wait()

    if rc != 0:
        print(f"FAIL: {why}")
        for a in absent:
            print(f"  must not be on screen: {a.pattern}")
    return rc


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("watch")
    w.add_argument("--qmp", required=True)
    w.add_argument("--shots", required=True)
    w.add_argument("--timeout", type=float, default=300)
    w.add_argument("--absent", action="append", default=[])
    w.add_argument("qemu", nargs=argparse.REMAINDER)
    args = ap.parse_args(argv)
    if args.qemu and args.qemu[0] == "--":
        args.qemu = args.qemu[1:]
    if not args.qemu:
        ap.error("watch needs -- QEMU ARGV")
    return watch(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
