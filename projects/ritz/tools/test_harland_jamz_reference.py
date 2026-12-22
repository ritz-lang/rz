"""harland/tools/jamz_reference.py computes what jamz plays for a playlist.

The prismd boot suite's jamz-playlist and jamz-window
(harland/tools/suite_checks.py) match QEMU's capture against it sample for sample, so it must be the
audio package's resampler exactly. The digests pinned here are of
`jamz.linux --raw` playing the same generated tracks; the other cases hold
the properties projects/audio/test/test_resample.ritz holds the Ritz
resampler to, and show the gate's match catches a gap at the join.
"""

from __future__ import annotations

import hashlib
import importlib.util
import struct
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

TOOLS = Path(__file__).resolve().parents[3] / "projects" / "harland" / "tools"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"harland_{name}", TOOLS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def jr():
    return _load("jamz_reference")


@pytest.fixture(scope="module")
def wc():
    return _load("wav_continuity")


# sha256 of `jamz.linux --raw` on `jamz_reference.py signal --rate R --frames N`.
JAMZ_DIGESTS = [
    (44100, 2205, "3573ef2f67c0428633e69becdf901eb87be4e2dc9d6fc3428a4a1c3b8a53e901"),
    (22050, 1000, "1d8cb0addce7e7f027a6d9d8b95c3530b39a01bf8d44c1beeb38025b5ede3a99"),
]


@pytest.mark.parametrize("rate,frames,digest", JAMZ_DIGESTS, ids=[str(r) for r, _, _ in JAMZ_DIGESTS])
def test_resample_is_what_jamz_plays_byte_for_byte(jr, tmp_path, rate, frames, digest):
    track = tmp_path / "t.wav"
    out = tmp_path / "ref.s16"
    assert jr.main(["signal", str(track), "--rate", str(rate), "--frames", str(frames)]) == 0
    assert jr.main(["resample", str(out), str(track)]) == 0
    assert hashlib.sha256(out.read_bytes()).hexdigest() == digest


def test_48k_is_unchanged_and_mono_goes_to_both_channels(jr):
    left = [0, 1000, -2000, 32767, -32768, 5]
    right = [7, -7, 300, 0, 12, -1]
    out = jr.resample(left, right, 48000)
    assert out[0::2] == left and out[1::2] == right
    mono = jr.resample(left, left, 48000)
    assert mono[0::2] == mono[1::2] == left


def test_length_is_the_rounded_up_ratio_and_a_constant_stays_constant(jr):
    assert len(jr.resample([0] * 1000, [0] * 1000, 44100)) == 1089 * 2
    assert len(jr.resample([0] * 1000, [0] * 1000, 96000)) == 500 * 2
    assert jr.resample([], [], 44100) == []
    flat = jr.resample([1000] * 2000, [1000] * 2000, 44100)
    middle = flat[200:-200]
    assert set(middle) == {1000}


def test_unsupported_rates_and_formats_are_refused(jr, tmp_path):
    with pytest.raises(jr.TrackError, match="7000 Hz"):
        jr.resample([0], [0], 7000)
    bad = tmp_path / "bad.wav"
    bad.write_bytes(b"RIFF\x04\x00\x00\x00WAVX")
    assert jr.main(["resample", str(tmp_path / "o.s16"), str(bad)]) == 1


def test_the_match_catches_a_gap_at_the_join(jr, wc, tmp_path, capsys):
    a_l, a_r = jr.signal(44100, 4410)
    b_l, b_r = jr.signal(44100, 2205)
    ref = jr.resample(a_l, a_r, 44100) + jr.resample(b_l, b_r, 44100)
    joined = len(jr.resample(a_l, a_r, 44100))
    (tmp_path / "ref.s16").write_bytes(struct.pack(f"<{len(ref)}h", *ref))

    def capture(samples: list[int]) -> Path:
        lead = [0] * 960            # the codec's silence before the stream
        path = tmp_path / "cap.wav"
        jr.write_wav(str(path), 48000, lead + samples[0::2], lead + samples[1::2])
        return path

    args = ["--reference", str(tmp_path / "ref.s16"), "--max-diff", "0"]
    assert wc.main(["match", str(capture(ref)), *args]) == 0
    gap = ref[:joined] + [0] * 2 * 48 + ref[joined:]
    assert wc.main(["match", str(capture(gap)), *args]) == 1
    assert f"reference frame {joined // 2}" in capsys.readouterr().out
