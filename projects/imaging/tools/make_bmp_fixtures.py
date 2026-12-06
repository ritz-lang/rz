#!/usr/bin/env python3
"""Regenerate the BMP fixtures in projects/imaging/test/fixtures.

Every BMP here is written by a small reference encoder from a known grid of
pixels, so the expected RGBA (`<name>.rgba`) follows from the BMP format and
not from another decoder. Needs only the Python standard library:
`python3 tools/make_bmp_fixtures.py` from projects/imaging.

The expected values follow the decoder's documented rules (README.md):

- a palette colour is opaque; its fourth byte is ignored;
- a bit-field channel of n bits is scaled to 0..255 rounding to nearest,
  `(v * 255 + (2^n - 1) / 2) / (2^n - 1)`; a missing mask reads 0, a missing
  alpha mask reads 255;
- alpha comes only from a V4 or V5 header's alpha mask under BI_BITFIELDS;
  the spare byte of a 32-bit BI_RGB pixel is ignored;
- a pixel an RLE stream skips (delta, end of line, end of bitmap) is
  transparent black.
"""

import os
import struct
import sys

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "test", "fixtures")

BI_RGB, BI_RLE8, BI_RLE4, BI_BITFIELDS = 0, 1, 2, 3
SKIPPED = None
W, H = 13, 11


def write(name, data):
    with open(os.path.join(OUT, name), "wb") as f:
        f.write(data)


def scale(v, bits):
    if bits == 0:
        return 0
    top = (1 << bits) - 1
    return (v * 255 + top // 2) // top


def palette_of(n):
    return [((i * 37) & 255, (i * 91 + 17) & 255, (255 - i * 13) & 255) for i in range(n)]


def index_grid(width, height, colours, runs=False):
    """Palette indexes: hashed noise, or with `runs` long stretches of one colour."""
    rows = []
    for y in range(height):
        row = []
        for x in range(width):
            if runs and y % 3 != 1:
                row.append(((x // 4) + y) % colours)
            else:
                row.append(((x * 73856093) ^ (y * 19349663)) % colours)
        rows.append(row)
    return rows


def colour_grid(width, height):
    return [[((x * 255) // (width - 1), (y * 255) // (height - 1), ((x + y) * 97) & 255)
             for x in range(width)] for y in range(height)]


def pad4(row):
    return row + bytes(-len(row) % 4)


def pack_indexes(row, bpp):
    out, acc, bits = bytearray(), 0, 0
    for v in row:
        acc = (acc << bpp) | v
        bits += bpp
        if bits == 8:
            out.append(acc)
            acc, bits = 0, 0
    if bits:
        out.append(acc << (8 - bits))
    return bytes(out)


def info_header(width, height, bpp, compression, size=40, colours=0, masks=None, image_size=0):
    """A BITMAPINFOHEADER, or a V2..V5 header of `size` bytes carrying `masks` (r, g, b, a)."""
    h = struct.pack("<IiiHHIIiiII", size, width, height, 1, bpp, compression, image_size,
                    2835, 2835, colours, 0)
    if size > 40:
        r, g, b, a = masks if masks is not None else (0, 0, 0, 0)
        h += struct.pack("<IIII", r, g, b, a)
        if size >= 108:
            h += b"sRGB"[::-1] + bytes(36) + bytes(12)
        if size == 124:
            h += struct.pack("<IIII", 4, 0, 0, 0)
    return h[:size] if size < 56 else h


def bmp(dib, extra, pixels):
    """File header + `dib` + `extra` (masks, palette) + `pixels`."""
    offset = 14 + len(dib) + len(extra)
    return b"BM" + struct.pack("<IHHI", offset + len(pixels), 0, 0, offset) + dib + extra + pixels


def palette_bytes(colours, entry=4):
    return b"".join(bytes([b, g, r]) + (b"\x7f" if entry == 4 else b"") for r, g, b in colours)


def rgba_of_indexes(grid, colours):
    out = bytearray()
    for row in grid:
        for v in row:
            out += bytes((0, 0, 0, 0)) if v is SKIPPED else bytes(colours[v] + (255,))
    return bytes(out)


def rows_stored(rows, top_down):
    return b"".join(rows if top_down else reversed(rows))


def paletted(name, bpp, colours, *, header=40, top_down=False, colours_used=None):
    pal = palette_of(colours)
    grid = index_grid(W, H, colours)
    rows = [pad4(pack_indexes(r, bpp) if bpp < 8 else bytes(r)) for r in grid]
    if header == 12:
        dib = struct.pack("<IHHHH", 12, W, H, 1, bpp)
        extra = palette_bytes(pal + [(0, 0, 0)] * ((1 << bpp) - colours), entry=3)
    else:
        used = colours if colours_used is None else colours_used
        entries = used if used else 1 << bpp
        dib = info_header(W, -H if top_down else H, bpp, BI_RGB, colours=used)
        extra = palette_bytes(pal + [(0, 0, 0)] * (entries - colours))
    write(name + ".bmp", bmp(dib, extra, rows_stored(rows, top_down)))
    write(name + ".rgba", rgba_of_indexes(grid, pal))


def true_colour(name, bpp, *, header=40, top_down=False):
    grid = colour_grid(W, H)
    rows = []
    for y, row in enumerate(grid):
        if bpp == 24:
            rows.append(pad4(b"".join(bytes([b, g, r]) for r, g, b in row)))
        else:
            rows.append(b"".join(bytes([b, g, r, (x * 19 + y) & 255]) for x, (r, g, b) in enumerate(row)))
    if header == 12:
        dib = struct.pack("<IHHHH", 12, W, H, 1, bpp)
    else:
        dib = info_header(W, -H if top_down else H, bpp, BI_RGB)
    want = b"".join(bytes([r, g, b, 255]) for row in grid for r, g, b in row)
    write(name + ".bmp", bmp(dib, b"", rows_stored(rows, top_down)))
    write(name + ".rgba", want)


def mask_shift(mask):
    if mask == 0:
        return 0, 0
    shift = (mask & -mask).bit_length() - 1
    return shift, bin(mask).count("1")


def bitfields(name, bpp, masks, *, header=40, compression=BI_BITFIELDS):
    """Raw pixel values filling every mask bit, decoded by each mask in turn.
    With a 40-byte header the masks follow it (three, no alpha)."""
    r, g, b, a = masks
    honour_alpha = header >= 108 and compression == BI_BITFIELDS
    rows, want = [], bytearray()
    for y in range(H):
        packed = bytearray()
        for x in range(W):
            v = ((x * 0x9E3779B1) ^ (y * 0x85EBCA77) ^ (x * y * 0xC2B2AE3D)) & ((1 << bpp) - 1)
            packed += v.to_bytes(bpp // 8, "little")
            px = []
            for m in (r, g, b):
                shift, bits = mask_shift(m)
                px.append(scale((v & m) >> shift, bits))
            if honour_alpha and a:
                shift, bits = mask_shift(a)
                px.append(scale((v & a) >> shift, bits))
            else:
                px.append(255)
            want += bytes(px)
        rows.append(pad4(bytes(packed)))
    if header == 40:
        dib = info_header(W, H, bpp, compression)
        extra = struct.pack("<III", r, g, b) if compression == BI_BITFIELDS else b""
    else:
        dib = info_header(W, H, bpp, compression, size=header, masks=masks)
        extra = b""
    write(name + ".bmp", bmp(dib, extra, rows_stored(rows, False)))
    write(name + ".rgba", bytes(want))


def rgb555(name):
    """16-bit BI_RGB: 5-5-5 with the top bit unused."""
    bitfields(name, 16, (0x7C00, 0x03E0, 0x001F, 0), compression=BI_RGB)


# ---- RLE ----------------------------------------------------------------

def rle_ops(grid, nibbles):
    """`grid` rows top to bottom as stored (row 0 is the file's first line),
    SKIPPED where the stream jumps. Returns the RLE byte stream."""
    height, width = len(grid), len(grid[0])
    out = bytearray()
    cells = [(x, y) for y in range(height) for x in range(width)]
    defined = [(x, y) for x, y in cells if grid[y][x] is not SKIPPED]

    def next_defined(x, y):
        for (cx, cy) in defined:
            if (cy, cx) >= (y, x):
                return cx, cy
        return None

    x, y = 0, 0
    while True:
        target = next_defined(x, y)
        if target is None:
            out += b"\x00\x01"
            return bytes(out)
        tx, ty = target
        if (tx, ty) != (x, y):
            if ty > y and tx < x:
                out += b"\x00\x00"
                x, y = 0, y + 1
            while (tx, ty) != (x, y):
                dx, dy = min(255, tx - x), min(255, ty - y)
                out += bytes([0, 2, dx, dy])
                x, y = x + dx, y + dy
            continue
        # The defined stretch from x to the next skip or the row's end.
        end = x
        while end < width and grid[y][end] is not SKIPPED:
            end += 1
        out += encode_span(grid[y][x:end], nibbles)
        x = end
        if x == width:
            last = next_defined(0, y + 1) is None
            out += b"\x00\x01" if last else b"\x00\x00"
            if last:
                return bytes(out)
            x, y = 0, y + 1


def encode_span(px, nibbles):
    out = bytearray()
    i = 0
    while i < len(px):
        # An encoded run: one byte repeated, or two nibbles alternating.
        n = 1
        if nibbles:
            pair = (px[i], px[i + 1] if i + 1 < len(px) else px[i])
            while i + n < len(px) and n < 255 and px[i + n] == pair[n % 2]:
                n += 1
            value = (pair[0] << 4) | pair[1]
        else:
            while i + n < len(px) and n < 255 and px[i + n] == px[i]:
                n += 1
            value = px[i]
        if n >= 3 or len(px) - i < 3:
            n = min(n, len(px) - i) if n >= 3 else min(2 if nibbles else 1, len(px) - i)
            out += bytes([n, value])
            i += n
            continue
        # An absolute run up to where an encoded run of 3 would start.
        j = i + 3
        while j < len(px) and j - i < 255 and not run_starts(px, j, nibbles):
            j += 1
        lit = px[i:j]
        data = pack_indexes(lit, 4) if nibbles else bytes(lit)
        out += bytes([0, len(lit)]) + data + bytes(len(data) % 2)
        i = j
    return bytes(out)


def run_starts(px, j, nibbles):
    if j + 2 >= len(px):
        return False
    if nibbles:
        return px[j + 2] == px[j]
    return px[j] == px[j + 1] == px[j + 2]


def rle(name, bpp, *, skip=True, width=W, height=H, colours=None):
    colours = colours or (1 << bpp if bpp == 4 else 40)
    pal = palette_of(colours)
    grid = index_grid(width, height, colours, runs=True)   # file order: bottom row first
    if skip:
        for x in range(3, 7):
            grid[2][x] = SKIPPED                            # a delta along a line
        for x in range(9, width):
            grid[4][x] = SKIPPED                            # end of line early
        for yy in range(5, 7):
            for x in range(width):
                grid[yy][x] = SKIPPED                       # a delta across lines
        for x in range(0, 2):
            grid[7][x] = SKIPPED
        grid[height - 1] = [SKIPPED] * width                # end of bitmap early
    stream = rle_ops(grid, nibbles=(bpp == 4))
    dib = info_header(width, height, bpp, BI_RLE4 if bpp == 4 else BI_RLE8,
                      colours=colours, image_size=len(stream))
    write(name + ".bmp", bmp(dib, palette_bytes(pal), stream))
    write(name + ".rgba", rgba_of_indexes(list(reversed(grid)), pal))


def rle_raw(name, bpp, stream, *, width=4, height=2, top_down=False):
    """An RLE file around a hand-written `stream`, for the malformed cases."""
    dib = info_header(width, -height if top_down else height, bpp,
                      BI_RLE4 if bpp == 4 else BI_RLE8, colours=2, image_size=len(stream))
    write(name + ".bmp", bmp(dib, palette_bytes(palette_of(2)), stream))


def bad_fixtures():
    rle_raw("bad_rle8_run_overrun", 8, b"\x05\x01\x00\x01")             # 5 pixels in a 4-wide line
    rle_raw("bad_rle8_absolute_overrun", 8, b"\x00\x05\x01\x01\x01\x01\x01\x00\x00\x01")
    rle_raw("bad_rle8_delta_overrun", 8, b"\x00\x02\x01\x05\x00\x01")   # 5 lines down in 2
    rle_raw("bad_rle8_past_last_line", 8, b"\x00\x00\x00\x00\x01\x01\x00\x01")
    rle_raw("bad_rle8_absolute_truncated", 8, b"\x00\x04\x01\x01")
    rle_raw("bad_rle8_no_end", 8, b"\x04\x01\x00\x00")
    rle_raw("bad_rle4_run_overrun", 4, b"\x05\x10\x00\x01")
    rle_raw("bad_rle8_index", 8, b"\x02\x07\x00\x01")                   # index 7 of 2 colours
    rle_raw("bad_rle_top_down", 8, b"\x00\x01", top_down=True)

    dib = info_header(4, 2, 8, BI_RGB, colours=2)
    write("bad_bmp_short_pixels.bmp", bmp(dib, palette_bytes(palette_of(2)), bytes(6)))
    write("bad_bmp_palette_index.bmp",
          bmp(dib, palette_bytes(palette_of(2)), bytes([0, 1, 5, 1]) * 2))
    write("bad_bmp_palette_too_long.bmp",
          bmp(info_header(4, 2, 1, BI_RGB, colours=3), palette_bytes(palette_of(3)), bytes(8)))
    short_palette = bytearray(bmp(dib, b"", b"") + bytes(5))
    short_palette[10:14] = struct.pack("<I", 14)                        # rows that fit, palette that does not
    write("bad_bmp_short_palette.bmp", bytes(short_palette))
    write("bad_bmp_huge.bmp", bmp(info_header(40000, 40000, 24, BI_RGB), b"", b""))
    write("bad_bmp_zero_width.bmp", bmp(info_header(0, 2, 24, BI_RGB), b"", b""))
    write("bad_bmp_depth.bmp", bmp(info_header(4, 2, 7, BI_RGB), b"", bytes(16)))
    write("bad_bmp_planes.bmp", bmp(info_header(4, 2, 24, BI_RGB)[:12] + b"\x02\x00" +
                                    info_header(4, 2, 24, BI_RGB)[14:], b"", bytes(24)))
    write("bad_bmp_rle_depth.bmp", bmp(info_header(4, 2, 24, BI_RLE8), b"", b"\x00\x01"))
    write("bad_bmp_mask_gaps.bmp",
          bmp(info_header(4, 2, 16, BI_BITFIELDS), struct.pack("<III", 0xF00F, 0x00F0, 0x0F00),
              bytes(16)))
    write("bad_bmp_os2v2.bmp", bmp(struct.pack("<IiiHH", 64, 4, 2, 1, 24) + bytes(48), b"", bytes(24)))
    write("bad_bmp_jpeg.bmp", bmp(info_header(4, 2, 24, 4), b"", bytes(24)))
    write("bad_bmp_header_size.bmp", bmp(struct.pack("<IiiHH", 20, 4, 2, 1, 24) + bytes(4), b"",
                                         bytes(24)))
    write("bad_bmp_truncated_header.bmp", b"BM" + bytes(12) + struct.pack("<I", 40) + bytes(8))
    write("bad_bmp_offset.bmp", bmp(info_header(4, 2, 24, BI_RGB), b"", bytes(24))[:10] +
          struct.pack("<I", 1 << 20) + bmp(info_header(4, 2, 24, BI_RGB), b"", bytes(24))[14:])


def main():
    os.makedirs(OUT, exist_ok=True)
    paletted("bmp_1bit", 1, 2)
    paletted("bmp_4bit", 4, 11)
    paletted("bmp_8bit", 8, 200)
    paletted("bmp_8bit_topdown", 8, 200, top_down=True)
    paletted("bmp_8bit_full_palette", 8, 7, colours_used=0)
    paletted("bmp_core_8bit", 8, 200, header=12)
    paletted("bmp_core_1bit", 1, 2, header=12)
    true_colour("bmp_24", 24)
    true_colour("bmp_24_topdown", 24, top_down=True)
    true_colour("bmp_core_24", 24, header=12)
    true_colour("bmp_32", 32)
    rgb555("bmp_16_555")
    bitfields("bmp_16_565", 16, (0xF800, 0x07E0, 0x001F, 0))
    bitfields("bmp_32_bitfields", 32, (0x000000FF, 0x0000FF00, 0x00FF0000, 0xFF000000))
    bitfields("bmp_32_v3_alpha_ignored", 32, (0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000),
              header=56)
    bitfields("bmp_32_v4_alpha", 32, (0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000), header=108)
    bitfields("bmp_32_v5_alpha", 32, (0x0000FFC0, 0x003F0000, 0xFFC00000, 0x0000003F), header=124)
    bitfields("bmp_16_v5_4444", 16, (0x0F00, 0x00F0, 0x000F, 0xF000), header=124)
    rle("bmp_rle8", 8)
    rle("bmp_rle4", 4)
    rle("bmp_rle8_full", 8, skip=False, width=300, height=3, colours=3)
    bad_fixtures()
    return 0


if __name__ == "__main__":
    sys.exit(main())
