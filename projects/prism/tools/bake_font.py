#!/usr/bin/env python3
"""Bake Prism's text faces into session coverage bitmaps.

The terminal and the login use JetBrains Mono NL Regular
(fonts/JetBrainsMonoNL-Regular.ttf, SIL OFL) at two sizes: 16px for a screen
1280 pixels wide or under, and 18px above it. Each is drawn at 1:1, one
coverage level per screen pixel. Pillow (FreeType) rasterizes each glyph
to grayscale coverage so the session can blend its edges; this writes the
tables the freestanding session draws. Regenerate with:

    pip install pillow fonttools
    python3 projects/prism/tools/bake_font.py

The point size of either face is a flag: `--large-point 20` rebakes the
20px large face (a 13x28 cell), so every size is one bake away.

The tables hold the codepoint ranges of `RANGES`, in order, then U+FFFD.
angelo's mono.ritz maps a codepoint to its glyph with the same ranges, and
draws U+FFFD for anything outside them. Box drawing (U+2500-257F) and block
elements (U+2580-259F) are drawn here rather than taken from the font: the
font's glyphs stop short of the cell's edges, and these must tile without a
gap. A codepoint in a range that the font has no glyph for bakes as U+FFFD.
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path

from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
MONO = ROOT / "fonts" / "JetBrainsMonoNL-Regular.ttf"
FONT_DATA_OUT = ROOT.parent / "angelo" / "src" / "mono_data.ritz"

# The baked codepoint ranges, inclusive, in table order. angelo's
# mono.ritz glyph_index must list the same ranges.
RANGES = [
    (0x20, 0x7E),      # printable ASCII
    (0xA0, 0xFF),      # Latin-1 supplement
    (0x2500, 0x257F),  # box drawing
    (0x2580, 0x259F),  # block elements
    (0x25A0, 0x25FF),  # geometric shapes
]
REPLACEMENT = 0xFFFD

# Point size of each face. The cell comes from the font's metrics: width is
# the advance rounded up plus a pixel of side bearing; height is the
# ascender and descender plus a pixel below the baseline, so no descender
# touches the next row.
SMALL_POINT = 16
LARGE_POINT = 18

# Supersampling for the box glyphs with curves and diagonals.
SUPER = 8

INK = 255

# The arms of each box-drawing line glyph, as up, right, down and left:
# "0" none, "L" light, "H" heavy, "D" double. The glyphs not listed here
# (dashes, arcs and diagonals) have their own drawing.
BOX_ARMS = {
    0x2500: "0L0L", 0x2501: "0H0H", 0x2502: "L0L0", 0x2503: "H0H0",
    0x250C: "0LL0", 0x250D: "0HL0", 0x250E: "0LH0", 0x250F: "0HH0",
    0x2510: "00LL", 0x2511: "00LH", 0x2512: "00HL", 0x2513: "00HH",
    0x2514: "LL00", 0x2515: "LH00", 0x2516: "HL00", 0x2517: "HH00",
    0x2518: "L00L", 0x2519: "L00H", 0x251A: "H00L", 0x251B: "H00H",
    0x251C: "LLL0", 0x251D: "LHL0", 0x251E: "HLL0", 0x251F: "LLH0",
    0x2520: "HLH0", 0x2521: "HHL0", 0x2522: "LHH0", 0x2523: "HHH0",
    0x2524: "L0LL", 0x2525: "L0LH", 0x2526: "H0LL", 0x2527: "L0HL",
    0x2528: "H0HL", 0x2529: "H0LH", 0x252A: "L0HH", 0x252B: "H0HH",
    0x252C: "0LLL", 0x252D: "0LLH", 0x252E: "0HLL", 0x252F: "0HLH",
    0x2530: "0LHL", 0x2531: "0LHH", 0x2532: "0HHL", 0x2533: "0HHH",
    0x2534: "LL0L", 0x2535: "LL0H", 0x2536: "LH0L", 0x2537: "LH0H",
    0x2538: "HL0L", 0x2539: "HL0H", 0x253A: "HH0L", 0x253B: "HH0H",
    0x253C: "LLLL", 0x253D: "LLLH", 0x253E: "LHLL", 0x253F: "LHLH",
    0x2540: "HLLL", 0x2541: "LLHL", 0x2542: "HLHL", 0x2543: "HLLH",
    0x2544: "HHLL", 0x2545: "LLHH", 0x2546: "LHHL", 0x2547: "HHLH",
    0x2548: "LHHH", 0x2549: "HLHH", 0x254A: "HHHL", 0x254B: "HHHH",
    0x2550: "0D0D", 0x2551: "D0D0", 0x2552: "0DL0", 0x2553: "0LD0",
    0x2554: "0DD0", 0x2555: "00LD", 0x2556: "00DL", 0x2557: "00DD",
    0x2558: "LD00", 0x2559: "DL00", 0x255A: "DD00", 0x255B: "L00D",
    0x255C: "D00L", 0x255D: "D00D", 0x255E: "LDL0", 0x255F: "DLD0",
    0x2560: "DDD0", 0x2561: "L0LD", 0x2562: "D0DL", 0x2563: "D0DD",
    0x2564: "0DLD", 0x2565: "0LDL", 0x2566: "0DDD", 0x2567: "LD0D",
    0x2568: "DL0L", 0x2569: "DD0D", 0x256A: "LDLD", 0x256B: "DLDL",
    0x256C: "DDDD",
    0x2574: "000L", 0x2575: "L000", 0x2576: "0L00", 0x2577: "00L0",
    0x2578: "000H", 0x2579: "H000", 0x257A: "0H00", 0x257B: "00H0",
    0x257C: "0H0L", 0x257D: "L0H0", 0x257E: "0L0H", 0x257F: "H0L0",
}

# Dashed lines: (pieces per cell, heavy, vertical).
BOX_DASHES = {
    0x2504: (3, False, False), 0x2505: (3, True, False),
    0x2506: (3, False, True), 0x2507: (3, True, True),
    0x2508: (4, False, False), 0x2509: (4, True, False),
    0x250A: (4, False, True), 0x250B: (4, True, True),
    0x254C: (2, False, False), 0x254D: (2, True, False),
    0x254E: (2, False, True), 0x254F: (2, True, True),
}

# Rounded corners: the arms each arc joins, as (right, down) signs.
BOX_ARCS = {
    0x256D: (1, 1),    # down and right
    0x256E: (-1, 1),   # down and left
    0x256F: (-1, -1),  # up and left
    0x2570: (1, -1),   # up and right
}


def cell_for(point: int) -> tuple[int, int]:
    """(width, height) in pixels of the cell the face at `point` needs."""
    font = ImageFont.truetype(str(MONO), point)
    ascender, descender = font.getmetrics()
    return math.ceil(font.getlength("M")) + 1, ascender + descender + 1


def coverage(ch: str, font: ImageFont.FreeTypeFont, width: int, height: int) -> bytes:
    """`ch` drawn at the ascender line, as one byte of coverage per pixel."""
    img = Image.new("L", (width, height), 0)
    ImageDraw.Draw(img).text((0, 0), ch, font=font, fill=255)
    return img.tobytes()


class Cell:
    """A width-by-height coverage canvas that box and block glyphs draw on."""

    def __init__(self, width: int, height: int) -> None:
        self.w = width
        self.h = height
        self.px = bytearray(width * height)
        # The centre stroke's column and row, and the stroke thicknesses.
        self.cx = width // 2
        self.cy = height // 2
        self.light = max(1, round(width / 11))
        self.heavy = self.light * 3

    def fill(self, x0: int, y0: int, x1: int, y1: int, level: int = INK) -> None:
        """Set columns x0..x1 and rows y0..y1, both exclusive at the end."""
        for y in range(max(0, y0), min(self.h, y1)):
            for x in range(max(0, x0), min(self.w, x1)):
                self.px[y * self.w + x] = level

    def stroke(self, weight: str) -> int:
        return self.heavy if weight == "H" else self.light

    def band(self, centre: int, weight: str) -> tuple[int, int]:
        """The first and last pixel of a light or heavy stroke at `centre`."""
        t = self.stroke(weight)
        lo = centre - (t - 1) // 2
        return lo, lo + t - 1


def span_of(c: Cell, centre: int, weights: list[str]) -> tuple[int, int] | None:
    """The pixels the strokes of `weights` cover across one axis, or None."""
    lo, hi = None, None
    for weight in weights:
        if weight == "0":
            continue
        a, b = (centre - c.light, centre + c.light) if weight == "D" else c.band(centre, weight)
        lo = a if lo is None else min(lo, a)
        hi = b if hi is None else max(hi, b)
    return None if lo is None else (lo, hi)


def draw_arms(c: Cell, arms: str) -> None:
    """Up, right, down and left arms from the cell's centre to its edges.

    A single arm reaches across the perpendicular arms so a corner is solid.
    A double arm is two light lines a light stroke either side of the
    centre; each line stops where it meets the perpendicular arm on its own
    side, or runs to the far line of the opposite arm when there is none, so
    a double corner has an outer and an inner line.
    """
    up, right, down, left = arms
    across_v = span_of(c, c.cx, [up, down]) or (c.cx, c.cx)
    across_h = span_of(c, c.cy, [left, right]) or (c.cy, c.cy)
    gap = c.light

    def double_start(near: str, far: str, centre: int) -> int:
        """How close to the centre a double line on the `near` side starts."""
        if near == "D":
            return centre + gap
        if near != "0":
            return centre
        return centre - gap if far == "D" else centre

    # Horizontal arms.
    for weight, to_right in ((right, True), (left, False)):
        if weight == "0":
            continue
        if weight != "D":
            lo, hi = c.band(c.cy, weight)
            if to_right:
                c.fill(across_v[0], lo, c.w, hi + 1)
            else:
                c.fill(0, lo, across_v[1] + 1, hi + 1)
            continue
        for side, near, far in ((-1, up, down), (1, down, up)):
            y = c.cy + side * gap
            reach = double_start(near, far, 0)
            if to_right:
                c.fill(c.cx + reach, y, c.w, y + 1)
            else:
                c.fill(0, y, c.cx - reach + 1, y + 1)

    # Vertical arms.
    for weight, to_down in ((down, True), (up, False)):
        if weight == "0":
            continue
        if weight != "D":
            lo, hi = c.band(c.cx, weight)
            if to_down:
                c.fill(lo, across_h[0], hi + 1, c.h)
            else:
                c.fill(lo, 0, hi + 1, across_h[1] + 1)
            continue
        for side, near, far in ((-1, left, right), (1, right, left)):
            x = c.cx + side * gap
            reach = double_start(near, far, 0)
            if to_down:
                c.fill(x, c.cy + reach, x + 1, c.h)
            else:
                c.fill(x, 0, x + 1, c.cy - reach + 1)


def draw_dashes(c: Cell, pieces: int, heavy: bool, vertical: bool) -> None:
    """`pieces` dashes per cell, each followed by its gap, so they tile."""
    weight = "H" if heavy else "L"
    length = c.h if vertical else c.w
    gap = max(1, round(length / pieces / 3))
    for i in range(pieces):
        a = round(i * length / pieces)
        b = round((i + 1) * length / pieces) - gap
        if vertical:
            lo, hi = c.band(c.cx, weight)
            c.fill(lo, a, hi + 1, b)
        else:
            lo, hi = c.band(c.cy, weight)
            c.fill(a, lo, b, hi + 1)


def supersampled(c: Cell, draw) -> None:
    """Draw with `draw(image_draw, scale)` at SUPER times the cell's size
    and fold the box-filtered result into the cell's coverage."""
    big = Image.new("L", (c.w * SUPER, c.h * SUPER), 0)
    draw(ImageDraw.Draw(big), SUPER)
    small = big.reduce(SUPER).tobytes()
    for i, v in enumerate(small):
        c.px[i] = max(c.px[i], v)


def draw_arc(c: Cell, right: int, down: int) -> None:
    """A light rounded corner joining the centre lines toward `right` and
    `down`, with straight runs out to the edges."""
    r = min(c.cx, c.cy, c.w - 1 - c.cx, c.h - 1 - c.cy)
    lo, hi = c.band(c.cx, "L")
    # The straight runs from the arc's ends to the cell's edges.
    if down > 0:
        c.fill(lo, c.cy + r, hi + 1, c.h)
    else:
        c.fill(lo, 0, hi + 1, c.cy - r + 1)
    lo, hi = c.band(c.cy, "L")
    if right > 0:
        c.fill(c.cx + r, lo, c.w, hi + 1)
    else:
        c.fill(0, lo, c.cx - r + 1, hi + 1)

    def arc(d: ImageDraw.ImageDraw, s: int) -> None:
        # The circle's centre, in supersampled units, at pixel centres.
        ox = (c.cx + 0.5 + right * r) * s
        oy = (c.cy + 0.5 + down * r) * s
        outer = r * s + c.light * s / 2
        start = {(1, 1): 180, (-1, 1): 270, (-1, -1): 0, (1, -1): 90}[(right, down)]
        d.arc([ox - outer, oy - outer, ox + outer, oy + outer], start, start + 90,
              fill=INK, width=c.light * s)

    supersampled(c, arc)


def draw_diagonals(c: Cell, rising: bool, falling: bool) -> None:
    """Corner-to-corner light diagonals, so they meet the next cell's."""
    def lines(d: ImageDraw.ImageDraw, s: int) -> None:
        w, h = c.w * s, c.h * s
        if rising:
            d.line([(0, h), (w, 0)], fill=INK, width=c.light * s)
        if falling:
            d.line([(0, 0), (w, h)], fill=INK, width=c.light * s)

    supersampled(c, lines)


def draw_box(c: Cell, code: int) -> None:
    if code in BOX_ARMS:
        draw_arms(c, BOX_ARMS[code])
    elif code in BOX_DASHES:
        draw_dashes(c, *BOX_DASHES[code])
    elif code in BOX_ARCS:
        draw_arc(c, *BOX_ARCS[code])
    else:
        draw_diagonals(c, code in (0x2571, 0x2573), code in (0x2572, 0x2573))


def draw_block(c: Cell, code: int) -> None:
    """A block element: eighths, halves, quadrants and the three shades."""
    w, h = c.w, c.h
    hx, hy = w // 2, h // 2

    # Eighths are floored, so four of them is exactly a half block and a
    # glyph and its complement share an edge.
    def lower(k: int) -> None:
        c.fill(0, h * (8 - k) // 8, w, h)

    def left(k: int) -> None:
        c.fill(0, 0, w * k // 8, h)

    quads = {"ul": (0, 0, hx, hy), "ur": (hx, 0, w, hy),
             "ll": (0, hy, hx, h), "lr": (hx, hy, w, h)}
    quadrants = {
        0x2596: ["ll"], 0x2597: ["lr"], 0x2598: ["ul"],
        0x2599: ["ul", "ll", "lr"], 0x259A: ["ul", "lr"],
        0x259B: ["ul", "ur", "ll"], 0x259C: ["ul", "ur", "lr"],
        0x259D: ["ur"], 0x259E: ["ur", "ll"], 0x259F: ["ur", "ll", "lr"],
    }
    if code == 0x2580:
        c.fill(0, 0, w, hy)
    elif 0x2581 <= code <= 0x2588:
        lower(code - 0x2580)
    elif 0x2589 <= code <= 0x258F:
        left(0x2590 - code)
    elif code == 0x2590:
        c.fill(hx, 0, w, h)
    elif 0x2591 <= code <= 0x2593:
        # A shade is a flat quarter, half or three quarters of the ink, so
        # a run of them is one even tone with no seam.
        c.fill(0, 0, w, h, (code - 0x2590) * 68)
    elif code == 0x2594:
        c.fill(0, 0, w, h // 8)
    elif code == 0x2595:
        c.fill(w * 7 // 8, 0, w, h)
    else:
        for q in quadrants[code]:
            c.fill(*quads[q])


def pack_nibbles(values: bytes) -> bytes:
    """Coverage as 16 levels, two pixels per byte, high nibble first."""
    packed = bytearray()
    for i in range(0, len(values), 2):
        hi = min((values[i] + 8) // 17, 15)
        lo = min((values[i + 1] + 8) // 17, 15) if i + 1 < len(values) else 0
        packed.append((hi << 4) | lo)
    return bytes(packed)


def emit_bytes(values: bytes) -> str:
    lines = []
    for i in range(0, len(values), 16):
        chunk = ", ".join(f"0x{b:02X}" for b in values[i : i + 16])
        lines.append(f"    {chunk},")
    return "\n".join(lines)


def baked_codes() -> list[int]:
    """Every baked codepoint in table order: the ranges, then U+FFFD."""
    codes = [code for lo, hi in RANGES for code in range(lo, hi + 1)]
    return codes + [REPLACEMENT]


def bake_face(point: int, width: int, height: int) -> bytes:
    """The packed coverage of every glyph of the face, in table order."""
    font = ImageFont.truetype(str(MONO), point)
    cmap = TTFont(str(MONO)).getBestCmap()
    replacement = coverage(chr(REPLACEMENT), font, width, height)
    values = bytearray()
    for code in baked_codes():
        if 0x2500 <= code <= 0x257F:
            cell = Cell(width, height)
            draw_box(cell, code)
            values.extend(cell.px)
        elif 0x2580 <= code <= 0x259F:
            cell = Cell(width, height)
            draw_block(cell, code)
            values.extend(cell.px)
        elif code in cmap:
            values.extend(coverage(chr(code), font, width, height))
        else:
            values.extend(replacement)
    return pack_nibbles(bytes(values))


def bake_mono(small_point: int, large_point: int) -> None:
    small_cell = cell_for(small_point)
    large_cell = cell_for(large_point)
    small = bake_face(small_point, *small_cell)
    large = bake_face(large_point, *large_cell)
    glyphs = len(baked_codes())

    FONT_DATA_OUT.write_text(f"""# Glyph coverage for angelo's two baked monospace faces.
#
# JetBrains Mono NL Regular at {small_point}px (small) and {large_point}px (large),
# 16 coverage levels, two pixels per byte, high nibble first, row-major.
# Generated by prism/tools/bake_font.py from prism/fonts (SIL OFL,
# prism/fonts/OFL.txt); the faces and their lookup are mono.ritz, which
# names the codepoints each table covers.

# How many glyphs each table holds.
pub const FONT_GLYPHS: i64 = {glyphs}

# The small face, at a screen 1280 pixels wide or under.
pub const FONT_CELL_W_SMALL: i64 = {small_cell[0]}
pub const FONT_CELL_H_SMALL: i64 = {small_cell[1]}
pub const FONT_COVERAGE_SMALL: [{len(small)}]u8 = [
{emit_bytes(small)}
]

# The large face, above 1280 pixels wide.
pub const FONT_CELL_W_LARGE: i64 = {large_cell[0]}
pub const FONT_CELL_H_LARGE: i64 = {large_cell[1]}
pub const FONT_COVERAGE_LARGE: [{len(large)}]u8 = [
{emit_bytes(large)}
]
""")
    print(f"{glyphs} glyphs")
    print(f"small {small_cell[0]}x{small_cell[1]} packed bytes {len(small)}")
    print(f"large {large_cell[0]}x{large_cell[1]} packed bytes {len(large)}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Bake Prism's text faces.")
    ap.add_argument("--small-point", type=int, default=SMALL_POINT,
                    help="the 1280px-and-under face (default 16)")
    ap.add_argument("--large-point", type=int, default=LARGE_POINT,
                    help="the above-1280px face (default 18; 20 bakes a 13x28 cell)")
    args = ap.parse_args()
    bake_mono(args.small_point, args.large_point)


if __name__ == "__main__":
    main()
