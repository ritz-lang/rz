#!/usr/bin/env python3
"""Prism previews for review.

Two renderers live here:

  * ``--session`` draws the Prism session (the PT4 canvas and terminal tile)
    pixel for pixel: the geometry and colours are read from the Ritz sources
    (``src/session/tile.ritz``, ``desk_paint.ritz``) and the glyphs rasterized by
    angelo's ``mono-face`` tool, the face prism paints. It needs only the
    standard library and the workspace's ``rz``, and writes
    ``output/session_preview.ppm`` and ``.png``.

  * the default mode renders a font sample sheet of the text pipeline, which
    needs Pillow (``pip install pillow``).

Usage: python tools/render_preview.py [--session] [--width W] [--height H]
"""

import argparse
import os
import re
import struct
import subprocess
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
PRISM = os.path.dirname(HERE)
ANGELO = os.path.join(os.path.dirname(PRISM), "angelo")
PALETTE = os.path.join(os.path.dirname(PRISM), "ritz", "ritzlib", "term_palette.ritz")
OUTPUT = os.path.join(PRISM, "output")
ROOT = os.path.dirname(os.path.dirname(PRISM))
MONO_TTF = os.path.join(ANGELO, "fonts", "JetBrainsMonoNL-Regular.ttf")
MONO_FACE_BIN = os.path.join(ANGELO, "build", "debug", "mono-face")


def read_source(name, subdir="session", package=PRISM):
    with open(os.path.join(package, "src", subdir, name), encoding="utf-8") as f:
        return f.read()


def constants(text, known=None):
    """Every ``pub const NAME: TYPE = value`` in a Ritz source, as ints. A
    value that names a constant in ``known`` (tile.ritz's ``TILE_BG =
    TERM_BACKGROUND``) takes that constant's value."""
    known = dict(known or {})
    found = {}
    for name, value in re.findall(
        r"pub const (\w+):\s*(?:u\d+|i\d+)\s*=\s*(0x[0-9A-Fa-f]+|\d+|[A-Z_][A-Z0-9_]*)\b", text
    ):
        if value[0].isdigit():
            found[name] = int(value, 0)
        elif value in found or value in known:
            found[name] = found.get(value, known.get(value))
    return found


def mono_face(px):
    """(cell width, cell height, each glyph's 0..15 levels) of the face at
    `px` pixels, from angelo's ``mono-face``, built first."""
    subprocess.run([os.path.join(ROOT, "rz"), "build", "angelo"], cwd=ROOT,
                   check=True, capture_output=True)
    dump = subprocess.run([MONO_FACE_BIN, MONO_TTF, str(px)], check=True,
                          capture_output=True, text=True).stdout.split()
    width, height = int(dump[0]), int(dump[1])
    cell = width * height
    glyphs = []
    for i, line in enumerate(dump[2:]):
        levels = [level for b in bytes.fromhex(line) for level in (b >> 4, b & 0x0F)]
        first = (i * cell) % 2
        glyphs.append(levels[first : first + cell])
    return width, height, glyphs


class Session:
    """The geometry and glyphs of the Prism session, read from the sources.

    Mirrors src/session/tile.ritz, desk_paint.ritz and angelo's mono.ritz; a change to any
    of them is picked up here without a second copy of the numbers.
    """

    def __init__(self, width, height):
        tile = read_source("tile.ritz")
        desk = read_source("desk_paint.ritz")
        font = read_source("mono.ritz", "", ANGELO)

        with open(PALETTE, encoding="utf-8") as f:
            theme = constants(f.read())
        c = constants(tile, theme)
        c.update(constants(desk, theme))
        c.update(constants(font))

        self.width = width
        self.height = height
        self.canvas = c["CANVAS"]
        self.tile_bg = c["TILE_BG"]
        self.border = c["TILE_BORDER"]
        self.ink = c["INK"]
        self.pad = c["PAD"]
        self.radius = c["RADIUS"]

        margin = min(c["MARGIN"], min(width, height) // 4)
        tw = max(width - 2 * margin, 1)
        th = max(height - 2 * margin, 1)
        self.tile = (margin, margin, tw, th)
        self.inner = (margin + self.pad, margin + self.pad,
                      max(tw - 2 * self.pad, 0), max(th - 2 * self.pad, 0))

        # The face a screen width draws with, at 1:1: the same choice
        # angelo's mono.ritz makes.
        self.large_at = int(re.search(r"pub const LARGE_AT: i64 = (\d+)", font).group(1))
        self.face = "LARGE" if width > self.large_at else "SMALL"
        self.font_w, self.font_h, self.glyphs = mono_face(c[f"{self.face}_PX"])
        self.cols = max(self.inner[2] // self.font_w, 1)
        self.rows = max(self.inner[3] // self.font_h, 1)
        self.font_size = self.font_w, self.font_h
        # Each glyph's codepoint, in table order: mono.ritz's
        # GLYPH_RANGES, then U+FFFD for everything else.
        ranges = re.findall(r"GlyphRange \{ first: (0x[0-9A-Fa-f]+), last: (0x[0-9A-Fa-f]+) \}", font)
        codes = [cp for lo, hi in ranges for cp in range(int(lo, 16), int(hi, 16) + 1)]
        self.glyph_index = {cp: i for i, cp in enumerate(codes)}
        self.replacement = len(codes)

    def glyph_coverage(self, ch, gx, gy):
        gw, gh = self.font_size
        if gx < 0 or gy < 0 or gx >= gw or gy >= gh:
            return 0
        index = self.glyph_index.get(ord(ch), self.replacement)
        return self.glyphs[index][gy * gw + gx] * 17

    @staticmethod
    def inside_rounded(dx, dy, w, h, r):
        if dx < 0 or dy < 0 or dx >= w or dy >= h:
            return False
        rad = min(max(r, 0), min(w, h) // 2)
        if rad == 0:
            return True
        near_left, near_right = dx < rad, dx >= w - rad
        near_top, near_bottom = dy < rad, dy >= h - rad
        if not (near_left or near_right) or not (near_top or near_bottom):
            return True
        cx = rad if near_left else w - rad
        cy = rad if near_top else h - rad
        return (dx - cx) ** 2 + (dy - cy) ** 2 <= rad * rad

    def tile_colour(self, x, y):
        tx, ty, tw, th = self.tile
        dx, dy = x - tx, y - ty
        r = min(self.radius, min(tw, th) // 2)
        if not self.inside_rounded(dx, dy, tw, th, r):
            return self.canvas
        if self.inside_rounded(dx - 1, dy - 1, tw - 2, th - 2, r - 1):
            return self.tile_bg
        return self.border

    def render(self, lines):
        pixels = [(self.canvas >> 16 & 0xFF, self.canvas >> 8 & 0xFF, self.canvas & 0xFF)
                  for _ in range(self.width * self.height)]

        def put(x, y, rgb):
            if 0 <= x < self.width and 0 <= y < self.height:
                pixels[y * self.width + x] = rgb

        for y in range(self.height):
            for x in range(self.width):
                rgb = self.tile_colour(x, y)
                if rgb != self.canvas:
                    put(x, y, (rgb >> 16 & 0xFF, rgb >> 8 & 0xFF, rgb & 0xFF))

        ink = (self.ink >> 16 & 0xFF, self.ink >> 8 & 0xFF, self.ink & 0xFF)
        bg = (self.tile_bg >> 16 & 0xFF, self.tile_bg >> 8 & 0xFF, self.tile_bg & 0xFF)
        glyph_w, glyph_h = self.font_size
        ox, oy, _, _ = self.inner
        for row, line in enumerate(lines[: self.rows]):
            for col, ch in enumerate(line[: self.cols]):
                x0 = ox + col * self.font_w
                y0 = oy + row * self.font_h
                for gy in range(glyph_h):
                    for gx in range(glyph_w):
                        a = self.glyph_coverage(ch, gx, gy)
                        if a == 0:
                            continue
                        rgb = tuple(
                            (f * a + b * (255 - a)) // 255 for f, b in zip(ink, bg)
                        )
                        put(x0 + gx, y0 + gy, rgb)
        return pixels


def write_ppm(path, width, height, pixels):
    with open(path, "wb") as f:
        f.write(f"P6\n{width} {height}\n255\n".encode("ascii"))
        for r, g, b in pixels:
            f.write(bytes((r, g, b)))


def write_png(path, width, height, pixels):
    def chunk(kind, data):
        body = kind + data
        return (struct.pack(">I", len(data)) + body
                + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF))

    raw = bytearray()
    for y in range(height):
        raw.append(0)
        for x in range(width):
            raw.extend(pixels[y * width + x])
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        f.write(chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)))
        f.write(chunk(b"IDAT", zlib.compress(bytes(raw), 9)))
        f.write(chunk(b"IEND", b""))


SESSION_LINES = [
    "rzsh> uname -a",
    "Ritz 0.1.0 harland x86_64",
    "rzsh> ls",
    "Desktop  Documents  README.md",
    "rzsh> ",
]


def render_session(width, height):
    os.makedirs(OUTPUT, exist_ok=True)
    s = Session(width, height)
    pixels = s.render(SESSION_LINES)
    ppm = os.path.join(OUTPUT, "session_preview.ppm")
    png = os.path.join(OUTPUT, "session_preview.png")
    write_ppm(ppm, width, height, pixels)
    write_png(png, width, height, pixels)
    print(f"Session {width}x{height}, tile {s.tile[2]}x{s.tile[3]}, "
          f"grid {s.cols}x{s.rows} at 1:1 ({s.face.lower()} face)")
    print(f"Saved {png}")
    print(f"Saved {ppm}")
    return png


def render_text_preview():
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        raise SystemExit("Please install Pillow: pip install pillow")

    width, height = 800, 400
    background = (30, 30, 40)
    font_path = os.path.join(HERE, "..", "..", "angelo", "tests", "fixtures", "aadhunik.ttf")

    os.makedirs(OUTPUT, exist_ok=True)
    img = Image.new("RGB", (width, height), background)
    draw = ImageDraw.Draw(img)

    if not os.path.exists(font_path):
        print(f"Font not found at {font_path}; using the default font")
        font_large = font_medium = font_small = ImageFont.load_default()
    else:
        font_large = ImageFont.truetype(font_path, 48)
        font_medium = ImageFont.truetype(font_path, 32)
        font_small = ImageFont.truetype(font_path, 20)

    y = 40
    draw.text((40, y), "Prism Display Server", fill=(255, 200, 100), font=font_large)
    y += 70
    draw.text((40, y), "Text Rendering Preview", fill=(200, 200, 200), font=font_medium)
    y += 50
    draw.line([(40, y), (width - 40, y)], fill=(80, 80, 100), width=2)
    y += 30

    for colour, label in [
        ((255, 100, 100), "Red"), ((100, 255, 100), "Green"),
        ((100, 100, 255), "Blue"), ((255, 255, 100), "Yellow"),
    ]:
        draw.text((40, y), label, fill=colour, font=font_small)
        y += 30

    draw.text((40, y), "Terminal Output:", fill=(150, 150, 150), font=font_small)
    y += 30
    for text, colour in [
        ("$ prism --version", (100, 255, 100)),
        ("Prism Display Server v0.1.0", (200, 200, 200)),
        ("$ ls -la", (100, 255, 100)),
        ("-rw-r--r--  1 aaron  staff  4096 main.ritz", (200, 200, 200)),
    ]:
        draw.text((40, y), text, fill=colour, font=font_small)
        y += 25

    output_path = os.path.join(OUTPUT, "text_preview.png")
    img.save(output_path)
    img.save(os.path.join(OUTPUT, "text_preview.ppm"), "PPM")
    print(f"Saved preview to: {output_path}")
    return output_path


def main(argv):
    ap = argparse.ArgumentParser(description="Prism previews for review")
    ap.add_argument("--session", action="store_true",
                    help="render the PT4 canvas and terminal tile")
    ap.add_argument("--width", type=int, default=640)
    ap.add_argument("--height", type=int, default=400)
    args = ap.parse_args(argv)
    if args.session:
        render_session(args.width, args.height)
    else:
        render_text_preview()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
