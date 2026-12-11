#!/usr/bin/env python3
"""Regenerate projects/imaging/test/fixtures/vp8.

The fixtures are VP8 test vectors (RFC 6386 section 20.2,
https://github.com/webmproject/vp8-test-vectors) in their IVF files, each
with `<name>.crc`: the CRC-32 (zlib's) of every shown frame's I420 picture,
4 bytes little-endian a frame, from ffmpeg's bit-exact VP8 decoder. The
script first checks that ffmpeg's decode matches the MD5 of every frame in
the vector's own `.md5` file, so the expected values are the vectors', not
ffmpeg's. `-noautoscale` keeps each frame at its own size: some vectors
change size at a key frame.

`<name>.rgba.crc` is the CRC-32 of the RGBA8 of the first picture of
RGBA_VECTOR, converted here from its I420 by BT.601 studio range in the
integer form the decoder uses, each chroma sample covering 2x2 pixels.

Usage, from projects/imaging:
    git clone https://github.com/webmproject/vp8-test-vectors /tmp/vp8tv
    tools/make_vp8_fixtures.py /tmp/vp8tv /path/to/ffmpeg
"""

import os
import shutil
import struct
import subprocess
import sys
import zlib

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "test", "fixtures", "vp8")

# Small vectors that between them reach every decoding path: key and inter
# frames, B_PRED, split motion vectors, golden and altref references and
# their sign bias, probabilities kept for one frame only, segmentation,
# sharpness, both loop filters, several token partitions, a size change, odd
# sizes, and versions 1 to 3 (bilinear and full-sample motion).
VECTORS = [
    "vp80-00-comprehensive-001",
    "vp80-00-comprehensive-003",
    "vp80-00-comprehensive-004",
    "vp80-00-comprehensive-005",
    "vp80-00-comprehensive-007",
    "vp80-00-comprehensive-016",
    "vp80-00-comprehensive-017",
    "vp80-01-intra-1416",
    "vp80-02-inter-1424",
    "vp80-03-segmentation-03",
    "vp80-03-segmentation-1436",
    "vp80-04-partitions-1404",
    "vp80-05-sharpness-1439",
    "vp80-05-sharpness-1443",
]

RGBA_VECTOR = "vp80-01-intra-1416"


def clamp(v):
    return 0 if v < 0 else 255 if v > 255 else v


def rgba_of(i420, width, height):
    """`i420`'s first picture as RGBA8, as the decoder converts it."""
    cw = (width + 1) // 2
    ch = (height + 1) // 2
    u_at = width * height
    v_at = u_at + cw * ch
    out = bytearray()
    for y in range(height):
        for x in range(width):
            luma = 298 * (i420[y * width + x] - 16) + 128
            cb = i420[u_at + (y // 2) * cw + x // 2] - 128
            cr = i420[v_at + (y // 2) * cw + x // 2] - 128
            out += bytes([clamp((luma + 409 * cr) >> 8), clamp((luma - 100 * cb - 208 * cr) >> 8),
                          clamp((luma + 516 * cb) >> 8), 255])
    return bytes(out)


def frame_hashes(ffmpeg, path, hash_name):
    """ffmpeg's `hash_name` of every frame it decodes from `path`, as text."""
    out = subprocess.run(
        [ffmpeg, "-v", "error", "-i", path, "-noautoscale", "-pix_fmt", "yuv420p",
         "-f", "framehash", "-hash", hash_name, "-"],
        check=True, capture_output=True, text=True).stdout
    return [line.split(",")[-1].strip() for line in out.splitlines() if not line.startswith("#")]


def main():
    vectors, ffmpeg = sys.argv[1], sys.argv[2]
    os.makedirs(OUT, exist_ok=True)
    for name in VECTORS:
        ivf = os.path.join(vectors, name + ".ivf")
        with open(ivf + ".md5") as f:
            want = [line.split()[0] for line in f if line.strip()]
        if frame_hashes(ffmpeg, ivf, "md5") != want:
            sys.exit(f"{name}: ffmpeg does not match the vector's md5")
        crcs = frame_hashes(ffmpeg, ivf, "crc32")
        shutil.copy(ivf, os.path.join(OUT, name + ".ivf"))
        with open(os.path.join(OUT, name + ".crc"), "wb") as f:
            for crc in crcs:
                f.write(struct.pack("<I", int(crc, 16)))
        if name == RGBA_VECTOR:
            i420 = subprocess.run(
                [ffmpeg, "-v", "error", "-i", ivf, "-frames:v", "1",
                 "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"],
                check=True, capture_output=True).stdout
            with open(ivf, "rb") as f:
                width, height = struct.unpack_from("<HH", f.read(32), 12)
            with open(os.path.join(OUT, name + ".rgba.crc"), "wb") as f:
                f.write(struct.pack("<I", zlib.crc32(rgba_of(i420, width, height)) & 0xFFFFFFFF))
        print(name, len(crcs), "frames")


if __name__ == "__main__":
    main()
