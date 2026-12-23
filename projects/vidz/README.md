# vidz

A video player on Prism. vidz plays an MJPEG AVI with PCM audio: each frame
into a Prism surface, the audio through `audio`'s resampler to the HD Audio
output stream, and the video paced against the audio. It is built from
`media` (the AVI demuxer and the playback clock), `imaging` (the MJPEG
decoder) and `audio` (the resampler).

```
vidz FILE.avi
```

vidz is a direct client of prismd. Typed at a shell in a Prism terminal it
asks the session to start it on the file, since only an app the session starts
gets the audio output. Booting with
`-- client=/bin/vidz FILE.avi` (indium's init) runs prismd with vidz as its
one client and powers off when vidz exits. Iris controls (play, pause,
seek) come when vidz moves into an Iris window.

## How it plays

The audio output is the master clock (`media.clock.AvSync`). The player
keeps 250 ms of audio queued ahead of the play position, reading the audio
packets as the queue drains, and asks the clock about each video frame in
turn: it decodes the frame while it is not due, shows it once it is, and
drops it once the next frame is due too. The output's first frame is media
time 0. A frame is sent as far ahead of its time as the screen has been
taking to put one up, smoothed and at most half a frame, so it is on screen
when its audio plays.

| Module | API |
|---|---|
| `vidz.player` | `Player.open(src, out) -> Result<Player, PlayError>`; `play(@&player, @&screen, @&log) -> Result<Summary, PlayError>`; the traits `AudioOut` (queue, queued, wait, finish; with `media.clock.Clock`), `Screen` (show) and `PlayLog` (shown, dropped) |
| `vidz.pcm_feed` | `PcmFeed.new(@format)`: 8- or 16-bit PCM at any rate the resampler takes, mono or stereo, to 48 kHz stereo s16 (`push`, `flush`) |
| `vidz.latency` | `ShowLatency.new(max_lead_us)`: `record(us)` each show's time, `lead_us()` how early to send the next frame |
| `vidz.frame` | `blit(@image, pixels, stride)` into a surface buffer; `frame_sum(@image)`, the checksum the gate compares |

`src/main.ritz` is the Harland program: the HD Audio `PcmStream` as the
`AudioOut`, the Prism surface as the `Screen`, and the serial console as the
`PlayLog`, which prints `vidz: show frame=N played=P sum=S` for each frame
shown.

## Tests

`./rz test vidz` plays `test/fixtures/clip4.avi` (four frames) against fakes:
an output whose clock moves only when the player waits, a screen and a log
that record. The frames must each show within their frame of the audio,
with the pixels they were drawn with, and a clock that wakes late must drop
frames rather than show them late.

`tools/test_vidz_boot.sh` is the QEMU gate (CI's "vidz plays an MJPEG AVI
with audio in sync" step). `tools/vidz_clip.py make` writes its five-second
clip with the standard library alone: grey frames whose 8x8 blocks are each
one flat level, coded as a DC coefficient alone, so every conforming decoder
reproduces them exactly, the frame number in binary across the top, and a
48 kHz stereo track whose right channel numbers every sample. The boot
captures the output to a wav, and `vidz_clip.py check` requires the frames
on screen at 1, 2 and 3 s of the captured audio to be the frames due then,
within one frame, with their expected checksums, and every frame shown
within 40 ms of the audio the capture played at that moment. A loaded host
runs QEMU's audio timer late and the play position then jumps 21-64 ms at
once, so a frame may read up to 100 ms late, at most three in a row; no
frame may be early.
`VIDZ_BOOTS=5` boots five times, each checked.
