#!/usr/bin/env python3
"""Regenerate projects/media/test/fixtures.

Two files are made by ffmpeg, and ffmpeg's own demux of each (`-f framecrc`,
one line per packet: stream, dts, pts, duration, size, crc) is written
beside it as `<name>.framecrc`; the tests compare the demuxer under test
with those lines, so the expected packets come from ffmpeg and not from the
code being tested:

    mjpeg_pcm.avi   2 s, MJPEG 32x24 at 10 fps and mono s16le PCM at 8 kHz
    mpeg4_gop.avi   2 s, MPEG-4 32x24 at 10 fps, a keyframe every 4 frames

The rest are written here, by a small RIFF writer:

    tiny.avi            one raw video and one PCM stream, idx1 present
    tiny_noidx.avi      the same without idx1, its chunks inside `LIST rec `
    tiny_odml.avi       tiny.avi with an `indx` in each strl (read as usual)
    tiny_absolute_idx1.avi  tiny.avi with idx1 offsets from the start of the file
    bad_*.avi           files the demuxer must refuse, each with one defect
    avix.avi            tiny.avi followed by an OpenDML `RIFF AVIX` part

and the tiny files seed the fuzz corpus (fuzz/avi/corpus).

Needs an ffmpeg: `python3 -m venv /tmp/v && /tmp/v/bin/pip install
imageio-ffmpeg`, then `/tmp/v/bin/python tools/make_fixtures.py` from
projects/media (or FFMPEG=/path/to/ffmpeg python3 tools/make_fixtures.py).
"""

import os
import shutil
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "test", "fixtures")
CORPUS = os.path.join(HERE, "..", "fuzz", "avi", "corpus")

AVIIF_KEYFRAME = 0x10


def find_ffmpeg():
    exe = os.environ.get("FFMPEG") or shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        sys.exit("make_fixtures.py: no ffmpeg (set FFMPEG, or pip install imageio-ffmpeg)")


def ffmpeg_fixtures(ff):
    common = [ff, "-hide_banner", "-loglevel", "error", "-y"]
    src = "testsrc=size=32x24:rate=10:duration=2"
    subprocess.run(
        common
        + ["-f", "lavfi", "-i", src, "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=8000:duration=2"]
        + ["-c:v", "mjpeg", "-q:v", "10", "-c:a", "pcm_s16le", "-ac", "1", "-fflags", "+bitexact"]
        + [os.path.join(OUT, "mjpeg_pcm.avi")],
        check=True,
    )
    subprocess.run(
        common
        + ["-f", "lavfi", "-i", src, "-c:v", "mpeg4", "-g", "4", "-bf", "0", "-sc_threshold", "1000000000"]
        + ["-q:v", "10", "-fflags", "+bitexact", os.path.join(OUT, "mpeg4_gop.avi")],
        check=True,
    )
    for name in ("mjpeg_pcm", "mpeg4_gop"):
        crc = subprocess.run(
            common[:-1] + ["-i", os.path.join(OUT, name + ".avi"), "-c", "copy", "-map", "0", "-f", "framecrc", "-"],
            check=True,
            capture_output=True,
        ).stdout
        packets = [line for line in crc.decode().splitlines() if not line.startswith("#")]
        with open(os.path.join(OUT, name + ".framecrc"), "w", newline="\n") as f:
            f.write("\n".join(packets) + "\n")


# ---------------------------------------------------------------------------
# A small RIFF writer for the hand-made files
# ---------------------------------------------------------------------------


def chunk(fcc, data):
    pad = b"\0" if len(data) % 2 else b""
    return fcc + struct.pack("<I", len(data)) + data + pad


def riff_list(kind, fcc, body):
    return kind + struct.pack("<I", len(body) + 4) + fcc + body


def avih(streams, frames):
    # usec/frame, max bytes/s, padding, flags (HASINDEX), frames, initial,
    # streams, suggested buffer, width, height, 4 reserved
    return chunk(b"avih", struct.pack("<10I16x", 100000, 0, 0, 0x10, frames, 0, streams, 0, 2, 2))


def strh(kind, handler, scale, rate, length, sample_size):
    return chunk(
        b"strh",
        struct.pack("<4s4sIHHIIIIIIIIhhhh", kind, handler, 0, 0, 0, 0, scale, rate, 0, length, 0, 0xFFFFFFFF, sample_size, 0, 0, 2, 2),
    )


def video_strf():
    # BITMAPINFOHEADER: size, width, height, planes, bit count, compression,
    # image size, x/y pixels per metre, colours used, colours important
    return chunk(b"strf", struct.pack("<IiiHH4sIiiII", 40, 2, 2, 1, 24, b"\0\0\0\0", 12, 0, 0, 0, 0))


def audio_strf():
    # WAVEFORMATEX: PCM, mono, 8000 Hz, 16000 bytes/s, block align 2, 16 bits
    return chunk(b"strf", struct.pack("<HHIIHH", 1, 1, 8000, 16000, 2, 16))


def indx(ckid):
    # An OpenDML super index with no entries: valid, and ignored when idx1 is there.
    return chunk(b"indx", struct.pack("<HBBI4s12x", 4, 0, 0, 0, ckid))


TINY_FRAMES = [bytes([i] * 12) for i in range(3)]
TINY_AUDIO = [bytes([0x10 + i] * 8) for i in range(3)]


def tiny(with_index=True, rec_lists=False, odml=False):
    vstrl = strh(b"vids", b"\0\0\0\0", 1, 10, 3, 0) + video_strf()
    astrl = strh(b"auds", b"\0\0\0\0", 2, 16000, 12, 2) + audio_strf()
    if odml:
        vstrl += indx(b"00db")
        astrl += indx(b"01wb")
    hdrl = riff_list(b"LIST", b"hdrl", avih(2, 3) + riff_list(b"LIST", b"strl", vstrl) + riff_list(b"LIST", b"strl", astrl))
    movi_body = b""
    index = b""
    for frame, audio in zip(TINY_FRAMES, TINY_AUDIO):
        group = b""
        for ckid, data, flags in ((b"00db", frame, AVIIF_KEYFRAME), (b"01wb", audio, AVIIF_KEYFRAME)):
            # idx1 offsets are relative to the `movi` fourcc, as ffmpeg writes them
            offset = 4 + len(movi_body) + (12 if rec_lists else 0) + len(group)
            index += struct.pack("<4sIII", ckid, flags, offset, len(data))
            group += chunk(ckid, data)
        movi_body += riff_list(b"LIST", b"rec ", group) if rec_lists else group
    body = b"AVI " + hdrl + riff_list(b"LIST", b"movi", movi_body)
    if with_index:
        body += chunk(b"idx1", index)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def find(data, fcc, start=0):
    at = data.find(fcc, start)
    assert at >= 0, fcc
    return at


def put_u32(data, at, value):
    return data[:at] + struct.pack("<I", value) + data[at + 4 :]


def absolute_index(data):
    """`data` with its idx1 offsets counted from the start of the file."""
    movi_code_at = find(data, b"movi")
    idx1_at = find(data, b"idx1")
    count = struct.unpack("<I", data[idx1_at + 4 : idx1_at + 8])[0] // 16
    for n in range(count):
        at = idx1_at + 8 + 16 * n + 8
        data = put_u32(data, at, struct.unpack("<I", data[at : at + 4])[0] + movi_code_at)
    return data


def hand_made():
    base = tiny()
    files = {
        "tiny.avi": base,
        "tiny_noidx.avi": tiny(with_index=False, rec_lists=True),
        "tiny_odml.avi": tiny(odml=True),
        # idx1 offsets from the start of the file, as some writers make them
        "tiny_absolute_idx1.avi": absolute_index(base),
        # cut inside the second video frame: the RIFF size runs past the end
        "bad_truncated.avi": base[: find(base, b"00db", find(base, b"00db", find(base, b"movi")) + 4) + 10],
        # the strh claims more bytes than its strl holds
        "bad_strh_size.avi": put_u32(base, find(base, b"strh") + 4, 4000),
        # the movi list claims more bytes than the RIFF holds
        "bad_movi_size.avi": put_u32(base, find(base, b"movi") - 4, 0x7FFFFFF0),
        # the first idx1 entry points past the movi list
        "bad_idx1_offset.avi": put_u32(base, find(base, b"idx1") + 8 + 8, 0x00FFFFFF),
        # entry 2 points at the movi code, before its first chunk; entry 1
        # claims more bytes than the movi list holds
        "bad_idx1_late_offset.avi": put_u32(base, find(base, b"idx1") + 8 + 2 * 16 + 8, 0),
        "bad_idx1_size.avi": put_u32(base, find(base, b"idx1") + 8 + 16 + 12, 0x00FFFFFF),
        # chunks name stream 07, which the header does not declare: listed
        # in idx1, and found by walking movi
        "bad_stream_number.avi": base.replace(b"01wb", b"07wb"),
        "bad_stream_number_noidx.avi": tiny(with_index=False, rec_lists=True).replace(b"01wb", b"07wb"),
        # the video stream's rate is 0, so it has no timestamps
        "bad_rate.avi": put_u32(base, find(base, b"strh") + 8 + 24, 0),
        # not an AVI at all: a RIFF WAVE
        "bad_wave.avi": base.replace(b"AVI ", b"WAVE", 1),
        # bytes after the RIFF that are not an OpenDML part
        "bad_trailing.avi": base + b"junk",
        "avix.avi": base + riff_list(b"RIFF", b"AVIX", riff_list(b"LIST", b"movi", chunk(b"00db", TINY_FRAMES[0]))),
    }
    for name, data in files.items():
        with open(os.path.join(OUT, name), "wb") as f:
            f.write(data)
    for name in ("tiny.avi", "tiny_noidx.avi", "tiny_odml.avi", "avix.avi"):
        with open(os.path.join(CORPUS, "seed-" + name.replace(".avi", ".bin")), "wb") as f:
            f.write(files[name])


def main():
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(CORPUS, exist_ok=True)
    ffmpeg_fixtures(find_ffmpeg())
    hand_made()


if __name__ == "__main__":
    main()
