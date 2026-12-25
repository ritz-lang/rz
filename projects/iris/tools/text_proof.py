#!/usr/bin/env python3
"""How close this tree's text is to FreeType's, as a picture and a number.

Draws one line of the terminal face at each size four ways, a row each:

  baked     FreeType with the font's own hints on a grid of whole cells, 16
            levels: what the session drew when its face was a baked table
  terminal  angelo's MonoFont table (``mono-face``), the terminal's text
  app       iris painting with AngeloFace (``text-line``), an app's text
  freetype  FreeType's light hinting with fractional advances, 256 levels

and prints, for each size, the mean difference on 0..255 over the pixels
either row inks: terminal against baked, app against freetype.

Needs the host's libfreetype.so.6, the workspace's ``rz`` and the standard
library.

Usage: python3 projects/iris/tools/text_proof.py [--out PNG]
"""

import argparse
import ctypes as C
import math
import os
import struct
import subprocess
import sys
import tempfile
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
TTF = os.path.join(ROOT, "projects/angelo/fonts/JetBrainsMonoNL-Regular.ttf")
MONO_FACE = os.path.join(ROOT, "projects/angelo/build/debug/mono-face")
TEXT_LINE = os.path.join(ROOT, "projects/iris/build/debug/text-line")

SIZES = (12, 14, 16, 18)
TEXT = "The quick brown fox: Settings {42} jumps_over a-lazy = dog@\u00e9\u00df"
PAPER, INK, ZOOM = 24, 224, 2

# FreeType's load flags: the font's own hints, or the light autohinter.
OWN_HINTS = 0
LIGHT = 1 << 16
# angelo's glyph table holds these codepoint ranges first (mono.ritz).
FIRST_ASCII, ASCII_COUNT, FIRST_LATIN1 = 0x20, 95, 0xA0


class Bitmap(C.Structure):
    _fields_ = [("rows", C.c_uint), ("width", C.c_uint), ("pitch", C.c_int),
                ("buffer", C.POINTER(C.c_ubyte)), ("num_grays", C.c_ushort),
                ("pixel_mode", C.c_ubyte), ("palette_mode", C.c_ubyte), ("palette", C.c_void_p)]


class Outline(C.Structure):
    _fields_ = [("n_contours", C.c_ushort), ("n_points", C.c_ushort), ("points", C.c_void_p),
                ("tags", C.c_void_p), ("contours", C.c_void_p), ("flags", C.c_int)]


class GlyphSlot(C.Structure):
    _fields_ = [("library", C.c_void_p), ("face", C.c_void_p), ("next", C.c_void_p),
                ("glyph_index", C.c_uint), ("generic", C.c_void_p * 2), ("metrics", C.c_long * 8),
                ("linear_hori_advance", C.c_long), ("linear_vert_advance", C.c_long),
                ("advance", C.c_long * 2), ("format", C.c_int), ("bitmap", Bitmap),
                ("bitmap_left", C.c_int), ("bitmap_top", C.c_int), ("outline", Outline)]


class Face(C.Structure):
    _fields_ = [("num_faces", C.c_long), ("face_index", C.c_long), ("face_flags", C.c_long),
                ("style_flags", C.c_long), ("num_glyphs", C.c_long), ("family", C.c_char_p),
                ("style", C.c_char_p), ("num_fixed", C.c_int), ("sizes", C.c_void_p),
                ("num_charmaps", C.c_int), ("charmaps", C.c_void_p), ("generic", C.c_void_p * 2),
                ("bbox", C.c_long * 4), ("units_per_em", C.c_ushort), ("ascender", C.c_short),
                ("descender", C.c_short), ("height", C.c_short), ("max_width", C.c_short),
                ("max_height", C.c_short), ("underline", C.c_short), ("thickness", C.c_short),
                ("glyph", C.POINTER(GlyphSlot))]


class FreeType:
    """One face through the host's FreeType."""

    def __init__(self, path):
        self.ft = C.CDLL("libfreetype.so.6")
        self.library = C.c_void_p()
        self.face = C.POINTER(Face)()
        self.ft.FT_Load_Char.argtypes = [C.c_void_p, C.c_ulong, C.c_int]
        self.ft.FT_Outline_Translate.argtypes = [C.c_void_p, C.c_long, C.c_long]
        self.check(self.ft.FT_Init_FreeType(C.byref(self.library)))
        self.check(self.ft.FT_New_Face(self.library, path.encode(), 0, C.byref(self.face)))

    @staticmethod
    def check(error):
        if error != 0:
            raise RuntimeError(f"FreeType error {error}")

    def advance(self, char, px, flags):
        """`char`'s unrounded advance in pixels."""
        self.load(char, px, flags)
        return self.face.contents.glyph.contents.linear_hori_advance / 65536

    def load(self, char, px, flags):
        self.check(self.ft.FT_Set_Pixel_Sizes(self.face, px, px))
        self.check(self.ft.FT_Load_Char(self.face, ord(char), flags))

    def draw(self, rows, char, px, flags, x, baseline):
        """Adds `char`, its pen `x` pixels along `baseline`, to `rows`."""
        self.load(char, px, flags)
        slot = self.face.contents.glyph
        column = math.floor(x)
        self.ft.FT_Outline_Translate(C.byref(slot.contents.outline), round((x - column) * 64), 0)
        self.check(self.ft.FT_Render_Glyph(slot, 0))
        glyph = slot.contents
        for gy in range(glyph.bitmap.rows):
            for gx in range(glyph.bitmap.width):
                to_x, to_y = column + glyph.bitmap_left + gx, baseline - glyph.bitmap_top + gy
                if 0 <= to_y < len(rows) and 0 <= to_x < len(rows[0]):
                    level = glyph.bitmap.buffer[gy * glyph.bitmap.pitch + gx]
                    rows[to_y][to_x] = min(255, rows[to_y][to_x] + level)


def blank(width, height):
    return [[0] * width for _ in range(height)]


def terminal_row(px):
    """TEXT from ``mono-face``'s table: (rows, cell width, cell height)."""
    dump = subprocess.run([MONO_FACE, TTF, str(px)], check=True, capture_output=True,
                          text=True).stdout.split()
    width, height, glyphs = int(dump[0]), int(dump[1]), dump[2:]
    rows = blank(width * len(TEXT), height)
    for i, char in enumerate(TEXT):
        code = ord(char)
        index = code - FIRST_ASCII if code < 0x7F else code - FIRST_LATIN1 + ASCII_COUNT
        levels = [level * 17 for b in bytes.fromhex(glyphs[index]) for level in (b >> 4, b & 15)]
        first = (index * width * height) % 2
        for y in range(height):
            start = first + y * width
            rows[y][i * width:(i + 1) * width] = levels[start:start + width]
    return rows, width, height


def baked_row(freetype, px, width, height):
    baseline = math.ceil(freetype.face.contents.ascender * px / freetype.face.contents.units_per_em)
    rows = blank(width * len(TEXT), height)
    for i, char in enumerate(TEXT):
        freetype.draw(rows, char, px, OWN_HINTS, i * width, baseline)
    return [[(v + 8) // 17 * 17 for v in row] for row in rows]


def freetype_row(freetype, px, width, height):
    baseline = math.ceil(freetype.face.contents.ascender * px / freetype.face.contents.units_per_em)
    rows, pen = blank(width, height), 0.0
    for char in TEXT:
        freetype.draw(rows, char, px, LIGHT, round(pen * 4) / 4, baseline)
        pen += freetype.advance(char, px, LIGHT)
    return rows


def app_row(px):
    with tempfile.TemporaryDirectory() as scratch:
        path = os.path.join(scratch, "line.png")
        subprocess.run([TEXT_LINE, TTF, str(px), TEXT, path], check=True)
        return read_png(path)


def read_png(path):
    """The first channel of an 8-bit PNG, as rows."""
    with open(path, "rb") as f:
        data = f.read()
    at, packed, width, channels = 8, b"", 0, 0
    while at < len(data):
        size, kind = struct.unpack(">I4s", data[at:at + 8])
        body = data[at + 8:at + 8 + size]
        if kind == b"IHDR":
            width, _, _, colour = struct.unpack(">IIBB", body[:10])
            channels = {0: 1, 2: 3, 6: 4}[colour]
        elif kind == b"IDAT":
            packed += body
        at += 12 + size
    raw, stride, rows = zlib.decompress(packed), width * channels, []
    above = bytes(stride)
    for start in range(0, len(raw), stride + 1):
        row = bytearray(raw[start + 1:start + 1 + stride])
        for x in range(stride):
            left = row[x - channels] if x >= channels else 0
            corner = above[x - channels] if x >= channels else 0
            row[x] = (row[x] + predicted(raw[start], left, above[x], corner)) & 255
        rows.append(list(row[::channels]))
        above = row
    return rows


def predicted(kind, left, up, corner):
    """What PNG filter `kind` guesses a byte to be."""
    if kind == 4:
        guess = left + up - corner
        return min((left, up, corner), key=lambda v: abs(guess - v))
    return (0, left, up, (left + up) // 2)[kind]


def write_png(path, rows):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    raw = b"".join(b"\0" + bytes(row) for row in rows)
    header = struct.pack(">IIBBBBB", len(rows[0]), len(rows), 8, 0, 0, 0, 0)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
                + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def difference(ours, theirs):
    """Mean |ours - theirs| over the pixels either of them inks."""
    pairs = [(a, b) for x, y in zip(ours, theirs) for a, b in zip(x, y) if a or b]
    return sum(abs(a - b) for a, b in pairs) / len(pairs)


def sheet(blocks):
    """The rows of every block on one page, light on dark and enlarged."""
    width = max(len(rows[0]) for rows in blocks)
    page = []
    for rows in blocks:
        for row in rows:
            shades = [PAPER + (INK - PAPER) * v // 255 for v in row]
            shades += [PAPER] * (width - len(shades))
            page += [[s for s in shades for _ in range(ZOOM)]] * ZOOM
    return page


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", help="write the picture to this PNG")
    args = parser.parse_args()
    for package in ("angelo", "iris"):
        subprocess.run([os.path.join(ROOT, "rz"), "build", package], cwd=ROOT, check=True,
                       stdout=subprocess.DEVNULL)
    freetype, blocks = FreeType(TTF), []
    print("px  terminal/baked  app/freetype")
    for px in SIZES:
        terminal, width, height = terminal_row(px)
        baked = baked_row(freetype, px, width, height)
        app = [row[:width * len(TEXT)] for row in app_row(px)[:height]]
        light = freetype_row(freetype, px, len(app[0]), height)
        print(f"{px}  {difference(terminal, baked):14.1f}  {difference(app, light):12.1f}")
        blocks += [baked, terminal, app, light, blank(1, 6)]
    if args.out:
        write_png(args.out, sheet(blocks))
    return 0


if __name__ == "__main__":
    sys.exit(main())
