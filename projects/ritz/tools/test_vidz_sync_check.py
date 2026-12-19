#!/usr/bin/env python3
"""The vidz boot gate's A/V sync rule (projects/vidz/tools/vidz_clip.py).

A frame is in sync within 40 ms of its audio. On a loaded host the audio
clock moves in 21.3 ms bursts, two or three at once, so a frame may read late
by up to 100 ms for at most three frames in a row; never early. The rule
must pass what loaded gate hosts produced and still fail a player that does
not pace its frames against the audio.

Run with:
    python3 -m pytest projects/ritz/tools/test_vidz_sync_check.py -q
"""

from __future__ import annotations

import importlib.util
import struct
import sys
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from case_table import assert_rows  # noqa: E402

VIDZ_CLIP = HERE.parents[1] / "vidz" / "tools" / "vidz_clip.py"
QUANTUM = 1024                      # the HD Audio position's step on a loaded host, in frames
# train-4-00421107aba0-1, failed by the 40 ms rule alone: frame -> ms late.
GATE_STALLS_MS = {30: 57.3, 32: 62.7, 40: 41.3, 41: 44.0, 42: 68.0, 118: 52.0}


def load_vidz_clip():
    spec = importlib.util.spec_from_file_location("vidz_clip_under_test", VIDZ_CLIP)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # The frame's number stands in for its checksum: the rule under test is
    # the timing, and the real sum costs seconds a clip in Python.
    module.frame_sum = lambda f: f
    return module


def paced(vc, late_ms):
    """(frame, skew_ms) for every frame shown one position step late, but
    the frames `late_ms` names, shown that late."""
    step_ms = QUANTUM * 1000.0 / vc.RATE
    return [(f, late_ms.get(f, step_ms)) for f in range(vc.FRAMES)]


def write_capture(vc, path, lead_silence=480):
    """A capture of the clip's audio after `lead_silence` frames of silence:
    the right channel carries the clip's marker."""
    data = bytearray(struct.pack("<hh", 0, 0) * lead_silence)
    for i in range(vc.FRAMES * vc.SAMPLES_PER_FRAME):
        data += struct.pack("<hh", 0, i // vc.MARK_STEP + 1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(vc.CHANNELS)
        w.setsampwidth(2)
        w.setframerate(vc.RATE)
        w.writeframes(bytes(data))


def write_serial(vc, path, played_of, dropped=()):
    """A serial log showing every frame but those `dropped` at the play
    position `played_of(f)`."""
    lines = ["vidz: playing /test/vidz/clip.avi, 160x120"]
    for f in range(vc.FRAMES):
        if f in dropped:
            lines.append(f"vidz: drop frame={f}")
        else:
            lines.append(f"vidz: show frame={f} played={played_of(f)} sum={f}")
    path.write_text("\n".join(lines) + "\n")


def test_sync_rule(tmp_path, capsys):
    vc = load_vidz_clip()

    def rule(late_ms, want):
        failures = vc.sync_failures(paced(vc, late_ms))
        assert len(failures) == len(want), failures
        for failure, words in zip(failures, want):
            assert all(w in failure for w in words), failure

    # check(), end to end over a capture and a serial log.
    wav = tmp_path / "out.wav"
    write_capture(vc, wav)

    def position_after(frame, late_frames):
        at = frame * vc.SAMPLES_PER_FRAME + late_frames
        return -(-at // QUANTUM) * QUANTUM

    def gate_stalls(f):
        return position_after(f, round(GATE_STALLS_MS.get(f, 0) * vc.RATE / 1000))

    def unpaced(f):
        return f * vc.RATE // 200          # shown as decoded, 5 ms apart

    def behind(f):
        return position_after(f, 60 * vc.RATE // 1000)

    def boot(played_of, want_rc):
        serial = tmp_path / "serial.log"
        write_serial(vc, serial, played_of)
        assert vc.check(str(serial), str(wav)) == want_rc

    # train-9-a5a940bf7da2-1: frame 24 shown 52 ms late, 25..27 skipped to
    # catch up, so frame 23 was on screen at 1 s.
    def train_9(f):
        return position_after(f, round((52.0 if f == 24 else 0) * vc.RATE / 1000))

    def three_frames_behind(f):
        return position_after(f, 3 * vc.SAMPLES_PER_FRAME)

    def point_check(played_of, dropped, want_line):
        serial = tmp_path / "serial.log"
        write_serial(vc, serial, played_of, dropped)
        capsys.readouterr()                # the rows before this one's output
        rc = vc.check(str(serial), str(wav))
        out = capsys.readouterr().out
        assert want_line in out, out
        assert rc == (1 if want_line.startswith("FAIL") else 0), out

    run_of_four = {f: 45.0 for f in range(60, 64)}
    two_runs_of_three = {f: 45.0 for f in (60, 61, 62, 64, 65, 66)}
    assert_rows(lambda body, args: body(*args), [
        ("unloaded", (rule, ({}, []))),
        ("gate stalls", (rule, (GATE_STALLS_MS, []))),
        ("separate stalls", (rule, (two_runs_of_three, []))),
        ("later than a stall", (rule, ({60: 100.1}, [("frame 60", "stall")]))),
        ("early", (rule, ({60: -40.1}, [("frame 60", "early")]))),
        ("run longer than a stall", (rule, (run_of_four, [("frames 60..63", "3 in a row")]))),
        ("a boot with the gate's host stalls passes", (boot, (gate_stalls, 0))),
        ("a player that does not pace fails", (boot, (unpaced, 1))),
        ("a player a stall behind throughout fails", (boot, (behind, 1))),
        ("a stall at 1 s the stall rule allows passes the point check",
         (point_check, (train_9, {0, 25, 26, 27}, "PASS: at 1 s frame 23"))),
        ("a player three frames late fails the point check",
         (point_check, (three_frames_behind, (), "FAIL: at 1 s frame 21"))),
        ("a run of frames skipped past a stall fails the point check",
         (point_check, (gate_stalls, set(range(23, 31)), "FAIL: at 1 s frame 22"))),
    ])
