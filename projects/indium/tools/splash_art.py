"""The boot splash the UEFI loader paints, scaled at build time.

The loader reads no PNG: harland's boot_abi/src/splash.ritz paints a
pre-decoded `.xrgb` (prism session/art.ritz's format) centred on the screen,
choosing the tallest of a few sizes that fits. This writes those sizes from
the splash PNG, one file per height SPLASH_FILES lists, the width keeping
the art's aspect:

    python3 splash_art.py IN.png OUTDIR

Scaling is an area average (a box filter), so the brushed-metal art keeps its
grain instead of aliasing; it only shrinks, which is all the sizes need.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "harland" / "tools"))
import prism_art  # noqa: E402
from splash_screen import splash_files  # noqa: E402  (the loader's size table)

# A filter tap's weight is fixed point: the weights of one output sum to this.
WEIGHT_ONE = 1 << 16


def scaled_width(src_w: int, src_h: int, height: int) -> int:
    """The width that keeps src_w:src_h at `height`, rounded, at least 1."""
    return max(1, (src_w * height + src_h // 2) // src_h)


def box_taps(src: int, dst: int) -> list[list[tuple[int, int]]]:
    """For each of `dst` outputs, the (source index, weight) pairs averaging
    the run of `src` inputs it covers. Weights are WEIGHT_ONE fixed point and
    sum to WEIGHT_ONE exactly, so a flat input stays flat."""
    if dst > src:
        raise ValueError(f"box_taps only shrinks: {src} -> {dst}")
    taps: list[list[tuple[int, int]]] = []
    for o in range(dst):
        # The output covers [o * src / dst, (o + 1) * src / dst) of the input,
        # in units of 1/dst of an input pixel.
        lo, hi = o * src, (o + 1) * src
        row: list[tuple[int, int]] = []
        i = lo // dst
        while i * dst < hi:
            cover = min(hi, (i + 1) * dst) - max(lo, i * dst)
            row.append((i, cover * WEIGHT_ONE // src))
            i += 1
        # Rounding down loses at most one unit per tap: give it to the largest.
        short = WEIGHT_ONE - sum(w for _, w in row)
        k = max(range(len(row)), key=lambda t: row[t][1])
        row[k] = (row[k][0], row[k][1] + short)
        taps.append(row)
    return taps


def _apply(line: list[int], taps: list[list[tuple[int, int]]]) -> list[int]:
    half = WEIGHT_ONE // 2
    return [(sum(line[i] * w for i, w in tap) + half) >> 16 for tap in taps]


def scale(pic: prism_art.Picture, width: int, height: int) -> prism_art.Picture:
    """`pic` shrunk to width x height by an area average, per channel."""
    across = box_taps(pic.width, width)
    down = box_taps(pic.height, height)
    rgb = pic.rgb
    # Rows first: each source row to `width` pixels, kept as three channels.
    rows: list[tuple[list[int], list[int], list[int]]] = []
    for y in range(pic.height):
        at = y * pic.width * 3
        line = rgb[at : at + pic.width * 3]
        rows.append((_apply(list(line[0::3]), across),
                     _apply(list(line[1::3]), across),
                     _apply(list(line[2::3]), across)))
    out = bytearray(width * height * 3)
    for c in range(3):
        for x in range(width):
            column = [rows[y][c][x] for y in range(pic.height)]
            for y, v in enumerate(_apply(column, down)):
                out[(y * width + x) * 3 + c] = v
    return prism_art.Picture(width, height, bytes(out))


def write_sizes(png: Path, out_dir: Path) -> list[Path]:
    """Each SPLASH_FILES size of `png` as `.xrgb` in out_dir; the paths."""
    pic = prism_art.load_picture(png)
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for height, name in splash_files():
        if height > pic.height:
            raise ValueError(f"{png}: {pic.height} px tall, too short for {name}")
        sized = scale(pic, scaled_width(pic.width, pic.height, height), height)
        path = out_dir / name
        scratch = path.with_name(path.name + ".new")
        scratch.write_bytes(prism_art.xrgb_bytes(sized))
        os.replace(scratch, path)
        written.append(path)
    return written


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: splash_art.py IN.png OUTDIR", file=sys.stderr)
        return 2
    write_sizes(Path(argv[0]), Path(argv[1]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
