#!/usr/bin/env python3
"""Bake Prism's two faces into session bitmaps.

The terminal and the login use JetBrains Mono NL Regular at 16px
(fonts/JetBrainsMonoNL-Regular.ttf, SIL OFL). The splash word uses
Angelo's Aadhunik face. ImageMagick renders each glyph; this writes the
1-bit tables the freestanding session draws. Regenerate with:

    python3 projects/prism/tools/bake_font.py
"""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MONO = ROOT / "fonts" / "JetBrainsMonoNL-Regular.ttf"
AADHUNIK = ROOT.parent / "angelo" / "tests" / "fixtures" / "aadhunik.ttf"
FONT_OUT = ROOT / "src" / "session" / "font.ritz"
HEAD_OUT = ROOT / "src" / "session" / "heading.ritz"
POINT = "16"
HEAD_POINT = "32"


def render_label(font: Path, point: str, text: str) -> tuple[int, int, bytes]:
    """1-bit PBM of `text` in `font`. '%' is escaped for ImageMagick."""
    label = "label:" + text.replace("%", "%%").replace("\\", "\\\\")
    raw = subprocess.check_output(
        [
            "convert",
            "-background",
            "black",
            "-fill",
            "white",
            "-font",
            str(font),
            "-pointsize",
            point,
            label,
            "-threshold",
            "50%",
            "pbm:-",
        ]
    )
    return parse_pbm(raw)


def parse_pbm(data: bytes) -> tuple[int, int, bytes]:
    if not data.startswith(b"P4"):
        raise ValueError("not a binary PBM")
    i = 2
    tokens: list[bytes] = []
    while len(tokens) < 2:
        while data[i] in b" \t\r\n":
            i += 1
        if data[i : i + 1] == b"#":
            while data[i] != 10:
                i += 1
            continue
        j = i
        while data[j] not in b" \t\r\n":
            j += 1
        tokens.append(data[i:j])
        i = j
    width, height = int(tokens[0]), int(tokens[1])
    while data[i] in b" \t\r\n":
        i += 1
    stride = (width + 7) // 8
    raw = data[i:]
    if len(raw) != stride * height:
        raise ValueError(f"PBM payload {len(raw)} != {stride}*{height}")
    return width, height, raw


def ink_bits(width: int, height: int, raw: bytes) -> list[int]:
    """PBM stores a 1 as black. The render is white ink on black, so ink is a 0."""
    stride = (width + 7) // 8
    values: list[int] = []
    for y in range(height):
        for byte_i in range(stride):
            inverted = (~raw[y * stride + byte_i]) & 0xFF
            used = width - byte_i * 8
            if used < 8:
                inverted &= (0xFF << (8 - used)) & 0xFF
            values.append(inverted)
    return values


def emit_bytes(values: list[int]) -> str:
    lines = []
    for i in range(0, len(values), 12):
        chunk = ", ".join(f"0x{b:02X}" for b in values[i : i + 12])
        lines.append(f"    {chunk},")
    return "\n".join(lines)


def bake_mono() -> None:
    cells: list[tuple[int, int, int, bytes]] = []
    for code in range(32, 127):
        if code == 32:
            # A blank cell the size of 'M'. Measured with the rest below.
            cells.append((code, 0, 0, b""))
            continue
        w, h, raw = render_label(MONO, POINT, chr(code))
        cells.append((code, w, h, raw))
    width = next(w for code, w, h, raw in cells if code == ord("M"))
    height = next(h for code, w, h, raw in cells if code == ord("M"))
    stride = (width + 7) // 8
    values: list[int] = []
    for code, w, h, raw in cells:
        if code == 32:
            values.extend([0] * (height * stride))
            continue
        if (w, h) != (width, height):
            raise SystemExit(f"{chr(code)!r} is {w}x{h}, not {width}x{height}")
        values.extend(ink_bits(w, h, raw))
    text = f"""# Terminal and login glyphs.
#
# JetBrains Mono NL Regular at {POINT}px, 1-bit, from
# fonts/JetBrainsMonoNL-Regular.ttf (SIL OFL, fonts/OFL.txt).
# {width} by {height}, bit 7 of each row byte is the leftmost pixel.
# Baked by tools/bake_font.py.

pub const FONT_W: i64 = {width}
pub const FONT_H: i64 = {height}
pub const FONT_STRIDE: i64 = {stride}
pub const FONT_FIRST: u8 = 32
pub const FONT_LAST: u8 = 126

const FONT_BITMAP: [{len(values)}]u8 = [
{emit_bytes(values)}
]

# True when pixel (x, y) of glyph `c` is ink.
pub fn glyph_on(c: u8, x: i64, y: i64) -> bool
    if x < 0 or y < 0 or x >= FONT_W or y >= FONT_H
        return false
    if c < FONT_FIRST or c > FONT_LAST
        return false
    let gi: i64 = (c - FONT_FIRST) as i64
    let shift: u8 = (x % 8) as u8
    let at: i64 = (gi * FONT_H + y) * FONT_STRIDE + x / 8
    (FONT_BITMAP[at] & (0x80 >> shift)) != 0
"""
    FONT_OUT.write_text(text)
    print(f"font {width}x{height} stride {stride} bytes {len(values)}")


def bake_heading() -> None:
    w, h, raw = render_label(AADHUNIK, HEAD_POINT, "PRISM")
    stride = (w + 7) // 8
    values = ink_bits(w, h, raw)
    text = f"""# The splash word, Aadhunik at {HEAD_POINT}px.
#
# One bitmap, not a cell. The terminal face is session/font.ritz.
# Baked by tools/bake_font.py from angelo's Aadhunik fixture.

pub const HEAD_W: i64 = {w}
pub const HEAD_H: i64 = {h}
pub const HEAD_STRIDE: i64 = {stride}

const HEAD_BITS: [{len(values)}]u8 = [
{emit_bytes(values)}
]

# True when pixel (x, y) of the splash word is ink.
pub fn head_on(x: i64, y: i64) -> bool
    if x < 0 or y < 0 or x >= HEAD_W or y >= HEAD_H
        return false
    let shift: u8 = (x % 8) as u8
    let at: i64 = y * HEAD_STRIDE + x / 8
    (HEAD_BITS[at] & (0x80 >> shift)) != 0
"""
    HEAD_OUT.write_text(text)
    print(f"heading {w}x{h} stride {stride} bytes {len(values)}")


def main() -> None:
    bake_mono()
    bake_heading()


if __name__ == "__main__":
    main()
