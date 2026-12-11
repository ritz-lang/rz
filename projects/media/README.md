# media

Media containers for the Ritz stack: an AVI (RIFF) demuxer and a WebM and
Matroska (EBML) demuxer, each listing a file's streams and packets and
reading each packet's payload on demand, so a file is never loaded whole,
and the playback clock that paces video against the audio. It depends on
ritzlib only.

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
| `media.ebml` | `read_element(@&src, at, parent_end) -> Result<Element, EbmlError>`; `Element` (`id`, `at`, `data_at`, `size`, `unknown_size`, `data_end()`); `read_uint`, `read_count`, `read_float`, `string_is` |
| `media.webm` | `webm_open(@&src) -> Result<Webm, WebmError>`; `Webm` (`doc_type`, `timescale`, `duration`, `track_count()`, `track(n)`, `frame_count()`, `frame(i)`, `time_us(pts)`, `seek(track, time_us)`); `read_frame(@&src, @frame, buf)`, `read_codec_private(@&src, @track, buf)`; `Track` (`number`, `kind`, `codec`, `codec_private`, `default_duration_ns`, `codec_delay_ns`), `TrackKind` (`Video(VideoTrack)`, `Audio(AudioTrack)`, `Other`), `Codec`, `Frame` (`track`, `keyframe`, `pts`, `offset`, `size`), `WebmError` (`describe()`) |
| `media.webm_demux` | `webm_demuxer_open(src) -> Result<WebmDemuxer<S>, WebmError>`; `WebmDemuxer` (`next_frame()`, `read(@f, buf)`, `read_private(@track, buf)`, `seek(track, time_us)`, `webm()`) |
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

## How it reads a WebM or Matroska file

`webm_open` checks the EBML header (DocType `webm` or `matroska`, a read
version it knows, IDs of at most 4 bytes and sizes of at most 8), then
reads the Segment: `Info` for the clock (`TimestampScale`, a millisecond
unless the file says, and `Duration`), `Tracks` for each `TrackEntry`, and
every `Cluster`'s block headers into a frame table; `SeekHead`, `Cues`,
`Tags` and the rest are skipped by their size. A `SimpleBlock` carries its
keyframe flag; a `BlockGroup`'s `Block` is a keyframe unless a
`ReferenceBlock` is beside it. Laced blocks (Xiph, EBML or fixed-size) give
a frame each, every one after the first a `DefaultDuration` later. A
frame's `pts` is in the segment's ticks, less its track's `CodecDelay`
rounded to a tick, as ffmpeg reports it. No payload is read until
`read_frame` asks for one.

A Segment or Cluster of unknown size, as a live stream writes them, runs to
the end of the source, or for a cluster to the next segment-level element.
Every size is hostile: an element is accepted only inside its parent
(`Oversized`), a lace only inside its block (`BadBlock`), a block only for
a declared track (`UnknownTrack`). A track whose frames are compressed or
encrypted (`ContentEncodings`) is refused with `Encoded`.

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

`./rz test media` runs `test/` and replays the fuzz corpora. The fixtures
in `test/fixtures` are written by `tools/make_fixtures.py` (AVI) and
`tools/make_webm_fixtures.py` (WebM and Matroska): some by ffmpeg (MJPEG
with PCM, MPEG-4 with a keyframe every 4 frames, VP8 with Vorbis, and MJPEG
with PCM in Matroska), with ffmpeg's own demux of each in a `.framecrc`
file, which the tests compare packet by packet; the rest are small
hand-made files, good and bad.

`./rz fuzz media avi` and `./rz fuzz media webm` run the fuzz targets in
`fuzz/`, seeded with the small fixtures.
