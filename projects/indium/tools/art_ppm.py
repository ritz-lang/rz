#!/usr/bin/env python3
"""Convert Indium's PNG art to binary PPM (P6) for the Prism session.

The session reads its splash and wallpaper from /usr/share/indium. Until
Prism decodes PNG itself (the imaging project's decoder), the image ships
the art as PPM, which the session parses in a few lines. This tool is that
conversion, and the boot harness uses its decoder to know what the screen
must show.

  art_ppm.py OUT_DIR PNG...     write OUT_DIR/<stem>.ppm for each PNG

Only what the art uses is supported: 8-bit truecolour (RGB or RGBA, alpha
dropped), not interlaced.
"""

from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
CHANNELS = {2: 3, 6: 4}     # colour type -> bytes per pixel at 8 bits


def decode_png(data: bytes) -> tuple[int, int, bytes]:
    """(width, height, RGB bytes) of an 8-bit truecolour PNG."""
    if data[:8] != PNG_MAGIC:
        raise ValueError("not a PNG")
    pos = 8
    width = height = channels = 0
    idat = bytearray()
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        kind = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            width, height, depth, colour, _, _, interlace = struct.unpack(">IIBBBBB", body)
            if depth != 8 or colour not in CHANNELS or interlace != 0:
                raise ValueError(f"unsupported PNG: depth {depth} colour {colour} interlace {interlace}")
            channels = CHANNELS[colour]
        elif kind == b"IDAT":
            idat += body
        elif kind == b"IEND":
            break
    raw = zlib.decompress(bytes(idat))
    stride = width * channels
    out = bytearray(width * height * 3)
    prev = bytearray(stride)
    for y in range(height):
        start = y * (stride + 1)
        kind = raw[start]
        line = bytearray(raw[start + 1:start + 1 + stride])
        unfilter(kind, line, prev, channels)
        row = y * width * 3
        if channels == 3:
            out[row:row + width * 3] = line
        else:
            out[row:row + width * 3:3] = line[0::4]
            out[row + 1:row + width * 3:3] = line[1::4]
            out[row + 2:row + width * 3:3] = line[2::4]
        prev = line
    return width, height, bytes(out)


def unfilter(kind: int, line: bytearray, prev: bytearray, bpp: int) -> None:
    n = len(line)
    if kind == 0:
        return
    if kind == 1:
        for i in range(bpp, n):
            line[i] = (line[i] + line[i - bpp]) & 0xFF
    elif kind == 2:
        for i in range(n):
            line[i] = (line[i] + prev[i]) & 0xFF
    elif kind == 3:
        for i in range(n):
            left = line[i - bpp] if i >= bpp else 0
            line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
    elif kind == 4:
        for i in range(n):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            p = a + b - c
            pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
            if pa <= pb and pa <= pc:
                pred = a
            elif pb <= pc:
                pred = b
            else:
                pred = c
            line[i] = (line[i] + pred) & 0xFF
    else:
        raise ValueError(f"bad PNG filter {kind}")


def ppm_bytes(width: int, height: int, rgb: bytes) -> bytes:
    return f"P6\n{width} {height}\n255\n".encode() + rgb


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    out_dir = Path(argv[0])
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in argv[1:]:
        src = Path(name)
        width, height, rgb = decode_png(src.read_bytes())
        (out_dir / f"{src.stem}.ppm").write_bytes(ppm_bytes(width, height, rgb))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
