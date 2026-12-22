#!/usr/bin/env python3
"""Read buddhafinger's window off a screendump: its text cells, its cursor
and its selection, and the pixel a pointer aims at to reach a cell.

The editor draws a grid of one face's cells from its window's top-left
corner (projects/buddhafinger/src/platform/raster.ritz). A block cursor and
a selected cell of plain text are both the cell filled with the cursor's
colour, the glyph carved out of it; without the keyboard the cursor is the
cell's one-pixel outline over its own look. `Grid.filled` and `Grid.hollow`
find those cells, so the gate names the cell it expects and compares.

It also holds the edit stage's note, the file the gate opens, and
`marked_serial`, which puts each step's name in a boot's serial log where the
step began.

prism_m1.py drives the guest with these and runs `selftest` on them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RASTER_SRC = ROOT / "projects" / "buddhafinger" / "src" / "platform" / "raster.ritz"
POINTER_SRC = ROOT / "projects" / "buddhafinger" / "src" / "core" / "pointer.ritz"
NOTE_SRC = ROOT / "projects" / "indium" / "test" / "fixtures" / "gatenote.txt"

Rect = tuple[int, int, int, int]
Cell = tuple[int, int]
Face = tuple[int, int, dict[int, str]]


def source_number(pattern: str, src: Path) -> int:
    """The one integer `pattern` captures in a Ritz source, so the gate and
    the editor cannot drift."""
    found = re.search(pattern, src.read_text(), re.M)
    if found is None:
        raise SystemExit(f"no {pattern!r} in {src}")
    return int(found.group(1), 0)


CARET_RGB = source_number(r"^ +Palette \{ fg: 0xCCCCCC, bg: 0x1E1E1E, caret: (0x[0-9A-F]{6}) \}",
                          RASTER_SRC).to_bytes(3, "big")
WHEEL_LINES = source_number(r"^pub const WHEEL_LINES: i64 = (\d+)$", POINTER_SRC)

# How much of the pixel ring just inside a cell's edge is the cursor's
# colour: most of it in a filled cell, which only a glyph's strokes cross,
# and little of it inside a hollow cursor.
RING_FILLED = 0.6


@dataclass(frozen=True)
class Grid:
    """The cells inside `rect` of a `width`-pixel-wide RGB frame."""

    width: int
    rgb: bytes
    rect: Rect
    face: Face
    lines: list[str]

    def centre(self, cell: Cell) -> tuple[int, int]:
        """The screen pixel in the middle of `cell`."""
        fw, fh, _ = self.face
        return self.rect[0] + cell[1] * fw + fw // 2, self.rect[1] + cell[0] * fh + fh // 2

    def row_of(self, text: str) -> int | None:
        """The first row that holds `text`."""
        return next((row for row, line in enumerate(self.lines) if text in line), None)

    def cell_of(self, line: str, word: str) -> Cell | None:
        """Where `word` starts on the row that holds `line`."""
        row = self.row_of(line)
        if row is None:
            return None
        start = self.lines[row].index(line)
        col = self.lines[row].find(word, start)
        return None if col < 0 else (row, col)

    def filled(self) -> set[Cell]:
        """The cells drawn on the cursor's colour: the selection, or the
        block cursor alone."""
        return {cell for cell in self._outlined() if self._ring(cell) >= RING_FILLED}

    def hollow(self) -> set[Cell]:
        """The cells drawn with the cursor's outline and not its fill."""
        return {cell for cell in self._outlined() if self._ring(cell) < RING_FILLED}

    def _is_caret(self, x: int, y: int) -> bool:
        at = (y * self.width + x) * 3
        return self.rgb[at:at + 3] == CARET_RGB

    def _outlined(self) -> list[Cell]:
        """The cells whose top and bottom pixel rows are the cursor's colour
        from edge to edge."""
        fw, fh, _ = self.face
        x0, y0, w, h = self.rect
        edge = CARET_RGB * fw
        found = []
        for row in range(h // fh):
            top = (y0 + row * fh) * self.width
            bottom = top + (fh - 1) * self.width
            for col in range(w // fw):
                x = x0 + col * fw
                if self.rgb[(top + x) * 3:(top + x + fw) * 3] == edge \
                        and self.rgb[(bottom + x) * 3:(bottom + x + fw) * 3] == edge:
                    found.append((row, col))
        return found

    def _ring(self, cell: Cell) -> float:
        fw, fh, _ = self.face
        x0, y0 = self.rect[0] + cell[1] * fw, self.rect[1] + cell[0] * fh
        ring = [(x0 + dx, y0 + dy) for dy in range(1, fh - 1) for dx in range(1, fw - 1)
                if dy in (1, fh - 2) or dx in (1, fw - 2)]
        return sum(self._is_caret(x, y) for x, y in ring) / len(ring)


def note_lines() -> list[str]:
    """The note's lines, as the image ships them."""
    return NOTE_SRC.read_text().splitlines()


def marked_serial(log: bytes, marks: list[tuple[int, str]]) -> bytes:
    """`log` with a `gate: step NAME` line for each (offset, name): at the
    first line that starts at or after the offset, so no guest line is
    split."""
    out = bytearray()
    done = 0
    for offset, name in marks:
        at = offset
        if 0 < at < len(log) and log[at - 1:at] != b"\n":
            newline = log.find(b"\n", at)
            at = len(log) if newline < 0 else newline + 1
        at = max(min(at, len(log)), done)
        out += log[done:at]
        if out and not out.endswith(b"\n"):
            out += b"\n"
        out += f"gate: step {name}\n".encode()
        done = at
    return bytes(out + log[done:])


def _drawn(face: Face, cols: int, rows: int, filled: set[Cell], hollow: set[Cell],
           stroke: bool) -> Grid:
    """A synthetic window at (3, 5) in a wider frame, a vertical stroke in
    the middle of every cell when `stroke`."""
    fw, fh, _ = face
    paper, ink = b"\x1e\x1e\x1e", CARET_RGB
    x0, y0, width = 3, 5, cols * fw + 9
    px = bytearray(paper * (width * (rows * fh + 9)))
    for row in range(rows):
        for col in range(cols):
            cell = (row, col)
            for dy in range(fh):
                for dx in range(fw):
                    edge = dx in (0, fw - 1) or dy in (0, fh - 1)
                    lit = cell in filled or (cell in hollow and edge)
                    if stroke and dx == fw // 2 and 3 <= dy < fh - 3:
                        lit = cell not in filled
                    if lit:
                        at = ((y0 + row * fh + dy) * width + x0 + col * fw + dx) * 3
                        px[at:at + 3] = ink
    return Grid(width, bytes(px), (x0, y0, cols * fw, rows * fh), face, [])


def selftest() -> str | None:
    """What is wrong with this module, or None."""
    for stroke in (False, True):
        grid = _drawn((8, 16, {}), 6, 3, {(1, 2), (1, 3)}, {(2, 5)}, stroke)
        if grid.filled() != {(1, 2), (1, 3)}:
            return f"filled cells, stroke {stroke}: {sorted(grid.filled())}"
        if grid.hollow() != {(2, 5)}:
            return f"hollow cells, stroke {stroke}: {sorted(grid.hollow())}"
    if grid.centre((2, 1)) != (3 + 8 + 4, 5 + 32 + 8):
        return f"the centre of a cell: {grid.centre((2, 1))}"
    text = Grid(0, b"", (0, 0, 0, 0), (8, 16, {}), ["  1 alpha a", "  2 beta alpha"])
    if text.cell_of("beta alpha", "alpha") != (1, 9) or text.cell_of("gamma", "g") is not None:
        return "cell_of finds a word on its line and nothing on a line not shown"
    log = b"one\ntwo\nthree\n"
    for marks, want in (
        ([], log),
        ([(0, "A")], b"gate: step A\none\ntwo\nthree\n"),
        ([(4, "A"), (5, "B")], b"one\ngate: step A\ntwo\ngate: step B\nthree\n"),
        ([(5, "A"), (6, "B")], b"one\ntwo\ngate: step A\ngate: step B\nthree\n"),
        ([(99, "A")], log + b"gate: step A\n"),
    ):
        if marked_serial(log, marks) != want:
            return f"marked_serial {marks}: {marked_serial(log, marks)!r}"
    if marked_serial(b"cut", [(2, "A")]) != b"cut\ngate: step A\n":
        return "marked_serial ends a line cut short before its mark"
    lines = note_lines()
    if len(set(lines)) != len(lines) or len(lines) < 100:
        return "the note's lines are not a long list of distinct lines"
    return None
