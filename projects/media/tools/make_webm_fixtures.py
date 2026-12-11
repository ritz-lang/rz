#!/usr/bin/env python3
"""Regenerate the WebM and Matroska fixtures in projects/media/test/fixtures.

Two files are made by ffmpeg, and ffmpeg's own demux of each (`-f framecrc`,
one line per packet: stream, dts, pts, duration, size, crc) is written
beside it as `<file>.framecrc` (`vp8_vorbis.webm.framecrc`), so the expected packets come from ffmpeg and
not from the code being tested:

    vp8_vorbis.webm     2 s, VP8 32x24 at 10 fps (a keyframe every 4 frames)
                        and mono Vorbis at 8 kHz, clusters of 500 ms
    mjpeg_pcm.mkv       1 s, Matroska: MJPEG 32x24 at 10 fps and mono s16le PCM

The rest are written here, by a small EBML writer:

    tiny.webm           two tracks; SimpleBlocks, a BlockGroup with and one
                        without a ReferenceBlock, Xiph, EBML and fixed-size
                        lacing, a negative block time, a Void and a Cues
    tiny_live.webm      tiny.webm with the Segment and Clusters of unknown size
    tiny_delay.webm     tiny.webm with an audio CodecDelay of 2.5 ms
    bad_*.webm          files the demuxer must refuse, each with one defect

and the small files seed the fuzz corpus (fuzz/webm/corpus).

Needs an ffmpeg with libvpx and libvorbis: `python3 -m venv /tmp/v &&
/tmp/v/bin/pip install imageio-ffmpeg`, then `/tmp/v/bin/python
tools/make_webm_fixtures.py` (or FFMPEG=/path/to/ffmpeg python3 ...).
"""

import hashlib
import os
import shutil
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "test", "fixtures")
CORPUS = os.path.join(HERE, "..", "fuzz", "webm", "corpus")


def find_ffmpeg():
    exe = os.environ.get("FFMPEG") or shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        sys.exit("make_webm_fixtures.py: no ffmpeg (set FFMPEG, or pip install imageio-ffmpeg)")


def ffmpeg_fixtures(ff):
    common = [ff, "-hide_banner", "-loglevel", "error", "-y"]
    exact = ["-fflags", "+bitexact", "-flags", "+bitexact"]
    subprocess.run(
        common
        + ["-f", "lavfi", "-i", "testsrc=size=32x24:rate=10:duration=2"]
        + ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=8000:duration=2"]
        + ["-c:v", "libvpx", "-g", "4", "-b:v", "50k", "-c:a", "libvorbis", "-ac", "1"]
        + exact
        + ["-cluster_time_limit", "500", os.path.join(OUT, "vp8_vorbis.webm")],
        check=True,
    )
    subprocess.run(
        common
        + ["-f", "lavfi", "-i", "testsrc=size=32x24:rate=10:duration=1"]
        + ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=8000:duration=1"]
        + ["-c:v", "mjpeg", "-q:v", "10", "-c:a", "pcm_s16le", "-ac", "1"]
        + exact
        + [os.path.join(OUT, "mjpeg_pcm.mkv")],
        check=True,
    )
    for name in ("vp8_vorbis.webm", "mjpeg_pcm.mkv"):
        crc = subprocess.run(
            common[:-1] + ["-i", os.path.join(OUT, name), "-c", "copy", "-map", "0", "-f", "framecrc", "-"],
            check=True,
            capture_output=True,
        ).stdout
        packets = [line for line in crc.decode().splitlines() if not line.startswith("#")]
        with open(os.path.join(OUT, name + ".framecrc"), "w", newline="\n") as f:
            f.write("\n".join(packets) + "\n")


# ---------------------------------------------------------------------------
# A small EBML writer for the hand-made files
# ---------------------------------------------------------------------------

UNKNOWN = None


def vint(n, width=None):
    """`n` as an EBML variable-length size; UNKNOWN as the 8-byte all-ones size."""
    if n is UNKNOWN:
        return b"\x01" + b"\xff" * 7
    length = width or next(w for w in range(1, 9) if n < (1 << (7 * w)) - 1)
    return ((1 << (7 * length)) | n).to_bytes(length, "big")


def el(id_, data, size=-1):
    ident = id_.to_bytes((id_.bit_length() + 7) // 8, "big")
    return ident + vint(len(data) if size == -1 else size) + data


def uint(id_, n):
    return el(id_, n.to_bytes(max(1, (n.bit_length() + 7) // 8), "big"))


def text(id_, s):
    return el(id_, s.encode())


def flt(id_, v):
    return el(id_, struct.pack(">d", v))


EBML, SEGMENT, INFO, TRACKS, CLUSTER, CUES, VOID = 0x1A45DFA3, 0x18538067, 0x1549A966, 0x1654AE6B, 0x1F43B675, 0x1C53BB6B, 0xEC
TRACK_ENTRY, SIMPLE_BLOCK, BLOCK_GROUP, BLOCK, REFERENCE_BLOCK = 0xAE, 0xA3, 0xA0, 0xA1, 0xFB


def header(doc="webm", read_version=2):
    return el(EBML, uint(0x4286, 1) + uint(0x42F7, 1) + uint(0x42F2, 4) + uint(0x42F3, 8) + text(0x4282, doc) + uint(0x4287, 4) + uint(0x4285, read_version))


def track(number, kind, codec, extra=b""):
    return el(TRACK_ENTRY, uint(0xD7, number) + uint(0x73C5, number) + uint(0x83, kind) + text(0x86, codec) + extra)


def block_body(track_number, rel, flags, frames, lacing=None):
    head = vint(track_number) + struct.pack(">hB", rel, flags | {None: 0, "xiph": 2, "fixed": 4, "ebml": 6}[lacing])
    if lacing is None:
        return head + frames[0]
    head += bytes([len(frames) - 1])
    if lacing == "xiph":
        for f in frames[:-1]:
            head += b"\xff" * (len(f) // 255) + bytes([len(f) % 255])
    elif lacing == "ebml":
        head += vint(len(frames[0]))
        for prev, f in zip(frames, frames[1:-1]):
            diff = len(f) - len(prev)
            head += vint(diff + 63, 1) if -63 <= diff <= 63 else vint(diff + 8191, 2)
    return head + b"".join(frames)


def frame(tag, n):
    return bytes([tag]) * n


VIDEO = el(0xE0, uint(0xB0, 2) + uint(0xBA, 2))
AUDIO = el(0xE1, flt(0xB5, 8000.0) + uint(0x9F, 1) + uint(0x6264, 16))
# DefaultDuration 4 ms: laced frames step 4 ticks at the default scale
AUDIO_TRACK_EXTRA = uint(0x23E383, 4000000) + el(0x63A2, b"\x02setup") + AUDIO


NO_TRACKS = object()


def tiny(live=False, tracks_body=None, info_body=None, doc="webm", read_version=2, extra_cluster=b""):
    info = info_body if info_body is not None else uint(0x2AD7B1, 1000000) + flt(0x4489, 300.0)
    tracks = tracks_body if tracks_body is not None else track(1, 1, "V_VP8", VIDEO) + track(2, 2, "A_VORBIS", AUDIO_TRACK_EXTRA)
    c1 = (
        uint(0xE7, 0)
        + el(SIMPLE_BLOCK, block_body(1, 0, 0x80, [frame(0xA0, 10)]))
        + el(SIMPLE_BLOCK, block_body(2, -8, 0x80, [frame(0xB0, 3), frame(0xB1, 300), frame(0xB2, 5)], "xiph"))
        + el(SIMPLE_BLOCK, block_body(1, 100, 0x00, [frame(0xA1, 7)]))
        + el(VOID, b"\0" * 3)
        + el(SIMPLE_BLOCK, block_body(2, 100, 0x80, [frame(0xB3, 4), frame(0xB4, 4)], "fixed"))
        + extra_cluster
    )
    c2 = (
        uint(0xE7, 200)
        + el(BLOCK_GROUP, el(BLOCK, block_body(1, 0, 0, [frame(0xA2, 9)])))
        + el(BLOCK_GROUP, el(BLOCK, block_body(1, 50, 0, [frame(0xA3, 6)])) + el(REFERENCE_BLOCK, b"\xce"))
        + el(SIMPLE_BLOCK, block_body(2, 10, 0x80, [frame(0xB5, 20), frame(0xB6, 30), frame(0xB7, 25), frame(0xB8, 1)], "ebml"))
    )
    size = UNKNOWN if live else -1
    tracks_el = el(TRACKS, tracks) if tracks is not NO_TRACKS else b""
    body = el(INFO, info) + tracks_el + el(CLUSTER, c1, size) + el(CLUSTER, c2, size)
    if not live:
        body += el(CUES, uint(0xBB, 0))
    return header(doc, read_version) + el(SEGMENT, body, size)


def put(data, at, new):
    return data[:at] + new + data[at + len(new) :]


def hand_made():
    base = tiny()
    cluster = base.find(CLUSTER.to_bytes(4, "big"))
    files = {
        "tiny.webm": base,
        "tiny.mkv": tiny(doc="matroska"),
        "tiny_live.webm": tiny(live=True),
        # an audio CodecDelay of 2.5 ms: its frames 3 ticks earlier (rounded half away)
        "tiny_delay.webm": tiny(tracks_body=track(1, 1, "V_VP8", VIDEO) + track(2, 2, "A_VORBIS", uint(0x56AA, 2500000) + AUDIO_TRACK_EXTRA)),
        # cut inside the second cluster: its size runs past the end
        "bad_truncated.webm": base[: base.rfind(CLUSTER.to_bytes(4, "big")) + 20],
        "bad_doctype.webm": tiny(doc="webx"),
        "bad_version.webm": tiny(read_version=5),
        "bad_not_ebml.webm": b"RIFF" + base[4:],
        # an ID whose first byte is 0, where the first cluster starts
        "bad_id.webm": put(base, cluster, b"\x00"),
        # the Info claims more bytes than the Segment holds
        "bad_info_size.webm": put(base, base.find(INFO.to_bytes(4, "big")) + 4, vint(0x0FFFFFFF, 4)),
        "bad_scale.webm": tiny(info_body=uint(0x2AD7B1, 0)),
        "bad_track_zero.webm": tiny(tracks_body=track(0, 1, "V_VP8", VIDEO)),
        "bad_duplicate_track.webm": tiny(tracks_body=track(1, 1, "V_VP8", VIDEO) + track(1, 2, "A_VORBIS", AUDIO)),
        "bad_encoded.webm": tiny(tracks_body=track(1, 1, "V_VP8", VIDEO + el(0x6D80, el(0x6240, uint(0x5034, 1)))) + track(2, 2, "A_VORBIS", AUDIO)),
        "bad_no_tracks.webm": tiny(tracks_body=NO_TRACKS),
        # a block of track 3, which no TrackEntry declares
        "bad_unknown_track.webm": tiny(extra_cluster=el(SIMPLE_BLOCK, block_body(3, 0, 0x80, [frame(0xC0, 4)]))),
        # Xiph lace sizes larger than the block
        "bad_lacing.webm": tiny(extra_cluster=el(SIMPLE_BLOCK, block_body(2, 0, 0x82, [b""]) + b"\x01\xff\xff\x05")),
        # fixed-size lacing of 3 frames over 4 bytes
        "bad_fixed_lacing.webm": tiny(extra_cluster=el(SIMPLE_BLOCK, vint(2) + b"\x00\x00" + bytes([0x84, 2]) + b"abcd")),
        # a block too short to hold its header
        "bad_short_block.webm": tiny(extra_cluster=el(SIMPLE_BLOCK, b"\x81\x00")),
    }
    for name, data in files.items():
        with open(os.path.join(OUT, name), "wb") as f:
            f.write(data)
    os.makedirs(CORPUS, exist_ok=True)
    for name in ("tiny.webm", "tiny_live.webm", "bad_lacing.webm", "bad_truncated.webm"):
        data = files[name]
        digest = hashlib.sha256(data).hexdigest()[:16]
        with open(os.path.join(CORPUS, "0x" + digest + ".bin"), "wb") as f:
            f.write(data)


def main():
    os.makedirs(OUT, exist_ok=True)
    if "--hand-made-only" not in sys.argv:
        ffmpeg_fixtures(find_ffmpeg())
    hand_made()


if __name__ == "__main__":
    main()
