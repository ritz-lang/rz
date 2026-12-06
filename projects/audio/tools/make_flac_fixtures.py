#!/usr/bin/env python3
"""Regenerate the FLAC fixtures in projects/audio/test/fixtures (`flac_*`).

Every decodable fixture is a pair: `<name>.flac` and `<name>.wav`, the same
samples stored as PCM. The test decodes both and requires the same s16
samples, and the FLAC decoder's MD5 check holds it to the samples at full
width. A WAV stores a 12- or 20-bit sample left-justified in 16 or 24 bits,
which narrows to the same s16 as the FLAC sample does.

Two encoders write the FLAC side:

  reference  libFLAC itself (libFLAC.so.14, through ctypes) at compression
             levels 0, 5 and 8, mono and stereo, 8, 16 and 24 bits: what
             real files look like.
  crafted    a small encoder here, written from RFC 9639, that puts each
             feature in a frame of its own where libFLAC would only choose
             it by chance: CONSTANT, VERBATIM, FIXED orders 0-4, LPC with a
             qlp shift, wasted bits, both Rice parameter widths, escaped
             partitions, every stereo decorrelation, the uncommon header
             codes and a variable block size. `flac_bad_*.flac` are crafted
             streams with valid CRCs that break one rule each; the decoder
             must refuse them.

Needs libFLAC (the `libflac14` package) only to regenerate; the fixtures are
checked in. Run with plain python3 from anywhere:
`python3 projects/audio/tools/make_flac_fixtures.py`.
"""

import ctypes
import hashlib
import math
import os
import random
import struct

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "test", "fixtures")


# --- WAV ----------------------------------------------------------------


def write_wav(path, rate, channels, bits, frames):
    """`frames` (a list of per-frame sample tuples, `bits` wide) as PCM.

    12 and 20 bits are stored left-justified in 16 and 24; 8 bits as
    unsigned, as WAV defines it.
    """
    container = 8 if bits <= 8 else 16 if bits <= 16 else 24
    shift = container - bits
    data = bytearray()
    for frame in frames:
        for v in frame:
            v <<= shift
            if container == 8:
                data.append(v + 128)
            elif container == 16:
                data += struct.pack("<h", v)
            else:
                data += struct.pack("<i", v)[:3]
    block = channels * container // 8
    fmt = struct.pack("<HHIIHH", 1, channels, rate, rate * block, block, container)
    body = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt
    body += b"data" + struct.pack("<I", len(data)) + bytes(data)
    if len(data) % 2 == 1:
        body += b"\x00"
    with open(path, "wb") as f:
        f.write(b"RIFF" + struct.pack("<I", len(body)) + body)


def md5_of(frames, bits):
    """The STREAMINFO MD5: each sample little-endian in whole bytes."""
    width = (bits + 7) // 8
    h = hashlib.md5()
    for frame in frames:
        for v in frame:
            h.update((v & ((1 << (8 * width)) - 1)).to_bytes(width, "little"))
    return h.digest()


# --- Signals ------------------------------------------------------------


def music(n, channels, bits, seed):
    """Two tones with noise, a quiet passage and silence: content on which
    the reference encoder picks LPC, FIXED and its stereo modes."""
    rng = random.Random(seed)
    peak = (1 << (bits - 1)) - 1
    out = []
    for i in range(n):
        t = i / 44100.0
        a = 0.45 * math.sin(2 * math.pi * 440 * t) + 0.2 * math.sin(2 * math.pi * 1250 * t)
        b = 0.3 * math.sin(2 * math.pi * 660 * t + 0.5)
        noise = rng.uniform(-0.02, 0.02)
        if n // 3 <= i < n // 3 + n // 10:
            a, b, noise = 0.0, 0.0, 0.0
        left = round((a + noise) * peak)
        right = round((0.8 * a + b + rng.uniform(-0.02, 0.02)) * peak * 0.9)
        frame = (left,) if channels == 1 else (left, right)
        out.append(tuple(max(-peak - 1, min(peak, v)) for v in frame))
    return out


# --- The reference encoder ----------------------------------------------


METADATA_SEEKTABLE = 3
METADATA_PADDING = 1


def libflac_encode(path, frames, rate, channels, bits, level, seek_every=0, blocksize=0):
    lib = ctypes.CDLL("libFLAC.so.14")
    lib.FLAC__stream_encoder_new.restype = ctypes.c_void_p
    lib.FLAC__metadata_object_new.restype = ctypes.c_void_p
    enc = ctypes.c_void_p(lib.FLAC__stream_encoder_new())
    lib.FLAC__stream_encoder_set_channels(enc, channels)
    lib.FLAC__stream_encoder_set_bits_per_sample(enc, bits)
    lib.FLAC__stream_encoder_set_sample_rate(enc, rate)
    lib.FLAC__stream_encoder_set_compression_level(enc, level)
    if blocksize:
        lib.FLAC__stream_encoder_set_blocksize(enc, blocksize)
    lib.FLAC__stream_encoder_set_total_samples_estimate(enc, ctypes.c_uint64(len(frames)))
    blocks = []
    if seek_every:
        table = ctypes.c_void_p(lib.FLAC__metadata_object_new(METADATA_SEEKTABLE))
        lib.FLAC__metadata_object_seektable_template_append_spaced_points_by_samples(
            table, ctypes.c_uint32(seek_every), ctypes.c_uint64(len(frames)))
        lib.FLAC__metadata_object_seektable_template_sort(table, 1)
        blocks.append(table)
    padding = ctypes.c_void_p(lib.FLAC__metadata_object_new(METADATA_PADDING))
    blocks.append(padding)
    arr = (ctypes.c_void_p * len(blocks))(*blocks)
    lib.FLAC__stream_encoder_set_metadata(enc, arr, len(blocks))
    status = lib.FLAC__stream_encoder_init_file(enc, path.encode(), None, None)
    assert status == 0, f"libFLAC init failed: {status}"
    flat = [v for frame in frames for v in frame]
    buf = (ctypes.c_int32 * len(flat))(*flat)
    assert lib.FLAC__stream_encoder_process_interleaved(enc, buf, len(frames)) == 1
    assert lib.FLAC__stream_encoder_finish(enc) == 1
    lib.FLAC__stream_encoder_delete(enc)


# --- The crafted encoder ------------------------------------------------


class Bits:
    def __init__(self):
        self.value = 0
        self.count = 0

    def put(self, n, v):
        """`v` in `n` bits, most significant first; a negative `v` as two's
        complement."""
        if n == 0:
            return
        self.value = (self.value << n) | (v & ((1 << n) - 1))
        self.count += n

    def unary(self, zeros):
        self.put(zeros, 0)
        self.put(1, 1)

    def align(self):
        self.put((8 - self.count % 8) % 8, 0)

    def bytes(self):
        assert self.count % 8 == 0
        return self.value.to_bytes(self.count // 8, "big")


def crc8(data):
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


def crc16(data):
    crc = 0
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x8005) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def coded_number(n):
    """The UTF-8-like coding of a frame or sample number."""
    if n < 0x80:
        return bytes([n])
    for length in range(2, 8):
        payload = 6 * (length - 1) + (7 - length if length < 7 else 0)
        if n < (1 << payload):
            out = []
            for _ in range(length - 1):
                out.append(0x80 | (n & 0x3F))
                n >>= 6
            lead = (0xFF << (8 - length)) & 0xFF
            return bytes([lead | n] + out[::-1])
    raise ValueError(n)


def streaminfo(min_block, max_block, rate, channels, bits, total, md5, last=True):
    b = Bits()
    b.put(16, min_block)
    b.put(16, max_block)
    b.put(24, 0)
    b.put(24, 0)
    b.put(20, rate)
    b.put(3, channels - 1)
    b.put(5, bits - 1)
    b.put(36, total)
    body = b.bytes() + md5
    return bytes([(0x80 if last else 0) | 0]) + len(body).to_bytes(3, "big") + body


BLOCK_CODES = {192: 1, 576: 2, 1152: 3, 2304: 4, 4608: 5,
               256: 8, 512: 9, 1024: 10, 2048: 11, 4096: 12, 8192: 13, 16384: 14, 32768: 15}
RATE_CODES = {88200: 1, 176400: 2, 192000: 3, 8000: 4, 16000: 5, 22050: 6, 24000: 7,
              32000: 8, 44100: 9, 48000: 10, 96000: 11}
BITS_CODES = {8: 1, 12: 2, 16: 4, 20: 5, 24: 6, 32: 7}

INDEPENDENT, LEFT_SIDE, SIDE_RIGHT, MID_SIDE = "independent", "left_side", "side_right", "mid_side"
ASSIGN_CODES = {LEFT_SIDE: 8, SIDE_RIGHT: 9, MID_SIDE: 10}


def zigzag(v):
    return v << 1 if v >= 0 else (-v << 1) - 1


def signed_bits(values):
    """The fewest bits that hold every value as two's complement."""
    n = 0
    for v in values:
        while not (-(1 << (n - 1)) <= v < (1 << (n - 1)) if n else v == 0):
            n += 1
    return n


def put_residual(b, residual, block, order, part_order=0, wide=False, escape=()):
    """Partitioned Rice coding; partitions listed in `escape` store raw. A
    partition order that leaves the first partition short of the warm-up
    is written and nothing after it, as the decoder must stop there."""
    b.put(2, 1 if wide else 0)
    b.put(4, part_order)
    param_bits, escape_code = (5, 31) if wide else (4, 15)
    per = block >> part_order
    at = 0
    if per < order:
        return
    for p in range(1 << part_order):
        n = per - order if p == 0 else per
        part = residual[at:at + n]
        at += n
        if p in escape:
            b.put(param_bits, escape_code)
            raw = signed_bits(part)
            b.put(5, raw)
            for v in part:
                b.put(raw, v)
            continue
        best = min(range(escape_code), key=lambda k: sum((zigzag(v) >> k) + 1 + k for v in part))
        b.put(param_bits, best)
        for v in part:
            u = zigzag(v)
            b.unary(u >> best)
            b.put(best, u)
    assert at == len(residual)


FIXED_COEFFS = [[], [1], [2, -1], [3, -3, 1], [4, -6, 4, -1]]


def subframe(b, samples, bits, kind, wasted=0, **opt):
    """One subframe of `kind`: constant, verbatim, fixed or lpc."""
    assert all(v % (1 << wasted) == 0 for v in samples)
    s = [v >> wasted for v in samples]
    width = bits - wasted
    b.put(1, 0)
    if kind == "constant":
        b.put(6, 0)
    elif kind == "verbatim":
        b.put(6, 1)
    elif kind == "fixed":
        b.put(6, 8 | opt["order"])
    else:
        b.put(6, 32 | (len(opt["coeffs"]) - 1))
    if wasted:
        b.put(1, 1)
        b.unary(wasted - 1)
    else:
        b.put(1, 0)
    if kind == "constant":
        assert len(set(s)) == 1
        b.put(width, s[0])
        return
    if kind == "verbatim":
        for v in s:
            b.put(width, v)
        return
    if kind == "fixed":
        coeffs, shift, precision = FIXED_COEFFS[opt["order"]], 0, None
    else:
        coeffs, shift, precision = opt["coeffs"], opt["shift"], opt["precision"]
    order = len(coeffs)
    for v in s[:order]:
        b.put(width, v)
    if kind == "lpc":
        b.put(4, precision - 1)
        b.put(5, shift)
        for c in coeffs:
            b.put(precision, c)
    residual = []
    for i in range(order, len(s)):
        pred = sum(c * s[i - 1 - j] for j, c in enumerate(coeffs)) >> shift
        residual.append(s[i] - pred)
    put_residual(b, residual, len(s), order, opt.get("part_order", 0),
                 opt.get("wide", False), opt.get("escape", ()))


def frame(number, channels, bits, rate, subframes, assign=INDEPENDENT, variable=False,
          block_code=None, rate_code=None, bits_code=None):
    """A frame from per-channel `(samples, kind, opts)`; the samples are the
    channels as coded (a side channel already one bit wider)."""
    block = len(subframes[0][0])
    b = Bits()
    b.put(15, 0x7FFC)
    b.put(1, 1 if variable else 0)
    if block_code is None:
        block_code = BLOCK_CODES.get(block, 6 if block <= 256 else 7)
    b.put(4, block_code)
    if rate_code is None:
        rate_code = RATE_CODES.get(rate, 0)
    b.put(4, rate_code)
    b.put(4, ASSIGN_CODES[assign] if assign != INDEPENDENT else channels - 1)
    b.put(3, BITS_CODES[bits] if bits_code is None else bits_code)
    b.put(1, 0)
    head = b.bytes() + coded_number(number)
    if block_code == 6:
        head += bytes([block - 1])
    elif block_code == 7:
        head += (block - 1).to_bytes(2, "big")
    if rate_code == 12:
        head += bytes([rate // 1000])
    elif rate_code == 13:
        head += rate.to_bytes(2, "big")
    elif rate_code == 14:
        head += (rate // 10).to_bytes(2, "big")
    head += bytes([crc8(head)])
    body = Bits()
    for ch, (samples, kind, opts) in enumerate(subframes):
        side = (assign == LEFT_SIDE and ch == 1) or (assign == SIDE_RIGHT and ch == 0) \
            or (assign == MID_SIDE and ch == 1)
        subframe(body, samples, bits + (1 if side else 0), kind, **opts)
    body.align()
    data = head + body.bytes()
    return data + crc16(data).to_bytes(2, "big")


def decorrelate(frames, assign):
    """The two coded channels of stereo `frames` under `assign`."""
    left = [f[0] for f in frames]
    right = [f[1] for f in frames]
    side = [l - r for l, r in zip(left, right)]
    if assign == LEFT_SIDE:
        return left, side
    if assign == SIDE_RIGHT:
        return side, right
    if assign == MID_SIDE:
        return [(l + r) >> 1 for l, r in zip(left, right)], side
    return left, right


def crafted(rate, channels, bits, blocks):
    """A fixed-block-size stream of crafted frames. `blocks` lists, per
    frame, its samples, `(kind, opts)` per channel and frame keywords."""
    frames = []
    data = b""
    for number, (samples, kinds, extra) in enumerate(blocks):
        assign = extra.get("assign", INDEPENDENT)
        coded = decorrelate(samples, assign) if channels == 2 else ([f[0] for f in samples],)
        subs = [(coded[ch], kinds[ch][0], kinds[ch][1]) for ch in range(channels)]
        data += frame(number, channels, bits, rate, subs, **extra)
        frames += samples
    block = len(blocks[0][0])
    info = streaminfo(block, block, rate, channels, bits, len(frames), md5_of(frames, bits))
    return frames, b"fLaC" + info + data


def tone(n, bits, freq, phase=0.0, scale=0.7, step=1):
    peak = (1 << (bits - 1)) - 1
    return [step * round(scale * peak / step * math.sin(2 * math.pi * freq * i / n + phase)) for i in range(n)]


def mono(values):
    return [(v,) for v in values]


def stereo(a, b):
    return list(zip(a, b))


def write_pair(name, rate, channels, bits, frames, flac_bytes):
    CRAFTED[name] = frames
    with open(os.path.join(OUT, name + ".flac"), "wb") as f:
        f.write(flac_bytes)
    write_wav(os.path.join(OUT, name + ".wav"), rate, channels, bits, frames)


def write_bad(name, flac_bytes):
    with open(os.path.join(OUT, name + ".flac"), "wb") as f:
        f.write(flac_bytes)


def crafted_mono():
    """12-bit mono at 32 kHz, block 256: every subframe kind and residual
    form, one frame each."""
    bits, n = 12, 256
    rng = random.Random(12)
    noise = [rng.randrange(-2048, 2048) for _ in range(n)]
    blocks = [
        (mono([-700] * n), [("constant", {})], {}),
        (mono(noise), [("verbatim", {})], {}),
    ]
    for order in range(5):
        blocks.append((mono(tone(n, bits, 3 + order)), [("fixed", {"order": order})], {}))
    blocks += [
        (mono(tone(n, bits, 5, 0.3)), [("lpc", {"coeffs": [7, -3], "shift": 2, "precision": 5})], {}),
        (mono(tone(n, bits, 2, 1.0, step=8)), [("fixed", {"order": 2, "wasted": 3})], {}),
        (mono(tone(n, bits, 4)), [("fixed", {"order": 1, "part_order": 3, "wide": True})], {}),
        (mono(tone(n, bits, 6)), [("fixed", {"order": 3, "part_order": 2, "escape": (0, 2)})], {}),
        (mono([0] * 128 + tone(128, bits, 2)), [("fixed", {"order": 0, "part_order": 1, "escape": (0,)})], {}),
        (mono(tone(n, bits, 3, 2.0)), [("lpc", {"coeffs": [29, -13], "shift": 4, "precision": 6,
                                                  "part_order": 4})], {}),
    ]
    frames, data = crafted(32000, 1, bits, blocks)
    write_pair("flac_craft_mono12", 32000, 1, bits, frames, data)


def crafted_stereo():
    """20-bit stereo, block 192: each channel assignment, with the header's
    explicit rate codes and 8- and 16-bit block size fields."""
    bits, n = 20, 192
    left, right = tone(n, bits, 3), tone(n, bits, 3, 0.4, 0.6)
    lpc = ("lpc", {"coeffs": [55, -26], "shift": 5, "precision": 8})
    fixed = ("fixed", {"order": 2})
    blocks = [
        (stereo(left, right), [lpc, fixed], {}),
        (stereo(left, right), [fixed, lpc], {"assign": LEFT_SIDE, "rate_code": 12}),
        (stereo(left, right), [lpc, ("fixed", {"order": 3})], {"assign": SIDE_RIGHT, "rate_code": 13}),
        (stereo(left, [v + 1 for v in right]), [fixed, ("fixed", {"order": 1})],
         {"assign": MID_SIDE, "rate_code": 14}),
        (stereo(left, [-v for v in left]), [fixed, ("verbatim", {})], {"assign": MID_SIDE, "block_code": 6}),
        (stereo([5] * n, [5] * n), [("constant", {}), ("constant", {})], {"assign": LEFT_SIDE, "block_code": 7}),
    ]
    frames, data = crafted(48000, 2, bits, blocks)
    write_pair("flac_craft_stereo20", 48000, 2, bits, frames, data)


def crafted_variable():
    """16-bit mono with a variable block size: each header codes its first
    sample, and a frame takes the sample size from STREAMINFO."""
    bits = 16
    sizes = [100, 300, 4096, 17]
    blocks = []
    for i, n in enumerate(sizes):
        blocks.append((mono(tone(n, bits, 2 + i)), [("fixed", {"order": 2})], {"bits_code": 0 if i == 1 else None}))
    frames, at, data = [], 0, b""
    for samples, kinds, extra in blocks:
        subs = [([f[0] for f in samples], kinds[0][0], kinds[0][1])]
        code = extra["bits_code"]
        data += frame(at, 1, bits, 22050, subs, variable=True, bits_code=code)
        at += len(samples)
        frames += samples
    info = streaminfo(min(sizes), max(sizes), 22050, 1, bits, len(frames), md5_of(frames, bits))
    write_pair("flac_craft_variable16", 22050, 1, bits, frames, b"fLaC" + info + data)
    # The same stream as an encoder that did not know its length writes it.
    unsized = streaminfo(min(sizes), max(sizes), 22050, 1, bits, 0, md5_of(frames, bits))
    write_pair("flac_craft_unsized16", 22050, 1, bits, frames, b"fLaC" + unsized + data)


def bad_streams():
    """Streams with valid CRCs that each break one rule."""
    bits, n = 16, 256
    good = [(tone(n, bits, 2), "fixed", {"order": 2})]
    info = streaminfo(n, n, 44100, 1, bits, n, bytes(16))

    def one(frame_bytes, stream_info=info):
        return b"fLaC" + stream_info + frame_bytes

    write_bad("flac_bad_magic", b"fLaX" + info + frame(0, 1, bits, 44100, good))
    write_bad("flac_bad_no_streaminfo", b"fLaC" + bytes([0x81, 0, 0, 4]) + bytes(4))
    write_bad("flac_bad_bits", one(b"", streaminfo(n, n, 44100, 1, 32, n, bytes(16))))
    write_bad("flac_bad_channels", one(b"", streaminfo(n, n, 44100, 3, bits, n, bytes(16))))
    write_bad("flac_bad_rate", one(b"", streaminfo(n, n, 0, 1, bits, n, bytes(16))))
    write_bad("flac_bad_max_block", one(b"", streaminfo(0, 0, 44100, 1, bits, n, bytes(16))))
    # A frame of 512 samples where STREAMINFO allows at most 256, in a
    # stream long enough to hold them.
    big = [(tone(512, bits, 2), "fixed", {"order": 2})]
    long_info = streaminfo(n, n, 44100, 1, bits, 2 * n, bytes(16))
    write_bad("flac_bad_block_size", one(frame(0, 1, bits, 44100, big), long_info))
    # 256 samples in 2^3 partitions of 32, less an order-2 warm-up: legal.
    # 2^8 partitions of 1 leave the first partition -1 samples.
    tight = [(tone(n, bits, 2), "fixed", {"order": 2, "part_order": 8})]
    write_bad("flac_bad_partition_order", one(frame(0, 1, bits, 44100, tight)))
    lpc_bad = [(tone(n, bits, 2), "lpc", {"coeffs": [1], "shift": 0, "precision": 16})]
    write_bad("flac_bad_lpc_precision", one(frame(0, 1, bits, 44100, lpc_bad)))
    neg = [(tone(n, bits, 2), "lpc", {"coeffs": [1], "shift": -1 & 0x1F, "precision": 4})]
    write_bad("flac_bad_lpc_shift", one(frame(0, 1, bits, 44100, neg)))
    write_bad("flac_bad_fixed_order", one(frame_type_patch(good, bits, 8 | 5)))
    write_bad("flac_bad_assignment", one(frame_assign_patch(good, bits, 11)))
    write_bad("flac_bad_mono_mid_side", one(frame_assign_patch(good, bits, 10)))
    write_bad("flac_bad_frame_number", one(frame(1, 1, bits, 44100, good)))
    # A wrong CRC-8 under a CRC-16 that matches it: only the header check
    # can catch it.
    write_bad("flac_bad_header_crc", one(patch_frame(good, bits, patch_body=flip_header_crc)))
    # A sample that leaves the 16-bit range through a residual.
    loud = [([32767] * n, "fixed", {"order": 1})]
    write_bad("flac_bad_sample_range", one(frame_residual_overflow(loud, bits)))


def patch_frame(frames_args, bits, patch_head=None, patch_body=None):
    """A 256-sample frame 0 at 44.1 kHz, patched, with both CRCs redone."""
    data = bytearray(frame(0, 1, bits, 44100, frames_args))
    head_len = 6  # sync and codes (4), frame number 0 (1), CRC-8 (1)
    if patch_head:
        patch_head(data)
        data[head_len - 1] = crc8(bytes(data[:head_len - 1]))
    if patch_body:
        patch_body(data, head_len)
    body = bytes(data[:-2])
    return body + crc16(body).to_bytes(2, "big")


def flip_header_crc(data, head_len):
    data[head_len - 1] ^= 0x01


def frame_type_patch(args, bits, type_code):
    """The frame with its first subframe's type bits replaced."""
    def body(data, at):
        data[at] = (data[at] & 0x81) | (type_code << 1)
    return patch_frame(args, bits, patch_body=body)


def frame_assign_patch(args, bits, assign_code):
    def head(data):
        data[3] = (data[3] & 0x0F) | (assign_code << 4)
    return patch_frame(args, bits, patch_head=head)


def frame_residual_overflow(args, bits):
    """A FIXED order-1 frame whose residual adds 1 to 32767 at every step."""
    n = len(args[0][0])
    b = Bits()
    b.put(1, 0)
    b.put(6, 8 | 1)
    b.put(1, 0)
    b.put(bits, 32767)
    put_residual(b, [1] * (n - 1), n, 1)
    b.align()
    head = bytearray(frame(0, 1, bits, 44100, args)[:6])
    data = bytes(head) + b.bytes()
    return data + crc16(data).to_bytes(2, "big")


def reference():
    """libFLAC streams: levels 0, 5 and 8 at mono, stereo, 8, 16, 24 bits."""
    cases = [
        ("flac_l0_mono16", 44100, 1, 16, 0, 0),
        ("flac_l5_stereo16", 44100, 2, 16, 5, 1000),
        ("flac_l8_stereo16", 48000, 2, 16, 8, 0),
        ("flac_l5_mono24", 96000, 1, 24, 5, 0),
        ("flac_l8_stereo24", 96000, 2, 24, 8, 2000),
        ("flac_l0_stereo24", 48000, 2, 24, 0, 0),
        ("flac_l5_stereo8", 22050, 2, 8, 5, 0),
    ]
    for i, (name, rate, channels, bits, level, seek_every) in enumerate(cases):
        frames = music(6000, channels, bits, seed=i)
        libflac_encode(os.path.join(OUT, name + ".flac"), frames, rate, channels, bits, level,
                       seek_every, blocksize=1024 if seek_every else 0)
        write_wav(os.path.join(OUT, name + ".wav"), rate, channels, bits, frames)


WRITE = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
                         ctypes.POINTER(ctypes.POINTER(ctypes.c_int32)), ctypes.c_void_p)
NOTE = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
ERROR = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p)


def libflac_decode(path):
    """The samples libFLAC decodes from `path` with its MD5 check on, and
    whether it saw no error; checks that the crafted encoder is FLAC."""
    lib = ctypes.CDLL("libFLAC.so.14")
    lib.FLAC__stream_decoder_new.restype = ctypes.c_void_p
    dec = ctypes.c_void_p(lib.FLAC__stream_decoder_new())
    lib.FLAC__stream_decoder_set_md5_checking(dec, 1)
    out, errors = [], []

    def on_frame(_dec, frame, buffers, _data):
        # FLAC__Frame starts with its header: blocksize, rate, channels.
        block, _rate, channels = struct.unpack_from("<III", ctypes.string_at(frame, 12))
        for i in range(block):
            out.append(tuple(buffers[ch][i] for ch in range(channels)))
        return 0

    callbacks = (WRITE(on_frame), NOTE(lambda *a: None), ERROR(lambda _d, status, _c: errors.append(status)))
    assert lib.FLAC__stream_decoder_init_file(dec, path.encode(), *callbacks, None) == 0
    finished = lib.FLAC__stream_decoder_process_until_end_of_stream(dec) == 1
    md5_ok = lib.FLAC__stream_decoder_finish(dec) == 1
    lib.FLAC__stream_decoder_delete(dec)
    return out, finished and md5_ok and not errors


def check_crafted():
    for name in CRAFTED:
        samples, ok = libflac_decode(os.path.join(OUT, name + ".flac"))
        assert ok, f"libFLAC refuses {name}"
        assert samples == CRAFTED[name], f"libFLAC decodes {name} differently"


CRAFTED = {}


def main():
    os.makedirs(OUT, exist_ok=True)
    reference()
    crafted_mono()
    crafted_stereo()
    crafted_variable()
    check_crafted()
    bad_streams()


if __name__ == "__main__":
    main()
