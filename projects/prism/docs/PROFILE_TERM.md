# Profiling the terminal

Where the Prism terminal's time goes on Harland, measured with the in-OS
profiler ([`projects/harland/docs/PROFILING.md`](../../harland/docs/PROFILING.md))
and rendered with `rprof`.

## Process model

`make prism` boots `mode=prism`, which runs `/bin/prism_session`, the v1
desktop. The VT parser, the cell grid and the renderer of every pane run
inside that one process; each pane's `rzsh` is a child on its own pty. So
only the `rzsh` processes show up as processes, and that is intended
([`ARCHITECTURE_V2.md`](ARCHITECTURE_V2.md), "Boot: the broker channel",
step 5): `mode=prism` stays the default until M3 gives the split session its
window manager. `mode=prism-v2` runs `prismd` and `prism-session`, which
spawns `/bin/prismterm` as a process per pane; it is the target
architecture, not what boots today.

## Method

`/test/term_frame` (`src/term_frame.ritz`) runs the terminal's own code with
no display; `tools/profile_term.sh` boots it under `/bin/prof` once per mode
and accelerator (`bash projects/prism/tools/profile_term.sh [OUT_DIR]`,
needs `./rz build rdb`). Each mode repeats for at least 4 s.

| Mode | What one round is |
|---|---|
| `cat` | 1 MiB of 58-byte text through `Cells.write` in 4 KiB reads, one paint per 64 KiB, at 1600x900 |
| `ls` | the same for 1 MiB of short path lines, as `ls -R` prints them |
| `scroll` | one line at the bottom of a full screen and a paint after each (a whole-screen scroll per frame) |
| `key` | a key typed into a real `/bin/rzsh` on a pty behind a `TermApp`, and the frame that shows its echo; then a rub-out |
| `v2cat` | `cat` on the v2 path: each paint is `TermApp`'s (`paint_grid`) into one of the pane's two buffers in `Theme.terminal()` (translucent), then prismd's `Scene` composite of its damage over an opaque wallpaper into a `RamFrame` |
| `v2scroll` | `scroll` on the v2 path, the same way |

`cat`, `ls` and `scroll` paint the grid into one frame, as the v1 session
does; the v2 modes use the rig `bench/term_app.ritz` and
`test/test_term_perf.ritz` share (`src/term/glass.ritz`), and both
stream the same text. All but `key` feed bytes from memory, so they measure
the parser, grid, renderer and compositor without the pty and the shell.
They are not a measurement of `cat` of a file through `rzsh`.

### Reading the profiles

A profile covers the whole process, start-up included: `term_frame` loads
the font and `ScreenFaces.from_font` rasterises every zoom size's glyphs
before the first round. That is `scanline_fill_antialiased`
(`angelo/src/raster/fill.ritz`), `push_levels`, `Ring.covers`,
`Diagonals.covers` and the rest of `angelo/src/raster` and `cell_art`, called
from `rasterize_into`: a fixed cost of about 100 samples under KVM, 13-21% of
a 4 s mode and most of `key`, which parks between keys. It is listed below
as "start-up" and is not a per-frame cost.

Two profiler defects hid most of the steady state before these numbers were
taken: `rld` wrote no local symbols, so every private function and generic
instance of a Harland program was `[outside the program]` (34-40% of the v1
modes), and `rprof`'s tables held 256 addresses, so up to 40% of a run's
samples were "not counted". Both are fixed; every run below counted every
sample. A generic instance (`ptr_read$Option_Painted`, `Span$Cell_fill`) is
named, but its source line is its instantiating module's, not the generic's.

## Measurements

`profile_term.sh`, one VM at a time on a shared 48-core host. KVM is the
range of three passes at load 19-26; a fourth pass at load 36 ran up to 2x
slower (`cat` 1.91 s, `v2scroll` 212 ms) and is left out. TCG is one pass
and moves with the host's load. The `key` row is one later pass at load 45:
`key` parks on the pty for the echo, as prismterm's loop does, so it has no
polling interval in it.

| Mode | KVM | TCG |
|---|---|---|
| `cat` 1 MiB | 0.92-0.99 s (1.0-1.1 MiB/s) | 2.75 s |
| `ls` 1 MiB | 1.17-1.21 s | 3.51 s |
| `scroll`, per line | 5.5-5.9 ms | 13.2 ms |
| `key`, per key-to-echo | 0.68 ms | 6.5 ms |
| `v2cat` 1 MiB | 2.82-3.20 s | 8.81 s |
| `v2scroll`, per line | 124-140 ms | 333 ms |

A v2 frame that scrolls costs 20-25 times a v1 one: the pane is
translucent, so every scrolled line damages the whole surface and prismd
re-blends all 1600x900 pixels of it over the wallpaper. These are a debug
build's numbers (the image is `debug`), and they are not comparable with the
tables this document held before: compare runs of one image, taken one at a
time.

## Top of the profile by self time, KVM (PMU samples)

Every function at 5% or more, then the next few. Start-up is the
rasterisation above.

`cat` (701 samples)

| % | Function | Where |
|---|---|---|
| 15.4 | `memcpy` (from `memmove`) | `ritzlib/str.ritz:78`, the word loop; called by `Span<u32>.copy_from` from `Surface.fill`'s row copies (`angelo/src/surface.ritz:121`) and `Renderer.refresh` (`prism/src/term/render.ritz:335`) |
| 6.6 | `Pen.ink` | `angelo/src/surface.ritz:193`, from `Surface.glyph` |
| 6.1 | `scanline_fill_antialiased` | start-up |
| 4.6 | `Grid.write_text` | `prism/src/term/grid.ritz:85` |
| 3.7 | `Surface.row_words` | `angelo/src/surface.ritz:161` |
| 3.6 | `ptr_read$Option_Painted` | `Vec<Option<Painted>>.set` in `Renderer.refresh` (`prism/src/term/render.ritz:326`) |
| 3.6 | `mix_premultiplied` | `angelo/src/pixel.ritz` |
| 3.3, 3.3 | `memmove`, `copy_split` | `ritzlib/str.ritz` |

Start-up all told: 17%.

`ls` (688 samples)

| % | Function | Where |
|---|---|---|
| 24.9 | `memcpy` (from `memmove`) | `ritzlib/str.ritz:78`, as in `cat` |
| 8.6 | `Span$Cell_fill` | `Grid.erase` (`prism/src/term/grid.ritz:122`): `Cell.blank()` written into each new line, cell by cell |
| 8.4 | `scanline_fill_antialiased` | start-up |
| 2.8 | `ptr_read$Option_Painted` | as in `cat` |

Start-up all told: 21%.

`scroll` (661 samples)

| % | Function | Where |
|---|---|---|
| 33.1 | `memcpy` (from `memmove`) | `ritzlib/str.ritz:78`: `Surface.move_rows_up` (`angelo/src/surface.ritz:126`), 5.7 MB per frame |
| 15.0 | `ptr_read$Option_Painted` | `Vec<Option<Painted>>.get`/`.set` in `Renderer.scroll_up` (`prism/src/term/render.ritz:374-378`) |
| 7.3 | `scanline_fill_antialiased` | start-up |
| 4.1 | `Renderer.scroll_up` | `render.ritz:374` |
| 3.6 | `Renderer.at` | `render.ritz:341` |
| 3.5 | `Vec$Option_Painted_set` | `Renderer.scroll_up` |

Start-up all told: 18%.

`key` (246 samples): start-up 58% (`scanline_fill_antialiased` 22.0,
`Diagonals.covers` 6.1, `Ring.covers` 5.7), the kernel on the program's
behalf 6.1 (`[outside the program]`: pty reads and sleeps), then nothing
over 3%. A key's echo is not a hotspot.

`v2cat` (782 samples)

| % | Function | Where |
|---|---|---|
| 22.0 | `over` | `prism/src/prismd/blend.ritz:30` (hot: lines 37-38, 79) |
| 14.5 | `div255` | `angelo/src/pixel.ritz:34-36`, from `over` and `blend_over` |
| 9.1 | `copy_opaque` | `prism/src/prismd/blend.ritz:24`, the wallpaper's row under the pane (`draw_surface_row`, `scene.ritz:1092`) |
| 6.3 | `scanline_fill_antialiased` | start-up |
| 5.5 | `memcpy` (from `memmove`) | `ritzlib/str.ritz:78` |
| 4.1 | `RamFrame.write_row` | `prism/src/backend/scanout.ritz:85` |
| 3.2 | `blend_over` | `prism/src/prismd/blend.ritz:11` |

`v2scroll` (2868 samples)

| % | Function | Where |
|---|---|---|
| 35.3 | `over` | `prism/src/prismd/blend.ritz:30` (line 79 13.0, 37 8.3) |
| 22.3 | `div255` | `angelo/src/pixel.ritz:34-36`, from `over` and `blend_over` |
| 12.1 | `copy_opaque` | `prism/src/prismd/blend.ritz:24` (line 71), the wallpaper |
| 7.3 | `RamFrame.write_row` | `prism/src/backend/scanout.ritz:92` |
| 5.6 | `blend_over` | `prism/src/prismd/blend.ritz:11` |
| 4.7 | `memcpy` (from `memmove`) | `ritzlib/str.ritz:78`: `Surface.move_rows_up` on the pane's buffer |
| 3.6 | `Backdrop.fill_row` | `prism/src/prismd/backdrop.ritz:33` |
| 3.6 | start-up | |

Under TCG the shares hold: `v2scroll` blend 75.2% and `move_rows_up` 2.3%;
`scroll` `memcpy` 26.1% and `Renderer.scroll_up` 13.5%; `ls` `memcpy`
19.5%.

## The two numbers M4.10 reads

On the v2 path, a scrolled line under KVM (three passes):

| | share of `v2scroll` |
|---|---|
| prismd's blend: `blend_over`, `over`, `div255` | **63.2%** (60.1, 60.3 in earlier passes) |
| `Surface.move_rows_up` (its `memmove` and `memcpy`) | **4.8%** (4.4, 5.3) |

The rest of the compositor's pass is the wallpaper copy under the pane
(`copy_opaque` 12.1%), the frame store (`RamFrame.write_row` 7.3%) and the
backdrop (3.6%): 86% of a v2 scroll is the composite, and the pixel move
the terminal does is a twentieth of it. In `v2cat`, which composites once
per 64 KiB, blend is 39.6% and the pixel move 7.5%.

## Hotspots over 5%

1. **prismd's blend** (`prism/src/prismd/blend.ritz` `over`/`blend_over`,
   `angelo/src/pixel.ritz` `div255`): 63% of `v2scroll`, 40% of `v2cat`. A
   translucent pane damaged whole is re-blended whole, per pixel with three
   divides.
2. **The wallpaper copy and frame store under it** (`copy_opaque`,
   `RamFrame.write_row`): 19% of `v2scroll`.
3. **`memcpy`'s word loop** (`ritzlib/str.ritz:78`, 8 bytes an iteration in
   the debug image): 33% of `scroll` through `Surface.move_rows_up`, 15-25%
   of `cat` and `ls` through `Surface.fill`'s row copies; 5% of the v2 modes.
4. **`Renderer.scroll_up`** (`prism/src/term/render.ritz:374`): the painted
   records follow a scroll one `Option<Painted>` at a time through
   `Vec.get`/`.set`, 26% of `scroll` with `Renderer.at` and the generic
   instances. The grid's own scroll is a ring (`Grid.scroll_up`); the
   records are not.
5. **`Grid.erase`'s `Span<Cell>.fill`** (`grid.ritz:122`): 8.6% of `ls`.
6. **`Pen.ink`** (`angelo/src/surface.ritz:193`): 6.6% of `cat`, the
   glyph blit's inner loop.
7. **Start-up rasterisation** (`ScreenFaces.from_font`): 13-21% of each
   4 s mode, once per process.

## The glyph blit

`Surface.glyph` (`angelo/src/surface.ritz`) used to read every pixel of a
cell through a bounds-checked `coverage_level` call (two for bold).
It now skips a glyph row with no ink after one scan of its bytes
(`GlyphRow.is_blank`), and reads each remaining pixel's nibble inline
(`GlyphRow.level` is `[[always_inline]]`, which holds in the debug build the
image uses). A `Pen` holds the 16 shades; the renderer keeps one and blends
them again only when a glyph's paper or ink differs from the last one's. The
pixels painted are unchanged; `surface.ritz`'s tests compare every look
(regular, bold, italic, bold italic) pixel by pixel against a model built
from `Face.coverage`.

`cat` under KVM, `profile_term.sh` with `MODES=cat ACCELS=kvm`, one VM at a
time on the same host:

| | per 1 MiB round | blit share of samples |
|---|---|---|
| before | 576 ms | 22% (`coverage_level` 11.8, `Surface.glyph` 8.3, blend 2.2) |
| after (3 runs) | 481, 502, 492 ms | 13% (`Pen.ink` 5.0, `is_blank` 2.2, blend 3.8, the rest under 1) |

A round is about 15% faster. rprof does not name `Pen.ink` and
`GlyphRow.is_blank` (they show as `[outside the program]`), so their share
is read from the `Surface.glyph -> [outside the program]` call edges at
those lines. The per-glyph blend (`mix_premultiplied`, `div255`: 3.8%) is
now the largest part of the blit: every cell of a `cat` has the same paper
and ink, so a renderer that kept its `Pen` across cells would remove it.

The renderers now keep their `Pen` (prism's `Renderer`, buddhafinger's
`Raster`), so a `cat` in one colour blends once. Same method, runs taken one at
a time on another host:

| | per 1 MiB round | blend samples |
|---|---|---|
| a `Pen` per glyph | 1038 ms | 16 of 613 (`mix_premultiplied` 1.3% and its calls from outside the program) |
| a kept `Pen` (2 runs) | 870, 902 ms | none |
Runs vary by up to 5% on an idle host; a second VM on the host at the same
time slows a run by 40%, so compare runs taken one at a time.

