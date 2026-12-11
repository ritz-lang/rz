#!/usr/bin/env python3
"""wav_continuity.py: is a captured stream continuous, with no gap or repeat?

QEMU's `-audiodev wav` writes what the HD Audio codec handed it. A stutter
is a run of silence inside the tone (a gap), or a jump in the waveform
where samples went missing or were played twice (a drop or a repeat).

Two signals, one per mode:

  tone   the left channel is jamz's 1 kHz sine (hda_abi.pcm.write_sine).
         Each sample is predicted from the two before it by the sine
         recurrence; a residual above JUMP_LIMIT is a discontinuity.
  ramp   the right channel counts frames from 1, +1 a frame, wrapping at
         2^16 (jamz_boot's marked tone, hda_abi.pcm.write_marked_sine_at).
         Any other step is a drop or a repeat, found to the frame; a
         capture that does not begin at 1 lost the stream's start.

  match  the capture holds --reference, raw s16le stereo PCM (what jamz
         played, decoded on the host), each sample within --max-diff
         steps: after however much silence the codec began with, every
         frame, once and in order.

In tone mode the active region runs from the first sample louder than
SILENCE to the last; in ramp mode from the first non-zero frame to the
last. Findings name the frame's index in the file. Silence inside it longer than GAP_FRAMES frames is a gap.

    wav_continuity.py tone|ramp WAV [--frames N] [--tolerance PCT]
    wav_continuity.py match WAV --reference S16 [--max-diff N]

Prints one line per finding and a verdict; exits 0 when continuous (and,
with --frames, within PCT percent of N frames long), 1 when not, 2 when the
file is not a 16-bit PCM wav.
"""

from __future__ import annotations

import argparse
import math
import struct
import sys
from dataclasses import dataclass, field

RATE_HZ = 48000
TONE_HZ = 1000
# Residual of the sine recurrence on the 256-step table tone stays under
# ~1700 (half a table step of phase error on two terms); a gap's edge or a
# dropped run jumps by thousands.
JUMP_LIMIT = 4000
SILENCE = 64
GAP_FRAMES = 4
RAMP_MOD = 65536
MAX_FINDINGS = 20
# A sample this loud or louder starts a stream: the codec's silence is 0,
# and a decode within --max-diff of the reference may differ by a step.
START_LEVEL = 3


@dataclass
class Capture:
    rate: int
    channels: int
    left: list[int]
    right: list[int]


@dataclass
class Verdict:
    frames: int = 0                 # frames in the active region
    first: int = 0                  # its first frame in the file
    findings: list[str] = field(default_factory=list)
    breaks: int = 0                 # every discontinuity, listed or not

    def note(self, msg: str) -> None:
        self.breaks += 1
        if len(self.findings) < MAX_FINDINGS:
            self.findings.append(msg)


class WavError(Exception):
    pass


def read_wav(data: bytes) -> Capture:
    """The 16-bit PCM in a RIFF/WAVE image, split into left and right."""
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise WavError("not a RIFF/WAVE file")
    off = 12
    fmt = None
    pcm = None
    while off + 8 <= len(data):
        cid = data[off:off + 4]
        size = struct.unpack_from("<I", data, off + 4)[0]
        body = data[off + 8:off + 8 + size]
        if cid == b"fmt " and len(body) >= 16:
            fmt = struct.unpack_from("<HHIIHH", body, 0)
        elif cid == b"data":
            pcm = body
        off += 8 + size + (size & 1)
    if fmt is None or pcm is None:
        raise WavError("no fmt or data chunk")
    audio_fmt, channels, rate, _byte_rate, align, bits = fmt
    if audio_fmt != 1 or bits != 16 or channels not in (1, 2) or align != channels * 2:
        raise WavError(f"format {audio_fmt}, {channels} ch, {bits}-bit")
    frames = len(pcm) // align
    samples = struct.unpack_from(f"<{frames * channels}h", pcm, 0)
    left = list(samples[0::channels])
    right = list(samples[1::channels]) if channels == 2 else list(left)
    return Capture(rate=rate, channels=channels, left=left, right=right)


def active_region(xs: list[int]) -> tuple[int, int]:
    """[first, last) of the samples louder than SILENCE; (0, 0) if none."""
    loud = [i for i, x in enumerate(xs) if abs(x) > SILENCE]
    if not loud:
        return 0, 0
    return loud[0], loud[-1] + 1


def find_gaps(xs: list[int], lo: int, hi: int, v: Verdict, rate: int) -> None:
    run = 0
    for i in range(lo, hi):
        if abs(xs[i]) <= SILENCE:
            run += 1
            continue
        if run > GAP_FRAMES:
            start = i - run
            v.note(f"gap: {run} silent frames at frame {start} ({start / rate:.4f} s)")
        run = 0


def check_tone(cap: Capture, v: Verdict) -> None:
    xs = cap.left
    lo, hi = active_region(xs)
    v.first, v.frames = lo, hi - lo
    if v.frames == 0:
        v.note("no tone: the capture is silent")
        return
    find_gaps(xs, lo, hi, v, cap.rate)
    coeff = 2.0 * math.cos(2.0 * math.pi * TONE_HZ / cap.rate)
    for i in range(lo + 2, hi):
        residual = xs[i] - (coeff * xs[i - 1] - xs[i - 2])
        if abs(residual) > JUMP_LIMIT:
            v.note(f"jump: residual {residual:.0f} at frame {i} ({i / cap.rate:.4f} s)")


def check_ramp(cap: Capture, v: Verdict) -> None:
    # The marked stream's first frame is frame 1 (right channel 1), so
    # every frame of it holds a non-zero sample: the region is exact.
    loud = [i for i in range(len(cap.left)) if cap.left[i] != 0 or cap.right[i] != 0]
    if not loud:
        v.note("no ramp: the capture is silent")
        return
    lo, hi = loud[0], loud[-1] + 1
    v.first, v.frames = lo, hi - lo
    xs = cap.right
    if xs[lo] != 1:
        v.note(f"start: the capture begins at stream frame {xs[lo] % RAMP_MOD}, not 1")
    for i in range(lo + 1, hi):
        step = (xs[i] - xs[i - 1]) % RAMP_MOD
        if step != 1:
            kind = "repeat" if step == 0 or step > RAMP_MOD // 2 else "drop"
            v.note(f"{kind}: step {step if step <= RAMP_MOD // 2 else step - RAMP_MOD} "
                   f"at frame {i} ({i / cap.rate:.4f} s)")


def read_s16_stereo(data: bytes) -> tuple[list[int], list[int]]:
    """Raw s16le stereo PCM, split into left and right."""
    frames = len(data) // 4
    samples = struct.unpack_from(f"<{frames * 2}h", data, 0)
    return list(samples[0::2]), list(samples[1::2])


def first_loud(left: list[int], right: list[int]) -> int:
    """The first frame with a sample of START_LEVEL or louder; -1 if none."""
    for i, (a, b) in enumerate(zip(left, right)):
        if abs(a) >= START_LEVEL or abs(b) >= START_LEVEL:
            return i
    return -1


def check_match(cap: Capture, ref_left: list[int], ref_right: list[int], max_diff: int,
                v: Verdict) -> None:
    ref_lo = first_loud(ref_left, ref_right)
    cap_lo = first_loud(cap.left, cap.right)
    if ref_lo < 0:
        v.note("the reference is silent")
        return
    if cap_lo < 0:
        v.note("no stream: the capture is silent")
        return
    start = cap_lo - ref_lo
    if start < 0:
        v.note(f"start: the capture's sound begins {-start} frames before the reference's could")
        return
    v.first = start
    for i in range(len(ref_left)):
        at = start + i
        if at >= len(cap.left):
            v.note(f"short: the capture ends at reference frame {i} of {len(ref_left)}")
            return
        dl = cap.left[at] - ref_left[i]
        dr = cap.right[at] - ref_right[i]
        if abs(dl) > max_diff or abs(dr) > max_diff:
            v.note(f"differs: reference frame {i} (file frame {at}) is off by {dl}, {dr}")
        v.frames += 1


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("mode", choices=("tone", "ramp", "match"))
    ap.add_argument("wav")
    ap.add_argument("--frames", type=int, default=0, help="the frames the tone should last")
    ap.add_argument("--tolerance", type=float, default=1.0, help="percent of --frames")
    ap.add_argument("--reference", help="match: the raw s16le stereo PCM the capture must hold")
    ap.add_argument("--max-diff", type=int, default=0, help="match: steps a sample may differ by")
    args = ap.parse_args(argv)
    if args.mode == "match" and not args.reference:
        ap.error("match needs --reference")
    try:
        with open(args.wav, "rb") as f:
            cap = read_wav(f.read())
    except (OSError, WavError) as e:
        print(f"FAIL: {args.wav}: {e}")
        return 2
    v = Verdict()
    if args.mode == "match":
        try:
            with open(args.reference, "rb") as f:
                ref_left, ref_right = read_s16_stereo(f.read())
        except OSError as e:
            print(f"FAIL: {args.reference}: {e}")
            return 2
        check_match(cap, ref_left, ref_right, args.max_diff, v)
    else:
        (check_tone if args.mode == "tone" else check_ramp)(cap, v)
    for msg in v.findings:
        print(msg)
    if v.breaks > len(v.findings):
        print(f"... {v.breaks - len(v.findings)} more")
    print(f"{args.mode}: {v.frames} frames ({v.frames / cap.rate:.4f} s) from frame {v.first}, "
          f"{cap.rate} Hz, {v.breaks} discontinuities")
    ok = v.breaks == 0
    if args.frames > 0:
        slack = args.frames * args.tolerance / 100.0
        if abs(v.frames - args.frames) > slack:
            print(f"FAIL: {v.frames} frames, want {args.frames} within {args.tolerance}%")
            ok = False
    print("PASS: continuous" if ok else "FAIL: not continuous")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
