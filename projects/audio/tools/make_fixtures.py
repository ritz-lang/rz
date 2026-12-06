#!/usr/bin/env python3
"""Regenerate projects/audio/test/fixtures.

Each WAV fixture is written here byte by byte from known sample values, so
the expected decode (`<name>.s16`, interleaved signed 16-bit little-endian
samples in the file's own channel count) follows from the RIFF/WAVE layout
and the conversion rules in lib/sample.ritz, not from another decoder:

  8-bit unsigned   (b - 128) * 256
  16-bit           as stored
  24-bit, 32-bit   v / 2^8, v / 2^16, rounded to nearest, ties to even
  float 32         f * 32768, rounded to nearest, ties to even
  every result clamped to -32768..32767; a float NaN is 0

Python's round() is ties-to-even, which is the rule. Malformed files
(`bad_*.wav`) have no `.s16`: the decoder must refuse them.

Run with plain python3 from anywhere: `python3 projects/audio/tools/make_fixtures.py`.
"""

import math
import os
import struct

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "test", "fixtures")

TAG_PCM = 1
TAG_FLOAT = 3
TAG_EXTENSIBLE = 0xFFFE
# The 14 bytes after the format tag in every KSDATAFORMAT_SUBTYPE GUID.
GUID_TAIL = bytes([0x00, 0x00, 0x00, 0x00, 0x10, 0x00, 0x80, 0x00, 0x00, 0xAA, 0x00, 0x38, 0x9B, 0x71])


def clamp16(v):
    return max(-32768, min(32767, v))


def u32(v):
    return struct.pack("<I", v)


def chunk(kind, data):
    pad = b"\x00" if len(data) % 2 == 1 else b""
    return kind + u32(len(data)) + data + pad


def riff(*chunks):
    body = b"WAVE" + b"".join(chunks)
    return b"RIFF" + u32(len(body)) + body


def fmt(tag, channels, rate, bits, extra=None):
    block = channels * bits // 8
    data = struct.pack("<HHIIHH", tag, channels, rate, rate * block, block, bits)
    if extra is not None:
        data += extra
    return chunk(b"fmt ", data)


def extensible(channels, rate, bits, valid_bits, sub_tag, guid_tail=GUID_TAIL):
    mask = 0x4 if channels == 1 else 0x3
    extra = struct.pack("<HHI", 22, valid_bits, mask) + struct.pack("<H", sub_tag) + guid_tail
    return fmt(TAG_EXTENSIBLE, channels, rate, bits, extra)


def s16_file(samples):
    return b"".join(struct.pack("<h", s) for s in samples)


# ---------------------------------------------------------------- samples

U8 = [0, 1, 127, 128, 129, 255, 64, 200]
S16 = [0, 1, -1, 32767, -32768, 1234, -4321, 7]
# 24-bit: ties (0x80 -> 0.5, 0x180 -> 1.5, -0x80 -> -0.5), and the top end,
# which rounds past 32767 and clamps.
S24 = [0, 0x80, 0x180, -0x80, -0x180, 0x7FFFFF, -0x800000, 0x123456, -0x123456, 0x7F7F80]
S32 = [0, 0x8000, 0x18000, -0x8000, 0x7FFFFFFF, -0x80000000, 0x12345678, -0x12345678]
F32 = [0.0, 0.5, -0.5, 1.0, -1.0, 1.5, -1.5, 0.25 / 32768.0, 1.5 / 32768.0, float("nan")]


def from_u8(b):
    return (b - 128) * 256


def from_scaled(v, shift):
    return clamp16(round(v / (1 << shift)))


def from_f32(f):
    if math.isnan(f):
        return 0
    stored = struct.unpack("<f", struct.pack("<f", f))[0]
    return clamp16(round(stored * 32768.0))


def pack_u8(vs):
    return bytes(vs)


def pack_s16(vs):
    return b"".join(struct.pack("<h", v) for v in vs)


def pack_s24(vs):
    return b"".join(struct.pack("<i", v)[:3] for v in vs)


def pack_s32(vs):
    return b"".join(struct.pack("<i", v) for v in vs)


def pack_f32(vs):
    return b"".join(struct.pack("<f", v) for v in vs)


LIST_INFO = chunk(b"LIST", b"INFO" + chunk(b"INAM", b"fixture\x00"))


def good_fixtures():
    """name -> (wav bytes, expected s16 samples)."""
    out = {}
    out["pcm8_mono"] = (riff(fmt(TAG_PCM, 1, 8000, 8), chunk(b"data", pack_u8(U8))), [from_u8(b) for b in U8])
    out["pcm16_mono"] = (riff(fmt(TAG_PCM, 1, 44100, 16), chunk(b"data", pack_s16(S16))), S16)
    out["pcm16_stereo"] = (riff(fmt(TAG_PCM, 2, 48000, 16), chunk(b"data", pack_s16(S16))), S16)
    out["pcm24_stereo"] = (
        riff(fmt(TAG_PCM, 2, 96000, 24), chunk(b"data", pack_s24(S24))),
        [from_scaled(v, 8) for v in S24],
    )
    out["pcm32_mono"] = (
        riff(fmt(TAG_PCM, 1, 22050, 32), chunk(b"data", pack_s32(S32))),
        [from_scaled(v, 16) for v in S32],
    )
    out["float32_stereo"] = (
        riff(fmt(TAG_FLOAT, 2, 44100, 32, struct.pack("<H", 0)), chunk(b"data", pack_f32(F32))),
        [from_f32(f) for f in F32],
    )
    out["ext_pcm24_stereo"] = (
        riff(extensible(2, 48000, 24, 24, TAG_PCM), chunk(b"data", pack_s24(S24))),
        [from_scaled(v, 8) for v in S24],
    )
    out["ext_float32_mono"] = (
        riff(extensible(1, 32000, 32, 32, TAG_FLOAT), chunk(b"data", pack_f32(F32))),
        [from_f32(f) for f in F32],
    )
    # 20 valid bits in a 24-bit container: decoded as the container says.
    out["ext_pcm20in24_mono"] = (
        riff(extensible(1, 44100, 24, 20, TAG_PCM), chunk(b"data", pack_s24(S24))),
        [from_scaled(v, 8) for v in S24],
    )
    # An odd-length unknown chunk and its pad byte before `fmt `, LIST
    # chunks before and after `data`.
    out["odd_chunks"] = (
        riff(chunk(b"junk", b"abc"), LIST_INFO, fmt(TAG_PCM, 1, 11025, 16), LIST_INFO, chunk(b"data", pack_s16(S16)), LIST_INFO),
        S16,
    )
    # An odd-length data chunk (7 mono 8-bit samples), its pad, then a LIST.
    out["odd_data"] = (
        riff(fmt(TAG_PCM, 1, 8000, 8), chunk(b"data", pack_u8(U8[:7])), LIST_INFO),
        [from_u8(b) for b in U8[:7]],
    )
    # `data` before `fmt `: the order is not fixed.
    out["data_first"] = (riff(chunk(b"data", pack_s16(S16)), fmt(TAG_PCM, 2, 44100, 16)), S16)
    # A data chunk whose length runs past the file (a stream that was cut
    # off): the whole frames that are there, the half frame dropped.
    cut = riff(fmt(TAG_PCM, 2, 44100, 16), chunk(b"data", pack_s16(S16)))
    cut = cut[: len(cut) - 6]
    out["cut_data"] = (cut, S16[:4])
    return out


def bad_fixtures():
    pcm = chunk(b"data", pack_s16(S16))
    out = {}
    out["bad_not_riff"] = b"RIFX" + riff(fmt(TAG_PCM, 1, 8000, 16), pcm)[4:]
    out["bad_not_wave"] = b"RIFF" + u32(4) + b"AVI "
    out["bad_short"] = b"RIFF\x04\x00"
    out["bad_no_fmt"] = riff(pcm)
    out["bad_no_data"] = riff(fmt(TAG_PCM, 1, 8000, 16))
    out["bad_fmt_short"] = riff(chunk(b"fmt ", b"\x01\x00\x01\x00"), pcm)
    out["bad_tag"] = riff(fmt(2, 1, 8000, 16), pcm)
    out["bad_bits"] = riff(fmt(TAG_PCM, 1, 8000, 12), pcm)
    out["bad_float_bits"] = riff(fmt(TAG_FLOAT, 1, 8000, 16), pcm)
    out["bad_channels"] = riff(fmt(TAG_PCM, 3, 8000, 16), pcm)
    out["bad_zero_channels"] = riff(fmt(TAG_PCM, 0, 8000, 16), pcm)
    out["bad_rate"] = riff(fmt(TAG_PCM, 1, 0, 16), pcm)
    out["bad_rate_low"] = riff(fmt(TAG_PCM, 1, 999, 16), pcm)
    out["bad_rate_high"] = riff(fmt(TAG_PCM, 1, 768001, 16), pcm)
    data = struct.pack("<HHIIHH", TAG_PCM, 2, 8000, 8000 * 4, 3, 16)
    out["bad_block_align"] = riff(chunk(b"fmt ", data), pcm)
    out["bad_ext_guid"] = riff(extensible(1, 8000, 16, 16, TAG_PCM, GUID_TAIL[:-1] + b"\x00"), pcm)
    out["bad_ext_valid_bits"] = riff(extensible(1, 8000, 16, 24, TAG_PCM), pcm)
    # A chunk length that runs past the file before `data` was found.
    # `data` first and cut off: the `fmt ` that should follow is missing.
    out["bad_cut_data_first"] = riff(chunk(b"data", pack_s16(S16)))[:-4]
    out["bad_chunk_len"] = riff(fmt(TAG_PCM, 1, 8000, 16), b"LIST" + u32(0xFFFFFF00) + b"INFO")
    return out


def main():
    os.makedirs(OUT, exist_ok=True)
    for name, (wav, samples) in good_fixtures().items():
        with open(os.path.join(OUT, name + ".wav"), "wb") as f:
            f.write(wav)
        with open(os.path.join(OUT, name + ".s16"), "wb") as f:
            f.write(s16_file(samples))
    for name, wav in bad_fixtures().items():
        with open(os.path.join(OUT, name + ".wav"), "wb") as f:
            f.write(wav)


if __name__ == "__main__":
    main()
