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
| `ls` | the same for 1 MiB of short path lines, as `ls -R /` prints them |
| `scroll` | one line at the bottom of a full screen and a paint after each (a whole-screen scroll per frame) |
| `key` | a key typed into a real `/bin/rzsh` on a pty behind a `TermApp`, and the frame that shows its echo; then a rub-out |

`cat`, `ls` and `scroll` feed bytes from memory, so they measure the parser,
grid and renderer without the pty and the shell. They are not a measurement
of `cat` of a file through `rzsh`. The numbers below were taken with 79-byte
`cat` lines; the source's line is now 58 bytes to fit the line limit, which
changes bytes per line, not the per-byte costs.

## Measurements

| Mode | TCG | KVM |
|---|---|---|
| `cat` 1 MiB | 4.17 s (0.24 MiB/s) | 1.16 s (0.86 MiB/s) |
| `ls` 1 MiB | 4.90 s (0.20 MiB/s) | 1.64 s (0.61 MiB/s) |
| `scroll`, per line | 67.6 ms | 23.2 ms |
| `key`, per key-to-echo | 10.2 ms | 10.1 ms |

TCG is wall-clock emulation and moves with the host's load. The `key` time
is the same under both accelerators and far above the work done: the PMU
profile has 53 samples in 4 s and a third of them are outside the program,
so the loop is waiting (it polls the pty with `sleep_ms(1)` between reads).
Read it as an upper bound set by that wait, not as the cost of a key; the
echo is not a hotspot.

## Top of the profile by self time, KVM (PMU samples)

`cat` (457 samples)

| % | Function | Line |
|---|---|---|
| 51.4 | `memmove` | `ritzlib/str.ritz:134-136` |
| 13.1 | `coverage_level` | `angelo/src/surface.ritz:189-194` |
| 9.8 | `Surface.glyph` | `angelo/src/surface.ritz:152-168` |
| 6.6 | [outside the program] | |
| 5.9 | `mix_premultiplied` | `angelo/src/pixel.ritz:47-49` |
| 3.9 | `Grid.write_text` | `prism/src/term/grid.ritz:85` |
| 1.8 | `memcpy` | |
| 1.1 | `div255` | |
| 0.7 | `premultiply` | |
| 0.4 | `lean_of` | |

`ls` (490 samples): `memmove` 72.4, [outside] 8.8, `Surface.glyph` 3.5,
`Grid.write_text` 3.3, `coverage_level` 2.7, `mix_premultiplied` 1.6,
`memcpy` 1.2, `Cell.blank` 1.2, `scanline_fill_antialiased` 0.8,
`Cells.write` 0.6.

`scroll` (459 samples): `memmove` 88.5 (line 130 alone 73.9), [outside]
2.6, `scanline_fill_antialiased` 1.3, `coverage_level` 1.1,
`mix_premultiplied` 0.9, `Renderer.render` 0.7, `Surface.glyph` 0.7,
`div255` 0.4, `push_levels` 0.4, `ActiveEdgeTable.add` 0.4.

`key` (53 samples): `memmove` 45.3, [outside] 32.1,
`scanline_fill_antialiased` 9.4, `Diagonals.covers` 3.8, then single hits.

Under TCG the same functions lead: `memmove` 37.4% of `cat` (`Surface.glyph`
25.6%), 62.3% of `ls` and 85.9% of `scroll`.

## Findings

`memmove` (`ritzlib/str.ritz`, a loop of one byte per iteration) is the
terminal's cost: half of `cat`, most of `ls` and nine tenths of a scrolling
screen. Its callers are `Surface.move_rows_up`, which moves the whole frame
for every scrolled line, and the grid's row moves. The glyph blit
(`coverage_level`, `Surface.glyph`, `mix_premultiplied`) is the next 25% of
`cat`. The parser itself (`Cells.write`, `Parser.*`) is under 1%.

## Hotspots over 5%

1. **#6310**: `memmove` is a byte loop (51-88% on `cat`, `ls`, `scroll`).
2. **#6311**: the glyph blit was 25% of `cat`. Done: see "The glyph blit"
   below.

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

