#!/usr/bin/env python3
"""Check the loader's boot splash on screen, before init and after it.

The UEFI loader paints the tallest `.xrgb` splash on the boot volume that
fits the screen, centred, the rest SPLASH_LETTERBOX (boot_abi/src/splash.ritz);
with `quiet` the kernel's console leaves it up. This repeats that choice and
placement from the same table, so a screendump can be compared with the
screen the splash must make, pixel for pixel.

  splash_screen.py pattern DIR
      write a test splash for every SPLASH_FILES size into DIR: a pattern
      that differs per pixel and per size, so a misplaced, mis-ordered or
      wrong-sized blit cannot match.

  splash_screen.py watch --qmp SOCK --shots DIR --serial LOG --splash DIR
                         --init RE --after RE --timeout S [--poll S] -- QEMU ARGV...
      start QEMU with QMP, take a screendump every --poll seconds, and pass
      once (1) a screendump taken before --init RE was in the serial LOG
      shows the splash, and (2) a screendump taken after --after RE was in it
      still does: the kernel kept the splash through init. Any screendump
      after the first splash that is not the splash fails at once.

Exit: 0 pass; 1 fail; 3 QEMU could not be started (a SETUP ERROR).
"""

from __future__ import annotations

import argparse
import re
import struct
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fbcon_screen  # noqa: E402  (QMP and PPM)

SPLASH_SRC = HERE.parent / "boot_abi" / "src" / "splash.ritz"

XRGB_MAGIC = b"XRGB"
XRGB_HEADER = struct.Struct("<4sII")

EXIT_FAIL = 1
EXIT_SETUP = 3

_FILE_RE = re.compile(r'SplashFile \{ height: (\d+), path: "\\\\harland\\\\([^"]+)" \}')
_LETTERBOX_RE = re.compile(r"const SPLASH_LETTERBOX: u32 = 0x([0-9A-Fa-f]{8})")


def splash_files(src: Path = SPLASH_SRC) -> list[tuple[int, str]]:
    """(height, file name under \\harland) for each SPLASH_FILES entry, in the
    loader's order, from the loader's own table."""
    found = [(int(h), name) for h, name in _FILE_RE.findall(src.read_text())]
    if not found:
        raise ValueError(f"{src}: no SPLASH_FILES entries")
    return found


def letterbox(src: Path = SPLASH_SRC) -> tuple[int, int, int]:
    """SPLASH_LETTERBOX as (r, g, b)."""
    m = _LETTERBOX_RE.search(src.read_text())
    if m is None:
        raise ValueError(f"{src}: no SPLASH_LETTERBOX")
    v = int(m.group(1), 16)
    return (v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF


@dataclass(frozen=True)
class Art:
    width: int
    height: int
    rgb: bytes          # row by row, three bytes a pixel


def xrgb_bytes(art: Art) -> bytes:
    """`art` as an .xrgb file: a 0x00RRGGBB word, little-endian, is the bytes
    blue, green, red, 0."""
    pixels = bytearray(art.width * art.height * 4)
    pixels[0::4] = art.rgb[2::3]
    pixels[1::4] = art.rgb[1::3]
    pixels[2::4] = art.rgb[0::3]
    return XRGB_HEADER.pack(XRGB_MAGIC, art.width, art.height) + bytes(pixels)


def read_xrgb(data: bytes) -> Art:
    magic, width, height = XRGB_HEADER.unpack_from(data)
    if magic != XRGB_MAGIC or len(data) != XRGB_HEADER.size + width * height * 4:
        raise ValueError("not an .xrgb file")
    px = data[XRGB_HEADER.size :]
    rgb = bytearray(width * height * 3)
    rgb[0::3] = px[2::4]
    rgb[1::3] = px[1::4]
    rgb[2::3] = px[0::4]
    return Art(width, height, bytes(rgb))


def pattern(height: int) -> Art:
    """A height-square test splash: every pixel differs from its neighbours,
    and every size from the others."""
    rgb = bytearray(height * height * 3)
    i = 0
    for y in range(height):
        for x in range(height):
            rgb[i] = (x * 7 + height) & 0xFF
            rgb[i + 1] = (y * 5 + 1) & 0xFF
            rgb[i + 2] = ((x ^ y) + height // 8) & 0xFF
            i += 3
    return Art(height, height, bytes(rgb))


def write_pattern(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for height, name in splash_files():
        (out_dir / name).write_bytes(xrgb_bytes(pattern(height)))


def choose(splash_dir: Path, width: int, height: int) -> Art | None:
    """The art the loader paints on a width x height screen: the first file,
    in table order, no taller and no wider than it."""
    for h, name in splash_files():
        path = splash_dir / name
        if h > height or not path.exists():
            continue
        art = read_xrgb(path.read_bytes())
        if art.width <= width and art.height <= height:
            return art
    return None


def expected_screen(art: Art, width: int, height: int) -> bytes:
    """The RGB screen: `art` centred, an odd margin's extra pixel on the right
    and at the bottom, SPLASH_LETTERBOX around it."""
    screen = bytearray(bytes(letterbox()) * (width * height))
    x0, y0 = (width - art.width) // 2, (height - art.height) // 2
    row = art.width * 3
    for y in range(art.height):
        at = ((y0 + y) * width + x0) * 3
        screen[at : at + row] = art.rgb[y * row : (y + 1) * row]
    return bytes(screen)


def watch(args: argparse.Namespace) -> int:
    shots = Path(args.shots)
    shots.mkdir(parents=True, exist_ok=True)
    serial = Path(args.serial)
    splash_dir = Path(args.splash)
    init_re, after_re = re.compile(args.init), re.compile(args.after)
    argv = args.qemu + ["-qmp", f"unix:{args.qmp},server=on,wait=off"]
    try:
        with open(shots / "qemu.out", "wb") as qemu_out:
            qemu = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=qemu_out,
                                    stderr=subprocess.STDOUT)
    except OSError as e:
        print(f"SETUP ERROR: QEMU could not be started: {e}", file=sys.stderr)
        return EXIT_SETUP
    deadline = time.monotonic() + args.timeout
    expected: dict[tuple[int, int], bytes | None] = {}
    before_init = after_init = False
    rc, why = EXIT_FAIL, "timeout"
    log = (shots / "shots.txt").open("w")
    try:
        qmp = fbcon_screen.Qmp(args.qmp, deadline)
        n = 0
        while time.monotonic() < deadline:
            if qemu.poll() is not None:
                why = f"QEMU exited ({qemu.returncode})"
                break
            # The serial log is read before the shot: what it holds was
            # written before the screen was dumped.
            text = serial.read_text(errors="replace") if serial.exists() else ""
            init_seen, after_seen = bool(init_re.search(text)), bool(after_re.search(text))
            shot = shots / "shot.ppm"
            reply = qmp.call("screendump", filename=str(shot))
            if "error" in reply or not shot.exists():
                time.sleep(args.poll)
                continue
            width, height, rgb = fbcon_screen.read_ppm(shot.read_bytes())
            if (width, height) not in expected:
                art = choose(splash_dir, width, height)
                expected[(width, height)] = expected_screen(art, width, height) if art else None
            want = expected[(width, height)]
            shows = want is not None and rgb == want
            n += 1
            log.write(f"shot {n}: {width}x{height} splash={shows} init={init_seen} after={after_seen}\n")
            if shows and not init_seen:
                before_init = True
            if shows and after_seen:
                after_init = True
            if before_init and not shows:
                shot.replace(shots / "not-splash.ppm")
                why = f"shot {n} ({width}x{height}) after the splash is not the splash"
                break
            if before_init and after_init:
                rc, why = 0, "pass"
                break
            time.sleep(args.poll)
    except (OSError, ConnectionError) as e:
        why = f"QMP: {e}"
    finally:
        qemu.kill()
        qemu.wait()
        log.close()
    if rc != 0:
        print(f"FAIL: {why}")
        if not before_init:
            print(f"  no screendump before {args.init!r} on serial showed the splash")
        if not after_init:
            print(f"  no screendump after {args.after!r} on serial showed the splash")
    return rc


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pattern")
    p.add_argument("dir")
    w = sub.add_parser("watch")
    w.add_argument("--qmp", required=True)
    w.add_argument("--shots", required=True)
    w.add_argument("--serial", required=True)
    w.add_argument("--splash", required=True)
    w.add_argument("--init", required=True)
    w.add_argument("--after", required=True)
    w.add_argument("--timeout", type=float, default=300)
    w.add_argument("--poll", type=float, default=0.2)
    w.add_argument("qemu", nargs=argparse.REMAINDER)
    args = ap.parse_args(argv)
    if args.cmd == "pattern":
        write_pattern(Path(args.dir))
        return 0
    if args.qemu and args.qemu[0] == "--":
        args.qemu = args.qemu[1:]
    if not args.qemu:
        ap.error("watch needs -- QEMU ARGV")
    return watch(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
