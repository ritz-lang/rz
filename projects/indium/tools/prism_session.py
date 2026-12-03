#!/usr/bin/env python3
"""Drive the Prism session through QMP screendumps.

The session paints JetBrains Mono NL (projects/prism/src/session/font.ritz)
at 1:1 with one of two baked faces, the larger above 1280 pixels wide. This
is not the kernel 8x16 console: that decoder reads a Prism frame as blank.

  prism_session.py watch --qmp SOCK --shots DIR --timeout S -- QEMU ARGV...

Polls screendumps and, in order, requires a filled splash (after typing keys
into it: no session owns the console yet, so those bytes were dropped and the
login that follows must be clean), a compositor login surface (not the
terminal tile) carrying the Indium wordmark and naming harland, a wrong
password that stays on that login, the password harland, then a terminal: the
interactive rzsh on its pty completes `ec<TAB>` to `echo` and `cat /et<TAB>`
to `/etc/`, echoes `echo` before Enter is typed (live echo), a completed
`echo hi` shows a line `hi` and a prompt, `echo xyz` with two Lefts and an
inserted `a` runs as `echo xayz` (the editor edits at the caret, not only at
the end), and `clear` leaves the screen blank but for the prompt. Then
`/bin/prism_demo` owns the frame: its triangle must stay untouched until the
next key, when the session restores the terminal, then buddhafinger drawing
its NORMAL status line (a full-screen program, which works only because the
shell runs on a pseudo-terminal) and `:q` returning to the prompt, then
`sleep 100` stopped by Ctrl-C (0x03 reaches the command's pty) and Up
recalling that line (ESC [ A reaches the shell's editor), then `ping 1.1.1.1`
stopped by one Ctrl-C once its first probe line shows (a program parked on
the network service, not in a sleep, still dies), then /test/numbered
printing `line 1` to `line 200`, then Shift+PgUp, typed as the tty's escape
sequence, showing an earlier line and not the last.
The splash's screendump also has to be at least 1400x900 (AGAST #5459):
below that the frame is the firmware's small default mode, which the loader
did not raise. The terminal's caret is checked on the screendump too: the
cursor is a solid ink block one cell past the prompt, so a screen without it
fails rather than passing on text alone. Prints `FRAME <seconds>` when the
splash is first seen, `RESOLUTION WxH` with it, `CARET (row, col)` when
checked, and `PASS` when the scrollback has shown the earlier line. Exit 0
pass; 1 a phase failed; 3 QEMU could not be started.

`--vkcube` runs the guest-surface scenario instead. Its login takes the
right password first, so a splash key that reached the field fails it as a
denial (the main scenario's wrong password would hide one). After login, typing
`vkcube` at the shell prompt makes rzsh ask the session for a guest tile;
the tile is read back by its face colours, `Ctrl-T` swaps the split and
must move and shrink the cube into the new pane, and two screendumps a
second apart must differ, so the cube is turning. Prints `VK SPLIT`,
`VK RESIZED`, `VK SPIN turned` and `PASS`.

`--chords` runs the M3 chord gate (AGAST #5571). Alt+Enter opens four
panes, Alt+Space cycles vsplit -> hsplit -> bento -> full -> vsplit,
Alt+Tab and Alt+Shift+Tab move the focused pane's accent rim, Alt+0 leaves
for desktop 10 and Alt+1 returns to desktop 1, and a chord held down while
its last key repeats advances exactly one step. Every assertion reads the
framebuffer: the tile grid from the canvas gaps, the focus from the accent
rim, and a desktop's emptiness from the absence of terminal ink. Prints
one `CHORD` line per assertion, then `CHORDS PASS`.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FBCON_TOOLS = HERE.parents[1] / "harland" / "tools"
FONT_SRC = ROOT / "projects" / "prism" / "src" / "session" / "font.ritz"
FONT_DATA_SRC = ROOT / "projects" / "prism" / "src" / "session" / "font_data.ritz"
TILE_SRC = ROOT / "projects" / "prism" / "src" / "session" / "tile.ritz"
DESK_SRC = ROOT / "projects" / "prism" / "src" / "session" / "desk.ritz"
HEADING_SRC = ROOT / "projects" / "prism" / "src" / "session" / "heading.ritz"
sys.path.insert(0, str(FBCON_TOOLS))

import fbcon_screen  # noqa: E402
import prism_frame  # noqa: E402  (the demo's grey background and triangle)

SPLASH = (0x1B, 0x3A, 0x4B)
ACCENT = (0x7E, 0xC8, 0xE3)
# The desktop fill outside the tiles.
CANVAS = (0x55, 0x55, 0x55)
# Super+Space opens the second pane; Alt+Tab moves focus (AGAST #5305).
SUPER_SPACE = "meta_l-spc"
ALT_TAB = "alt-tab"
# The M3 chord gate (#5571): every ALT chord, driven through the input
# device. Four panes make the four layouts distinct: with two, vsplit and
# bento are the same picture.
ALT_ENTER = "alt-ret"
ALT_SPACE = "alt-spc"
ALT_SHIFT_TAB = "alt-shift-tab"
ALT_DESKTOP_1 = "alt-1"
ALT_DESKTOP_10 = "alt-0"
CHORD_PANES = 4
# A screen must hold this long before it is read as settled: a workspace
# transition slides, so one matching screendump can be mid-flight.
CHORDS_SETTLE_S = 0.4
FBCON_BG = (0x10, 0x20, 0x40)
GREY = (0x80, 0x80, 0x80)
# The painter's ink (session/desk.ritz INK): the cursor block is this colour.
INK = (0xE8, 0xEE, 0xF2)
PROMPT = "rzsh> "
SAMPLE_STEP = 4
SPLASH_MIN_PERCENT = 70
# The smallest frame the boot accepts (AGAST #5459). Under it the screen is
# the firmware's 1280x800 default, not the 1600x900 mode the harness asks
# QEMU's VGA EDID to advertise.
MIN_WIDTH = 1400
MIN_HEIGHT = 900

EXIT_FAIL = 1
EXIT_SETUP = 3

WRONG = "n o p e ret"
PASSWORD = "h a r l a n d ret"
# Typed while the splash is up (AGAST #5463). No session owns the console
# yet, so these bytes must be dropped: if they were buffered they would land
# in the login's password field as `*` and the row "password" would no longer
# decode whole.
SPLASH_KEYS = "s p o i l"
# How long the login must stay clean after it is first seen, so a leak that
# renders just after the phase change is caught rather than raced past.
LOGIN_SETTLE_S = 1.0
# The shell on the pty is already interactive at login, so a TAB reaches its
# editor directly, which completes a command from $PATH (`ec` -> `echo`) and
# a path argument (`/et` -> `/etc/`) (AGAST #5470).
TAB_COMMAND = "e c tab"
TAB_COMMAND_TEXT = "rzsh> echo"
TAB_PATH = "c a t spc slash e t tab"
TAB_PATH_TEXT = "rzsh> cat /etc/"
# The tiled desktop (AGAST #5305): Super+Space opens a second pane with its
# own shell, Alt+Tab moves focus, and each pane's `echo` output is read from
# its own grid. `exit` in the focused pane closes it; the survivor fills the
# screen and the single-pane gate below continues on it.
ECHO_ONE = "e c h o spc o n e ret"
ECHO_TWO = "e c h o spc t w o ret"
EXIT = "e x i t ret"
# `echo` and then ` hi` as two halves: the first must show before Enter is
# typed, the shell echoing each key through the pty as it arrives.
ECHO_PREFIX = "e c h o"
ECHO_REST = "spc h i ret"
# The line editor edits at the caret, not only at the end: `echo xyz`, two
# Lefts, then an `a` between x and y, which runs as `echo xayz`.
MIDLINE = "e c h o spc x y z left left a ret"
MIDLINE_OUTPUT = "xayz"
# `clear` must blank the screen but for a fresh prompt.
CLEAR = "c l e a r ret"
# The graphics demo, run from the terminal. It maps the frame for itself,
# so its triangle must stay until the next key restores the session
# (AGAST #5444). `_` is shift-minus on the guest's keyboard.
NESTED = "slash b i n slash p r i s m shift-minus d e m o ret"
# How long the demo's frame must stay untouched before a key brings the
# terminal back.
NESTED_HOLD_S = 2.0
# Any key takes the frame back from a client: an empty line is enough, and
# the shell on the pty answers it with a fresh prompt.
RESTORE = "ret"
# The editor in the terminal: its status line (insert NORMAL) must show, and
# `:q` must return to the prompt. A full-screen program works only because
# the shell runs on a pseudo-terminal.
EDITOR = "slash b i n slash b u d d h a f i n g e r ret"
EDITOR_QUIT = "shift-semicolon q ret"
NUMBERED_COUNT = 200
NUMBERED = "slash t e s t slash n u m b e r e d spc 2 0 0 ret"
# Shift+PgUp as the tty sends it, ESC [ 5 ; 2 ~. The console is raw, so the
# bytes reach the session at once; it scrolls, and the shell ignores the key.
SCROLL_UP = "esc bracket_left 5 semicolon 2 shift-grave_accent"
# A command that keeps running until Ctrl-C reaches it (#5458), and the two
# keys that must travel the same byte path: Ctrl-C (0x03) to the command's
# pty master, Up (ESC [ A) to the shell's line editor.
SLEEP_LINE = "s l e e p spc 1 0 0"
SLEEP_TEXT = "rzsh> sleep 100"
CTRL_C = "ctrl-c"
UP = "up"
# The guest surface (`--vkcube`): the line that splits the screen, the
# resize key that swaps the split, and how long the spin must be seen over.
VKCUBE = "v k c u b e ret"
VK_RESIZE = "ctrl-t"
VK_SPIN_HOLD_S = 1.2
# The stacked pane's cube is under this fraction of the side-by-side one's.
# (The cube's silhouette grows up to sqrt(2) as it turns, so the two frames
# are not exactly half.)
VK_EXTENT_RATIO = 0.85
# How long to wait after Enter before the first Ctrl-C, so the command is
# running on its pty rather than still queued for the shell.
CTRL_C_DELAY_S = 0.7
# A program that runs until Ctrl-C and spends that time parked on the
# network service, not in a sleep: one Ctrl-C, typed once its first probe
# line shows, must end it and return the prompt within PING_STOP_S.
PING_LINE = "p i n g spc 1 dot 1 dot 1 dot 1 ret"
PING_PROBE = "icmp_seq="
PING_STOP_S = 5.0
NUMBERED_LINE = re.compile(r"line (\d+)")


def load_face(
    size: str, first: int, data: str, data_src: Path
) -> tuple[int, int, dict[int, str]]:
    """(cell width, cell height, glyph point mask -> character) of a face.

    The 16-level coverage, two pixels per byte, is in `data`. A pixel is ink
    when more than half its block is covered, the same threshold the
    painter's `Face.on` uses.
    """
    width = int(re.search(rf"pub const FONT_CELL_W_{size}: i64 = (\d+)", data).group(1))
    height = int(re.search(rf"pub const FONT_CELL_H_{size}: i64 = (\d+)", data).group(1))
    m = re.search(
        rf"^pub const FONT_COVERAGE_{size}: \[\d+\]u8 = \[(.*?)^\]",
        data,
        re.DOTALL | re.MULTILINE,
    )
    if m is None:
        raise ValueError(f"{data_src}: no FONT_COVERAGE_{size} table")
    body = re.sub(r"#[^\n]*", "", m.group(1))
    packed = [int(v, 16) for v in re.findall(r"0x[0-9A-Fa-f]{2}", body)]
    coverage = [level for b in packed for level in (b >> 4, b & 0x0F)]
    cell = width * height
    if len(coverage) < cell:
        raise ValueError(f"{data_src}: {len(coverage)} pixels, less than one cell")
    glyphs: dict[int, str] = {}
    for i in range(len(coverage) // cell):
        mask = 0
        for p, level in enumerate(coverage[i * cell : (i + 1) * cell]):
            if level > 7:
                mask |= 1 << p
        glyphs.setdefault(mask, chr(first + i))
    return width, height, glyphs


def load_faces(
    src: Path = FONT_SRC, data_src: Path = FONT_DATA_SRC
) -> tuple[int, dict[str, tuple[int, int, dict[int, str]]]]:
    """(width the large face starts above, each baked face).

    The face metrics and glyph range are in `src`; the coverage tables are in
    `data_src`; both are read so the decoder cannot drift from the painter.
    """
    text = src.read_text()
    large_at = int(re.search(r"pub const LARGE_AT: i64 = (\d+)", text).group(1))
    first = int(re.search(r"pub const FONT_FIRST: u8 = (\d+)", text).group(1))
    data = data_src.read_text()
    faces = {size: load_face(size, first, data, data_src) for size in ("SMALL", "LARGE")}
    return large_at, faces


def _rgb(hex6: str) -> tuple[int, int, int]:
    v = int(hex6, 16)
    return (v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF


def load_tile(
    src: Path = TILE_SRC,
) -> tuple[int, int, int, tuple[int, int, int], tuple[int, int, int]]:
    """The terminal tile's geometry and colours: (MARGIN, PAD, GAP, fill, rim)."""
    text = src.read_text()
    margin = int(re.search(r"pub const MARGIN: i64 = (\d+)", text).group(1))
    pad = int(re.search(r"pub const PAD: i64 = (\d+)", text).group(1))
    gap = int(re.search(r"pub const GAP: i64 = (\d+)", text).group(1))
    tile_bg = _rgb(
        re.search(r"pub const TILE_BG: u32 = 0x00([0-9A-Fa-f]{6})", text).group(1)
    )
    border = _rgb(
        re.search(r"pub const TILE_BORDER: u32 = 0x00([0-9A-Fa-f]{6})", text).group(1)
    )
    return margin, pad, gap, tile_bg, border


def load_desk(src: Path = DESK_SRC) -> tuple[int, int, int]:
    """(LOGIN_FORM_COLS, LOGIN_ROWS, WORD_GAP) of the compositor login."""
    text = src.read_text()
    return tuple(
        int(re.search(rf"const {name}: i64 = (\d+)", text).group(1))
        for name in ("LOGIN_FORM_COLS", "LOGIN_ROWS", "WORD_GAP")
    )


def load_heading(src: Path = HEADING_SRC) -> tuple[int, int, list[int]]:
    """(width, height, coverage[row-major]) of the product word."""
    text = src.read_text()
    width = int(re.search(r"HEAD_W: i64 = (\d+)", text).group(1))
    height = int(re.search(r"HEAD_H: i64 = (\d+)", text).group(1))
    m = re.search(r"HEAD_AA: \[\d+\]u8 = \[(.*?)^\]", text, re.DOTALL | re.MULTILINE)
    if m is None:
        raise ValueError(f"{src}: no HEAD_AA table")
    body = re.sub(r"#[^\n]*", "", m.group(1))
    packed = [int(v, 16) for v in re.findall(r"0x[0-9A-Fa-f]{2}", body)]
    coverage = [level for b in packed for level in (b >> 4, b & 0x0F)]
    if len(coverage) < width * height:
        raise ValueError(f"{src}: {len(coverage)} pixels, less than one word")
    return width, height, coverage


MARGIN, PAD, GAP, TILE_BG, TILE_BORDER = load_tile()
LOGIN_FORM_COLS, LOGIN_ROWS, WORD_GAP = load_desk()
HEAD_W, HEAD_H, HEAD_COVERAGE = load_heading()


def tile_origin(width: int, height: int) -> tuple[int, int]:
    """Where the tile's text grid starts, as the painter computes it."""
    margin = min(MARGIN, min(width, height) // 4)
    return margin + PAD, margin + PAD


def grid_size(width: int, height: int, cw: int, ch: int) -> tuple[int, int]:
    """The terminal's columns and rows: the tile's inner rect over a cell."""
    margin = min(MARGIN, min(width, height) // 4)
    inner_w = max(width - 2 * margin - 2 * PAD, 0)
    inner_h = max(height - 2 * margin - 2 * PAD, 0)
    return max(inner_w // cw, 1), max(inner_h // ch, 1)


def login_origin(
    width: int, height: int, font_w: int, font_h: int
) -> tuple[int, int]:
    """Where the compositor login's form grid starts, as the painter does.

    The brand word and the form are one block centred vertically; the form
    is a fixed width centred horizontally."""
    cw, ch = font_w, font_h
    form_w = LOGIN_FORM_COLS * cw
    form_h = LOGIN_ROWS * ch
    block_h = HEAD_H + WORD_GAP + form_h
    top = max((height - block_h) // 2, 0)
    x = max((width - form_w) // 2, 0)
    y = top + HEAD_H + WORD_GAP
    return x, y


def login_word_origin(
    width: int, height: int, font_w: int, font_h: int
) -> tuple[int, int]:
    """Where the product word's bitmap starts on the login surface."""
    x = max((width - HEAD_W) // 2, 0)
    _, form_y = login_origin(width, height, font_w, font_h)
    return x, form_y - HEAD_H - WORD_GAP


def luma(rgb: bytes, width: int, x: int, y: int) -> int:
    r, g, b = pixel(rgb, width, x, y)
    return (299 * r + 587 * g + 114 * b) // 1000


def login_is_compositor_surface(width: int, height: int, rgb: bytes) -> bool:
    """The login frame is the compositor's brand surface: the splash fill
    at the corners and none of the terminal tile's fill or rim."""
    if pixel(rgb, width, 0, 0) != SPLASH:
        return False
    if pixel(rgb, width, width - 1, height - 1) != SPLASH:
        return False
    for y in range(0, height, 4):
        for x in range(0, width, 4):
            p = pixel(rgb, width, x, y)
            if p == TILE_BG or p == TILE_BORDER:
                return False
    return True


def word_is_drawn(
    width: int, height: int, rgb: bytes, face: tuple[int, int, dict[int, str]]
) -> bool:
    """The compositor login paints the baked product word above the form.

    The word table is the label's source of truth: every pixel the table
    calls ink must be lit on the frame."""
    font_w, font_h, _ = face
    ox, oy = login_word_origin(width, height, font_w, font_h)
    want = lit = 0
    for gy in range(HEAD_H):
        for gx in range(HEAD_W):
            if HEAD_COVERAGE[gy * HEAD_W + gx] < 8:
                continue
            want += 1
            px, py = ox + gx, oy + gy
            if 0 <= px < width and 0 <= py < height and luma(rgb, width, px, py) > 140:
                lit += 1
    return want > 0 and lit * 100 >= want * 95


def pixel(rgb: bytes, width: int, x: int, y: int) -> tuple[int, int, int]:
    i = (y * width + x) * 3
    return rgb[i], rgb[i + 1], rgb[i + 2]


def pane_rect(layout: str, index: int, width: int, height: int) -> tuple[int, int, int, int]:
    """The outer rect of pane `index`, as session/tile.ritz computes it."""
    margin = min(MARGIN, min(width, height) // 4)
    x0, y0 = margin, margin
    area_w = max(width - 2 * margin, 1)
    area_h = max(height - 2 * margin, 1)
    if layout == "single":
        return x0, y0, area_w, area_h
    if layout == "columns":
        usable = max(area_w - GAP, 1)
        # The first pane takes an odd pixel, as split_rect gives it.
        first = (usable + 1) // 2
        second = usable - first
        if index <= 0:
            return x0, y0, first, area_h
        return x0 + first + GAP, y0, second, area_h
    usable = max(area_h - GAP, 1)
    first = (usable + 1) // 2
    second = usable - first
    if index <= 0:
        return x0, y0, area_w, first
    return x0, y0 + first + GAP, area_w, second


def content_rect(rect: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """The pane inset by the tile's PAD, as session/tile.ritz does."""
    x, y, w, h = rect
    return x + PAD, y + PAD, max(w - 2 * PAD, 0), max(h - 2 * PAD, 0)


def screen_is_large_enough(width: int, height: int) -> bool:
    """Whether a screendump is the boot's large GOP mode, not firmware's
    default (AGAST #5459)."""
    return width >= MIN_WIDTH and height >= MIN_HEIGHT


def splash_frame(width: int, height: int, rgb: bytes) -> bool:
    """A filled splash: the corner is the splash colour, the midline is the
    accent bar, and kernel-console blue and the old grey field are absent."""
    if width < 8 or height < 8:
        return False
    corner = pixel(rgb, width, 0, 0)
    if corner != SPLASH or corner == FBCON_BG or corner == GREY:
        return False
    if pixel(rgb, width, width // 2, height // 2) != ACCENT:
        return False
    total = splash = 0
    for y in range(0, height, SAMPLE_STEP):
        for x in range(0, width, SAMPLE_STEP):
            total += 1
            if pixel(rgb, width, x, y) == SPLASH:
                splash += 1
    if total == 0:
        return False
    return splash * 100 >= total * SPLASH_MIN_PERCENT


def decode(
    width: int,
    height: int,
    rgb: bytes,
    face: tuple[int, int, dict[int, str]],
    origin: tuple[int, int] | None = None,
    cols: int | None = None,
    rows: int | None = None,
) -> list[str]:
    """Session text, one glyph pixel per screen pixel.

    A cell's own light and dark extremes set the threshold, so anti-aliased
    edges and reverse video both read cleanly. The grid starts at the
    terminal tile's inner origin unless `origin`, `cols` or `rows` name
    another surface, as the login form does."""
    font_w, font_h, glyphs = face
    if cols is None or rows is None:
        grid_cols, grid_rows = grid_size(width, height, font_w, font_h)
        cols = grid_cols if cols is None else cols
        rows = grid_rows if rows is None else rows
    ox, oy = tile_origin(width, height) if origin is None else origin
    area = font_w * font_h
    full = (1 << area) - 1

    def luma_at(x: int, y: int) -> int:
        if x < 0 or y < 0 or x >= width or y >= height:
            return 0
        return luma(rgb, width, x, y)

    lines = []
    for row in range(rows):
        chars = []
        for col in range(cols):
            x0, y0 = ox + col * font_w, oy + row * font_h
            samples = [
                luma_at(x0 + gx, y0 + gy)
                for gy in range(font_h)
                for gx in range(font_w)
            ]
            lo, hi = min(samples), max(samples)
            mask = 0
            if hi - lo > 6:
                mid = (lo + hi) / 2
                lit = 0
                for p, s in enumerate(samples):
                    if s > mid:
                        mask |= 1 << p
                        lit += 1
                # A reverse-video cell (a status line, the editor's mode bar)
                # fills the cell with the light colour and draws the glyph in
                # the dark one: its glyph is the dark pixels, not the light.
                if lit * 2 > area:
                    mask ^= full
            chars.append(glyphs.get(mask, "?"))
        lines.append("".join(chars).rstrip())
    return lines


def decode_pane(
    width: int,
    height: int,
    rgb: bytes,
    face: tuple[int, int, dict[int, str]],
    layout: str,
    index: int,
) -> list[str]:
    """Session text in one pane of a split: the same grid over the pane's
    content rect instead of the whole-screen tile."""
    font_w, font_h, _glyphs = face
    x, y, inner_w, inner_h = content_rect(pane_rect(layout, index, width, height))
    cols = max(inner_w // font_w, 1)
    rows = max(inner_h // font_h, 1)
    return decode(width, height, rgb, face, origin=(x, y), cols=cols, rows=rows)


def caret_cells(
    width: int,
    height: int,
    rgb: bytes,
    face: tuple[int, int, dict[int, str]],
) -> list[tuple[int, int]]:
    """The grid cells the painter filled with the cursor block, in reading
    order. The cursor is the cell with its colours swapped; at a blank insert
    point that is a solid INK fill, so every sampled pixel matches INK."""
    font_w, font_h, _ = face
    cols, rows = grid_size(width, height, font_w, font_h)
    ox, oy = tile_origin(width, height)
    found: list[tuple[int, int]] = []
    for row in range(rows):
        for col in range(cols):
            x0, y0 = ox + col * font_w, oy + row * font_h
            if all(
                pixel(rgb, width, x0 + gx, y0 + gy) == INK
                for gy in range(font_h)
                for gx in range(font_w)
            ):
                found.append((row, col))
    return found


def caret_problem(lines: list[str], cells: list[tuple[int, int]]) -> str | None:
    """Why the screen does not show exactly one caret at the live prompt.
    None when a single ink block sits one column past a `rzsh>` prompt."""
    if len(cells) != 1:
        return f"{len(cells)} caret cells, expected 1"
    row, col = cells[0]
    if row >= len(lines) or not lines[row].startswith(PROMPT.strip()):
        return f"the caret is on row {row}, not on a prompt"
    if col != len(PROMPT):
        return f"the caret is at column {col}, not {len(PROMPT)}"
    return None


def decode_pane_rect(
    width: int,
    height: int,
    rgb: bytes,
    face: tuple[int, int, dict[int, str]],
    rect: tuple[int, int, int, int],
) -> list[str]:
    """One pane's text: the pane's own origin, cell size and grid, inset by
    PAD only (the canvas margin is outside the pane rect)."""
    font_w, font_h, _glyphs = face
    px, py, pw, ph = rect
    ox = px + PAD
    oy = py + PAD
    cols = max((pw - 2 * PAD) // font_w, 1)
    rows = max((ph - 2 * PAD) // font_h, 1)
    return decode(width, height, rgb, face, origin=(ox, oy), cols=cols, rows=rows)


def pane_face(
    faces: dict[str, tuple[int, int, dict[int, str]]], large_at: int,
    rect: tuple[int, int, int, int],
) -> tuple[int, int, dict[int, str]]:
    """The face the painter bakes for a pane of this width."""
    return faces["LARGE" if rect[2] > large_at else "SMALL"]


def two_panes(width: int, height: int, rgb: bytes) -> bool:
    """Whether the frame is split: the canvas shows in the gap between the
    two panes, at mid-height."""
    left = pane_rect("columns", 0, width, height)
    gap_x = left[0] + left[2] + GAP // 2
    return pixel(rgb, width, gap_x, height // 2) == CANVAS


def pane_rim_is_accent(width: int, height: int, rgb: bytes, index: int) -> bool:
    """Whether the pane `index`'s top rim is the focused tile's accent."""
    px, py, pw, _ph = pane_rect("columns", index, width, height)
    return pixel(rgb, width, px + pw // 2, py) == ACCENT


def _canvas_runs(length: int, lit) -> int:
    """The number of contiguous stretches `lit` accepts."""
    runs = 0
    inside = False
    for i in range(length):
        if lit(i):
            if not inside:
                runs += 1
                inside = True
        else:
            inside = False
    return runs


def layout_shape(width: int, height: int, rgb: bytes) -> tuple[int, int]:
    """(columns, rows) of tiles on the desktop, read from the canvas.

    A line just inside the top margin crosses every tile in the top row,
    and one just inside the left margin every tile in the left column; the
    grey canvas separates them. A workspace with no panes reads (0, 0)."""
    margin = min(MARGIN, min(width, height) // 4)
    inset = margin + 2
    if inset >= width or inset >= height:
        return 0, 0
    cols = _canvas_runs(width, lambda x: pixel(rgb, width, x, inset) != CANVAS)
    rows = _canvas_runs(height, lambda y: pixel(rgb, width, inset, y) != CANVAS)
    return cols, rows


def focus_span(width: int, height: int, rgb: bytes) -> tuple[int, int] | None:
    """The x range of the accent top rim, or None when no pane is focused.

    Only the focused tile's rim is the accent colour, so the span is also
    which pane holds the keyboard."""
    margin = min(MARGIN, min(width, height) // 4)
    if margin >= height:
        return None
    xs = [x for x in range(width) if pixel(rgb, width, x, margin) == ACCENT]
    if not xs:
        return None
    return min(xs), max(xs)


def has_ink(width: int, height: int, rgb: bytes) -> bool:
    """Whether terminal ink is on the screen. The cursor block and every
    glyph core are solid ink; an empty workspace has none."""
    for y in range(0, height, 2):
        for x in range(0, width, 2):
            if pixel(rgb, width, x, y) == INK:
                return True
    return False


def _key_event(name: str, down: bool) -> dict:
    """One QMP key event for the qcode `name`."""
    return {"type": "key", "data": {"down": down, "key": {"type": "qcode", "data": name}}}


def chord_press_events(chord: str) -> list[dict]:
    """The events that press every key of `chord` (e.g. "alt-spc")."""
    return [_key_event(name, True) for name in chord.split("-")]


def chord_repeat_events(chord: str) -> list[dict]:
    """The event that presses the chord's last key again while it is held:
    the repeat of a held grab, which must not fire the chord twice."""
    return [_key_event(chord.split("-")[-1], True)]


def chord_release_events(chord: str) -> list[dict]:
    """The events that release every key of `chord`, modifiers first."""
    return [_key_event(name, False) for name in reversed(chord.split("-"))]


def send_chord_events(qmp, events: list[dict]) -> None:
    """Send one batch of key events through QMP's input-send-event.

    `send-key` only presses and releases, so it cannot hold a key down for
    a repeat; this can."""
    reply = qmp.call("input-send-event", events=events)
    if "error" in reply:
        raise ConnectionError(f"input-send-event: {reply['error']}")


def has_line(lines: list[str], want: str) -> bool:
    return any(line == want for line in lines)


def decode_login(
    width: int, height: int, rgb: bytes, face: tuple[int, int, dict[int, str]]
) -> list[str]:
    """The compositor login's form: its own centred grid, not the tile's."""
    font_w, font_h, _ = face
    ox, oy = login_origin(width, height, font_w, font_h)
    return decode(
        width, height, rgb, face,
        origin=(ox, oy), cols=LOGIN_FORM_COLS, rows=LOGIN_ROWS,
    )


def login_clean(lines: list[str]) -> bool:
    return (
        has_line(lines, "harland")
        and has_line(lines, "password")
        and not has_line(lines, "denied")
        and not any(line.startswith("rzsh>") for line in lines)
    )


def login_denied(lines: list[str]) -> bool:
    return (
        has_line(lines, "harland")
        and has_line(lines, "denied")
        and not any(line.startswith("rzsh>") for line in lines)
    )


def terminal_ready(lines: list[str]) -> bool:
    return any(line == "rzsh>" or line.startswith("rzsh>") for line in lines)


def echo_started(lines: list[str]) -> bool:
    """`echo` is on the prompt line before Enter: the shell on the pty
    echoes each key as it arrives."""
    return has_line(lines, "rzsh> echo")


def echo_done(lines: list[str]) -> bool:
    return has_line(lines, "hi") and any(
        line == "rzsh>" or line.startswith("rzsh>") for line in lines
    )


def cleared(lines: list[str]) -> bool:
    """The screen is blank but for one fresh prompt: `clear` ran."""
    shown = [line for line in lines if line]
    return len(shown) == 1 and shown[0].startswith("rzsh>")


def editor_ready(lines: list[str]) -> bool:
    """The editor's reverse-video status line is on the screen: its mode
    label NORMAL, read out of the cell fill."""
    return any("NORMAL" in line for line in lines)


def numbered_lines(lines: list[str]) -> list[int]:
    """The numbers of the `line N` rows on the screen."""
    found = []
    for line in lines:
        m = NUMBERED_LINE.fullmatch(line)
        if m is not None:
            found.append(int(m.group(1)))
    return found


def numbered_done(lines: list[str]) -> bool:
    return NUMBERED_COUNT in numbered_lines(lines) and lines_end_at_prompt(lines)


def lines_end_at_prompt(lines: list[str]) -> bool:
    shown = [line for line in lines if line]
    return bool(shown) and shown[-1].startswith("rzsh>")


def bare_prompt_count(lines: list[str]) -> int:
    """The empty prompts on the screen: a finished command adds one."""
    return sum(1 for line in lines if line == "rzsh>")


def ping_probed(lines: list[str]) -> bool:
    """ping has printed a probe: a reply or a lost probe, so it is running
    on the pty and not still being spawned."""
    return any(PING_PROBE in line for line in lines)


def last_line_is(lines: list[str], want: str) -> bool:
    shown = [line for line in lines if line]
    return bool(shown) and shown[-1] == want


def scrolled_back(lines: list[str], lowest_live: int) -> int | None:
    """The earlier line the viewport shows once scrolled up: one below the
    lowest the live screen held, with the last line gone. None until then."""
    seen = numbered_lines(lines)
    if not seen or NUMBERED_COUNT in seen or min(seen) >= lowest_live:
        return None
    return min(seen)


# The six flat face colours gpu/cube.ritz gives the cube; anything else in
# the guest pane is the tile behind it.
FACE_COLORS = {
    (0xFF, 0x00, 0x00), (0x00, 0xFF, 0x00), (0xFF, 0xFF, 0x00),
    (0x00, 0x00, 0xFF), (0xFF, 0x00, 0xFF), (0x00, 0xFF, 0xFF),
}
# Scan every other pixel: enough to find a cube's bounding box cheaply.
CUBE_STEP = 2


def cube_bounds(
    rgb: bytes, width: int, rect: tuple[int, int, int, int]
) -> tuple[int, int, int, int, int] | None:
    """(left, top, right, bottom, pixels) of the cube's face colours inside
    `rect`, or None when none are there. Right and bottom are exclusive."""
    x0, y0, w, h = rect
    left, top, right, bottom = x0 + w, y0 + h, -1, -1
    found = 0
    for y in range(y0, y0 + h, CUBE_STEP):
        for x in range(x0, x0 + w, CUBE_STEP):
            if pixel(rgb, width, x, y) in FACE_COLORS:
                found += 1
                left = min(left, x)
                top = min(top, y)
                right = max(right, x)
                bottom = max(bottom, y)
    if found == 0:
        return None
    return left, top, right + 1, bottom + 1, found


def cube_signature(
    rgb: bytes, width: int, rect: tuple[int, int, int, int]
) -> int:
    """A hash of the cube's face pixels in `rect`: a turned cube hashes
    differently."""
    x0, y0, w, h = rect
    hsh = 2166136261
    for y in range(y0, y0 + h, CUBE_STEP):
        for x in range(x0, x0 + w, CUBE_STEP):
            p = pixel(rgb, width, x, y)
            if p in FACE_COLORS:
                hsh = (hsh * 16777619 + x * 7919 + y * 104729 + p[0] * 17 + p[1] * 1907 + p[2] * 27449) & 0xFFFFFFFF
    return hsh


def cube_inside(bounds: tuple[int, int, int, int, int], rect: tuple[int, int, int, int]) -> bool:
    """Whether every cube pixel lies inside `rect`."""
    left, top, right, bottom, _n = bounds
    x0, y0, w, h = rect
    return left >= x0 and top >= y0 and right <= x0 + w and bottom <= y0 + h


def sample_text(width: int, height: int, rgb: bytes) -> str:
    c = pixel(rgb, width, 0, 0)
    m = pixel(rgb, width, width // 2, height // 2)
    return f"{width}x{height} corner={c[0]:02X}{c[1]:02X}{c[2]:02X} mid={m[0]:02X}{m[1]:02X}{m[2]:02X}"


# The terminal's first text row sits inside the tile, at the top-left of
# the screen. When a client has the frame, that area is the client's
# background, not the session's text.
DEMO_TOP_W = 200
DEMO_TOP_H = 40
DEMO_TOP_GREY_PERCENT = 95


def top_is_the_client_background(width: int, height: int, rgb: bytes) -> bool:
    """Whether the frame's top-left, where the session's first text row is,
    is the demo's grey background: the session did not paint over it."""
    total = grey = 0
    for y in range(0, min(DEMO_TOP_H, height), 2):
        for x in range(0, min(DEMO_TOP_W, width), 2):
            total += 1
            if pixel(rgb, width, x, y) == GREY:
                grey += 1
    return total > 0 and grey * 100 >= total * DEMO_TOP_GREY_PERCENT


def save(shots: Path, name: str, shot: Path, text: str) -> None:
    dest = shots / f"{name}.ppm"
    dest.write_bytes(shot.read_bytes())
    (shots / f"{name}.txt").write_text(text + "\n")


def chords_scenario(qmp, shots: Path, deadline: float) -> int:
    """Drive the M3 chord set after login and read each result from the
    screen (AGAST #5571).

    Alt+Enter opens panes, Alt+Space cycles the four layouts, Alt+Tab and
    Alt+Shift+Tab move the accent rim, Alt+0 and Alt+1 switch desktops,
    and a chord held down while its last key repeats advances exactly one
    step. Returns 0 when every assertion holds."""
    def capture():
        shot = shots / "shot.ppm"
        shot.unlink(missing_ok=True)
        reply = qmp.call("screendump", filename=str(shot))
        if "error" in reply or not shot.exists():
            return None
        return fbcon_screen.read_ppm(shot.read_bytes())

    def shape(frame) -> tuple[int, int]:
        return layout_shape(frame[0], frame[1], frame[2])

    def await_frame(want, what, hold: float = CHORDS_SETTLE_S):
        """The frame `want` accepts once it has held for `hold` seconds."""
        held_since = None
        last = None
        while time.monotonic() < deadline:
            frame = capture()
            if frame is None:
                time.sleep(0.1)
                continue
            last = frame
            if want(frame[0], frame[1], frame[2]):
                if held_since is None:
                    held_since = time.monotonic()
                elif time.monotonic() - held_since >= hold:
                    return frame
            else:
                held_since = None
            time.sleep(0.1)
        got = "nothing" if last is None else f"layout {shape(last)}"
        print(f"FAIL: {what} (last: {got})")
        return None

    def await_settled():
        """The first layout that stops changing."""
        seen = None
        held_since = None
        while time.monotonic() < deadline:
            frame = capture()
            if frame is None:
                time.sleep(0.1)
                continue
            now = shape(frame)
            if now == seen:
                if time.monotonic() - held_since >= CHORDS_SETTLE_S:
                    return frame
            else:
                seen = now
                held_since = time.monotonic()
            time.sleep(0.1)
        return None

    def note(name: str, frame) -> None:
        save(shots, name, shots / "shot.ppm", f"layout {shape(frame)}")

    # Alt+Enter: a pane joins the focused workspace and takes focus. The
    # first layout is vsplit, so each press adds a column.
    frame = None
    for count in range(2, CHORD_PANES + 1):
        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_ENTER))
        frame = await_frame(
            lambda w, h, rgb, count=count: layout_shape(w, h, rgb) == (count, 1),
            f"Alt+Enter did not open pane {count} as a column",
        )
        if frame is None:
            return EXIT_FAIL
        note(f"chord-enter-{count}", frame)
        print(f"CHORD Alt+Enter opened pane {count}")
    desktop_one = frame

    # Alt+Space: vsplit -> hsplit -> bento -> full -> vsplit.
    for want, name in (
        ((1, CHORD_PANES), "hsplit"),
        ((2, 2), "bento"),
        ((1, 1), "full"),
        ((CHORD_PANES, 1), "vsplit"),
    ):
        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_SPACE))
        frame = await_frame(
            lambda w, h, rgb, want=want: layout_shape(w, h, rgb) == want,
            f"Alt+Space did not cycle the layout to {name}",
        )
        if frame is None:
            return EXIT_FAIL
        note(f"chord-layout-{name}", frame)
        print(f"CHORD Alt+Space -> {name}")

    # Alt+Tab and Alt+Shift+Tab: the accent rim moves, then comes back.
    before = focus_span(frame[0], frame[1], frame[2])
    if before is None:
        print("FAIL: the vsplit layout has no focused pane's accent rim")
        return EXIT_FAIL
    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_TAB))
    moved = await_frame(
        lambda w, h, rgb: focus_span(w, h, rgb) is not None
        and focus_span(w, h, rgb) != before,
        "Alt+Tab did not move the accent rim to another pane",
    )
    if moved is None:
        return EXIT_FAIL
    note("chord-tab", moved)
    print("CHORD Alt+Tab focus moved")
    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_SHIFT_TAB))
    back = await_frame(
        lambda w, h, rgb: focus_span(w, h, rgb) == before,
        "Alt+Shift+Tab did not reverse focus",
    )
    if back is None:
        return EXIT_FAIL
    note("chord-shift-tab", back)
    print("CHORD Alt+Shift+Tab focus reversed")

    # Alt+0 and Alt+1: desktop 10 is empty, desktop 1 holds the panes and
    # their terminal ink again.
    panes = shape(desktop_one)
    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_DESKTOP_10))
    away = await_frame(
        lambda w, h, rgb: layout_shape(w, h, rgb) != panes and not has_ink(w, h, rgb),
        "Alt+0 did not switch to an empty desktop 10",
    )
    if away is None:
        return EXIT_FAIL
    note("chord-desktop-10", away)
    print("CHORD Alt+0 desktop switched")
    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_DESKTOP_1))
    home = await_frame(
        lambda w, h, rgb: layout_shape(w, h, rgb) == panes and has_ink(w, h, rgb),
        "Alt+1 did not restore desktop 1 with its panes",
    )
    if home is None:
        return EXIT_FAIL
    note("chord-desktop-1", home)
    print("CHORD Alt+1 desktop restored")

    # A held chord repeats once: press Alt+Space, show that the first
    # advance settled, send the repeat while the chord is still held, then
    # release. The layout must still be the first step's.
    send_chord_events(qmp, chord_press_events(ALT_SPACE))
    advanced = await_frame(
        lambda w, h, rgb: layout_shape(w, h, rgb) == (1, CHORD_PANES),
        "a held Alt+Space did not advance the layout once",
    )
    if advanced is None:
        return EXIT_FAIL
    send_chord_events(qmp, chord_repeat_events(ALT_SPACE))
    send_chord_events(qmp, chord_release_events(ALT_SPACE))
    settled = await_settled()
    if settled is None:
        print("FAIL: the held Alt+Space screen never settled")
        return EXIT_FAIL
    got = shape(settled)
    if got != (1, CHORD_PANES):
        print(f"FAIL: the held Alt+Space fired more than once: layout {got}")
        return EXIT_FAIL
    note("chord-held", settled)
    print("CHORD held Alt+Space fired once")

    print("CHORDS PASS")
    return 0


def watch(args: argparse.Namespace) -> int:
    shots = Path(args.shots)
    shots.mkdir(parents=True, exist_ok=True)
    large_at, faces = load_faces()
    argv = args.qemu + ["-qmp", f"unix:{args.qmp},server=on,wait=off"]
    start = time.monotonic()
    try:
        with open(shots / "qemu.out", "wb") as qemu_out:
            qemu = subprocess.Popen(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=qemu_out,
                stderr=subprocess.STDOUT,
            )
    except OSError as e:
        print(f"SETUP ERROR: QEMU could not be started: {e}", file=sys.stderr)
        return EXIT_SETUP

    deadline = start + args.timeout
    phase = "splash"
    login_settle_at = 0.0
    lowest_live = 0
    nested_at = 0.0
    prompt_base = 0
    ctrl_at = 0.0
    # The vkcube scenario's recorded cube, and the turn it must still show.
    vk_columns_extent = 0
    vk_spin_at = 0.0
    vk_spin_sig = 0
    why = "timeout"
    rc = EXIT_FAIL
    qmp = None
    try:
        qmp = fbcon_screen.Qmp(args.qmp, deadline)
        while time.monotonic() < deadline:
            if qemu.poll() is not None:
                why = f"QEMU exited ({qemu.returncode})"
                break
            shot = shots / "shot.ppm"
            shot.unlink(missing_ok=True)
            reply = qmp.call("screendump", filename=str(shot))
            if "error" in reply or not shot.exists():
                time.sleep(0.2)
                continue
            width, height, rgb = fbcon_screen.read_ppm(shot.read_bytes())
            note = sample_text(width, height, rgb)
            if phase == "splash":
                if splash_frame(width, height, rgb):
                    if not screen_is_large_enough(width, height):
                        why = (f"the Prism frame is {width}x{height}, under "
                               f"{MIN_WIDTH}x{MIN_HEIGHT}")
                        break
                    save(shots, "splash", shot, note)
                    print(f"FRAME {time.monotonic() - start:.2f}")
                    print(f"SPLASH {note}")
                    print(f"RESOLUTION {width}x{height}")
                    # Type while nothing owns the console's input (#5463).
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(SPLASH_KEYS))
                    phase = "login"
                time.sleep(0.1)
                continue
            face = faces["LARGE" if width > large_at else "SMALL"]
            if phase == "login":
                login = decode_login(width, height, rgb, face)
                if (
                    login_clean(login)
                    and login_is_compositor_surface(width, height, rgb)
                    and word_is_drawn(width, height, rgb, face)
                ):
                    login_settle_at = time.monotonic() + LOGIN_SETTLE_S
                    phase = "login-settle"
                elif login_clean(login):
                    why = "the login is not on the compositor surface or the product word is missing"
                    break
                time.sleep(0.1)
                continue
            if phase == "login-settle":
                # Keys typed during the splash must never arrive here: a
                # buffered one would fill the password field and the login
                # row would no longer decode whole (AGAST #5463).
                login = decode_login(width, height, rgb, face)
                if not login_clean(login):
                    why = "a keystroke typed during the splash reached the login"
                    break
                if time.monotonic() >= login_settle_at:
                    if not (
                        login_is_compositor_surface(width, height, rgb)
                        and word_is_drawn(width, height, rgb, face)
                    ):
                        why = "the login is not on the compositor surface or the product word is missing"
                        break
                    save(shots, "login", shot, "\n".join(login))
                    print("LOGIN compositor surface, Indium wordmark")
                    print("SPLASH-DROPPED: every key typed during the splash")
                    if args.vkcube or args.chords:
                        # These scenarios skip the wrong-password proof: the
                        # right password is the first key they type.
                        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(PASSWORD))
                        phase = "vk-terminal" if args.vkcube else "chords-terminal"
                        time.sleep(0.1)
                        continue
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(WRONG))
                    phase = "denied"
                time.sleep(0.1)
                continue
            if phase == "denied":
                login = decode_login(width, height, rgb, face)
                if login_denied(login):
                    save(shots, "denied", shot, "\n".join(login))
                    print("DENIED")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(PASSWORD))
                    phase = "terminal"
                time.sleep(0.1)
                continue
            lines = decode(width, height, rgb, face)
            text = "\n".join(lines)
            if phase == "terminal":
                if terminal_ready(lines) and not has_line(lines, "hi"):
                    caret = caret_cells(width, height, rgb, face)
                    problem = caret_problem(lines, caret)
                    if problem is not None:
                        why = f"the terminal has no caret: {problem}"
                        break
                    save(shots, "terminal", shot, text)
                    print(f"TERMINAL CARET ({caret[0][0]}, {caret[0][1]})")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(SUPER_SPACE))
                    phase = "tiling-open"
                time.sleep(0.1)
                continue
            if phase == "tiling-open":
                rect = pane_rect("columns", 1, width, height)
                right = decode_pane_rect(width, height, rgb, pane_face(faces, large_at, rect), rect)
                if two_panes(width, height, rgb) and terminal_ready(right):
                    save(shots, "tiling-open", shot, text)
                    print("TILING two panes")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ECHO_ONE))
                    phase = "tiling-right"
                time.sleep(0.1)
                continue
            if phase == "tiling-right":
                rect = pane_rect("columns", 1, width, height)
                right = decode_pane_rect(width, height, rgb, pane_face(faces, large_at, rect), rect)
                if has_line(right, "one") and terminal_ready(right):
                    save(shots, "tiling-right", shot, text)
                    print("TILING right typed")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_TAB))
                    phase = "tiling-switch"
                time.sleep(0.1)
                continue
            if phase == "tiling-switch":
                rect = pane_rect("columns", 0, width, height)
                left = decode_pane_rect(width, height, rgb, pane_face(faces, large_at, rect), rect)
                if pane_rim_is_accent(width, height, rgb, 0) and terminal_ready(left):
                    print("TILING focus left")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ECHO_TWO))
                    phase = "tiling-left"
                time.sleep(0.1)
                continue
            if phase == "tiling-left":
                left_rect = pane_rect("columns", 0, width, height)
                right_rect = pane_rect("columns", 1, width, height)
                left = decode_pane_rect(width, height, rgb, pane_face(faces, large_at, left_rect), left_rect)
                right = decode_pane_rect(width, height, rgb, pane_face(faces, large_at, right_rect), right_rect)
                if has_line(left, "two") and has_line(right, "one") and terminal_ready(left):
                    save(shots, "tiling-left", shot, text)
                    print("TILING both tiles")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ALT_TAB))
                    phase = "tiling-back"
                time.sleep(0.1)
                continue
            if phase == "tiling-back":
                if pane_rim_is_accent(width, height, rgb, 1):
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(EXIT))
                    phase = "tiling-close"
                time.sleep(0.1)
                continue
            if phase == "tiling-close":
                if not two_panes(width, height, rgb) and terminal_ready(lines):
                    save(shots, "tiling-close", shot, text)
                    print("TILING closed, one pane fills the screen")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(TAB_COMMAND))
                    phase = "tab-command"
                time.sleep(0.1)
                continue
            if phase == "tab-command":
                if last_line_is(lines, TAB_COMMAND_TEXT):
                    save(shots, "tab-command", shot, text)
                    print("TAB completed a command")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(CTRL_C))
                    phase = "tab-command-clear"
                time.sleep(0.1)
                continue
            if phase == "tab-command-clear":
                if last_line_is(lines, "rzsh>"):
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(TAB_PATH))
                    phase = "tab-path"
                time.sleep(0.1)
                continue
            if phase == "tab-path":
                if last_line_is(lines, TAB_PATH_TEXT):
                    save(shots, "tab-path", shot, text)
                    print("TAB completed a path")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(CTRL_C))
                    phase = "tab-path-clear"
                time.sleep(0.1)
                continue
            if phase == "tab-path-clear":
                if last_line_is(lines, "rzsh>"):
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ECHO_PREFIX))
                    phase = "echo-prefix"
                time.sleep(0.1)
                continue
            if phase == "echo-prefix":
                # The keys show before Enter: the shell's echo comes back
                # through the pty, not from the console's line discipline.
                if echo_started(lines):
                    save(shots, "echo-prefix", shot, text)
                    print("ECHO before Enter")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(ECHO_REST))
                    phase = "echo"
                time.sleep(0.1)
                continue
            if phase == "chords-terminal":
                if login_denied(decode_login(width, height, rgb, face)):
                    save(shots, "chords-denied", shot, text)
                    why = "the password was denied: a key typed during the splash reached it"
                    break
                if terminal_ready(lines):
                    save(shots, "chords-terminal", shot, text)
                    print("CHORDS terminal")
                    rc = chords_scenario(qmp, shots, deadline)
                    why = "pass" if rc == 0 else "the chord gate failed"
                    break
                time.sleep(0.1)
                continue
            if phase == "vk-terminal":
                # The right password is the first thing typed at this login,
                # so a splash key that reached the field shows as a denial.
                if login_denied(decode_login(width, height, rgb, face)):
                    save(shots, "vk-denied", shot, text)
                    why = "the password was denied: a key typed during the splash reached it"
                    break
                if terminal_ready(lines):
                    save(shots, "vk-terminal", shot, text)
                    print("VK TERMINAL")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(VKCUBE))
                    phase = "vk-split"
                time.sleep(0.1)
                continue
            if phase == "vk-split":
                pane = pane_rect("columns", 1, width, height)
                content = content_rect(pane)
                cube = cube_bounds(rgb, width, pane)
                left = decode_pane(width, height, rgb, face, "columns", 0)
                if cube is not None and cube_inside(cube, content) and terminal_ready(left):
                    save(shots, "vk-split", shot, note)
                    vk_columns_extent = max(cube[2] - cube[0], cube[3] - cube[1])
                    print(f"VK SPLIT cube {cube[2] - cube[0]}x{cube[3] - cube[1]}")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(VK_RESIZE))
                    phase = "vk-resized"
                time.sleep(0.1)
                continue
            if phase == "vk-resized":
                pane = pane_rect("rows", 1, width, height)
                content = content_rect(pane)
                cube = cube_bounds(rgb, width, pane)
                left = decode_pane(width, height, rgb, face, "rows", 0)
                if cube is not None and cube_inside(cube, content) and terminal_ready(left):
                    extent = max(cube[2] - cube[0], cube[3] - cube[1])
                    if extent < int(vk_columns_extent * VK_EXTENT_RATIO):
                        save(shots, "vk-resized", shot, note)
                        print(f"VK RESIZED cube {cube[2] - cube[0]}x{cube[3] - cube[1]}")
                        vk_spin_at = time.monotonic()
                        vk_spin_sig = cube_signature(rgb, width, pane)
                        phase = "vk-spin"
                time.sleep(0.1)
                continue
            if phase == "vk-spin":
                if time.monotonic() - vk_spin_at >= VK_SPIN_HOLD_S:
                    pane = pane_rect("rows", 1, width, height)
                    sig = cube_signature(rgb, width, pane)
                    if sig != vk_spin_sig:
                        save(shots, "vk-spin", shot, note)
                        print("VK SPIN turned")
                        print("PASS")
                        rc = 0
                        why = "pass"
                        break
                    vk_spin_at = time.monotonic()
                time.sleep(0.1)
                continue
            if phase == "echo":
                if echo_done(lines):
                    problem = caret_problem(lines, caret_cells(width, height, rgb, face))
                    if problem is not None:
                        why = f"the caret left the prompt: {problem}"
                        break
                    save(shots, "echo", shot, text)
                    print("ECHO")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(MIDLINE))
                    phase = "midline"
                time.sleep(0.1)
                continue
            if phase == "midline":
                if has_line(lines, MIDLINE_OUTPUT) and terminal_ready(lines):
                    save(shots, "midline", shot, text)
                    print("MIDLINE insert at the caret")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(CLEAR))
                    phase = "clear"
                time.sleep(0.1)
                continue
            if phase == "clear":
                if cleared(lines):
                    save(shots, "clear", shot, text)
                    print("CLEAR")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(NESTED))
                    phase = "nested"
                time.sleep(0.1)
                continue
            if phase == "nested":
                if prism_frame.prism_frame(width, height, rgb):
                    save(shots, "nested-frame", shot, note)
                    print("NESTED frame")
                    nested_at = time.monotonic()
                    phase = "nested-hold"
                time.sleep(0.1)
                continue
            if phase == "nested-hold":
                # A client owns the frame. The session must leave it alone
                # until it has input; a repaint would put its text rows over
                # the triangle (AGAST #5444).
                if not top_is_the_client_background(width, height, rgb):
                    why = "the session painted over the client's frame"
                    break
                if time.monotonic() - nested_at >= NESTED_HOLD_S:
                    if not prism_frame.prism_frame(width, height, rgb):
                        why = "the client's frame left the screen"
                        break
                    save(shots, "nested-held", shot, note)
                    print("NESTED held")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(RESTORE))
                    phase = "nested-restore"
                time.sleep(0.1)
                continue
            if phase == "nested-restore":
                if terminal_ready(lines) and any(
                        line.startswith("[prism_demo]") for line in lines):
                    save(shots, "nested-restore", shot, text)
                    print("NESTED restored")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(EDITOR))
                    phase = "editor"
                time.sleep(0.1)
                continue
            if phase == "editor":
                if editor_ready(lines):
                    save(shots, "editor", shot, text)
                    print("EDITOR")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(EDITOR_QUIT))
                    phase = "editor-quit"
                time.sleep(0.1)
                continue
            if phase == "editor-quit":
                if lines_end_at_prompt(lines):
                    save(shots, "editor-quit", shot, text)
                    print("EDITOR QUIT")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(SLEEP_LINE))
                    phase = "sleep-typed"
                time.sleep(0.1)
                continue
            if phase == "sleep-typed":
                if last_line_is(lines, SLEEP_TEXT):
                    save(shots, "sleep-typed", shot, text)
                    print("SLEEP typed")
                    prompt_base = bare_prompt_count(lines)
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys("ret"))
                    ctrl_at = time.monotonic()
                    phase = "sleep-running"
                time.sleep(0.1)
                continue
            if phase == "sleep-running":
                # The command is on its pty. Ctrl-C must reach the slave's
                # line discipline and kill it, returning the prompt; resend
                # if a key landed before the command owned the pty.
                if bare_prompt_count(lines) > prompt_base:
                    save(shots, "ctrl-c", shot, text)
                    print("CTRL-C returned the prompt")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(UP))
                    phase = "history-up"
                elif time.monotonic() - ctrl_at >= CTRL_C_DELAY_S:
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(CTRL_C))
                    ctrl_at = time.monotonic()
                time.sleep(0.1)
                continue
            if phase == "history-up":
                # Up must recall the line just entered (#5458).
                if last_line_is(lines, SLEEP_TEXT):
                    save(shots, "history-up", shot, text)
                    print("HISTORY Up recalled the last line")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(CTRL_C))
                    phase = "history-clear"
                time.sleep(0.1)
                continue
            if phase == "history-clear":
                if last_line_is(lines, "rzsh>"):
                    save(shots, "history-clear", shot, text)
                    print("HISTORY cleared")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(CLEAR))
                    phase = "ping-clear"
                time.sleep(0.1)
                continue
            if phase == "ping-clear":
                # A clean screen, so a probe line can only be this ping's.
                if cleared(lines):
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(PING_LINE))
                    phase = "ping-typed"
                time.sleep(0.1)
                continue
            if phase == "ping-typed":
                if ping_probed(lines):
                    save(shots, "ping", shot, text)
                    print("PING running")
                    prompt_base = bare_prompt_count(lines)
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(CTRL_C))
                    ctrl_at = time.monotonic()
                    phase = "ping-running"
                time.sleep(0.1)
                continue
            if phase == "ping-running":
                if bare_prompt_count(lines) > prompt_base:
                    save(shots, "ping-ctrl-c", shot, text)
                    print("CTRL-C stopped ping")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(NUMBERED))
                    phase = "numbered"
                elif time.monotonic() - ctrl_at >= PING_STOP_S:
                    save(shots, "ping-ctrl-c", shot, text)
                    why = f"one Ctrl-C did not stop ping within {PING_STOP_S}s"
                    break
                time.sleep(0.1)
                continue
            if phase == "numbered":
                if numbered_done(lines):
                    save(shots, "numbered", shot, text)
                    lowest_live = min(numbered_lines(lines))
                    print(f"NUMBERED lowest on screen: line {lowest_live}")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(SCROLL_UP))
                    phase = "scrollback"
                time.sleep(0.1)
                continue
            earlier = scrolled_back(lines, lowest_live)
            if phase == "scrollback" and earlier is not None:
                save(shots, "scrollback", shot, text)
                print(f"SCROLLBACK line {earlier}")
                print("PASS")
                rc = 0
                why = "pass"
                break
            time.sleep(0.15)
        if rc != 0 and (shots / "shot.ppm").exists():
            last = shots / "shot.ppm"
            width, height, rgb = fbcon_screen.read_ppm(last.read_bytes())
            face = faces["LARGE" if width > large_at else "SMALL"]
            lines = decode(width, height, rgb, face)
            save(shots, "last", last, sample_text(width, height, rgb) + "\n" + "\n".join(lines))
    except (OSError, ConnectionError, ValueError) as e:
        why = f"{type(e).__name__}: {e}"
    finally:
        qemu.kill()
        try:
            qemu.wait(timeout=5)
        except subprocess.TimeoutExpired:
            qemu.kill()

    if rc != 0:
        print(f"FAIL: {why} (phase {phase})")
    return rc


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("watch")
    w.add_argument("--qmp", required=True)
    w.add_argument("--shots", required=True)
    w.add_argument("--timeout", type=float, default=300)
    w.add_argument(
        "--vkcube",
        action="store_true",
        help="the guest-surface scenario: vkcube splits the screen, the "
             "resize key moves the cube, and the cube keeps spinning",
    )
    w.add_argument(
        "--chords",
        action="store_true",
        help="the M3 chord scenario: Alt+Enter, Alt+Space's four layouts, "
             "Alt+Tab focus, Alt+0/Alt+1 desktops, and a held chord",
    )
    w.add_argument("qemu", nargs=argparse.REMAINDER)
    args = ap.parse_args(argv)
    if args.qemu and args.qemu[0] == "--":
        args.qemu = args.qemu[1:]
    if not args.qemu:
        ap.error("watch needs -- QEMU ARGV")
    return watch(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
