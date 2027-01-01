"""What the Prism session draws from Indium's art, pixel for pixel.

The session (projects/prism/src/types/picture.ritz, session/art.ritz,
session/login_field.ritz) decodes the PNG art the image ships from
projects/indium/assets and covers the screen with its splash art and its
wallpaper in integer arithmetic. This decodes the same files and repeats
that arithmetic, with the constants read from the Ritz sources, so the boot
harness can say what any screen pixel of the splash, the login or the
desktop must be. Only what the art uses is decoded: 8-bit truecolour (RGB
or RGBA, alpha dropped), not interlaced.

It also writes the splash the image ships pre-decoded, which session/art.ritz
reads with nothing to inflate:

    python3 prism_art.py xrgb IN.png OUT.xrgb
"""

from __future__ import annotations

import os
import re
import struct
import sys
import zlib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SESSION_SRC = ROOT / "projects" / "prism" / "src" / "session"
ART_SRC = SESSION_SRC / "art.ritz"
FIELD_SRC = SESSION_SRC / "login_field.ritz"
GREETER_SRC = ROOT / "projects" / "prism" / "src" / "greeter" / "core.ritz"

ASSETS = ROOT / "projects" / "indium" / "assets"
SPLASH_PNG = ASSETS / "indium.png"
WALLPAPER_PNG = ASSETS / "indium-wallpaper.png"

# session/art.ritz's pre-decoded art: this magic, the width and the height as
# little-endian u32, then each pixel as a little-endian 0x00RRGGBB word.
XRGB_MAGIC = b"XRGB"

FRAC_BITS = 8
FRAC_ONE = 1 << FRAC_BITS
FRAC_HALF = FRAC_ONE // 2
FRAC_MASK = FRAC_ONE - 1

Rgb = tuple[int, int, int]


def tdiv(a: int, b: int) -> int:
    """Ritz's signed division: the quotient truncated toward zero."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


def clamp(n: int, lo: int, hi: int) -> int:
    """session/art.ritz's clamp: the low bound is tested first."""
    if n < lo:
        return lo
    if n > hi:
        return hi
    return n


def _const_int(text: str, name: str) -> int:
    return int(re.search(rf"const {name}: \w+ = (\d+)", text).group(1))


def _const_rgb(text: str, name: str) -> Rgb:
    v = int(re.search(rf"const {name}: u32 = 0x00([0-9A-Fa-f]{{6}})", text).group(1), 16)
    return (v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF


def _const_text(text: str, name: str) -> str:
    return re.search(rf'const {name}: StrView = "([^"]*)"', text).group(1)


@dataclass(frozen=True)
class Consts:
    word_top: int
    word_bottom: int
    bar_gap: int
    bar_h: int
    bar_span: int
    field_gap: int
    field_cols: int
    field_pad: int
    accent: Rgb
    bar_alpha: int
    track: Rgb
    track_alpha: int
    field_bg: Rgb
    field_border: Rgb
    placeholder: str
    denied: str
    name_prompt: str
    phrase_prompt: str


def load_consts(art_src: Path = ART_SRC, field_src: Path = FIELD_SRC,
                greeter_src: Path = GREETER_SRC) -> Consts:
    art = art_src.read_text()
    field = field_src.read_text()
    return Consts(
        word_top=_const_int(art, "WORD_TOP_PERMILLE"),
        word_bottom=_const_int(art, "WORD_BOTTOM_PERMILLE"),
        bar_gap=_const_int(art, "BAR_GAP"),
        bar_h=_const_int(art, "BAR_H"),
        bar_span=_const_int(art, "BAR_SPAN_PERCENT"),
        field_gap=_const_int(art, "FIELD_GAP"),
        field_cols=_const_int(art, "FIELD_COLS"),
        field_pad=_const_int(art, "FIELD_PAD"),
        accent=_const_rgb(art, "BAR_FILL"),
        bar_alpha=_const_int(art, "BAR_ALPHA"),
        track=_const_rgb(art, "TRACK"),
        track_alpha=_const_int(art, "TRACK_ALPHA"),
        field_bg=_const_rgb(art, "FIELD_BG"),
        field_border=_const_rgb(art, "FIELD_BORDER"),
        placeholder=_const_text(field, "PLACEHOLDER"),
        denied=_const_text(field, "DENIED"),
        name_prompt=_const_text(field, "NAME_PROMPT"),
        phrase_prompt=_const_text(greeter_src.read_text(), "PHRASE_PROMPT"),
    )


@dataclass(frozen=True)
class Picture:
    width: int
    height: int
    rgb: bytes

    def pixel(self, x: int, y: int) -> Rgb:
        i = (y * self.width + x) * 3
        return self.rgb[i], self.rgb[i + 1], self.rgb[i + 2]


@dataclass(frozen=True)
class Cover:
    """types/picture.ritz's Cover: the picture scaled by num/den to fill the
    screen, the screen showing it from (off_x, off_y)."""
    src_w: int
    src_h: int
    width: int
    height: int
    num: int
    den: int
    off_x: int
    off_y: int

    @staticmethod
    def new(src_w: int, src_h: int, width: int, height: int) -> "Cover":
        sw, sh = max(src_w, 1), max(src_h, 1)
        w, h = max(width, 1), max(height, 1)
        by_width = w * sh >= h * sw
        num, den = (w, sw) if by_width else (h, sh)
        c = Cover(sw, sh, w, h, num, den, 0, 0)
        return Cover(sw, sh, w, h, num, den,
                     (c.scaled_w() - w) // 2, (c.scaled_h() - h) // 2)

    def scaled_w(self) -> int:
        return max(self.src_w * self.num // self.den, self.width)

    def scaled_h(self) -> int:
        return max(self.src_h * self.num // self.den, self.height)

    def with_top(self, y: int) -> "Cover":
        last = self.scaled_h() - self.height
        top = 0 if y < 0 else last if y > last else y
        return Cover(self.src_w, self.src_h, self.width, self.height,
                     self.num, self.den, self.off_x, top)

    def scaled_y(self, src_y: int) -> int:
        return src_y * self.num // self.den

    def screen_y(self, src_y: int) -> int:
        return self.scaled_y(src_y) - self.off_y

    def _source(self, s: int) -> int:
        fixed = ((2 * s + 1) * self.den * FRAC_ONE) // (2 * self.num) - FRAC_HALF
        return max(fixed, 0)

    def sample(self, pic: Picture, x: int, y: int) -> Rgb:
        """The pixel cover_picture puts at screen (x, y)."""
        fx = self._source(x + self.off_x)
        fy = self._source(y + self.off_y)
        x0 = min(fx >> FRAC_BITS, pic.width - 1)
        y0 = min(fy >> FRAC_BITS, pic.height - 1)
        x1 = min(x0 + 1, pic.width - 1)
        y1 = min(y0 + 1, pic.height - 1)
        wx, wy = fx & FRAC_MASK, fy & FRAC_MASK
        tl, tr = pic.pixel(x0, y0), pic.pixel(x1, y0)
        bl, br = pic.pixel(x0, y1), pic.pixel(x1, y1)
        out = []
        for c in range(3):
            top = tl[c] * (256 - wx) + tr[c] * wx
            bottom = bl[c] * (256 - wx) + br[c] * wx
            out.append((top * (256 - wy) + bottom * wy) >> 16)
        return out[0], out[1], out[2]


def mix(bg: Rgb, fg: Rgb, alpha: int) -> Rgb:
    """types/picture.ritz's mix: `fg` over `bg` at opacity alpha/255."""
    return tuple((f * alpha + b * (255 - alpha)) // 255 for b, f in zip(bg, fg))


def _scale_channel(c: int, by: int) -> int:
    """iris/lib/core/color.ritz's scale_channel: c * by / 255, rounded."""
    t = c * by + 128
    return (t + (t >> 8)) >> 8


def over(bg: Rgb, fg: Rgb, alpha: int) -> Rgb:
    """Iris's blend_over: `fg` premultiplied at alpha/255, over the opaque
    `bg`, each term rounded. The greeter's bar is drawn by Iris."""
    keep = 255 - alpha
    return tuple(_scale_channel(f, alpha) + _scale_channel(b, keep) for b, f in zip(bg, fg))


Rect = tuple[int, int, int, int]    # x, y, width, height


def inside(r: Rect, x: int, y: int) -> bool:
    return r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]


@dataclass(frozen=True)
class Stage:
    cover: Cover
    bar: Rect
    field: Rect

    def field_text(self, pad: int) -> tuple[int, int]:
        return self.field[0] + pad, self.field[1] + pad


def stage_layout(k: Consts, art_w: int, art_h: int, width: int, height: int,
                 cell_w: int, cell_h: int) -> Stage:
    """session/art.ritz's stage_layout, for a face of cell_w x cell_h."""
    w, h = width, height
    base = Cover.new(art_w, art_h, w, h)
    word_top = base.scaled_y(art_h * k.word_top // 1000)
    word_bottom = base.scaled_y(art_h * k.word_bottom // 1000)
    field_w = k.field_cols * cell_w + 2 * k.field_pad
    field_h = cell_h + 2 * k.field_pad
    below = k.bar_gap + k.bar_h + k.field_gap + field_h
    block_h = word_bottom - word_top + below
    cover = base.with_top(word_top - tdiv(h - block_h, 2))
    bar_w = w * k.bar_span // 100
    lowest_bar = h - below if h > below else 0
    bar_y = clamp(word_bottom - cover.off_y + k.bar_gap, 0, lowest_bar)
    field_y = bar_y + k.bar_h + k.field_gap
    return Stage(
        cover,
        (tdiv(w - bar_w, 2), bar_y, bar_w, k.bar_h),
        (tdiv(w - field_w, 2), field_y, field_w, field_h),
    )


PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
CHANNELS = {2: 3, 6: 4}     # colour type -> bytes per pixel at 8 bits


def decode_png(data: bytes) -> tuple[int, int, bytes]:
    """(width, height, RGB bytes) of an 8-bit truecolour PNG."""
    if data[:8] != PNG_MAGIC:
        raise ValueError("not a PNG")
    pos = 8
    width = height = channels = 0
    idat = bytearray()
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        kind = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            width, height, depth, colour, _, _, interlace = struct.unpack(">IIBBBBB", body)
            if depth != 8 or colour not in CHANNELS or interlace != 0:
                raise ValueError(f"unsupported PNG: depth {depth} colour {colour} interlace {interlace}")
            channels = CHANNELS[colour]
        elif kind == b"IDAT":
            idat += body
        elif kind == b"IEND":
            break
    raw = zlib.decompress(bytes(idat))
    stride = width * channels
    out = bytearray(width * height * 3)
    prev = bytearray(stride)
    for y in range(height):
        start = y * (stride + 1)
        kind = raw[start]
        line = bytearray(raw[start + 1:start + 1 + stride])
        unfilter(kind, line, prev, channels)
        row = y * width * 3
        if channels == 3:
            out[row:row + width * 3] = line
        else:
            out[row:row + width * 3:3] = line[0::4]
            out[row + 1:row + width * 3:3] = line[1::4]
            out[row + 2:row + width * 3:3] = line[2::4]
        prev = line
    return width, height, bytes(out)


def unfilter(kind: int, line: bytearray, prev: bytearray, bpp: int) -> None:
    n = len(line)
    if kind == 0:
        return
    if kind == 1:
        for i in range(bpp, n):
            line[i] = (line[i] + line[i - bpp]) & 0xFF
    elif kind == 2:
        for i in range(n):
            line[i] = (line[i] + prev[i]) & 0xFF
    elif kind == 3:
        for i in range(n):
            left = line[i - bpp] if i >= bpp else 0
            line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
    elif kind == 4:
        for i in range(n):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            p = a + b - c
            pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
            if pa <= pb and pa <= pc:
                pred = a
            elif pb <= pc:
                pred = b
            else:
                pred = c
            line[i] = (line[i] + pred) & 0xFF
    else:
        raise ValueError(f"bad PNG filter {kind}")


def load_picture(path: Path) -> Picture:
    width, height, rgb = decode_png(path.read_bytes())
    return Picture(width, height, rgb)


def xrgb_bytes(pic: Picture) -> bytes:
    """`pic` as pre-decoded art: a 0x00RRGGBB word, little-endian, is the
    bytes blue, green, red, 0."""
    pixels = bytearray(pic.width * pic.height * 4)
    pixels[0::4] = pic.rgb[2::3]
    pixels[1::4] = pic.rgb[1::3]
    pixels[2::4] = pic.rgb[0::3]
    return XRGB_MAGIC + struct.pack("<II", pic.width, pic.height) + bytes(pixels)


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[0] != "xrgb":
        print("usage: prism_art.py xrgb IN.png OUT.xrgb", file=sys.stderr)
        return 2
    out = Path(argv[2])
    scratch = out.with_name(out.name + ".new")
    scratch.write_bytes(xrgb_bytes(load_picture(Path(argv[1]))))
    os.replace(scratch, out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
