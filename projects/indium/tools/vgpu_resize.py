#!/usr/bin/env python3
"""Resize a virtio-gpu guest's display the way a host window does, headless.

QEMU's D-Bus display takes a client's window size through
org.qemu.Display1.Console.SetUIInfo, the same `ui_info` GTK sends when its
window is resized. virtio-gpu stores the size, raises
VIRTIO_GPU_EVENT_DISPLAY and the guest's driver rescans (Harland:
drivers/virtio/gpu.ritz, projects/prism/docs/DISPLAY_RESIZE.md).

    vgpu_resize.py --serial LOG --qmp SOCK --shots DIR --sizes 1280x720,1920x1200 \\
        [--timeout S] -- QEMU-COMMAND ...

starts a private session bus, runs QEMU on it with `-display dbus` and a QMP
socket, waits for the display server to map the frame (the kernel's
"[fb_map] Mapped" line), then for each size: SetUIInfo, the kernel's
"[virtio-gpu] scanout 0: WxH" line, the display owner reading the change
("[display] the display owner read WxH"), and a screendump of exactly WxH
that the session has painted to its bottom-right corner (not one colour).
With --greeter (a `mode=prism-v2` boot) it first waits for the greeter on
the boot's own mode, and then each size's screendump must be the greeter
laid out at that size, its splash or its login (prism_m1.greeter_screen),
not the greeter left at its old size in a corner of the new frame.
Prints `RESIZE WxH` per size and exits 0; prints why and exits 1 otherwise.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

FBCON_TOOLS = Path(__file__).resolve().parents[2] / "harland" / "tools"
sys.path.insert(0, str(FBCON_TOOLS))

import fbcon_screen  # noqa: E402
import prism_m1  # noqa: E402

CONSOLE_PATH = "/org/qemu/Display1/Console_0"
SET_UI_INFO = "org.qemu.Display1.Console.SetUIInfo"
MAPPED = "[fb_map] Mapped"
# How long the session gets to repaint after it read the change.
SETTLE_S = 60.0
POLL_S = 0.5


def parse_size(text: str) -> tuple[int, int]:
    w, _, h = text.partition("x")
    return int(w), int(h)


def serial_has(log: Path, line: str) -> bool:
    try:
        return line.encode() in log.read_bytes()
    except FileNotFoundError:
        return False


def wait_serial(log: Path, line: str, deadline: float, qemu: subprocess.Popen) -> bool:
    while time.monotonic() < deadline:
        if serial_has(log, line):
            return True
        if qemu.poll() is not None:
            return False
        time.sleep(POLL_S)
    return False


def corner_painted(width: int, height: int, rgb: bytes) -> bool:
    """True when the bottom-right quarter of the screen is not one colour:
    the session drew there. A frame nobody painted after the change is the
    new frame's untouched pages, one colour."""
    first = None
    for y in range(height // 2, height, 7):
        row = y * width * 3
        for x in range(width // 2, width, 7):
            px = rgb[row + x * 3 : row + x * 3 + 3]
            if first is None:
                first = px
            elif px != first:
                return True
    return False


def screendump(qmp: fbcon_screen.Qmp, path: Path) -> tuple[int, int, bytes] | None:
    path.unlink(missing_ok=True)
    reply = qmp.call("screendump", filename=str(path))
    if "error" in reply or not path.exists():
        return None
    return fbcon_screen.read_ppm(path.read_bytes())


def shows_greeter(frame: tuple[int, int, bytes]) -> bool:
    """True when `frame` is the greeter laid out at the frame's whole size."""
    width, height, rgb = frame
    return prism_m1.greeter_screen(prism_m1.Frame(width, height, rgb)) is not None


def wait_greeter(args, qmp, qemu) -> str | None:
    """Wait for the greeter on the boot's mode. Returns why not, or None."""
    shot = args.shots / "resize-greeter-boot.ppm"
    deadline = time.monotonic() + args.timeout
    while time.monotonic() < deadline:
        if qemu.poll() is not None:
            return "QEMU exited before the greeter showed"
        frame = screendump(qmp, shot)
        if frame is not None and shows_greeter(frame):
            return None
        time.sleep(POLL_S)
    return "the greeter never showed on the boot's mode"


def resize(env: dict[str, str], width: int, height: int) -> str | None:
    """Ask for width x height as a host window would. Returns why not."""
    done = subprocess.run(
        ["gdbus", "call", "--session", "--dest", "org.qemu", "--object-path", CONSOLE_PATH,
         "--method", SET_UI_INFO, "0", "0", "0", "0", str(width), str(height)],
        env=env, capture_output=True, text=True, timeout=30,
    )
    if done.returncode != 0:
        return f"SetUIInfo {width}x{height}: {done.stderr.strip()}"
    return None


def follow(args, env, qmp, qemu, width: int, height: int) -> str | None:
    """One resize, checked end to end. Returns why it failed, or None."""
    why = resize(env, width, height)
    if why:
        return why
    deadline = time.monotonic() + args.timeout
    shown = f"[virtio-gpu] scanout 0: {width}x{height}"
    if not wait_serial(args.serial, shown, deadline, qemu):
        return f"the kernel never logged '{shown}'"
    told = f"[display] the display owner read {width}x{height}"
    if not wait_serial(args.serial, told, deadline, qemu):
        return f"the display owner never read the change ('{told}')"
    shot = args.shots / f"resize-{width}x{height}.ppm"
    settle = time.monotonic() + SETTLE_S
    last = None
    while time.monotonic() < settle:
        frame = screendump(qmp, shot)
        if frame is not None:
            last = frame[:2]
            if frame[:2] == (width, height) and corner_painted(*frame):
                if not args.greeter or shows_greeter(frame):
                    return None
        time.sleep(POLL_S)
    if last != (width, height):
        return f"the scanout is {last}, not {width}x{height}"
    if args.greeter:
        return f"the {width}x{height} frame is not the greeter laid out at that size"
    return f"the session did not paint the {width}x{height} frame's bottom-right quarter"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--serial", type=Path, required=True, help="the file QEMU's -serial writes")
    ap.add_argument("--qmp", required=True, help="the QMP socket to create")
    ap.add_argument("--shots", type=Path, required=True, help="where screendumps go")
    ap.add_argument("--sizes", required=True, help="WxH,WxH,...: the window sizes, in order")
    ap.add_argument("--greeter", action="store_true",
                    help="each frame must be the greeter at the new size (mode=prism-v2)")
    ap.add_argument("--timeout", type=float, default=300.0, help="seconds for each wait")
    ap.add_argument("qemu", nargs=argparse.REMAINDER, help="-- then the QEMU command line")
    args = ap.parse_args()
    argv = args.qemu[1:] if args.qemu[:1] == ["--"] else args.qemu
    if not argv:
        ap.error("no QEMU command line")
    for tool in ("dbus-daemon", "gdbus"):
        if shutil.which(tool) is None:
            print(f"SETUP ERROR: {tool} not found", file=sys.stderr)
            return 3
    sizes = [parse_size(s) for s in args.sizes.split(",")]
    args.shots.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="vgpu-bus-") as bus_dir:
        bus = f"unix:path={bus_dir}/bus"
        daemon = subprocess.Popen(
            ["dbus-daemon", "--session", "--nofork", "--nopidfile", f"--address={bus}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        env = dict(os.environ, DBUS_SESSION_BUS_ADDRESS=bus)
        qemu = None
        try:
            deadline = time.monotonic() + 10
            while not Path(f"{bus_dir}/bus").exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            qemu = subprocess.Popen(
                argv + ["-display", "dbus", "-qmp", f"unix:{args.qmp},server=on,wait=off"],
                env=env, stdout=subprocess.DEVNULL,
            )
            deadline = time.monotonic() + args.timeout
            if not wait_serial(args.serial, MAPPED, deadline, qemu):
                print(f"FAIL: the display server never mapped the frame ('{MAPPED}')")
                return 1
            qmp = fbcon_screen.Qmp(args.qmp, deadline)
            if args.greeter:
                why = wait_greeter(args, qmp, qemu)
                if why:
                    print(f"FAIL: {why}")
                    return 1
                print("GREETER boot mode")
            for width, height in sizes:
                why = follow(args, env, qmp, qemu, width, height)
                if why:
                    print(f"FAIL: resize to {width}x{height}: {why}")
                    return 1
                print(f"RESIZE {width}x{height}")
            return 0
        finally:
            if qemu is not None:
                qemu.terminate()
                try:
                    qemu.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    qemu.kill()
            daemon.terminate()
            daemon.wait(timeout=10)


if __name__ == "__main__":
    sys.exit(main())
