#!/usr/bin/env python3
"""vidz_clip: the stamped MJPEG + PCM AVI the vidz gate plays, and its checks.

The clip is written with the standard library alone, so no host needs
ffmpeg or PIL to build or check it.

Video: FRAMES grey frames of WIDTH x HEIGHT at FPS, one baseline JPEG each
with no DHT (an MJPEG stream relies on the decoder's Annex K tables). Every
8x8 block is one flat level, coded as its DC coefficient alone, so any
conforming decoder reproduces the frame exactly and the expected pixels, and
their checksum, are known here without a decoder. The top STAMP_ROWS block
rows carry the frame number in binary, one STAMP_CELL-block-wide cell a bit.

Audio: 48 kHz stereo s16 PCM, one chunk per video frame. The left channel is
a 440 Hz tone; the right is the marker: sample i holds i // MARK_STEP + 1, so
a capture of the output names the media time of every frame it holds, and a
marker is never 0, which tells the stream's first frame from the silence
before it.

    vidz_clip.py make OUT.avi [--frames N]  write the clip (the tests' is 4 frames)
    vidz_clip.py sums                    print each frame's expected checksum
    vidz_clip.py check SERIAL WAV        the gate: frame identity and A/V sync
"""

import argparse
import math
import struct
import sys
import wave

WIDTH = 160
HEIGHT = 120
FPS = 25
FRAMES = 125                       # five seconds
RATE = 48000
CHANNELS = 2
BLOCK = 8
STAMP_ROWS = 2                     # block rows the frame number takes
STAMP_CELL = 2                     # blocks a bit is wide
STAMP_BITS = 10
STAMP_ON = 224
STAMP_OFF = 32
QUANT = 8                          # every quantiser step: the DC level is exact
MARK_STEP = 8
TONE_HZ = 440
TONE_AMPLITUDE = 8000
SAMPLES_PER_FRAME = RATE // FPS

CHECK_TIMES_S = (1, 2, 3)          # the frames shown at these media times are checked
FRAME_TOLERANCE = 1                # ...each within this many frames of the expected one,
                                   # or further behind only during a stall (point_failure)
# A frame is in sync within SYNC_TOLERANCE_MS of its audio. The audio clock is
# the HD Audio link position, which QEMU's codec advances in 64-frame steps
# while the host keeps up, but in 1024-frame (21.3 ms) transfers, two or three
# at once, when a loaded host runs its timer late: a frame then reads late
# though the player shows it on the first position past its time. Such a frame is a stall, not a drift, while it
# is at most STALL_LIMIT_MS late and the player is back in sync within
# STALL_RUN_FRAMES frames. No stall makes a frame early.
SYNC_TOLERANCE_MS = 40.0
STALL_LIMIT_MS = 100.0
STALL_RUN_FRAMES = 3

# T.81 Annex K.3, table K.3: the luminance DC code lengths, codes 0..11.
DC_CODES = [
    (0b00, 2), (0b010, 3), (0b011, 3), (0b100, 3), (0b101, 3), (0b110, 3),
    (0b1110, 4), (0b11110, 5), (0b111110, 6), (0b1111110, 7),
    (0b11111110, 8), (0b111111110, 9),
]
EOB = (0b1010, 4)                  # table K.5: the luminance AC end of block


def block_level(frame, bx, by):
    """The grey level of block (bx, by) in frame `frame`."""
    if by < STAMP_ROWS:
        bit = bx // STAMP_CELL
        if bit < STAMP_BITS and (frame >> (STAMP_BITS - 1 - bit)) & 1:
            return STAMP_ON
        return STAMP_OFF
    return 28 + (bx * 13 + by * 7 + frame * 5) % 200


def frame_pixels(frame):
    """The frame's grey levels, row by row."""
    rows = []
    for y in range(HEIGHT):
        rows.append([block_level(frame, x // BLOCK, y // BLOCK) for x in range(WIDTH)])
    return rows


def frame_sum(frame):
    """FNV-1a (32 bits) over the frame's R, G, B bytes, row by row: what vidz
    logs for the frame it shows (vidz.frame_sum)."""
    h = 0x811C9DC5
    for row in frame_pixels(frame):
        for v in row:
            for _ in range(3):
                h = ((h ^ v) * 0x01000193) & 0xFFFFFFFF
    return h


class Bits:
    def __init__(self):
        self.out = bytearray()
        self.acc = 0
        self.n = 0

    def put(self, code, length):
        for i in range(length - 1, -1, -1):
            self.acc = (self.acc << 1) | ((code >> i) & 1)
            self.n += 1
            if self.n == 8:
                self.out.append(self.acc)
                if self.acc == 0xFF:
                    self.out.append(0)
                self.acc = 0
                self.n = 0

    def flush(self):
        while self.n != 0:
            self.put(1, 1)
        return bytes(self.out)


def segment(marker, body):
    return struct.pack(">BBH", 0xFF, marker, len(body) + 2) + body


def jpeg(frame):
    """Frame `frame` as a baseline grey JPEG with no DHT."""
    bits = Bits()
    previous = 0
    for by in range(HEIGHT // BLOCK):
        for bx in range(WIDTH // BLOCK):
            dc = block_level(frame, bx, by) - 128     # DC = 8 * mean / QUANT
            diff = dc - previous
            previous = dc
            size = abs(diff).bit_length()
            bits.put(*DC_CODES[size])
            if size:
                bits.put(diff if diff > 0 else diff + (1 << size) - 1, size)
            bits.put(*EOB)
    scan = bits.flush()
    dqt = segment(0xDB, bytes([0]) + bytes([QUANT]) * 64)
    sof = segment(0xC0, struct.pack(">BHHB", 8, HEIGHT, WIDTH, 1) + bytes([1, 0x11, 0]))
    sos = segment(0xDA, bytes([1, 1, 0x00, 0, 63, 0]))
    return b"\xff\xd8" + dqt + sof + sos + scan + b"\xff\xd9"


def audio_chunk(frame):
    """The PCM that plays under frame `frame`: tone left, marker right."""
    out = bytearray()
    first = frame * SAMPLES_PER_FRAME
    for i in range(first, first + SAMPLES_PER_FRAME):
        tone = int(round(TONE_AMPLITUDE * math.sin(2 * math.pi * TONE_HZ * i / RATE)))
        out += struct.pack("<hh", tone, i // MARK_STEP + 1)
    return bytes(out)


def chunk(fcc, data):
    pad = b"\0" if len(data) % 2 else b""
    return fcc + struct.pack("<I", len(data)) + data + pad


def riff_list(kind, fcc, body):
    return kind + struct.pack("<I", len(body) + 4) + fcc + body


def strh(kind, handler, scale, rate, length, suggested, sample_size):
    """An AVISTREAMHEADER: no flags, priority, language, initial frames or
    start; any quality; an empty frame rectangle."""
    return kind + handler + struct.pack("<IHHIIIIIIIIhhhh", 0, 0, 0, 0, scale, rate, 0,
                                        length, suggested, 0xFFFFFFFF, sample_size,
                                        0, 0, 0, 0)


def make_avi(frames=FRAMES):
    frame_us = 1000000 // FPS
    max_video = max(len(jpeg(f)) for f in range(frames))
    avih = struct.pack("<14I", frame_us, 0, 0, 0x10, frames, 0, 2, max_video,
                       WIDTH, HEIGHT, 0, 0, 0, 0)
    vstrh = strh(b"vids", b"MJPG", 1, FPS, frames, max_video, 0)
    vstrf = struct.pack("<IiiHH4sIiiII", 40, WIDTH, HEIGHT, 1, 24, b"MJPG",
                        WIDTH * HEIGHT * 3, 0, 0, 0, 0)
    block_align = CHANNELS * 2
    astrh = strh(b"auds", b"\0\0\0\0", 1, RATE, frames * SAMPLES_PER_FRAME,
                 SAMPLES_PER_FRAME * block_align, block_align)
    astrf = struct.pack("<HHIIHH", 1, CHANNELS, RATE, RATE * block_align, block_align, 16)
    hdrl = riff_list(b"LIST", b"hdrl",
                     chunk(b"avih", avih)
                     + riff_list(b"LIST", b"strl", chunk(b"strh", vstrh) + chunk(b"strf", vstrf))
                     + riff_list(b"LIST", b"strl", chunk(b"strh", astrh) + chunk(b"strf", astrf)))
    movi = bytearray()
    index = bytearray()
    for f in range(frames):
        for fcc, data in ((b"00dc", jpeg(f)), (b"01wb", audio_chunk(f))):
            index += fcc + struct.pack("<III", 0x10, 4 + len(movi), len(data))
            movi += chunk(fcc, data)
    body = hdrl + riff_list(b"LIST", b"movi", bytes(movi)) + chunk(b"idx1", bytes(index))
    return riff_list(b"RIFF", b"AVI ", body)


# ---------------------------------------------------------------------------
# The gate's check
# ---------------------------------------------------------------------------

def read_shows(serial_path):
    """(frame, played, sum) for each `vidz: show` line in the serial log."""
    shows = []
    with open(serial_path, "rb") as f:
        for raw in f:
            line = raw.decode("ascii", "replace")
            at = line.find("vidz: show ")
            if at < 0:
                continue
            fields = dict(p.split("=", 1) for p in line[at + len("vidz: show "):].split())
            shows.append((int(fields["frame"]), int(fields["played"]), int(fields["sum"])))
    return shows


def read_markers(wav_path):
    """The right channel of a 48 kHz stereo s16 capture."""
    with wave.open(wav_path, "rb") as w:
        if w.getframerate() != RATE or w.getnchannels() != CHANNELS or w.getsampwidth() != 2:
            raise SystemExit(f"FAIL: {wav_path} is not {RATE} Hz stereo s16")
        data = w.readframes(w.getnframes())
    return [v for (_, v) in struct.iter_unpack("<hh", data)]


def sync_failures(skews):
    """Why the frames shown, (frame, skew_ms) in the order shown with the skew
    positive when the frame is late, are not in sync with the audio: one line
    each, none when they are (SYNC_TOLERANCE_MS, with the stall rule)."""
    failures = []
    run = []
    for frame, skew in skews:
        if skew < -SYNC_TOLERANCE_MS:
            failures.append(f"frame {frame} shown {skew:+.1f} ms from its audio, "
                            f"early by more than {SYNC_TOLERANCE_MS:.0f} ms")
        elif skew > STALL_LIMIT_MS:
            failures.append(f"frame {frame} shown {skew:+.1f} ms from its audio, "
                            f"late by more than a stall's {STALL_LIMIT_MS:.0f} ms")
        if skew > SYNC_TOLERANCE_MS:
            run.append(frame)
            if len(run) == STALL_RUN_FRAMES + 1:
                failures.append(f"frames {run[0]}..{frame} shown late: more than "
                                f"{STALL_RUN_FRAMES} in a row over {SYNC_TOLERANCE_MS:.0f} ms")
        else:
            run = []
    return failures


def point_failure(t, frame, held_ms):
    """Why `frame`, on screen at `t` s and replaced `held_ms` after the next
    frame was due (None when nothing replaced it), is the wrong frame: None
    when it is right. Within FRAME_TOLERANCE of the frame due it is right.
    Further behind it is a stall, which the stall rule allows, only while the
    screen moves on within STALL_LIMIT_MS of the next frame's time: a player
    that drifts behind, or skips a run of frames, holds it longer."""
    want = t * FPS
    if frame > want + FRAME_TOLERANCE:
        return f"more than {FRAME_TOLERANCE} ahead"
    if frame >= want - FRAME_TOLERANCE:
        return None
    if held_ms is None:
        return "and never replaced"
    if held_ms > STALL_LIMIT_MS:
        return (f"and held {held_ms:.1f} ms past frame {frame + 1}'s time, "
                f"longer than a stall's {STALL_LIMIT_MS:.0f} ms")
    return None


def check(serial_path, wav_path):
    shows = read_shows(serial_path)
    if not shows:
        print("FAIL: vidz showed no frame")
        return 1
    markers = read_markers(wav_path)
    start = next((i for i, m in enumerate(markers) if m > 0), None)
    if start is None:
        print("FAIL: the capture holds no marked audio")
        return 1
    rc = 0
    expected = {}

    def media_ms(played):
        at = start + played
        if at >= len(markers) or markers[at] <= 0:
            return None
        return (markers[at] - 1) * MARK_STEP * 1000.0 / RATE

    skews = []
    for frame, played, total in shows:
        expected.setdefault(frame, frame_sum(frame))
        if total != expected[frame]:
            print(f"FAIL: frame {frame} shown with sum {total}, expected {expected[frame]}")
            rc = 1
        audio = media_ms(played)
        if audio is None:
            print(f"FAIL: frame {frame} shown at played={played}, past the captured audio")
            rc = 1
            continue
        skews.append((frame, audio - frame * 1000.0 / FPS))
    for failure in sync_failures(skews):
        print(f"FAIL: {failure}")
        rc = 1
    worst = max((abs(s) for _, s in skews), default=0.0)
    late = sum(1 for _, s in skews if s > SYNC_TOLERANCE_MS)
    print(f"vidz: {len(shows)} frames shown of {FRAMES}, worst A/V skew {worst:.1f} ms, "
          f"{late} late from a stall (limit {SYNC_TOLERANCE_MS:.0f} ms; a stall "
          f"{STALL_LIMIT_MS:.0f} ms for {STALL_RUN_FRAMES} frames)")
    for t in CHECK_TIMES_S:
        target = t * RATE // MARK_STEP + 1
        at = next((i for i in range(start, len(markers)) if markers[i] >= target), None)
        if at is None:
            print(f"FAIL: the capture ends before {t} s")
            rc = 1
            continue
        shown = [i for i, s in enumerate(shows) if s[1] <= at - start]
        if not shown:
            print(f"FAIL: no frame on screen at {t} s")
            rc = 1
            continue
        frame, _, total = shows[shown[-1]]
        after = shows[shown[-1] + 1:]
        replaced_at = media_ms(after[0][1]) if after else None
        held_ms = None if replaced_at is None else replaced_at - (frame + 1) * 1000.0 / FPS
        why = point_failure(t, frame, held_ms)
        if why is None and total != frame_sum(frame):
            why = "with the wrong sum"
        print(f"{'PASS' if why is None else 'FAIL'}: at {t} s frame {frame} on screen "
              f"(expected {t * FPS} +-{FRAME_TOLERANCE}, or a stall), sum {total}"
              + ("" if why is None else f": {why}"))
        if why is not None:
            rc = 1
    return rc


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    make = sub.add_parser("make")
    make.add_argument("out")
    make.add_argument("--frames", type=int, default=FRAMES, help="frames of video (default %(default)s)")
    sub.add_parser("sums")
    chk = sub.add_parser("check")
    chk.add_argument("serial")
    chk.add_argument("wav")
    args = parser.parse_args()
    if args.cmd == "make":
        with open(args.out, "wb") as f:
            f.write(make_avi(args.frames))
        return 0
    if args.cmd == "sums":
        for f in range(FRAMES):
            print(f, frame_sum(f))
        return 0
    return check(args.serial, args.wav)


if __name__ == "__main__":
    sys.exit(main())
