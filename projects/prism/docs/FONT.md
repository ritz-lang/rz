# The session's text face

The terminal and the login draw JetBrains Mono NL Regular (SIL OFL,
`fonts/OFL.txt`) at 1:1: one coverage level is one screen pixel. The session
picks a baked face by the frame's width, so the same grid reads well on a
small frame and on a desktop monitor.

| Frame width | Face | Point size | Cell | Grid at the size |
|---|---|---|---|---|
| 1280 or under | small | 16px | 11x23 | — |
| above 1280 | large | 18px | 12x26 | 129x32 at 1600x900, 156x39 at 1920x1080 |

`LARGE_AT` in angelo's `src/mono.ritz` is the switch. A screen wider than it
draws the large face; the boot's 1600x900 GOP mode and a 1920x1080 desktop
both do.

## The cell

The cell is not a padded box chosen by hand. `tools/bake_font.py` reads the
font's metrics and derives it:

- width: the advance rounded up, plus one pixel of side bearing;
- height: the ascender and the descender, plus one pixel below the baseline,
  so a descender never touches the next row.

The baked cells are `FONT_CELL_W_*` / `FONT_CELL_H_*` in
angelo's `src/mono_data.ritz`, next to the coverage tables. Every glyph of a
face is rasterised into that one cell, so the grid is dense: no cell carries
padding a screen could spend on another column.

## Changing the size

The size is a bake-time choice, not a runtime setting:

1. Change `LARGE_POINT` (or pass `--large-point`) in `tools/bake_font.py`.
2. Regenerate the tables:

   ```bash
   pip install pillow
   python3 projects/prism/tools/bake_font.py
   ```

3. Pin the new cell in `test/test_aa.ritz` (`test_large_face_is_18px`) and
   run `./rz test prism`.

`--large-point 20` rebakes the 20px large face (a 13x28 cell, 144x36 at
1920x1080), so an old size stays reproducible. `--small-point` does the same
for the small face.

The coverage is 16 levels, two pixels per byte, high nibble first, row-major;
angelo's `mono.ritz` reads it (prism's `term/font.ritz` re-exports it), and both `tools/render_preview.py --session`
and Indium's boot screendump decoder follow the same tables and cell metrics.
A preview at a given frame size is one command:

```bash
python3 projects/prism/tools/render_preview.py --session --width 1920 --height 1080
```

It writes `output/session_preview.ppm` and `.png` with the frame's own grid.
