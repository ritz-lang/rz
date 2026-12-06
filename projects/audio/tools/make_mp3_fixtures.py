#!/usr/bin/env python3
"""Regenerate the MP3 fixtures in projects/audio/test/fixtures.

Each `l3_<name>.mp3` is encoded here by LAME from a known signal, and its
expected decode `l3_<name>.s16` (interleaved signed 16-bit little-endian, in
the stream's own rate and channels) is what FFmpeg's floating-point Layer III
decoder makes of it: each sample times 32768, rounded to nearest with ties
to even and clamped, the rule lib/sample.ritz narrows with. The decoder
under test must come within one step of it (ISO 11172-4's compliance bound
is looser).

The expected samples are trimmed the way FFmpeg trims a stream with a LAME
(or Lavf) tag: the encoder delay plus 529 decoder samples off the front, the
padding less 529 off the end, and the tag's own frame dropped. A stream
whose last frames are missing keeps its end. The script checks its trimming
against FFmpeg's own demuxer before it writes anything.

`l3_x_*` are not from LAME: tools/craft_mp3.py writes them field by field
to reach what LAME never uses (intensity stereo, mixed blocks, dual
channel), and they are decoded the same way.

It needs PyAV (FFmpeg with libmp3lame) and NumPy, which plain python3 lacks,
and the Huffman tables' source (see make_mp3_tables.py):

    python3 -m venv /tmp/mp3ref
    /tmp/mp3ref/bin/pip install av numpy
    /tmp/mp3ref/bin/python -I projects/audio/tools/make_mp3_fixtures.py /tmp/pdmp3/pdmp3.c
"""

import io
import os
import struct
import sys

import av
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import craft_mp3  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "test", "fixtures")

DECODER_DELAY = 529
SECONDS = 0.25

BITRATES = {
    1: [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320],
    2: [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160],
}
RATES = {
    1: [44100, 48000, 32000],
    2: [22050, 24000, 16000],
    25: [11025, 12000, 8000],
}


class Header:
    """The fields of a Layer III frame header at `at`, or None."""

    def __init__(self, b, at):
        self.ok = False
        if at + 4 > len(b) or b[at] != 0xFF or (b[at + 1] & 0xE0) != 0xE0:
            return
        h = struct.unpack(">I", b[at:at + 4])[0]
        ver = (h >> 19) & 3
        layer = (h >> 17) & 3
        br = (h >> 12) & 15
        sr = (h >> 10) & 3
        if ver == 1 or layer != 1 or br in (0, 15) or sr == 3:
            return
        self.version = {3: 1, 2: 2, 0: 25}[ver]
        self.lsf = self.version != 1
        self.crc = ((h >> 16) & 1) == 0
        self.bitrate = BITRATES[1 if self.version == 1 else 2][br] * 1000
        self.rate = RATES[self.version][sr]
        self.padding = (h >> 9) & 1
        self.mode = (h >> 6) & 3
        self.channels = 1 if self.mode == 3 else 2
        per = 72 if self.lsf else 144
        self.length = per * self.bitrate // self.rate + self.padding
        if self.lsf:
            self.side = 9 if self.channels == 1 else 17
        else:
            self.side = 17 if self.channels == 1 else 32
        self.samples = 576 if self.lsf else 1152
        self.ok = True


def id3_len(b):
    if b[:3] != b"ID3":
        return 0
    size = 0
    for x in b[6:10]:
        size = (size << 7) | (x & 0x7F)
    footer = 10 if (b[5] & 0x10) else 0
    return 10 + size + footer


def frames_of(b):
    """(offset, Header) of each whole frame, after any ID3v2 tag."""
    at = id3_len(b)
    out = []
    while True:
        h = Header(b, at)
        if not h.ok or at + h.length > len(b):
            return out
        out.append((at, h))
        at += h.length


def lame_tag(b, at, h):
    """(frames, delay, padding) of an Info/Xing frame, or None."""
    x = at + 4 + h.side
    if b[x:x + 4] not in (b"Xing", b"Info"):
        return None
    flags = struct.unpack(">I", b[x + 4:x + 8])[0]
    p = x + 8
    frames = None
    if flags & 1:
        frames = struct.unpack(">I", b[p:p + 4])[0]
        p += 4
    if flags & 2:
        p += 4
    if flags & 4:
        p += 100
    if flags & 8:
        p += 4
    if b[p:p + 4] not in (b"LAME", b"Lavf", b"Lavc"):
        return (frames, None, None)
    v = int.from_bytes(b[p + 21:p + 24], "big")
    return (frames, v >> 12, v & 0xFFF)


def to_s16(x):
    return np.clip(np.round(x.astype(np.float64) * 32768.0), -32768, 32767).astype("<i2")


def reference(b):
    """FFmpeg's decode of the audio frames of `b`, trimmed, as s16."""
    frames = frames_of(b)
    tag = lame_tag(b, *frames[0])
    audio = frames[1:] if tag is not None else frames
    ctx = av.CodecContext.create("mp3float", "r")
    chans = []
    for at, h in audio:
        for f in ctx.decode(av.Packet(b[at:at + h.length])):
            chans.append(f.to_ndarray())
    for f in ctx.decode(None):
        chans.append(f.to_ndarray())
    pcm = np.concatenate(chans, axis=1)
    total = len(audio) * audio[0][1].samples
    assert pcm.shape[1] == total, (pcm.shape, total)
    start, end = 0, total
    if tag is not None and tag[1] is not None:
        start = tag[1] + DECODER_DELAY
        if tag[0] == len(audio):
            end = total - max(0, tag[2] - DECODER_DELAY)
    return to_s16(pcm[:, start:end].T.reshape(-1)), pcm.shape[0]


def demuxer_decode(b):
    """FFmpeg's own trimmed decode, to check `reference` trims as it does."""
    c = av.open(io.BytesIO(b), format="mp3")
    st = c.streams.audio[0]
    st.codec_context.skip_frame = "NONE"
    chans = [f.to_ndarray() for f in c.decode(st)]
    c.close()
    pcm = np.concatenate(chans, axis=1)
    return to_s16(pcm.T.reshape(-1))


def signal(rate, channels, seed, clicks=True, level=0.3):
    """Two tones, a little noise and, for short blocks, a click every 50 ms."""
    rng = np.random.default_rng(seed)
    n = int(rate * SECONDS)
    t = np.arange(n) / rate
    out = []
    for ch in range(channels):
        f = 440.0 * (ch + 1)
        x = level * np.sin(2 * np.pi * f * t) + 0.1 * np.sin(2 * np.pi * rate / 7.3 * t)
        x += 0.02 * rng.standard_normal(n)
        if clicks:
            for k in range(0, n, rate // 20):
                x[k:k + 8] += 0.6
        out.append(x.astype(np.float32))
    return np.stack(out)


def encode(rate, channels, bitrate=None, vbr_q=None, options=None, clicks=True, seed=1):
    pcm = signal(rate, channels, seed, clicks)
    buf = io.BytesIO()
    c = av.open(buf, "w", format="mp3")
    s = c.add_stream("libmp3lame", rate=rate, options=options or {})
    s.layout = "stereo" if channels == 2 else "mono"
    if bitrate is not None:
        s.bit_rate = bitrate
    if vbr_q is not None:
        s.codec_context.flags |= av.codec.context.Flags.qscale
        s.codec_context.qscale = vbr_q
    frame = av.AudioFrame.from_ndarray(pcm, format="fltp", layout=s.layout.name)
    frame.sample_rate = rate
    frame.pts = 0
    for p in s.encode(frame):
        c.mux(p)
    for p in s.encode(None):
        c.mux(p)
    c.close()
    return buf.getvalue()


def crc16(data):
    """The Layer III frame check: CRC-16, polynomial 0x8005, from 0xFFFF."""
    crc = 0xFFFF
    for byte in data:
        for i in range(7, -1, -1):
            bit = ((byte >> i) & 1) ^ (crc >> 15)
            crc = (crc << 1) & 0xFFFF
            if bit:
                crc ^= 0x8005
    return crc


def side_bits_used(b, at, h):
    """main_data_begin and the main data bits each granule/channel declares."""
    s = b[at + 4:at + 4 + h.side]
    bits = int.from_bytes(s, "big")
    width = h.side * 8

    def take(n):
        nonlocal width
        width -= n
        return (bits >> width) & ((1 << n) - 1)

    if h.lsf:
        begin = take(8)
        take(1 if h.channels == 1 else 2)
        granules = 1
    else:
        begin = take(9)
        take(5 if h.channels == 1 else 3)
        take(4 * h.channels)
        granules = 2
    used = 0
    for _ in range(granules):
        for _ in range(h.channels):
            used += take(12)
            take(9 + 8 + (9 if h.lsf else 4))
            if take(1):
                take(2 + 1 + 10 + 9)
            else:
                take(15 + 4 + 3)
            take((0 if h.lsf else 1) + 1 + 1)
    return begin, used


def with_crc(b):
    """`b` (no bit reservoir) with a CRC on every audio frame: each frame's
    main data moves down two bytes into its stuffing. None if a frame has
    none. The tag frame stays as it is, where readers look for the tag."""
    frames = frames_of(b)
    tag_at, tag = frames[0]
    out = bytearray(b[:tag_at + tag.length])
    for at, h in frames[1:]:
        begin, used = side_bits_used(b, at, h)
        body = at + 4 + h.side
        room = at + h.length - body
        if begin != 0 or (used + 7) // 8 > room - 2:
            return None
        head = bytearray(b[at:at + 4])
        head[1] &= 0xFE
        side = b[at + 4:body]
        crc = crc16(bytes(head[2:4]) + side)
        out += head + struct.pack(">H", crc) + side + b[body:body + room - 2]
    return bytes(out)


def write(name, data, expected, channels):
    with open(os.path.join(OUT, name + ".mp3"), "wb") as f:
        f.write(data)
    with open(os.path.join(OUT, name + ".s16"), "wb") as f:
        f.write(expected.tobytes())
    print(f"{name}: {len(data)} bytes, {len(expected) // channels} frames")


def fixture(name, data, check_demuxer=True):
    expected, channels = reference(data)
    if check_demuxer:
        via = demuxer_decode(data)
        if len(via) != len(expected) or not np.array_equal(via, expected):
            sys.exit(f"{name}: the trim disagrees with FFmpeg's demuxer")
    write(name, data, expected, channels)
    return data, expected


ALL_BLOCKS = ["normal", "start", "short", "mixed", "stop"]


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    pdmp3 = sys.argv[1]
    os.makedirs(OUT, exist_ok=True)
    # Joint stereo with intensity and mid/side, then intensity alone; MPEG-1,
    # MPEG-2 and 2.5. Mode extension bit 0 is intensity, bit 1 mid/side.
    fixture("l3_x_is_ms", craft_mp3.stream(11, pdmp3, 1, 0, 1, 3, ALL_BLOCKS), check_demuxer=False)
    fixture("l3_x_is", craft_mp3.stream(12, pdmp3, 1, 2, 1, 1, ["normal", "short"]), check_demuxer=False)
    fixture("l3_x_lsf_is_ms", craft_mp3.stream(13, pdmp3, 2, 3, 1, 3, ALL_BLOCKS), check_demuxer=False)
    fixture("l3_x_25_is", craft_mp3.stream(14, pdmp3, 25, 7, 1, 1, ALL_BLOCKS), check_demuxer=False)
    # Dual channel and mono with mixed blocks.
    fixture("l3_x_dual_mixed", craft_mp3.stream(15, pdmp3, 1, 0, 2, 0, ["mixed", "short", "normal"]),
            check_demuxer=False)
    fixture("l3_x_lsf_mixed", craft_mp3.stream(16, pdmp3, 2, 4, 3, 0, ["mixed", "short", "start"]),
            check_demuxer=False)
    joint, _ = fixture("l3_44k_joint", encode(44100, 2, bitrate=128000))
    fixture("l3_48k_mono_vbr", encode(48000, 1, vbr_q=2))
    fixture("l3_48k_320", encode(48000, 2, bitrate=320000, seed=2))
    fixture("l3_32k_stereo", encode(32000, 2, bitrate=96000, options={"joint_stereo": "0"}))
    fixture("l3_22k_stereo", encode(22050, 2, bitrate=64000))
    fixture("l3_24k_mono", encode(24000, 1, bitrate=32000))
    fixture("l3_16k_stereo", encode(16000, 2, bitrate=48000, seed=3))
    fixture("l3_11k_mono", encode(11025, 1, bitrate=24000))
    fixture("l3_12k_stereo", encode(12000, 2, bitrate=32000, seed=4))
    fixture("l3_8k_mono", encode(8000, 1, bitrate=16000))

    # The same stream without its tag frame: nothing is trimmed.
    tagged = frames_of(joint)
    first = tagged[0][0]
    untagged = joint[:first] + joint[tagged[1][0]:]
    fixture("l3_notag", untagged, check_demuxer=False)

    # Cut inside its last frame: the whole frames decode, the end is kept.
    cut = joint[:tagged[-3][0] + 100]
    fixture("l3_cut", cut, check_demuxer=False)

    # Every frame protected by a CRC.
    plain = encode(44100, 2, bitrate=320000, options={"reservoir": "0"}, clicks=False, seed=5)
    crc = with_crc(plain)
    if crc is None:
        sys.exit("the CRC source has a frame without two bytes of stuffing")
    _, crc_expected = fixture("l3_crc", crc, check_demuxer=False)
    if not np.array_equal(reference(plain)[0], crc_expected):
        sys.exit("adding CRCs changed the decode")
    # The same with one frame's CRC wrong.
    frames = frames_of(crc)
    at, _ = frames[BAD_CRC_FRAME + 1]
    bad = bytearray(crc)
    bad[at + 4] ^= 0xFF
    with open(os.path.join(OUT, "l3_crc_bad.mp3"), "wb") as f:
        f.write(bytes(bad))
    print("l3_crc_bad: frame", BAD_CRC_FRAME, "of the audio has a wrong CRC")


# The audio frame (after the tag frame) whose CRC l3_crc_bad breaks.
BAD_CRC_FRAME = 4


if __name__ == "__main__":
    main()
