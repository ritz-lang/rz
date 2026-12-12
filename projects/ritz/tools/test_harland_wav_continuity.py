"""harland/tools/wav_continuity.py finds a gap, a drop and a repeat.

The HDA boot tests (harland/tools/test_hda_boot.sh) judge QEMU's captured
wav with it, so a stutter in the stream fails the boot. These cases build
the wav in memory: a clean tone and ramp pass, and each kind of break is
found where it was made.
"""

from __future__ import annotations

import importlib.util
import math
import struct
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

TOOL = Path(__file__).resolve().parents[3] / "projects" / "harland" / "tools" / "wav_continuity.py"


@pytest.fixture(scope="module")
def wc():
    spec = importlib.util.spec_from_file_location("harland_wav_continuity", TOOL)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _wav(left: list[int], right: list[int], rate: int = 48000) -> bytes:
    pcm = b"".join(struct.pack("<hh", a, b) for a, b in zip(left, right))
    fmt = struct.pack("<HHIIHH", 1, 2, rate, rate * 4, 4, 16)
    body = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", len(pcm)) + pcm
    return b"RIFF" + struct.pack("<I", len(body)) + body


def _sine(frames: int) -> list[int]:
    return [int(round(32767 * math.sin(2 * math.pi * 1000 * i / 48000))) for i in range(frames)]


def _ramp(frames: int, start: int = 1) -> list[int]:
    return [((start + i) % 65536) - 65536 if (start + i) % 65536 >= 32768 else (start + i) % 65536
            for i in range(frames)]


def _run(wc, tmp_path: Path, mode: str, left: list[int], right: list[int], *extra: str):
    path = tmp_path / "cap.wav"
    path.write_bytes(_wav(left, right))
    return wc.main([mode, str(path), *extra])


def _breaks():
    """(name, mode, left, right, extra args, what the report must say)."""
    tone = _sine(4800) + [0] * 480 + _sine(4800)
    s = _sine(9600)
    dropped = s[:4800] + s[4813:]
    r = _ramp(20000)
    repeated = r[:10000] + r[9520:]
    skipped = r[:10000] + r[10096:]
    late = _ramp(5000, start=40)
    n = 9600
    short_r = ([0] * 300 + _ramp(n))[:-1]
    short_l = ([0] * 300 + _sine(n))[:-1]
    return [
        ("silent gap", "tone", tone, tone, (), "gap: 481 silent frames at frame 4800"),
        ("dropped samples", "tone", dropped, dropped, (), "jump:"),
        ("short tone", "tone", _sine(9000), _sine(9000), ("--frames", "9600"), "want 9600 within 1.0%"),
        ("repeated run", "ramp", _sine(len(repeated)), repeated, (), "repeat: step -479 at frame 10000"),
        ("skipped run", "ramp", _sine(len(skipped)), skipped, (), "drop: step 97 at frame 10000"),
        ("lost start", "ramp", _sine(5000), late, (), "begins at stream frame 40, not 1"),
        ("one frame short", "ramp", short_l, short_r, ("--frames", str(n), "--tolerance", "0"),
         f"want {n} within 0.0%"),
    ]


def test_continuous_captures_pass_and_each_break_is_found_where_it_was_made(wc, tmp_path, capsys):
    n = 9600
    tone = [0] * 500 + _sine(n) + [0] * 700
    assert _run(wc, tmp_path, "tone", tone, tone, "--frames", str(n)) == 0
    # Across the ramp's 2^16 wrap, with silence around it, counted exactly.
    m = 70000
    left = [0] * 300 + _sine(m) + [0] * 300
    right = [0] * 300 + _ramp(m) + [0] * 300
    assert _run(wc, tmp_path, "ramp", left, right, "--frames", str(m), "--tolerance", "0") == 0
    capsys.readouterr()
    for name, mode, left, right, extra, said in _breaks():
        assert _run(wc, tmp_path, mode, left, right, *extra) == 1, name
        out = capsys.readouterr().out
        assert said in out, (name, out)
    path = tmp_path / "x.wav"
    path.write_bytes(b"nope")
    assert wc.main(["tone", str(path)]) == 2, "not a wav"


def _s16(left: list[int], right: list[int]) -> bytes:
    return b"".join(struct.pack("<hh", a, b) for a, b in zip(left, right))


def _match_cases():
    """(name, capture left, capture right, max diff, exit status). The
    reference is a sine on the left and a ramp on the right, 4800 frames."""
    ref_l, ref_r = _sine(4800), _ramp(4800, 100)
    near_l = [x - (1 if x > 0 else -1) if i % 3 == 0 else x for i, x in enumerate(ref_l)]
    off_by_2 = ref_l[:1000] + [ref_l[1000] - 2] + ref_l[1001:]
    dropped = ref_l[:2000] + ref_l[2001:] + [0]
    return [
        # jamz play's boot test: the decoded file after the codec's silence,
        # each sample within 1 step.
        ("found after leading silence", [0] * 777 + near_l + [0] * 300,
         [0] * 777 + ref_r + [0] * 300, 1, 0),
        ("a sample off by 2", [0] * 50 + off_by_2, [0] * 50 + ref_r, 1, 1),
        ("a dropped frame", [0] * 50 + dropped, [0] * 50 + ref_r, 1, 1),
        ("the end cut off", [0] * 50 + ref_l[:4000], [0] * 50 + ref_r[:4000], 1, 1),
        ("a silent capture", [0] * 1000, [0] * 1000, 1, 1),
    ]


def test_match_finds_the_reference_or_says_where_it_differs(wc, tmp_path, capsys):
    ref = tmp_path / "ref.s16"
    ref.write_bytes(_s16(_sine(4800), _ramp(4800, 100)))
    for name, left, right, max_diff, want in _match_cases():
        got = _run(wc, tmp_path, "match", left, right, "--reference", str(ref),
                   "--max-diff", str(max_diff))
        out = capsys.readouterr().out
        assert got == want, (name, out)
        assert ("PASS" in out) == (want == 0), (name, out)
