# Harland HD Audio: one output stream, and Jamz

| | |
|---|---|
| Status | Decided (AGAST #5265, the QEMU slice of epic #5263) |
| Date | 2026-11-30 |
| Audience | Harland kernel, indium |
| Drives | Jamz's tone, streamed gapless and captured by QEMU's wav audiodev |

## Goal

Harland plays PCM on an Intel High Definition Audio controller. The first
bar is one output stream on QEMU (`ich9-intel-hda` + `hda-output`): the
controller leaves reset, a verb walk programs the codec, and Jamz's tone
lands in the captured wav. The same codec path, given the Acer ALC256 and
ThinkPad ALC287 widget graphs, must choose an internal speaker rather than
a mic or a disabled pin. Those machines are not booted in this slice.

Out of scope: a Jamz window on Prism (its own epic), capture, ACP or any
other digital mic, HDMI and DisplayPort audio, jack sensing beyond the pin
default, power management beyond what one playback needs, a mixer daemon,
and compressed file codecs. Jamz plays PCM.

## Target controllers

| Machine | Controller | Codec | Interrupts | IOMMU |
|---|---|---|---|---|
| QEMU (this slice) | ICH9 HDA, PCI class 04:03, BAR0 MMIO | `hda-output`, vendor 0x1af4, id 0x1af40012 when the mixer (the default) is on | MSI (`msi=on\|off\|auto`, default auto). No MSI-X | none in the proof boot |
| chungus (Acer A315-24PT) | later | ALC256 0x10ec0256, subsys 0x10251654. Speaker pin 0x14, headphone pin 0x21 | later | AMD-Vi DMA is untranslated |
| ThinkPad P16 Gen 2 | later | ALC287 0x10ec0287, subsys 0x17aa2304. Speaker pin 0x17 | later | VT-d |
| ASRock X99 | later | ALC1150, ids only, no widget graph yet | later | VT-d identity domain for kernel DMA |

## Decision: where the driver runs

**Decision: a kernel driver.** The HDA controller driver and the codec
bring-up run in ring 0. Verbs, the widget graph, path selection and the
buffer descriptor list are a leaf package with no MMIO, so a later CPL-3
process can link the same bytes. Jamz stays in user space and submits PCM
through one syscall.

### Why not a CPL-3 driver (D8)

D8 (`RING1_DRIVER.md`) gives a ring-1 driver a translated DMA domain. A
boot with no translated domain does not spawn one, and the kernel keeps
the device. The QEMU proof boot has no IOMMU, so a CPL-3 HDA driver would
never be started on the boot that has to play the tone. Kernel DMA is
physical, from `dma_alloc_zeroed`, the same path xHCI uses. When VT-d is
on it identity-maps RAM, so that physical address is the IOVA. This driver
does not allocate a private `vtd_domain` IOVA: that allocator is the
translated domain a CPL-3 driver gets, and it is not installed here.

D9 would put the driver in the process that consumes the samples. The
consumer is Jamz. D8 still wins on this boot, because there is no
translated domain to hand Jamz. The move waits until a boot both has a
translated domain and runs something in user space that owns the
controller. Until then the kernel is the only owner.

## Device model

One PCI function, class multimedia / subclass HDA. The driver claims the
first such function that leaves reset with a codec in `STATESTS`. On the
proof boot that is the ICH9 controller. On a real machine the first
function can be an HDMI codec; this slice does not try the next one, and
it logs the BDF it claimed.

BAR0 is the register block, mapped with `vmm_map_mmio`.

**Reset.** `GCTL.CRST` (bit 0 at 0x08) is cleared, waited out, then set,
and waited out. `STATESTS` (0x0E) then names the codec addresses that
answered.

**CORB and RIRB.** One command ring and one response ring, in a page from
`dma_alloc_zeroed`, sized to the largest of 256, 16 or 2 entries that both
`CORBSIZE` and `RIRBSIZE` support. A command is four bytes; a response is
eight (the 32-bit value plus the response-ex word). `CORBCTL` and `RIRBCTL`
run their DMA engines with bit 1; bit 0 is an interrupt enable in both.
`RINTCNT` is 255 and `RIRBSTS.RINTFL` is cleared before each command, so
the response count never pauses the ring. The hardware writes the response
at the write pointer *after* incrementing it, so the first response lands
at index 1 when reset left the pointer at 0. The driver remembers the last
write pointer and waits until it changes. An unsolicited response
(response-ex bit 4) is skipped. A command that draws no response in about
10 ms fails the playback. The first command and its response are logged,
so a dead codec is visible on the serial line.

Command word: bits 31:28 codec address, 27:20 node id. A 12-bit verb with
an 8-bit payload sits in bits 19:8 and 7:0 (`Get Parameter` 0xF00,
`Set Power` 0x705, `Set Connection Select` 0x701, `Set Pin Widget Control`
0x707, `Set EAPD` 0x70C, `Set Channel Stream Id` 0x706). A 4-bit verb with
a 16-bit payload sits in bits 19:16 and 15:0 (`Set Converter Format` 0x2,
`Set Amplifier Gain/Mute` 0x3). QEMU tells those shapes apart by bits
18:16 being 0x7.

**One output stream.** `GCAP` (0x00) gives the input, output and
bidirectional stream counts. Stream descriptors are numbered inputs first,
then outputs, then bidirectional, so the first output stream is index
`ISS`, and
its registers start at `0x80 + index * 0x20`. A controller that reports no
output stream fails playback. The stream descriptor is reset (`SDCTL.SRST`)
while stopped. The buffer descriptor list, cyclic buffer length, last
valid index and format are programmed before `RUN`.

The stream format for this slice is fixed: 48 kHz, 16-bit, stereo PCM,
stream format word `0x0011` (channel count minus one in bits 3:0, 16-bit
samples in bits 6:4, 48 kHz base, multiplier and divisor 1). The same word
is sent to the DAC with `Set Converter Format`. The stream tag is 1, sent
to the DAC with `Set Channel Stream Id` as `0x10` (tag in bits 7:4,
channel in bits 3:0). QEMU's codec starts its output voice only when the
controller's running stream number matches that tag, and it pulls samples
while `RUN` is set. The buffer is cyclic: while `RUN` stays set the
device plays it lap after lap, so the driver keeps whatever it has not
been given as silence (see Streaming).

**Buffer descriptor list.** Each entry is 16 bytes, little-endian: address
low, address high, length, flags. Bit 0 of flags is interrupt-on-completion,
set on every entry, so each fragment the device finishes is an interrupt
and a writer waiting for room hears it free up. The entries cover the PCM
window exactly: their lengths sum to the window's length, and each address
is the previous plus that length. The addresses are the physical addresses
`dma_alloc_zeroed` returned. Fragment length and the window length are
multiples of 128 bytes. The window is 256 KiB in 32 fragments of 8 KiB,
about 43 ms each.

**Interrupts.** When the function offers MSI and the boot did not ask for
the poll path, the driver enables one MSI message on a vector from
`msix_vector_alloc`, aimed at the BSP, and sets `INTCTL.GIE` plus the
stream's interrupt bit and `SDCTL.IOCE`. `irq_handler` calls `hda_irq`
with that vector. When MSI is absent, or the boot says so, INTx is masked
and the BSP's 100 Hz tick calls the same completion check (`hda_tick`,
after `usb_tick`). QEMU accepts `msi=off` on `ich9-intel-hda`. The proof
boot that must take the tick path also sets `\harland\hda-poll` (command
line word `hda-poll`, flag bit 131072), so the kernel does not enable MSI
even if the capability is still visible.

Both paths run one service function. It acknowledges the completion
bit, reads the link position (`SD_LPIB`), zeroes the bytes the device
consumed since the last call, and moves the stream on: a drain that has
played its queue and its tail stops, a stream that ran dry counts an
underrun, and a device whose position has not moved for half a second
fails the stream. Then it wakes the interrupt wait queue. A writer waiting
for room parks on that queue when its CPU has a process to park, and
spins with interrupts on when it has none (`waitq_can_park`).

All of this state is BSP-owned, like xHCI. The `Pcm*` calls are not
`SYS_LOCAL`, so a call from an AP is forwarded to the BSP. A stream call
masks interrupts around each step the service function also takes, so the
two never interleave. Bring-up runs in `kernel_main` beside `usb_boot`,
after PCI and DMA exist, before user processes.

## Codec path

The leaf turns a widget graph into an output path and the verb list that
makes that path play. The kernel fills the graph from `Get Parameter` /
`Get Connection List` / `Get Config Default`. Host tests fill it by parsing
a Linux `/proc/asound` codec dump, including the real ALC256 and ALC287
dumps under `docs/hardware/` and a dump of QEMU 10.2 `hda-output` (mixer
on) taken from `hw/audio/hda-codec-common.h`. One selector serves both.

A widget is a node id, its capability word, pin capability, pin default,
up to eight connection-list entries, and the output-amp step count when
it has an output amp. Sixty-four nodes cover these codecs. The graph is
about 2 KiB and lives only for bring-up. The walk is `hda_abi.codec`'s
`walk_codec`, which sends commands through the driver's `CodecLink`; the
host tests walk a fake codec that answers from the dumps.

An output pin is a pin widget with the output capability, whose pin-default
device is speaker, headphone or line-out, and whose connectivity is not
"none". The disabled-pin pattern `0x411111f0` is connectivity none and
loses. An input-only pin (a mic, a line-in) loses because it has no output
capability. Among the pins that remain, a speaker beats a headphone, and
a headphone beats a line-out; the same device keeps the lowest node id.

QEMU's only pin is a green line-out (node 3, default `0x00004010`,
capability output, connection `{2}`). That is the output this slice plays.
The real codecs have speakers, and the selector takes those:

| Graph | Pin | DAC | Why the others lose |
|---|---|---|---|
| QEMU `hda-output` | 0x03 line-out | 0x02 | no other pin |
| ALC256 | 0x14 fixed internal speaker | 0x02, the only connection | 0x21 is the front headphone; 0x12 and 0x19 are input-only |
| ALC287 | 0x17 fixed internal speaker | 0x02, the first audio output in `{0x02, 0x03, 0x06, 0x08}` | 0x14 is output-capable but default `0x411111f0`; 0x21 is the headphone jack; 0x19 is a mic |

The DAC is the first analog audio-output widget in the pin's connection
list. A mixer or selector in that list is walked, and an audio input is
not. A digital converter (capability bit 9) is not the DAC. Each widget on
the walk that has more than one connection gets `Set Connection Select`
for the child that stays on the path.

The verb list, in order:

1. `Set Power State` D0 on the audio function group and on every widget on the path.
2. `Set Connection Select` where the list has more than one entry.
3. `Set Amplifier Gain/Mute` on every widget with an output amp: output,
   left and right, mute clear, gain equal to the amp's step count (its
   loudest legal step). A muted amp is silence. QEMU's DAC step count is
   `0x4a`; the pin has no output amp, and a gain verb is not sent to it.
   QEMU applies the pin control it already holds (`OUT_EN`, `0x40`) and
   logs anything else.
4. `Set Pin Widget Control`: output enable, plus headphone enable when the
   pin capability says the pin can drive a headphone.
5. `Set EAPD` payload `0x02` when the pin capability has EAPD. QEMU's
   line-out has none. ALC256 pin 0x14 has it. ALC287 pin 0x17 does not.
6. `Set Converter Format` `0x0011` and `Set Channel Stream Id` `0x10` on
   the DAC.

## PCM API

The format is only the one stream format above: signed 16-bit
little-endian, stereo, interleaved, 48 kHz, a frame 4 bytes. A length that
is not whole frames is `Errno.Inval`. No device is `Errno.NoDev`. A bad
user pointer is `Errno.Fault`.

`PcmOpen` and `PcmPlay` need the AUDIO capability (`CAP_TYPE_AUDIO`, 24)
with WRITE, and answer `Errno.Perm` without it. init holds it (index 13,
generation 14 of its bootstrap table); a console session inherits a
session's copy, and a Prism app gets one only when its registry line lists
`audio`. The other calls need only the open stream.

### Streaming

One output stream, owned by the process that opened it:

| Call | Number | Does |
|---|---|---|
| `PcmOpen()` | 0xB0D | Takes the stream: reset, programmed, silent, RUN clear. `Errno.Busy` while another live process has it; a stream whose owner has exited is taken over. |
| `PcmWrite(buf, len, mode)` | 0xB0E | Queues bytes behind what is queued and returns how many it took. The first bytes set RUN. `PcmWriteMode.Wait` takes every byte, parking while the ring is full; `Poll` takes what fits now, maybe 0. |
| `PcmStatus(*PcmStatus)` | 0xB0F | Frames played since open, frames queued, and underruns. |
| `PcmClose(mode)` | 0xB10 | `PcmCloseMode.Drain` plays the queue and then a tail of silence before clearing RUN; `Drop` stops now. The stream is closed either way. |

The ring is the 256 KiB PCM window, about 1.4 s. `hda_abi.pcm_ring`
keeps its arithmetic: the bytes written, the bytes the device has played
(the link position, unwrapped once a lap), the run of offsets each write
lands in and each service call consumed. Everything outside the queued
bytes is silence: the service function zeroes what the device consumed,
so a device that outruns the writer plays silence, never the last lap
again. When that happens the stream counts an underrun and moves the
write position to the device's, so the next write plays next. The stream
keeps running through silence until it is closed, or until its owner has
exited, which the service function checks only while the stream is dry.

The drain's tail is 16 KiB of silence. Clearing RUN throws away whatever
the codec still holds: QEMU's `hda-output` buffers up to 8 KiB, and its
timer mode drops that buffer when the stream stops. A drain without the
tail lost the last ~10 ms of a stream (479497 of 480000 frames). The
tail is `PCM_DRAIN_TAIL_FRAMES` in `ritzlib.harland.abi`: a player that
closes with `Drop` once its audio has played (jamz's window, which gives
the output back between tracks) waits until `played` is that far past
the end of its audio, or it loses the same frames.

Every machine that plays this output runs the codec with
`use-timer=off` (`tools/hda_qemu.sh`, the one device definition `make
shell`, `make prism`, their gate boots and the HDA boot test share). In
QEMU's default timer mode the codec feeds its 8 KiB buffer at exactly the
guest clock's rate, starting empty, and adds only 1-4 ms a callback when
the buffer runs low (`hda_audio_adjust`), so a real-time backend
(pipewire, pa) underflows from the stream's first chunk until the buffer
catches up. That was jamz's stutter: the trace of a 200 ms tone shows the
buffer below half full (`pos -4096` to `-1084`) for the whole tone. With
`use-timer=off` the codec takes each chunk from DMA as the backend asks,
and the ring keeps the backend fed.

### One buffer

```text
pcm_play(buf, len) -> bytes played, or -errno
```

`Syscall.PcmPlay` is 234: open, write all of `buf`, drain and close, for
the caller. Any length of whole frames plays; the ring refills as it goes.

### ritzlib

`ritzlib.pcm` wraps both: `pcm_play(pcm) -> Result<i64, Errno>`, and
`pcm_open() -> Result<PcmStream, Errno>` with `write` (poll), `write_all`
(wait), `status`, `drain` and `close`. A `PcmStream` dropped while open is
closed without draining. In the kernel each handler checks the user
range, makes it a slice, and maps the driver's `StreamError` to the errno
once.

### Jamz

`/bin/jamz FILE...` plays WAV, FLAC, MP3 and Ogg Vorbis files, picked by their
header (`audio.probe`) and resampled to 48 kHz stereo as they are read
(`audio.convert.OutputReader`). Each file is a track (`jamz.file`) that
the deck pumps in 50 ms blocks into `jamz.device`'s `StreamSink`, a
`PcmSink` over the `PcmStream`, so one track follows another with no gap;
jamz drains the stream and exits, or names the file and the error and
exits 1 on a file it cannot play. On a terminal, space pauses, the arrows
seek and turn the volume, n and p skip and q quits (`jamz.controls`); the
status line (`[1/3] Title  1:07 / 3:25`) goes to stderr. It never powers
the machine off. `jamz --raw` writes the PCM to stdout instead, which is
how `jamz.linux` plays on a Linux host (`| aplay -f dat`).

The marked tone of the HDA boot test is a 1 kHz sine from a 65-entry
quarter-wave table in the leaf (a recurrence drifts), indexed by the
frame's phase rounded to the nearest of 256 steps a cycle, so the peak and
the zero crossings are exact and blocks written one after another join
without a seam.

The HDA boot test's init is `/test/jamz_boot`. It streams ten seconds of
the marked tone in 100 ms writes: the sine on the left and each frame's
index (from 1, mod 2^16) on the right. It prints the stream's status,
drains, and calls `AcpiPoweroff`, which pid 1 is allowed to do, so
QEMU's shutdown finalizes the wav header. `tools/wav_continuity.py` then
reads the capture: every one of the 480000 frames, once and in order, and
the left channel a continuous tone.

The player's tests are in the `prismd` boot suite (`tools/boot_suite.sh
prismd`, `make test-prismd-suite`; `tools/boot_suites.md`), whose boot
records the output to one wav, cut at each test's end. `jamz-mp3` has
`/test/jamz_play_boot` play the audio package's 48 kHz MP3 fixture through
jamz's player loop. `wav_continuity.py` then finds the file's decode in the
recording: every frame, once and in order, each sample within one step of
FFmpeg's decode, the reference the MP3 decoder is held to.

`jamz-playlist` plays a two-track playlist, a WAV then a FLAC, both at
44.1 kHz, so both are resampled. `tools/jamz_reference.py` makes the WAV
and the reference: each track's PCM through a Python port of the audio
package's resampler, the two concatenated with nothing between them. It
equals `jamz.linux --raw`'s output sample for sample, so the recording must
hold it exactly: a gap, a repeat or a lost frame at the join is a mismatch.
`jamz-window` plays the same two from its window.

## Code layout

| Path | Contents |
|---|---|
| `projects/harland/hda_abi/` | Leaf package, no MMIO and no kernel imports. `verbs.ritz` and `caps.ritz` are the register map, the verbs, the command word and the capability decoders HWINV shares. `stream.ritz` is the stream descriptor registers. `ring.ritz` is the CORB/RIRB bookkeeping behind `RirbMemory`; `codec.ritz` walks a codec behind `CodecLink`. `output.ritz`, `graph.ritz`, `bdl.ritz`, `pcm_ring.ritz` and `pcm.ritz` are the playback path: set-command payloads, the widget graph and path selection, the buffer descriptor list, the PCM ring's arithmetic, and the sine filler. Host tests live in its `test/`, against fakes of both traits. |
| `kernel/src/drivers/hda/hda.ritz` | PCI probe, reset, the rings and the stream, MSI or the tick, the stream calls and `hda_pcm_play`. |
| `kernel/src/drivers/hda/hw.ritz` | The BAR0 register window, the DMA pages and the RIRB view: the driver's only raw access. |
| `kernel/src/syscall/runtime/pcm.ritz` | The `PcmPlay`, `PcmOpen`, `PcmWrite`, `PcmStatus` and `PcmClose` handlers: the user range checked, the errno mapped. |
| `projects/ritz/ritzlib/pcm.ritz` | `pcm_play` and `PcmStream`, the user-side `Result` wrappers. |
| `projects/jamz/` | The CLI player, `/bin/jamz`, and the HDA boot test's init, `/test/jamz_boot`. |
| `tools/hda_qemu.sh` | The QEMU HD Audio devices every machine carries. |
| `tools/wav_continuity.py` | Reads a captured wav: gaps, drops and repeats, to the frame. |

## What a later slice adds

Audible playback on the Acer, the X99 and the ThinkPad; HDMI; capture; a
translated DMA domain and a CPL-3 owner once D8 allows it; a Jamz GUI on
Prism.
