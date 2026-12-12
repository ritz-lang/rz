# Profiling the greeter's first frame

Where `prism-greeter`'s time goes on Harland, measured with the in-OS
profiler ([`projects/harland/docs/PROFILING.md`](../../harland/docs/PROFILING.md))
and rendered with `rprof`.

## Method

`prism-greeter` is spawned by `prism-session`, and the kernel profiles only
a process's own children, so `/bin/prof` cannot attach to it in a running
session. `/test/greeter_frame` (`src/greeter_frame.ritz`) runs the greeter's
own code with no display instead:

| Mode | What one round is |
|---|---|
| `first` | load `/usr/share/indium/indium.xrgb`, cover the 1600x900 output prismd gives with it, lay the Iris greeter out and draw its splash (`greeter/offscreen.ritz`, the app, theme and drawing prism-greeter's host uses) |
| `key` | on a greeter built once and showing the login: type `x`, lay out and draw the damage; rub it out, lay out and draw the damage (two key-to-frames) |

The measurements below were taken before the greeter became an Iris app
(`greeter/app.ritz`), when it painted a canvas of its own and copied it into
each buffer (`copy_area`); they explain that design's costs, not today's.

Each mode repeats for at least 4 s of wall time; `key` runs for nine times
its setup, so most of its samples are keys. Everything prismd does
(composite, scanout) is outside this measurement.

```bash
./rz build rdb                              # rprof
bash projects/prism/tools/profile_greeter.sh [OUT_DIR]   # default out/profile-greeter
MODES=key ACCELS=kvm bash projects/prism/tools/profile_greeter.sh
```

The script builds the OS image (`build_os.sh`, `SKIP_BUILD=1` to reuse it)
and boots `-- run=/bin/prof /test/greeter_frame MODE` once per mode and
accelerator, under TCG and, where QEMU starts under it, KVM. It leaves each
boot's serial log, `rprof` report and callgrind file in OUT_DIR as
`MODE-ACCEL.{log,rprof,callgrind}`. Under KVM with a host PMU the samples
are cycle-overflow (`pmu`); under TCG they are the 100 Hz timer.

## Measurements

The two images are the same tree, except that #5728 (Harland guests at
`-O2` through rllvm) was applied on the second.

| Image | first frame, TCG | first frame, KVM | per key, TCG | per key, KVM |
|---|---|---|---|---|
| base (unoptimised guests) | 49.4 s | 4.18-4.71 s | 5.2 ms | 1.10-1.52 ms |
| with #5728 (`-O2`) | 11.3 s | 2.64 s | 6.0 ms | 0.89 ms |
| `-O2`, splash pre-decoded, fitted once, no re-zeroing | 1.41 s | 0.45 s | | |

The last row is the fix for the findings below: the splash ships as
`indium.xrgb` and is read straight into a picture, the greeter fits the art
and allocates its canvas at its first paint (so at prismd's size, once), and
`calloc` no longer zeroes a block the kernel already zeroed. Its first-frame
top 10 under KVM has no inflate, PNG or `memset` function in it:
`cover_picture` (one call) leads the program's own time at 18%, then
`copy_area`'s per-pixel `Rect.right` and `put_opaque`.

### Quiet-host relogin under TCG (#5816)

The greeter's art decode+fit without a cache (the `prism: art loaded in`
line of the v1 session, `ACCEL=tcg PRISM_STAGES=serial
tools/test_prism_boot.sh`) with #5728 and #5775 landed, five boots on an
idle 16-core host (load 0.8-1.6): 1287, 1292, 1281, 1262, 1271 ms.
Median 1281 ms, spread 1262-1292 ms (30 ms). Under the 2 s target, so
#5728's criterion 1 is met. The earlier 2.0-4.3 s figures were taken at
host load 18-76.

The KVM first frame is the number to watch: TCG time is wall-clock
emulation and moves with the host's load.

## Top 10 by self time: first frame, `-O2`, KVM (294 PMU samples)

| Hits | % | Function | Hottest line | What it is doing |
|---|---|---|---|---|
| 77 | 26.2 | `decode_huffman` | `squeeze/lib/inflate.ritz:232` | inflating the splash PNG's 2.6 MB zlib stream |
| 56 | 19.0 | [outside the program] | | ~10% the kernel (`sys_fs_read` reading the PNG, interrupts), ~9% private functions with no ELF symbol (see below) |
| 24 | 8.2 | `memset` | `ritz/ritzlib/str.ritz:77` | `calloc` zero-filling frame-sized buffers (`vec_zeroed`) that are then overwritten |
| 20 | 6.8 | `Filter_unfilter` | `imaging/lib/png_filter.ritz:65` | undoing the PNG row filters |
| 20 | 6.8 | `cover_picture` | `prism/src/types/picture.ritz:203` | scaling the 1254x1254 art to cover the screen, done twice (hint size, then configured size) |
| 15 | 5.1 | `paeth_predict` | `imaging/lib/png_filter.ritz:37` | the Paeth filter, per byte |
| 12 | 4.1 | `slice8` | | CRC-32 over every PNG chunk |
| 11 | 3.7 | `expand_rgb8` | `imaging/lib/png_decode.ritz:285` | RGB8 rows to an RGBA intermediate |
| 10 | 3.4 | `memcpy` | `ritz/ritzlib/str.ritz:97` | `realloc` growing the decode buffers |
| 8 | 2.7 | `Rect_right` | `prism/src/types/rect.ritz:68` | `copy_area`'s per-pixel bounds |

Under TCG (276 timer samples) the same functions lead in a different order:
`decode_huffman` 15.9%, `cover_picture` 9.4%, `memset` 9.1%,
`paeth_predict` 5.4%, `Picture.from_rgba` 5.4%. Decoding the PNG
(inflate, unfilter, checksums, the RGBA intermediate, the file read) is
about 55% of the first frame.

## Top 10 by self time: key-to-frame, `-O2`, KVM (1258 PMU samples)

| Hits | % | Function | Hottest line | What it is doing |
|---|---|---|---|---|
| 174 | 13.8 | `Rect_right` | `prism/src/types/rect.ritz:68` | `Rect.union` for each pixel's damage, and `copy_area`'s bounds |
| 159 | 12.6 | [outside the program] | | mostly `TrackedFrame.mark` and the scanout helpers, which have no symbol |
| 126 | 10.0 | `Rect_union` | `prism/src/types/rect.ritz:123` | growing the damage box by one pixel |
| 118 | 9.4 | `Rect_bottom` | `prism/src/types/rect.ritz:71` | inside `Rect.union` |
| 98 | 7.8 | `Rect_is_empty` | `prism/src/types/rect.ritz:83` | inside `Rect.union` |
| 44 | 3.5 | `decode_huffman` | `squeeze/lib/inflate.ritz:232` | the one-off setup's PNG decode |
| 39 | 3.1 | `Rect_new` | `prism/src/types/rect.ritz:44` | the 1x1 rect `mark` builds per pixel |
| 28 | 2.2 | `clamp_i64` | `prism/src/backend/scanout.ritz:164` | `mark`'s four clamps per pixel |
| 18 | 1.4 | `RamFrame_pixel` | `prism/src/backend/scanout.ritz:47` | `copy_area` reading the canvas pixel by pixel |
| 16 | 1.3 | `pack_rgba` | `prism/src/api/display_buffer.ritz:52` | `copy_area` writing each pixel |

`TrackedFrame.put` marks every pixel the renderer writes as its own 1x1
damage rect, so about half of a key-to-frame is damage bookkeeping, not
drawing.

### After damage tracking by edges (#5799)

`TrackedFrame` now keeps its damage as four edges that a `put` grows with
compares, and `copy_area` copies whole rows (`RamFrame.row` into
`Surface.put_opaque_row`). Per key: 0.41 ms under KVM (was 0.89 ms) and
2.0 ms under TCG (was 6.0 ms). No `Rect_*` method is in either top 10;
under KVM the top named functions are `TrackedFrame.put` 6.2% and
`RamFrame.put` 5.6% (the pixel writes themselves), under TCG
`GlyphAtlas.coverage` 10.7% and `opaque_rgb` 9.1%. The host twin is
`bench/greeter_key.ritz`.

## Hotspots filed under #5546

1. **#5798**: decoding the splash PNG is ~55% of the first frame. Load
   art pre-decoded at image build time.
2. **#5799** (done): per-pixel damage tracking was ~50% of a key-to-frame.
3. **#5800**: the art is fitted twice (surface hint, then the configured
   size) and every frame-sized buffer is zero-filled before it is
   overwritten.

## Reading the profile: unnamed code

`[outside the program]` is not only the kernel. Splitting its samples by
address (`ip` at or above `0xffff800000000000` is the kernel) shows that
half or more fall inside the program's own text, in stretches with no ELF
symbol and no DWARF line: private methods such as `TrackedFrame.mark` and,
in the unoptimised build, squeeze's `BitWindow` and `Inflated` methods
(16 KB after `DeflateError.code`). `rprof` can only name what the symbol
table names, so treat that row as program time attributed to nothing.
