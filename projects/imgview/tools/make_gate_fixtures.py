#!/usr/bin/env python3
"""Writes the pictures the open gate shows (indium/tools/prism_m1.py checks them on screen).

They are this folder, test/gate, as the image ships it in /share/imgview, in
natural order:
  gatea.png   160x120, #E0307A, solid; PNG, so exact
  gateb.jpg   160x120, #30B050, solid; JPEG, so within a few levels
  gatec.bmp   1080x1802, RLE8: 80-pixel bands, each a palette colour
              `band_rgb` names, so a screen pixel says which source pixels
              it shows. Larger than the screen both ways, upright and
              turned, so 1:1 covers the canvas and the arrows pan.
  gated.gif   120x90, two solid frames (GIF_FRAME_RGB) of 500 ms each,
              looping forever
The PNG and the JPEG need Pillow (the imaging fixtures' generator does too);
the BMP and the GIF are written here byte by byte.

Usage: make_gate_fixtures.py [OUT_DIR]   (default: projects/imgview/test/gate)
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

SIZE = (160, 120)
PNG_RGB = (0xE0, 0x30, 0x7A)
JPEG_RGB = (0x30, 0xB0, 0x50)

# The BMP. Its half-sizes put the source pixel at the centre of a 1:1 view,
# turned a quarter clockwise, 20 pixels inside its band one way and 60 the
# other, so one 40-pixel arrow pan (imgview.app's PAN_STEP) crosses into the
# next band each way, and a pixel of error does not.
BMP_SIZE = (1080, 1802)
BAND = 80
BAND_BLUE = 0xA5            # no other gate colour, nor the PNG's or JPEG's within 12
BANDS_ACROSS = -(-BMP_SIZE[0] // BAND)      # 14
BAND_ROWS = 16              # band rows repeat their colours every 16 (a palette holds 256)

# The GIF.
GIF_SIZE = (120, 90)
GIF_FRAME_RGB = ((0xF0, 0x40, 0x20), (0x20, 0xE0, 0xF0))
GIF_DELAY_MS = 500


def band_index(x: int, y: int) -> int:
    """The BMP's palette index at source pixel (x, y)."""
    return (y // BAND % BAND_ROWS) * BANDS_ACROSS + x // BAND


def palette_rgb(index: int) -> tuple[int, int, int]:
    """The colour of the BMP's palette entry `index`."""
    across, row = index % BANDS_ACROSS, index // BANDS_ACROSS
    return (0x10 + across * 0x0F, 0x10 + row * 0x0C, BAND_BLUE)


def band_rgb(x: int, y: int) -> tuple[int, int, int]:
    """The BMP's colour at source pixel (x, y)."""
    return palette_rgb(band_index(x, y))


def bmp_palette() -> list[tuple[int, int, int]]:
    return [palette_rgb(i) for i in range(BANDS_ACROSS * BAND_ROWS)]


def bmp_rle8() -> bytes:
    """The BMP: BITMAPINFOHEADER, the palette, RLE8 rows bottom up."""
    width, height = BMP_SIZE
    palette = bmp_palette()
    data = bytearray()
    for y in range(height - 1, -1, -1):
        for x in range(0, width, BAND):
            data += bytes((min(BAND, width - x), band_index(x, y)))
        data += b"\x00\x00"                 # end of line
    data[-1] = 1                            # the last end of line ends the bitmap
    table = b"".join(bytes((b, g, r, 0)) for r, g, b in palette)
    offset = 14 + 40 + len(table)
    info = struct.pack("<IiiHHIIiiII", 40, width, height, 1, 8, 1, len(data), 2835, 2835,
                       len(palette), 0)
    head = b"BM" + struct.pack("<IHHI", offset + len(data), 0, 0, offset)
    return head + info + table + bytes(data)


def lzw(indexes: bytes, min_code_size: int) -> bytes:
    """`indexes` as GIF LZW codes, packed least significant bit first and cut
    into sub-blocks. Every code is a literal and a clear code follows each
    pair, so the decoder's table never grows past its first code width:
    larger than LZW proper, but a stream any decoder reads one way."""
    clear, end = 1 << min_code_size, (1 << min_code_size) + 1
    width = min_code_size + 1
    bits = bytearray()

    def put(code: int) -> None:
        bits.extend((code >> i) & 1 for i in range(width))

    for n, i in enumerate(indexes):
        if n % 2 == 0:
            put(clear)
        put(i)
    put(end)
    packed = bytes(sum(bits[i + j] << j for j in range(8) if i + j < len(bits))
                   for i in range(0, len(bits), 8))
    blocks = b"".join(bytes((len(packed[i:i + 255]),)) + packed[i:i + 255]
                      for i in range(0, len(packed), 255))
    return bytes((min_code_size,)) + blocks + b"\x00"


def gif_anim() -> bytes:
    """The GIF: a four-entry global table, NETSCAPE looping forever, and a
    solid frame of each GIF_FRAME_RGB."""
    width, height = GIF_SIZE
    table = b"".join(bytes(c) for c in GIF_FRAME_RGB) + bytes(6)
    out = bytearray(b"GIF89a" + struct.pack("<HHBBB", width, height, 0x81, 0, 0) + table)
    out += b"\x21\xff\x0bNETSCAPE2.0\x03\x01" + struct.pack("<H", 0) + b"\x00"
    for index in range(len(GIF_FRAME_RGB)):
        out += b"\x21\xf9\x04" + struct.pack("<BHB", 1 << 2, GIF_DELAY_MS // 10, 0) + b"\x00"
        out += b"\x2c" + struct.pack("<HHHHB", 0, 0, width, height, 0)
        out += lzw(bytes((index,)) * (width * height), 2)
    out += b"\x3b"
    return bytes(out)


def main() -> int:
    from PIL import Image

    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "test" / "gate"
    Image.new("RGB", SIZE, PNG_RGB).save(out / "gatea.png", optimize=True)
    Image.new("RGB", SIZE, JPEG_RGB).save(out / "gateb.jpg", quality=90, subsampling=0)
    (out / "gatec.bmp").write_bytes(bmp_rle8())
    (out / "gated.gif").write_bytes(gif_anim())
    return 0


if __name__ == "__main__":
    sys.exit(main())
