# The session's text face

The terminal, the session and the unlock prompt draw JetBrains Mono NL
Regular (SIL OFL; the file and its licence are in `angelo/fonts`) at 1:1:
one coverage level is one screen pixel. The face is rasterized at run
time, at any pixel size, by angelo's `MonoFont` (`angelo/src/mono.ritz`)
from the TrueType file the image ships at `/share/fonts/JetBrainsMonoNL-Regular.ttf` (`MONO_FONT_PATH` in
`src/term/font.ritz`; `harland/tools/mkinitramfs.py` packs it into every
image). The session picks a size by the frame's width, so the same grid reads
well on a small frame and on a desktop monitor.

| Frame width | Size | Cell | Grid at the size |
|---|---|---|---|
| 1280 or under | `SMALL_PX`, 14px | 10x21 | — |
| above 1280 | `LARGE_PX`, 16px | 11x23 | 145x39 at 1600x900, 174x46 at 1920x1080 |

`LARGE_AT` in angelo's `src/mono.ritz` is the switch, `px_for` the choice
and `MonoFont.face_for` the face it names. Any other size is one
`MonoFont.face(px)` away (clamped to `MIN_PX..MAX_PX`).

## Zoom

A terminal pane zooms its text with Ctrl+`=` (or `+`, or the keypad's +) to
grow it a pixel, Ctrl+`-` (or the keypad's -) to shrink it, and Ctrl+0 to
return to the size its width picks. Shift is ignored. The size stays within
`ZOOM_MIN_PX..ZOOM_MAX_PX` (10..32, `src/term/zoom.ritz`); `ScreenFaces`
holds a face for every size in that range, so a zoom is a lookup. The grid
and the shell's pty are re-laid at the new cell, and a size the user chose
survives a resize of the surface. `prismterm` and the session's panes both
zoom; the keys never reach the shell.

## The cell

The cell is not a padded box chosen by hand. `MonoFont` derives it from the
font's metrics at the size:

- width: the advance of `M` rounded up, plus one pixel of side bearing;
- height: the ascender and the descender, each rounded up, plus one pixel
  below the baseline, so a descender never touches the next row.

Every glyph of a size is rasterized into that one cell, its origin on the
cell's left edge and its baseline the rounded-up ascender below the top, so
the grid is dense: no cell carries padding a screen could spend on another
column.

## The cache

A size is rasterized the first time it is asked for, every glyph at once
(printable ASCII, Latin-1, box drawing, block elements, geometric shapes and
U+FFFD), into a table of 16 coverage levels, two pixels per byte, high nibble
first, row-major. The `MonoFont` keeps the table; a `Face` is a view of one
size's table and its cell, so the `MonoFont` must outlive its faces. Asking
for a size again returns the cached table.

Box drawing (U+2500-257F) and block elements (U+2580-259F) are drawn by
angelo's `src/cell_art.ritz` rather than taken from the font: the font's
glyphs stop short of the cell's edges, and these must tile without a gap.

## How close it is to FreeType

The face was baked by FreeType (through Pillow) at 16 and 18px until the
runtime rasterizer replaced it. Those two tables are kept, only as the
reference angelo's `src/mono_test.ritz` measures the rasterizer against
(`src/mono_data.ritz`; no binary imports it): the cells match exactly, the
outline glyphs' mean coverage difference stays under `MEAN_DIFF_MAX` and each
glyph's under `GLYPH_MEAN_DIFF_MAX`.

Coverage is exact: each pixel's level is the area of it the outline covers
(`angelo/src/raster/coverage.ritz`), not a count of samples.

Before it rasterizes a glyph, angelo fits it to the pixel rows the way
FreeType's light autohinter does (`angelo/src/raster/hint.ritz`): the
baseline, x-height, capitals, ascender and descender go to whole rows, round
letters lose the overshoot that would blur them, and a stem keeps its
thickness, at least a row, with a side on or near a row. Without it a
one-pixel bar (`_`, `-`, the arms of `E`) straddles two rows at half ink and
reads as a grey smear. Nothing is hinted horizontally.

An Iris app's text (`AngeloFace`, `iris/lib/core/text.ritz`) goes through the
same fit, with the font's unrounded advances and the pen on quarter pixels.

`python3 projects/iris/tools/text_proof.py --out PNG` draws one line at 12,
14, 16 and 18px and measures it. Each size is four rows: the baked face, the
terminal's, an app's, and FreeType's light hinting with fractional advances.
[`text_proof.png`](../../iris/docs/text_proof.png) is that picture, and
[`text_proof_before.png`](../../iris/docs/text_proof_before.png) the same
with 4 samples a pixel, only flat edges snapped and app text unhinted at
whole-pixel advances. The mean difference on 0..255, over the pixels either
row inks:

| Size | Terminal against baked: before | now | App against FreeType: before | now |
|---|---|---|---|---|
| 12px | 22.0 | 4.4 | 115.6 | 4.7 |
| 14px | 22.4 | 5.7 | 122.5 | 3.7 |
| 16px | 21.8 | 5.8 | 131.7 | 4.3 |
| 18px | 22.8 | 7.9 | 141.3 | 5.3 |

Two things the comparison leaves alone. The table's 16 levels are at most
8 of 255 from the true coverage, as the baked table's were. Ink is blended in
the screen's own encoding, as the baked face was and as most desktops do: in
linear light the regular weight reads as bold on a dark background and as
thin on a light one.

## Reading a screen back

The host tools that turn a prism frame back into text read the same face:
angelo's `mono-face TTF PX` prints a size's cell and packed table, and
`indium/tools/prism_session.py` (the boot harness) and
`tools/render_preview.py --session` build and run it. A preview at a given
frame size is one command:

```bash
python3 projects/prism/tools/render_preview.py --session --width 1920 --height 1080
```

It writes `output/session_preview.ppm` and `.png` with the frame's own grid.
