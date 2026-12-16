#!/usr/bin/env python3
"""jamz_reference.py: what jamz should play for a playlist, computed on the host.

The playlist boot test (test_jamz_play_boot.sh playlist) has jamz play
tracks at rates other than 48 kHz, so the capture holds them resampled.
This is the reference it is matched against: each track's PCM put through
the audio package's resampler (projects/audio/lib/resample.ritz and
filter.ritz), re-implemented here from its description, and the tracks
concatenated with nothing between them, as a gapless player plays them.

The algorithm is the same, sample for sample: a polyphase Kaiser-windowed
sinc of 64 taps over a 257-row table interpolated linearly, the instant kept
as an exact fraction, f64 sums in the same order, each output rounded half
to even. Only `sin` differs (libm here, ritzlib.math.trig there), so an
output may land a step away where the sum sits on a rounding boundary: the
test allows one step.

    jamz_reference.py signal OUT.wav [--rate HZ] [--frames N]
        a stereo s16 test track: two tones and a slow sweep, loud from
        its first frame, so the capture's start is found by its level.
    jamz_reference.py resample OUT.s16 TRACK.wav...
        48 kHz s16le stereo: each 16-bit PCM wav resampled, concatenated.
"""

from __future__ import annotations

import argparse
import math
import struct
import sys

OUTPUT_RATE = 48000
HALF_TAPS = 32
TAPS = 64
PHASES = 256
KAISER_BETA = 9.0
BESSEL_EPSILON = 1.0e-12
ROLLOFF = 0.9
S16_MIN = -32768
S16_MAX = 32767
MIN_RATE = 8000
MAX_RATE = 192000


class TrackError(Exception):
    pass


def bessel_i0(x: float) -> float:
    half = x / 2.0
    term = 1.0
    total = 1.0
    k = 1.0
    while True:
        term = term * (half / k) * (half / k)
        total += term
        if term < total * BESSEL_EPSILON:
            break
        k += 1.0
    return total


def sinc(x: float) -> float:
    if x == 0.0:
        return 1.0
    return math.sin(math.pi * x) / (math.pi * x)


def kernel(distance: float, cutoff: float) -> float:
    edge = float(HALF_TAPS)
    if distance <= -edge or distance >= edge:
        return 0.0
    x = distance / edge
    window = bessel_i0(KAISER_BETA * math.sqrt(1.0 - x * x)) / bessel_i0(KAISER_BETA)
    return cutoff * sinc(cutoff * distance) * window


def sinc_table(cutoff: float) -> list[list[float]]:
    """PHASES + 1 rows of TAPS weights, each row summing to 1."""
    rows = []
    for phase in range(PHASES + 1):
        offset = phase / PHASES
        row = [kernel(offset - (tap - HALF_TAPS + 1), cutoff) for tap in range(TAPS)]
        total = 0.0
        for w in row:
            total += w
        rows.append([w / total for w in row])
    return rows


def cutoff_for(rate: int) -> float:
    if rate == OUTPUT_RATE:
        return 1.0
    if rate < OUTPUT_RATE:
        return ROLLOFF
    return ROLLOFF * OUTPUT_RATE / rate


def round_to_s16(x: float) -> int:
    """Nearest, ties to even, saturating: ritzlib's round_half_even `as i16`."""
    return max(S16_MIN, min(S16_MAX, round(x)))


def resample(left: list[int], right: list[int], rate: int) -> list[int]:
    """One track's frames as 48 kHz stereo, interleaved: ceil(n * 48000 / rate) frames."""
    if rate < MIN_RATE or rate > MAX_RATE:
        raise TrackError(f"a rate of {rate} Hz is not supported")
    table = sinc_table(cutoff_for(rate))
    common = math.gcd(rate, OUTPUT_RATE)
    step = rate // common
    den = OUTPUT_RATE // common
    # The stream with HALF_TAPS - 1 frames of silence before it and
    # HALF_TAPS after: input frame f is at index f + HALF_TAPS - 1.
    pad_lo = [0.0] * (HALF_TAPS - 1)
    pad_hi = [0.0] * HALF_TAPS
    ls = pad_lo + [float(s) for s in left] + pad_hi
    rs = pad_lo + [float(s) for s in right] + pad_hi
    end = len(left) + HALF_TAPS
    out: list[int] = []
    pos = 0
    num = 0
    while pos + HALF_TAPS < end:
        position = (num / den) * PHASES
        row = min(int(position), PHASES - 1)
        frac = position - row
        lo = table[row]
        hi = table[row + 1]
        first = pos  # input frame pos - HALF_TAPS + 1, at its padded index
        acc_l = 0.0
        acc_r = 0.0
        for tap in range(TAPS):
            w = lo[tap] + frac * (hi[tap] - lo[tap])
            acc_l += w * ls[first + tap]
            acc_r += w * rs[first + tap]
        out.append(round_to_s16(acc_l))
        out.append(round_to_s16(acc_r))
        num += step
        pos += num // den
        num = num % den
    return out


def read_wav(data: bytes) -> tuple[int, list[int], list[int]]:
    """A 16-bit PCM wav's rate, left and right (mono: the same samples twice)."""
    if len(data) < 12 or data[0:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise TrackError("not a RIFF/WAVE file")
    fmt = None
    pcm = None
    at = 12
    while at + 8 <= len(data):
        tag = data[at:at + 4]
        size = struct.unpack_from("<I", data, at + 4)[0]
        body = data[at + 8:at + 8 + size]
        if tag == b"fmt ":
            fmt = struct.unpack_from("<HHIIHH", body, 0)
        elif tag == b"data":
            pcm = body
        at += 8 + size + (size & 1)
    if fmt is None or pcm is None:
        raise TrackError("no fmt or data chunk")
    code, channels, rate, _, _, bits = fmt
    if code != 1 or bits != 16 or channels not in (1, 2):
        raise TrackError(f"format {code}, {channels} channels, {bits} bits: want 16-bit PCM")
    count = len(pcm) // (2 * channels) * channels
    samples = struct.unpack_from(f"<{count}h", pcm, 0)
    if channels == 1:
        return rate, list(samples), list(samples)
    return rate, list(samples[0::2]), list(samples[1::2])


def write_wav(path: str, rate: int, left: list[int], right: list[int]) -> None:
    pcm = struct.pack(f"<{len(left) * 2}h", *[s for pair in zip(left, right) for s in pair])
    fmt = struct.pack("<HHIIHH", 1, 2, rate, rate * 4, 4, 16)
    body = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", len(pcm)) + pcm
    with open(path, "wb") as f:
        f.write(b"RIFF" + struct.pack("<I", len(body)) + body)


def signal(rate: int, frames: int) -> tuple[list[int], list[int]]:
    """Two tones and a sweep, about -6 dBFS: no clipping after resampling."""
    left = []
    right = []
    for i in range(frames):
        t = i / rate
        sweep = 200.0 + 1800.0 * t
        left.append(int(9000 * math.cos(2 * math.pi * 440.0 * t) + 4000 * math.sin(2 * math.pi * 3150.0 * t)))
        right.append(int(9000 * math.cos(2 * math.pi * 660.0 * t) + 4000 * math.sin(2 * math.pi * sweep * t)))
    return left, right


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sig = sub.add_parser("signal", help="write a stereo s16 test track")
    sig.add_argument("out")
    sig.add_argument("--rate", type=int, default=44100)
    sig.add_argument("--frames", type=int, default=44100)
    res = sub.add_parser("resample", help="the tracks resampled to 48 kHz stereo and concatenated")
    res.add_argument("out")
    res.add_argument("tracks", nargs="+")
    args = ap.parse_args(argv)
    if args.cmd == "signal":
        left, right = signal(args.rate, args.frames)
        write_wav(args.out, args.rate, left, right)
        return 0
    out: list[int] = []
    for path in args.tracks:
        try:
            with open(path, "rb") as f:
                rate, left, right = read_wav(f.read())
            out.extend(resample(left, right, rate))
        except (OSError, TrackError) as e:
            print(f"jamz_reference: {path}: {e}", file=sys.stderr)
            return 1
    with open(args.out, "wb") as f:
        f.write(struct.pack(f"<{len(out)}h", *out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
