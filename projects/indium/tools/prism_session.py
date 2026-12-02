#!/usr/bin/env python3
"""Drive the Prism session through QMP screendumps.

The session paints JetBrains Mono NL (projects/prism/src/session/font.ritz)
at 1:1 with one of two baked faces, the larger above 1280 pixels wide. This
is not the kernel 8x16 console: that decoder reads a Prism frame as blank.

  prism_session.py watch --qmp SOCK --shots DIR --timeout S -- QEMU ARGV...

  --art DIR names the converted art the image ships (indium.ppm and
  indium-wallpaper.ppm, from art_ppm.py): what the screen must show is
  computed from it (prism_art.py).

Polls screendumps and, in order, requires the splash art covering the
screen with a translucent progress bar (no pixel of it opaque or black), a
login that is that art with one field under the bar asking for harland's
password, a wrong password that the field refuses, the password harland,
then a terminal on the wallpaper: the interactive rzsh on its pty completes
`ec<TAB>` to `echo` and `cat /et<TAB>` to `/etc/`, echoes `echo` before
Enter is typed (live echo), a completed `echo hi` shows a line `hi` and a
prompt, `echo xyz` with two Lefts and an inserted `a` runs as `echo xayz`
(the editor edits at the caret, not only at the end), and `clear` leaves
the screen blank but for the prompt. Then `/bin/prism_demo`
owns the frame: its triangle must stay untouched until the next key, when
the session restores the terminal, then buddhafinger drawing its NORMAL
status line (a full-screen program, which works only because the shell runs
on a pseudo-terminal) and `:q` returning to the prompt, then `sleep 100`
stopped by Ctrl-C (0x03 reaches the command's pty) and Up recalling that
line (ESC [ A reaches the shell's editor), then /test/numbered printing
`line 1` to `line 200`, then Shift+PgUp, typed as the tty's escape
sequence, showing an earlier line and not the last.
The splash's screendump also has to be at least 1400x900 (AGAST #5459):
below that the frame is the firmware's small default mode, which the loader
did not raise. The terminal's caret is checked on the screendump too: the
cursor is a solid ink block one cell past the prompt, so a screen without it
fails rather than passing on text alone. Prints `FRAME <seconds>` when the
splash is first seen, `RESOLUTION WxH` with it, `CARET (row, col)` when
checked, and `PASS` when the scrollback has shown the earlier line. Exit 0
pass; 1 a phase failed; 3 QEMU could not be started.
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
sys.path.insert(0, str(FBCON_TOOLS))

import fbcon_screen  # noqa: E402
import prism_art  # noqa: E402  (what the session draws from the art)
import prism_frame  # noqa: E402  (the demo's grey background and triangle)

FBCON_BG = (0x10, 0x20, 0x40)
GREY = (0x80, 0x80, 0x80)
# The painter's ink (session/desk.ritz INK): the cursor block is this colour.
INK = (0xE8, 0xEE, 0xF2)
PROMPT = "rzsh> "
SAMPLE_STEP = 4
# The art is checked at every ART_STEP-th pixel in each axis, the bar at
# every BAR_STEP-th pixel of its rows.
ART_STEP = 16
BAR_STEP = 2
# The smallest frame the boot accepts (AGAST #5459). Under it the screen is
# the firmware's 1280x800 default, not the 1600x900 mode the harness asks
# QEMU's VGA EDID to advertise.
MIN_WIDTH = 1400
MIN_HEIGHT = 900

EXIT_FAIL = 1
EXIT_SETUP = 3

WRONG = "n o p e ret"
PASSWORD = "h a r l a n d ret"
# The shell on the pty is already interactive at login, so a TAB reaches its
# editor directly, which completes a command from $PATH (`ec` -> `echo`) and
# a path argument (`/et` -> `/etc/`) (AGAST #5470).
TAB_COMMAND = "e c tab"
TAB_COMMAND_TEXT = "rzsh> echo"
TAB_PATH = "c a t spc slash e t tab"
TAB_PATH_TEXT = "rzsh> cat /etc/"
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
# How long to wait after Enter before the first Ctrl-C, so the command is
# running on its pty rather than still queued for the shell.
CTRL_C_DELAY_S = 0.7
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
) -> tuple[int, int, tuple[int, int, int], tuple[int, int, int]]:
    """The terminal tile's geometry and colours: (MARGIN, PAD, fill, rim)."""
    text = src.read_text()
    margin = int(re.search(r"pub const MARGIN: i64 = (\d+)", text).group(1))
    pad = int(re.search(r"pub const PAD: i64 = (\d+)", text).group(1))
    tile_bg = _rgb(
        re.search(r"pub const TILE_BG: u32 = 0x00([0-9A-Fa-f]{6})", text).group(1)
    )
    border = _rgb(
        re.search(r"pub const TILE_BORDER: u32 = 0x00([0-9A-Fa-f]{6})", text).group(1)
    )
    return margin, pad, tile_bg, border


MARGIN, PAD, TILE_BG, TILE_BORDER = load_tile()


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


def luma(rgb: bytes, width: int, x: int, y: int) -> int:
    r, g, b = pixel(rgb, width, x, y)
    return (299 * r + 587 * g + 114 * b) // 1000


def pixel(rgb: bytes, width: int, x: int, y: int) -> tuple[int, int, int]:
    i = (y * width + x) * 3
    return rgb[i], rgb[i + 1], rgb[i + 2]


def screen_is_large_enough(width: int, height: int) -> bool:
    """Whether a screendump is the boot's large GOP mode, not firmware's
    default (AGAST #5459)."""
    return width >= MIN_WIDTH and height >= MIN_HEIGHT


class Art:
    """The art the image ships, and what the session draws from it on a
    screen of a given size."""

    def __init__(self, art_dir: Path):
        self.k = prism_art.load_consts()
        self.splash = prism_art.load_picture(art_dir / prism_art.SPLASH_PPM, fbcon_screen.read_ppm)
        self.wallpaper = prism_art.load_picture(art_dir / prism_art.WALLPAPER_PPM, fbcon_screen.read_ppm)

    def stage(self, width: int, height: int, face) -> prism_art.Stage:
        font_w, font_h, _ = face
        return prism_art.stage_layout(
            self.k, self.splash.width, self.splash.height, width, height, font_w, font_h)

    def art_shown(self, width: int, height: int, rgb: bytes, stage, skip) -> bool:
        """Every sampled pixel outside the `skip` rects is the splash art."""
        for y in range(0, height, ART_STEP):
            for x in range(0, width, ART_STEP):
                if any(prism_art.inside(r, x, y) for r in skip):
                    continue
                if pixel(rgb, width, x, y) != stage.cover.sample(self.splash, x, y):
                    return False
        return True

    def bar_problem(self, width: int, height: int, rgb: bytes, stage, full: bool) -> str | None:
        """Why the bar is not the translucent bar; None when every sampled
        pixel is the art tinted (filled) or veiled (track), never opaque."""
        k = self.k
        bx, by, bw, bh = stage.bar
        for y in range(by, by + bh):
            for x in range(bx, bx + bw, BAR_STEP):
                under = stage.cover.sample(self.splash, x, y)
                p = pixel(rgb, width, x, y)
                fill = prism_art.mix(under, k.accent, k.bar_alpha)
                track = prism_art.mix(under, k.track, k.track_alpha)
                if p == k.accent or p == (0, 0, 0):
                    return f"the bar is opaque at ({x}, {y})"
                if p != fill and (full or p != track):
                    return f"the bar at ({x}, {y}) is not the art seen through it"
        return None

    def splash_frame(self, width: int, height: int, rgb: bytes, face) -> bool:
        """The splash: the art everywhere but the bar, and the bar see-through."""
        if pixel(rgb, width, 0, 0) in (FBCON_BG, GREY):
            return False
        stage = self.stage(width, height, face)
        return (self.art_shown(width, height, rgb, stage, [stage.bar])
                and self.bar_problem(width, height, rgb, stage, False) is None)

    def bar_partly_filled(self, width: int, height: int, rgb: bytes, face) -> bool:
        """The splash with its bar part way: the left end filled, the right
        end still track."""
        k = self.k
        stage = self.stage(width, height, face)
        bx, by, bw, _ = stage.bar
        left, right = bx, bx + bw - 1
        under_l = stage.cover.sample(self.splash, left, by)
        under_r = stage.cover.sample(self.splash, right, by)
        return (pixel(rgb, width, left, by) == prism_art.mix(under_l, k.accent, k.bar_alpha)
                and pixel(rgb, width, right, by) == prism_art.mix(under_r, k.track, k.track_alpha))

    def login_frame(self, width: int, height: int, rgb: bytes, face) -> bool:
        """The login surface: the art, the full bar, and one field."""
        stage = self.stage(width, height, face)
        fx, fy, _, _ = stage.field
        return (self.art_shown(width, height, rgb, stage, [stage.bar, stage.field])
                and self.bar_problem(width, height, rgb, stage, True) is None
                and pixel(rgb, width, fx, fy) == self.k.field_border
                and pixel(rgb, width, fx + 2, fy + 2) == self.k.field_bg)

    def field_line(self, width: int, height: int, rgb: bytes, face) -> str:
        """The text in the login field."""
        stage = self.stage(width, height, face)
        lines = decode(width, height, rgb, face,
                       origin=stage.field_text(self.k.field_pad),
                       cols=self.k.field_cols, rows=1)
        return lines[0]

    def wallpaper_shown(self, width: int, height: int, rgb: bytes) -> bool:
        """Around the terminal tile the screen is the wallpaper."""
        cover = prism_art.Cover.new(self.wallpaper.width, self.wallpaper.height, width, height)
        margin = min(MARGIN, min(width, height) // 4)
        seen = 0
        for y in range(0, height, ART_STEP // 2):
            for x in range(0, width, ART_STEP // 2):
                if margin <= x < width - margin and margin <= y < height - margin:
                    continue
                seen += 1
                if pixel(rgb, width, x, y) != cover.sample(self.wallpaper, x, y):
                    return False
        return seen > 0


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


def has_line(lines: list[str], want: str) -> bool:
    return any(line == want for line in lines)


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


def watch(args: argparse.Namespace) -> int:
    shots = Path(args.shots)
    shots.mkdir(parents=True, exist_ok=True)
    large_at, faces = load_faces()
    art = Art(Path(args.art))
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
    progress_saved = False
    lowest_live = 0
    nested_at = 0.0
    prompt_base = 0
    ctrl_at = 0.0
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
            face = faces["LARGE" if width > large_at else "SMALL"]
            if phase == "splash":
                if art.splash_frame(width, height, rgb, face):
                    if not screen_is_large_enough(width, height):
                        why = (f"the Prism frame is {width}x{height}, under "
                               f"{MIN_WIDTH}x{MIN_HEIGHT}")
                        break
                    save(shots, "splash", shot, note)
                    print(f"FRAME {time.monotonic() - start:.2f}")
                    print(f"SPLASH art with a translucent bar, {note}")
                    print(f"RESOLUTION {width}x{height}")
                    phase = "login"
                time.sleep(0.1)
                continue
            if phase == "login":
                # The bar filling, kept as a screenshot of the progress.
                if not progress_saved and art.bar_partly_filled(width, height, rgb, face) \
                        and art.splash_frame(width, height, rgb, face):
                    save(shots, "splash-progress", shot, note)
                    progress_saved = True
                field = art.field_line(width, height, rgb, face)
                if field == art.k.placeholder:
                    if not art.login_frame(width, height, rgb, face):
                        why = "the login is not the art with one field under the bar"
                        break
                    save(shots, "login", shot, field)
                    print("LOGIN one field under the wordmark")
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(WRONG))
                    phase = "denied"
                time.sleep(0.1)
                continue
            if phase == "denied":
                field = art.field_line(width, height, rgb, face)
                if field == art.k.denied and art.login_frame(width, height, rgb, face):
                    save(shots, "denied", shot, field)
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
                    if not art.wallpaper_shown(width, height, rgb):
                        why = "the terminal is not on the wallpaper"
                        break
                    print("WALLPAPER behind the terminal")
                    save(shots, "terminal", shot, text)
                    print(f"TERMINAL CARET ({caret[0][0]}, {caret[0][1]})")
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
                    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(NUMBERED))
                    phase = "numbered"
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
    w.add_argument("--art", required=True, help="the converted art (art_ppm.py's output)")
    w.add_argument("qemu", nargs=argparse.REMAINDER)
    args = ap.parse_args(argv)
    if args.qemu and args.qemu[0] == "--":
        args.qemu = args.qemu[1:]
    if not args.qemu:
        ap.error("watch needs -- QEMU ARGV")
    return watch(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
