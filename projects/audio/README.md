# audio

Audio decoding and resampling for the Ritz stack. Every decoder hands out
interleaved signed 16-bit samples behind one trait, `Decoder`, and the
resampler turns any of them into the one format Harland's HD Audio output
plays: 48 kHz, 16-bit, stereo, little-endian
([`projects/harland/docs/HDA.md`](../harland/docs/HDA.md), `ritzlib.pcm`).
It is a package of its own, not part of ritzlib, and depends only on
ritzlib.

## Using it

```toml
# ritz.toml
[dependencies]
audio = { path = "../audio" }
```

```ritz
import ritzlib.gvec { Vec }
import ritzlib.result { Result }

import audio.convert { ConvertError, decode_to_output }
import audio.wav { WavDecoder }

# `file` is a WAV read by the caller; the result is ready for pcm_play.
fn to_output(file: [u8]) -> Result<Vec<i16>, ConvertError>
    var dec: WavDecoder = match WavDecoder.new(file)
        Ok(d) => d
        Err(e) => return Err(ConvertError.Decode(e))
    decode_to_output(@&dec)
```

| Module | API |
|---|---|
| `audio.decoder` | `trait Decoder` (`format()`, `read(out: [i16])`, `seek(frame)`), `AudioFormat`, `DecodeError` (`describe()`), `MIN_RATE`, `MAX_RATE` |
| `audio.wav` | `WavDecoder.new(bytes) -> Result<WavDecoder, DecodeError>`, a `Decoder` |
| `audio.resample` | `Resampler.new(rate, channels)`, `push(input, @&out)`, `finish(@&out)`; `ResampleError`; `OUTPUT_RATE`, `OUTPUT_CHANNELS` |
| `audio.convert` | `decode_to_output(@&decoder) -> Result<Vec<i16>, ConvertError>` |
| `audio.sample` | `SampleEncoding`, and each encoding's conversion to s16 |
| `audio.filter` | `SincTable`, the resampler's kernel bank |

`Decoder.read` fills the front of the buffer with whole frames and returns
the number of samples written, 0 at the end; `seek` takes a frame index.
A decoder borrows the file's bytes, which must outlive it.

## WAV

PCM at 8 (unsigned), 16, 24 and 32 bits and IEEE float at 32 bits, mono or
stereo, 1 kHz to 768 kHz, in the plain and the WAVE_FORMAT_EXTENSIBLE
`fmt ` layouts. `fmt ` and `data` may come in either order; every other
chunk (LIST, fact, cue, ...) is skipped, with its pad byte when its length
is odd. A `data` chunk that runs past the end of the file is read in whole
frames as far as the file goes.

Every width narrows to s16 by one rule: scaled to the 16-bit range, rounded
to nearest with ties to even, clamped. An 8-bit sample is `(b - 128) * 256`;
a float's full scale 1.0 is 32768 steps, and NaN is silence.

## Resampling

A polyphase windowed-sinc resampler: a Kaiser-windowed (beta 9) sinc
reaching 32 input samples each side of the output instant, tabulated at 256
offsets between two inputs and interpolated linearly between them. The
cutoff is 0.9 of the lower Nyquist frequency, so downsampling does not
alias. The rate ratio is kept as an exact fraction, so the output never
drifts; a stream already at 48 kHz passes through unchanged. Mono is sent
to both channels at full level. Output frame 0 is input frame 0's instant,
and `finish` brings the output to `ceil(frames * 48000 / rate)` frames.

## Tests and fuzzing

```bash
./rz test audio             # unit tests, then the fuzz corpus replayed
./rz fuzz audio wav         # a fuzz campaign against the WAV parser
python3 projects/audio/tools/make_fixtures.py   # regenerate test/fixtures
```

The WAV fixtures and their expected samples (`<name>.s16`) are written by
`tools/make_fixtures.py` from the RIFF layout, not by another decoder. The
resampler is held to what a tone must do: a 1 kHz sine keeps its zero
crossings and its level within 0.1 dB at every supported rate, each output
sample stays within 3 steps of the ideal waveform, and a 40 kHz tone at
96 kHz is rejected by more than 60 dB.
