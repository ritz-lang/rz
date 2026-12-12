# Build the committed E1M1 fixture: a PWAD the sim tests and the Harland
# client both load. Geometry is integer map units. Run from anywhere:
#   python3 projects/doom/tools/make_fixture.py
import math
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WAD_PATH = ROOT / "test" / "fixtures" / "map.wad"
TRIG_PATH = ROOT / "lib" / "trig.ritz"
RNG_PATH = ROOT / "lib" / "rng.ritz"
RNG = [
    0, 8, 109, 220, 222, 241, 149, 107, 75, 248, 254, 140, 16, 66,
    74, 21, 211, 47, 80, 242, 154, 27, 205, 128, 161, 89, 77, 36,
    95, 110, 85, 48, 212, 140, 211, 249, 22, 79, 200, 50, 28, 188,
    52, 140, 202, 120, 68, 145, 62, 70, 184, 190, 91, 197, 152, 224,
    149, 104, 25, 178, 252, 182, 202, 182, 141, 197, 4, 81, 181, 242,
    145, 42, 39, 227, 156, 198, 225, 193, 219, 93, 122, 175, 249, 0,
    175, 143, 70, 239, 46, 246, 163, 53, 163, 109, 168, 135, 2, 235,
    25, 92, 20, 145, 138, 77, 69, 166, 78, 176, 173, 212, 166, 113,
    94, 161, 41, 50, 239, 49, 111, 164, 70, 60, 2, 37, 171, 75,
    136, 156, 11, 56, 42, 146, 138, 229, 73, 146, 77, 61, 98, 196,
    135, 106, 63, 197, 195, 86, 96, 203, 113, 101, 170, 247, 181, 113,
    80, 250, 108, 7, 255, 237, 129, 226, 79, 107, 112, 166, 103, 241,
    24, 223, 239, 120, 198, 58, 60, 82, 128, 3, 184, 66, 143, 224,
    145, 224, 81, 206, 163, 45, 63, 90, 168, 114, 59, 33, 159, 95,
    28, 139, 123, 98, 125, 196, 15, 70, 194, 253, 54, 14, 109, 226,
    71, 17, 161, 93, 186, 87, 244, 138, 20, 52, 123, 251, 26, 36,
    17, 46, 52, 231, 232, 76, 31, 221, 84, 37, 216, 165, 212, 106,
    197, 242, 98, 43, 39, 175, 254, 145, 190, 84, 118, 222, 187, 136,
    120, 163, 236, 249,
]

BLOCK = 1
TWO = 4


def name8(text: str) -> bytes:
    raw = text.encode("ascii")
    if len(raw) > 8:
        raise SystemExit(f"name too long: {text}")
    return raw + b"\0" * (8 - len(raw))


def i16(n: int) -> bytes:
    return struct.pack("<h", n)


def i32(n: int) -> bytes:
    return struct.pack("<i", n)


def u16(n: int) -> bytes:
    return struct.pack("<H", n)


def u32(n: int) -> bytes:
    return struct.pack("<I", n)


MORTAR = 4


def texel(index: int, col: int, row: int) -> int:
    # Gray squares on a 4-texel grid. A face samples more than one color.
    if (col // 2) % 2 == 1 and (row // 2) % 2 == 1:
        if index == MORTAR:
            return 1
        return MORTAR
    return index


def patch(index: int, w: int = 16, h: int = 16, left: int = 0, top: int = 0) -> bytes:
    # One post per column, topdelta 0, then a 0xFF end. `left` and `top`
    # place a sprite: its anchor is `left` columns in and `top` rows down.
    header = i16(w) + i16(h) + i16(left) + i16(top)
    columns = bytearray()
    offsets = []
    for col in range(w):
        offsets.append(8 + w * 4 + len(columns))
        columns.append(0)
        columns.append(h)
        columns.append(0)
        for row in range(h):
            columns.append(texel(index, col, row))
        columns.append(0)
        columns.append(0xFF)
    ofs = b"".join(i32(n) for n in offsets)
    return header + ofs + bytes(columns)


def flat(index: int) -> bytes:
    pix = bytearray(4096)
    for row in range(64):
        for col in range(64):
            pix[row * 64 + col] = texel(index, col, row)
    return bytes(pix)


def palette() -> bytes:
    rgb = [
        (0, 0, 0),
        (255, 0, 0),
        (255, 128, 0),
        (255, 255, 0),
        (128, 128, 128),
        (0, 255, 0),
        (0, 0, 255),
        (255, 0, 255),
        (255, 255, 255),
    ]
    out = bytearray(768)
    for i, (r, g, b) in enumerate(rgb):
        out[i * 3] = r
        out[i * 3 + 1] = g
        out[i * 3 + 2] = b
    return bytes(out)


def pistol() -> bytes:
    # Doom sound: format 3, 11025 Hz, unsigned samples. Not silence.
    samples = bytearray()
    for i in range(256):
        samples.append(255 if (i // 8) % 2 == 0 else 0)
    return u16(3) + u16(11025) + u32(len(samples)) + bytes(samples)


VERTS = [
    (0, 0),
    (256, 0),
    (256, 64),
    (256, 192),
    (256, 256),
    (0, 256),
    (288, 192),
    (288, 64),
    (448, 192),
    (448, 150),
    (448, 64),
    (480, 150),
    (480, 64),
    (640, 150),
    (640, 64),
    (87, 40),
    (87, 220),
]

# v1, v2, flags, special, front sector, mid, upper, back sector or None.
# Interior of a one-sided line is on the right of v1 -> v2.
LINES = [
    (1, 0, BLOCK, 0, 0, "WALLRED", "-", None),
    (0, 5, BLOCK, 0, 0, "WALLRED", "-", None),
    (5, 4, BLOCK, 0, 0, "WALLORG", "-", None),
    (4, 3, BLOCK, 0, 0, "WALLRED", "-", None),
    (3, 2, TWO, 1, 0, "-", "DOORYEL", 1),
    (2, 1, BLOCK, 0, 0, "WALLRED", "-", None),
    (7, 2, BLOCK, 0, 1, "WALLRED", "-", None),
    (3, 6, BLOCK, 0, 1, "WALLRED", "-", None),
    (6, 7, TWO, 0, 1, "-", "DOORYEL", 2),
    (8, 6, BLOCK, 0, 2, "WALLORG", "-", None),
    (7, 10, BLOCK, 0, 2, "WALLRED", "-", None),
    (8, 9, BLOCK, 11, 2, "WALLRED", "-", None),
    (9, 10, TWO, 27, 2, "-", "DOORYEL", 3),
    (12, 10, BLOCK, 0, 3, "WALLRED", "-", None),
    (9, 11, BLOCK, 0, 3, "WALLRED", "-", None),
    (11, 12, TWO, 0, 3, "-", "DOORYEL", 4),
    (13, 11, BLOCK, 0, 4, "WALLORG", "-", None),
    (13, 14, BLOCK, 0, 4, "WALLRED", "-", None),
    (14, 12, BLOCK, 0, 4, "WALLRED", "-", None),
    (15, 16, BLOCK, 0, 0, "FENCE", "-", None),
]

SECTORS = [
    (0, 128, "FLOOR", "CEIL"),
    (0, 0, "FLOOR", "CEIL"),
    (0, 128, "FLOOR", "CEIL"),
    (0, 0, "FLOOR", "CEIL"),
    (0, 128, "FLOOR", "CEIL"),
]

# x, y, angle degrees, type, flags. Skill bits 7 = easy+medium+hard.
THINGS = [
    (128, 128, 0, 1, 7),
    (200, 128, 0, 3004, 7),
    (128, 40, 270, 3004, 7),
    (128, 170, 0, 2014, 7),
    (128, 220, 0, 2007, 7),
    (220, 220, 0, 2001, 7),
    (200, 220, 0, 6, 7),
    (560, 100, 180, 3001, 7),
]


def build_map_lumps() -> list[tuple[str, bytes]]:
    things = b"".join(i16(x) + i16(y) + i16(ang) + i16(typ) + i16(flags) for x, y, ang, typ, flags in THINGS)
    verts = b"".join(i16(x) + i16(y) for x, y in VERTS)
    sidedefs = bytearray()
    linedefs = bytearray()
    for v1, v2, flags, special, front, mid, upper, back in LINES:
        side0 = len(sidedefs) // 30
        sidedefs += i16(0) + i16(0) + name8(upper) + name8("-") + name8(mid) + i16(front)
        side1 = -1
        if back is not None:
            side1 = len(sidedefs) // 30
            sidedefs += i16(0) + i16(0) + name8(upper) + name8("-") + name8("-") + i16(back)
        linedefs += i16(v1) + i16(v2) + i16(flags) + i16(special) + i16(0) + i16(side0) + i16(side1)
    sectors = b"".join(
        i16(floor) + i16(ceil) + name8(floort) + name8(ceilt) + i16(160) + i16(0) + i16(0)
        for floor, ceil, floort, ceilt in SECTORS
    )
    return [
        ("E1M1", b""),
        ("THINGS", things),
        ("LINEDEFS", bytes(linedefs)),
        ("SIDEDEFS", bytes(sidedefs)),
        ("VERTEXES", verts),
        ("SECTORS", sectors),
    ]


def build_wad() -> bytes:
    lumps = build_map_lumps()
    lumps += [
        ("PLAYPAL", palette()),
        ("WALLRED", patch(1)),
        ("WALLORG", patch(2)),
        ("DOORYEL", patch(3)),
        ("FENCE", patch(4)),
        ("SPRITE", patch(7, 16, 32, 8, 32)),
        ("FLOOR", flat(5)),
        ("CEIL", flat(6)),
        ("DSPISTOL", pistol()),
    ]
    directory = bytearray()
    body = bytearray()
    for lump_name, data in lumps:
        directory += i32(12 + len(body)) + i32(len(data)) + name8(lump_name)
        body += data
    header = b"PWAD" + i32(len(lumps)) + i32(12 + len(body))
    return header + bytes(body) + bytes(directory)


def write_trig() -> None:
    vals = []
    for i in range(257):
        vals.append(int(round(math.sin(i * math.pi / 2.0 / 256.0) * 65536.0)))
    vals[0] = 0
    vals[256] = 65536
    rows = []
    for i in range(0, 257, 8):
        comma = "," if i + 8 < 257 else ""
        rows.append("    " + ", ".join(str(v) for v in vals[i:i + 8]) + comma)
    text = "\n".join([
        "# trig: quarter-turn BAM sine. Index 0 is 0, index 256 is FRACUNIT.",
        "",
        "# FRACUNIT: one map unit in 16.16 fixed point.",
        "pub const FRAC: i64 = 65536",
        "",
        "const FINE_SIN: [257]i32 = [",
        *rows,
        "]",
        "",
        "# Sine of a BAM angle. The top two bits pick the quadrant.",
        "pub fn sin_bam(angle: u32) -> i32",
        "    let q: i64 = (angle >> 30) as i64",
        "    let along: i64 = (((angle & 0x3FFFFFFF) as i64) * 256) >> 30",
        "    if q == 0",
        "        return FINE_SIN[along]",
        "    if q == 1",
        "        return FINE_SIN[256 - along]",
        "    if q == 2",
        "        return 0 - FINE_SIN[along]",
        "    0 - FINE_SIN[256 - along]",
        "",
        "# Cosine is sine one quarter-turn ahead.",
        "pub fn cos_bam(angle: u32) -> i32",
        "    sin_bam(angle +% 0x40000000)",
        "",
    ])
    TRIG_PATH.write_text(text)


def write_rng() -> None:
    if len(RNG) != 256:
        raise SystemExit(f"rng table is {len(RNG)}")
    rows = []
    for i in range(0, 256, 8):
        comma = "," if i + 8 < 256 else ""
        rows.append("    " + ", ".join(str(v) for v in RNG[i:i + 8]) + comma)
    text = "\n".join([
        "# rng: Doom's P_Random table. The index increments before the read.",
        "",
        "const RNG: [256]u8 = [",
        *rows,
        "]",
        "",
        "# The byte P_Random returns when `index` is already the new index.",
        "pub fn rng_at(index: i64) -> i64",
        "    if index < 0 or index >= 256",
        "        return 0",
        "    RNG[index] as i64",
        "",
    ])
    RNG_PATH.write_text(text)


def verify(blob: bytes) -> None:
    assert blob[:4] == b"PWAD"
    count = struct.unpack_from("<i", blob, 4)[0]
    diroff = struct.unpack_from("<i", blob, 8)[0]
    lumps = {}
    for i in range(count):
        at = diroff + i * 16
        pos, size = struct.unpack_from("<ii", blob, at)
        lump_name = blob[at + 8:at + 16].split(b"\0", 1)[0].decode()
        lumps[lump_name] = blob[pos:pos + size]
    assert lumps["E1M1"] == b""
    things = lumps["THINGS"]
    assert len(things) == len(THINGS) * 10
    verts = lumps["VERTEXES"]
    assert len(verts) == len(VERTS) * 4
    lines = lumps["LINEDEFS"]
    assert len(lines) == len(LINES) * 14
    # The blocking wall is the last linedef: verts 15 -> 16, special 0.
    last = lines[-14:]
    v1, v2, flags, special = struct.unpack_from("<hhhh", last, 0)
    assert (v1, v2, flags, special) == (15, 16, BLOCK, 0)
    # First door special is 1, the yellow door special is 27, and 27 comes later.
    specials = []
    for i in range(len(LINES)):
        specials.append(struct.unpack_from("<h", lines, i * 14 + 6)[0])
    assert specials.index(1) < specials.index(27)
    assert 11 in specials
    pistol_lump = lumps["DSPISTOL"]
    assert pistol_lump[8:] != bytes([128]) * (len(pistol_lump) - 8)
    assert len(lumps["PLAYPAL"]) == 768
    assert len(lumps["FLOOR"]) == 4096
    assert RNG[1] == 8
    assert len(RNG) == 256


def main() -> None:
    blob = build_wad()
    verify(blob)
    WAD_PATH.parent.mkdir(parents=True, exist_ok=True)
    WAD_PATH.write_bytes(blob)
    write_trig()
    write_rng()
    print(f"wrote {WAD_PATH} ({len(blob)} bytes)")


if __name__ == "__main__":
    main()
