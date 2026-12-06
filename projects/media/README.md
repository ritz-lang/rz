# media

Media containers for the Ritz stack. Today: an AVI (RIFF) demuxer that
lists a file's streams and packets and reads each packet's payload on
demand, so a file is never loaded whole, and the playback clock that
paces video against the audio. It depends on ritzlib only.

## Using it

```toml
# ritz.toml
[dependencies]
media = { path = "../media" }
```

```ritz
import ritzlib.result { Result }
import ritzlib.strview { StrView }

import media.avi { AviError, Packet }
import media.demux { demuxer_open }
import media.source { FileSource, SourceError }

fn play(path: StrView) -> Result<(), AviError>
    let file: FileSource = match FileSource.open(path)
        Ok(f) => f
        Err(e) => return Err(AviError.Io(SourceError.Io(e)))
    var d = demuxer_open<FileSource>(file)?
    var buf: [65536]u8 = [0; 65536]
    d.seek(0, 1000000)                      # resume video at its keyframe before 1 s
    loop
        let p: Packet = match d.next_packet()
            Some(p) => p
            None => break
        let payload: [u8] = d.read(@p, @buf)?
        decode(p.stream, p.pts, payload)
    Ok(())
```

| Module | API |
|---|---|
| `media.source` | `ByteSource` (`size()`, `read_at(offset, buf)`), `FileSource.open(path)`, `MemSource.new(bytes)`, `SourceError` |
| `media.avi` | `avi_open(@&src) -> Result<Avi, AviError>`; `Avi` (`header`, `stream_count()`, `stream(n)`, `packet_count()`, `packet(i)`, `seek(stream, time_us)`, `indexed`); `read_packet(@&src, @packet, buf)`; `Stream` (`kind`, `scale`, `rate`, `sample_size`, `time_us(pts)`), `StreamKind` (`Video(VideoFormat)`, `Audio(AudioFormat)`, `Other`), `Packet` (`stream`, `keyframe`, `pts`, `offset`, `size`), `AviError` (`describe()`) |
| `media.demux` | `demuxer_open(src) -> Result<Demuxer<S>, AviError>`; `Demuxer` (`next_packet()`, `read(@p, buf)`, `seek(stream, time_us)`, `avi()`) |
| `media.riff` | `FourCC`, `fourcc("movi")`, `Chunk`, `read_chunk`, `read_list_type`, `read_fourcc` |
| `media.clock` | `Clock` (`played()`, `rate()`: an audio sink's position); `AvSync.new(clock, frame_us, coding)`; `AvSync` (`frame_action(frame)`, `audio_started(time_us)`, `pause()`, `resume()`, `seek(keyframe_us)`, `end_of_stream(end_us)`, `position_us()`, `state()`, `audio_wanted()`, `clock()`); `Coding`, `VideoFrame`, `FrameAction`, `PlayState`, `SyncError` |

## How it reads a file

`avi_open` reads the `hdrl` list (the `avih` main header, then a `strh` and
`strf` per stream: BITMAPINFOHEADER for video, WAVEFORMATEX for audio) and
builds a packet table: from `idx1` when there is one, with its keyframe
flags and offsets counted from the `movi` code or from the start of the
file, else by walking the chunk headers of `movi` (into `LIST rec `
groups), taking every chunk as a keyframe. No payload is read until
`read_packet` asks for one; the table holds 40 bytes a packet, up to
`MAX_PACKETS`.

A packet's `pts` counts its stream's ticks of `scale / rate` seconds: one a
chunk, or one per `sample_size` bytes for audio that has a sample size, so
PCM audio counts samples. `Avi.seek` finds the last keyframe of a stream at
or before a time.

Every size in the file is hostile. A chunk is accepted only inside its
parent (`Oversized`), the RIFF only inside the source (`Truncated`), each
`idx1` entry only inside `movi` (`BadIndex`), each chunk's stream only when
the header declares it (`UnknownStream`), and bytes after the RIFF are
refused (`TrailingData`). OpenDML files are read while their data fits the
first RIFF (`indx` and `odml` are skipped); a file that goes on in a
`RIFF AVIX` part, as files past 1 GiB do, is refused with `OpenDml`.

## The playback clock

The audio is the master: `AvSync` turns the sink's count of played samples
into media time, anchored by `audio_started` where the audio resumes. Each
video frame asks `frame_action`: `Wait` until it is due, `Show` while it is
less than a frame late, and once the next frame is due too it is dropped:
`Skip` for an `Intra` codec (MJPEG), `DecodeOnly` for a `Chained` one, and
for a `Keyframed` one (MPEG-4, VP8) a late non-keyframe skips the frames up
to the next keyframe, which is still decoded. `pause` freezes the position
and `audio_wanted`; `seek` holds video (`Hold`) until the audio is anchored,
then the frames from the keyframe up to the audio are dropped and the next
shows within a frame. `end_of_stream` says when the state turns `Ended`.

## Tests

`./rz test media` runs `test/` and replays the fuzz corpus. The fixtures
in `test/fixtures` are written by `tools/make_fixtures.py`: two by ffmpeg
(MJPEG with PCM, and MPEG-4 with a keyframe every 4 frames), with ffmpeg's
own demux of each in `<name>.framecrc`, which the tests compare packet by
packet; the rest are small hand-made files, good and bad.

`./rz fuzz media avi` runs the fuzz target in `fuzz/avi.ritz`, seeded with
the small fixtures.
