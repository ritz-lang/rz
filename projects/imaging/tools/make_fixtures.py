#!/usr/bin/env python3
"""Regenerate projects/imaging/test/fixtures.

Every PNG fixture is written here by a small reference encoder from known
sample values, so the expected RGBA (`<name>.rgba`) follows from the PNG spec
and not from another decoder; Pillow reads each one back as a cross-check
where it can. JPEG fixtures are written by Pillow (libjpeg-turbo) and their
expected RGB (`<name>.rgb`) is Pillow's own decode: the decoder under test
uses the same integer IDCT, fancy upsampling and YCbCr tables, so it must
match byte for byte.

The large fixture (`indium_splash.png`, 1920x1080) is checked by the SHA-256
of its RGBA, written to `indium_splash.sha256`, to keep the tree small.

The progressive JPEG fixtures are lossless transcodes of baseline ones by
libjpeg-turbo's `jpegtran` with scan scripts, so each has a baseline twin
with the same coefficients, plus one file `cjpeg -progressive` writes. They
need `cjpeg` and `jpegtran` (libjpeg-turbo-progs) on PATH.

Needs Pillow: `python3 -m venv /tmp/v && /tmp/v/bin/pip install pillow`,
then `/tmp/v/bin/python tools/make_fixtures.py` from projects/imaging.
"""

import hashlib
import io
import os
import struct
import subprocess
import sys
import zlib

from PIL import Image, ImageDraw

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "test", "fixtures")

ADAM7 = [(0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)]
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


def chunk(kind, data):
    body = kind + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)


def paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def filter_row(kind, row, prior, stride):
    out = bytearray()
    for i, x in enumerate(row):
        a = row[i - stride] if i >= stride else 0
        b = prior[i] if prior else 0
        c = prior[i - stride] if prior and i >= stride else 0
        pred = [0, a, b, (a + b) // 2, paeth(a, b, c)][kind]
        out.append((x - pred) & 0xFF)
    return bytes([kind]) + bytes(out)


def pack_row(samples, depth):
    """Samples (ints) of one row, packed at `depth` bits, big-endian."""
    if depth == 16:
        return b"".join(struct.pack(">H", s) for s in samples)
    if depth == 8:
        return bytes(samples)
    out, acc, bits = bytearray(), 0, 0
    for s in samples:
        acc = (acc << depth) | s
        bits += depth
        if bits == 8:
            out.append(acc)
            acc, bits = 0, 0
    if bits:
        out.append(acc << (8 - bits))
    return bytes(out)


def encode_png(width, height, colour, depth, pixels, *, palette=None, trns=None,
               interlace=False, idat_pieces=1, extra=b""):
    """`pixels[y][x]` is a tuple of raw samples. Rows cycle through filters 0-4."""
    ch = CHANNELS[colour]
    bpp_bits = ch * depth
    stride = max(1, bpp_bits // 8)
    passes = ADAM7 if interlace else [(0, 0, 1, 1)]
    raw = bytearray()
    row_index = 0
    for x0, y0, dx, dy in passes:
        cols = list(range(x0, width, dx))
        rows = list(range(y0, height, dy))
        if not cols or not rows:
            continue
        prior = None
        for y in rows:
            samples = [s for x in cols for s in pixels[y][x]]
            row = pack_row(samples, depth)
            raw += filter_row(row_index % 5, row, prior, stride)
            prior = row
            row_index += 1
    ihdr = struct.pack(">IIBBBBB", width, height, depth, colour, 0, 0, 1 if interlace else 0)
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + extra
    if palette is not None:
        out += chunk(b"PLTE", b"".join(bytes(c) for c in palette))
    if trns is not None:
        out += chunk(b"tRNS", trns)
    z = zlib.compress(bytes(raw), 9)
    step = max(1, -(-len(z) // idat_pieces))
    for i in range(0, len(z), step):
        out += chunk(b"IDAT", z[i:i + step])
    out += chunk(b"IEND", b"")
    return out


def scale(v, depth):
    if depth == 16:
        return v >> 8
    if depth == 8:
        return v
    return v * 255 // ((1 << depth) - 1)


def expected_rgba(width, height, colour, depth, pixels, palette=None, trns=None):
    out = bytearray()
    for y in range(height):
        for x in range(width):
            s = pixels[y][x]
            if colour == 3:
                r, g, b = palette[s[0]]
                a = trns[s[0]] if trns is not None and s[0] < len(trns) else 255
                out += bytes([r, g, b, a])
            elif colour == 0:
                v = scale(s[0], depth)
                key = struct.unpack(">H", trns)[0] if trns is not None else None
                out += bytes([v, v, v, 0 if s[0] == key else 255])
            elif colour == 4:
                v = scale(s[0], depth)
                out += bytes([v, v, v, scale(s[1], depth)])
            elif colour == 2:
                key = struct.unpack(">HHH", trns) if trns is not None else None
                a = 0 if key is not None and tuple(s) == key else 255
                out += bytes([scale(s[0], depth), scale(s[1], depth), scale(s[2], depth), a])
            else:
                out += bytes(scale(v, depth) for v in s)
    return bytes(out)


def pattern(width, height, ch, depth, seed):
    """Deterministic, varied samples: gradients plus a hash, so every filter has work."""
    top = (1 << depth) - 1
    rows = []
    for y in range(height):
        row = []
        for x in range(width):
            px = []
            for c in range(ch):
                h = (x * 73856093 ^ y * 19349663 ^ (c + seed) * 83492791) & 0xFFFF
                v = ((x * (c + 1) * top) // max(1, width - 1) + y * 7 + h % 5) % (top + 1)
                px.append(v)
            row.append(tuple(px))
        rows.append(row)
    return rows


def write(name, data):
    with open(os.path.join(OUT, name), "wb") as f:
        f.write(data)


def png_case(name, colour, depth, *, width=13, height=11, palette_size=0, trns=None,
             interlace=False, idat_pieces=1, extra=b"", pillow_check=True):
    ch = CHANNELS[colour]
    if colour == 3:
        pixels = [[(v[0] % palette_size,) for v in row] for row in pattern(width, height, 1, depth, 3)]
        palette = [((i * 37) & 255, (i * 91 + 17) & 255, (255 - i * 13) & 255) for i in range(palette_size)]
    else:
        pixels = pattern(width, height, ch, depth, colour)
        palette = None
    if trns == "key":
        key = pixels[1][2]
        trns = b"".join(struct.pack(">H", v) for v in key)
    data = encode_png(width, height, colour, depth, pixels, palette=palette, trns=trns,
                      interlace=interlace, idat_pieces=idat_pieces, extra=extra)
    want = expected_rgba(width, height, colour, depth, pixels, palette, trns)
    write(name + ".png", data)
    write(name + ".rgba", want)
    if pillow_check and depth <= 8:
        got = Image.open(io.BytesIO(data)).convert("RGBA").tobytes()
        assert got == want, name


def png_fixtures():
    png_case("grey1", 0, 1)
    png_case("grey2", 0, 2)
    png_case("grey4", 0, 4)
    png_case("grey8", 0, 8)
    png_case("grey16", 0, 16)
    png_case("grey8_trns", 0, 8, trns="key")
    png_case("rgb8", 2, 8)
    png_case("rgb16", 2, 16)
    png_case("rgb8_trns", 2, 8, trns="key")
    png_case("palette1", 3, 1, palette_size=2)
    png_case("palette2", 3, 2, palette_size=4)
    png_case("palette4", 3, 4, palette_size=16)
    png_case("palette8", 3, 8, palette_size=200)
    png_case("palette8_trns", 3, 8, palette_size=200, trns=bytes(range(0, 250, 3)))
    png_case("grey_alpha8", 4, 8)
    png_case("grey_alpha16", 4, 16)
    png_case("rgba8", 6, 8)
    png_case("rgba16", 6, 16)
    png_case("rgba8_adam7", 6, 8, interlace=True)
    png_case("palette2_adam7", 3, 2, palette_size=4, interlace=True)
    png_case("grey16_adam7", 0, 16, interlace=True)
    png_case("rgb8_adam7_tiny", 2, 8, width=3, height=2, interlace=True)
    png_case("rgba8_split_idat", 6, 8, idat_pieces=4, extra=chunk(b"tEXt", b"Comment\x00skipped"))

    # Pillow's own encoder: zlib's adaptive filters and default level.
    img = Image.new("RGBA", (29, 17))
    img.putdata([((x * 9) & 255, (y * 15) & 255, (x * y) & 255, (255 - x * 3) & 255)
                 for y in range(17) for x in range(29)])
    buf = io.BytesIO()
    img.save(buf, "PNG")
    write("pillow_rgba.png", buf.getvalue())
    write("pillow_rgba.rgba", img.tobytes())


def bad_png_fixtures():
    """Valid CRCs around invalid content, each failing one decoder check."""
    def rgb(width=4, height=3, *, depth=8, colour=2, raw=None, chunks_before=b"", drop_idat=False,
            palette=None):
        ihdr = struct.pack(">IIBBBBB", width, height, depth, colour, 0, 0, 0)
        if raw is None:
            raw = b"".join(b"\x00" + bytes([1, 2, 3]) * width for _ in range(height))
        out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunks_before
        if palette is not None:
            out += chunk(b"PLTE", palette)
        if not drop_idat:
            out += chunk(b"IDAT", zlib.compress(raw))
        return out + chunk(b"IEND", b"")

    write("bad_filter.png", rgb(raw=b"".join(b"\x07" + bytes(12) for _ in range(3))))
    write("bad_depth.png", rgb(depth=4))
    write("bad_colour_type.png", rgb(colour=5))
    write("bad_zero_width.png", rgb(width=0))
    write("bad_short_data.png", rgb(raw=b"\x00" + bytes(12)))
    write("bad_no_idat.png", rgb(drop_idat=True))
    write("bad_no_plte.png", rgb(colour=3, raw=b"".join(b"\x00" + bytes(4) for _ in range(3))))
    write("bad_palette_index.png", rgb(colour=3, palette=bytes(6),
                                       raw=b"".join(b"\x00" + bytes([0, 1, 2, 1]) for _ in range(3))))
    write("bad_critical_chunk.png", rgb(chunks_before=chunk(b"ABCD", b"")))
    write("bad_huge.png", rgb(width=40000, height=40000, raw=b"\x00"))


def indium_splash():
    """A 1920x1080 splash in the Indium style: a deep diagonal gradient with a
    centred mark, saved by Pillow at its default settings."""
    w, h = 1920, 1080
    grad = Image.linear_gradient("L").resize((w, h))
    base = Image.merge("RGB", (
        grad.point(lambda v: 3 + v * 30 // 255),
        grad.point(lambda v: 20 + v * 40 // 255),
        grad.point(lambda v: 37 + v * 45 // 255),
    ))
    draw = ImageDraw.Draw(base)
    cx, cy = w // 2, h // 2
    draw.ellipse((cx - 120, cy - 120, cx + 120, cy + 120), fill=(242, 78, 26))
    draw.ellipse((cx - 60, cy - 60, cx + 60, cy + 60), fill=(255, 167, 0))
    buf = io.BytesIO()
    base.save(buf, "PNG")
    write("indium_splash.png", buf.getvalue())
    rgba = Image.open(io.BytesIO(buf.getvalue())).convert("RGBA").tobytes()
    write("indium_splash.sha256", (hashlib.sha256(rgba).hexdigest() + "\n").encode())


def jpeg_case(name, mode, size, **save):
    w, h = size
    img = Image.new("RGB", size)
    img.putdata([((x * 255) // max(1, w - 1), (y * 255) // max(1, h - 1), ((x + y) * 97) & 255)
                 for y in range(h) for x in range(w)])
    if mode == "L":
        img = img.convert("L")
    buf = io.BytesIO()
    img.save(buf, "JPEG", **save)
    data = buf.getvalue()
    write(name + ".jpg", data)
    write(name + ".rgb", Image.open(io.BytesIO(data)).convert("RGB").tobytes())


def jpeg_fixtures():
    jpeg_case("jpeg_444", "RGB", (37, 23), quality=90, subsampling=0)
    jpeg_case("jpeg_422", "RGB", (37, 23), quality=90, subsampling=1)
    jpeg_case("jpeg_420", "RGB", (37, 23), quality=75, subsampling=2)
    jpeg_case("jpeg_420_even", "RGB", (64, 48), quality=50, subsampling=2)
    jpeg_case("jpeg_grey", "L", (21, 13), quality=85)
    jpeg_case("jpeg_restart", "RGB", (40, 24), quality=80, subsampling=2, restart_marker_blocks=2)
    jpeg_case("jpeg_optimized", "RGB", (33, 17), quality=95, subsampling=0, optimize=True)
    jpeg_case("jpeg_tiny", "RGB", (1, 1), quality=90, subsampling=2)
    jpeg_case("jpeg_progressive", "RGB", (16, 16), quality=90, progressive=True)


# Scan scripts for jpegtran (T.81 G.1.1: components: Ss Se Ah Al).
SPECTRAL_SCANS = """
0,1,2: 0 0 0 0;
0: 1 5 0 0;
2: 1 63 0 0;
1: 1 63 0 0;
0: 6 63 0 0;
"""
APPROXIMATION_SCANS = """
0,1,2: 0 0 0 2;
0: 1 8 0 3;
0: 9 63 0 3;
1: 1 63 0 2;
2: 1 63 0 2;
0,1,2: 0 0 2 1;
0: 1 63 3 2;
0: 1 63 2 1;
1: 1 63 2 1;
2: 1 63 2 1;
0,1,2: 0 0 1 0;
1: 1 63 1 0;
2: 1 63 1 0;
0: 1 63 1 0;
"""
# Non-interleaved DC scans, used with restart intervals.
SEPARATE_DC_SCANS = """
0: 0 0 0 1;
1: 0 0 0 1;
2: 0 0 0 1;
0: 1 63 0 1;
1: 1 63 0 0;
2: 1 63 0 0;
0: 0 0 1 0;
1: 0 0 1 0;
2: 0 0 1 0;
0: 1 63 1 0;
"""
DC_ONLY_SCANS = """
0: 0 0 0 0;
"""


def run(args, data):
    return subprocess.run(args, input=data, stdout=subprocess.PIPE, check=True).stdout


def transcode(name, base, *args, scans=None):
    """`<name>.jpg`: baseline fixture `base` made progressive by jpegtran,
    with `scans` as its scan script. Its pixels are its twin's, `<base>.rgb`."""
    with open(os.path.join(OUT, base + ".jpg"), "rb") as f:
        data = f.read()
    flags = list(args)
    if scans is None:
        flags.append("-progressive")
    else:
        script = os.path.join(OUT, "..", name + ".scans")
        with open(script, "w") as f:
            f.write(scans)
        flags += ["-scans", script]
    try:
        out = run(["jpegtran", "-copy", "none", *flags], data)
    finally:
        if scans is not None:
            os.remove(script)
    write(name + ".jpg", out)


def cjpeg_case(name, size, *args, expected=True):
    """`<name>.jpg` written by cjpeg from the fixture gradient, with `args`,
    and when `expected`, `<name>.rgb` its decode."""
    w, h = size
    img = Image.new("RGB", size)
    img.putdata([((x * 255) // max(1, w - 1), (y * 255) // max(1, h - 1), ((x + y) * 97) & 255)
                 for y in range(h) for x in range(w)])
    ppm = io.BytesIO()
    img.save(ppm, "PPM")
    out = run(["cjpeg", *args], ppm.getvalue())
    write(name + ".jpg", out)
    if expected:
        write(name + ".rgb", Image.open(io.BytesIO(out)).convert("RGB").tobytes())


def progressive_fixtures():
    cjpeg_case("jpeg_prog_cjpeg_base", (45, 29), "-quality", "80", "-sample", "2x2")
    cjpeg_case("jpeg_prog_cjpeg", (45, 29), "-quality", "80", "-sample", "2x2", "-progressive",
               expected=False)
    transcode("jpeg_prog_420", "jpeg_420")
    transcode("jpeg_prog_spectral", "jpeg_444", scans=SPECTRAL_SCANS)
    transcode("jpeg_prog_approx", "jpeg_420_even", scans=APPROXIMATION_SCANS)
    transcode("jpeg_prog_restart", "jpeg_422", "-restart", "2B", scans=SEPARATE_DC_SCANS)
    transcode("jpeg_prog_grey", "jpeg_grey")
    transcode("jpeg_prog_dc_only", "jpeg_grey", scans=DC_ONLY_SCANS)


def main():
    os.makedirs(OUT, exist_ok=True)
    png_fixtures()
    bad_png_fixtures()
    indium_splash()
    jpeg_fixtures()
    progressive_fixtures()
    return 0


if __name__ == "__main__":
    sys.exit(main())
