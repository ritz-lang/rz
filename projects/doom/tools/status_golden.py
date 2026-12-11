# The status bar's golden hashes for test/test_status.ritz, from vanilla
# DOOM's st_stuff.c and st_lib.c layout drawn with the wad's own lumps.
#
#   python3 projects/doom/tools/status_golden.py [projects/doom/test/fixtures/e1m1.wad]
#
# Prints, for each state the tests draw, the FNV-1a hash of the 32 status
# rows of a 320 by 200 RGBA frame, R, G, B, 255 per pixel.

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

ST_Y = 168
ST_H = 32
SCREEN_W = 320

AMMO_X, AMMO_Y = 44, 171
HEALTH_X, HEALTH_Y = 90, 171
ARMOR_X, ARMOR_Y = 221, 171
ARMS_BG_X, ARMS_BG_Y = 104, 168
ARMS_X, ARMS_Y, ARMS_DX, ARMS_DY = 111, 172, 12, 10
FACE_X, FACE_Y = 143, 168
KEY_X, KEY_Y = 239, (171, 181, 191)
SMALL_AMMO_Y = (173, 179, 191, 185)     # clip, shell, cell, rocket
SMALL_AMMO_X, SMALL_MAX_X = 288, 314
MAX_AMMO = (200, 50, 300, 50)


def lumps(path):
    data = Path(path).read_bytes()
    count, diroff = struct.unpack_from("<ii", data, 4)
    out = {}
    for i in range(count):
        pos, size = struct.unpack_from("<ii", data, diroff + 16 * i)
        name = data[diroff + 16 * i + 8:diroff + 16 * i + 16].split(b"\0")[0].decode()
        out[name] = data[pos:pos + size]
    return out


def patch(blob):
    width, height, left, top = struct.unpack_from("<hhhh", blob, 0)
    texels = {}
    for col in range(width):
        at = struct.unpack_from("<i", blob, 8 + 4 * col)[0]
        while blob[at] != 255:
            row, length = blob[at], blob[at + 1]
            for k in range(length):
                texels[(col, row + k)] = blob[at + 3 + k]
            at += length + 4
    return width, height, left, top, texels


class Bar:
    def __init__(self, wad):
        self.lumps = lumps(wad)
        self.rows = [[0] * SCREEN_W for _ in range(ST_H)]

    def draw(self, name, x, y):
        _w, _h, left, top, texels = patch(self.lumps[name])
        for (col, row), index in texels.items():
            px, py = x - left + col, y - top + row - ST_Y
            if 0 <= px < SCREEN_W and 0 <= py < ST_H:
                self.rows[py][px] = index

    def number(self, stem, value, digits, x, y):
        width = patch(self.lumps[stem + "0"])[0]
        if value == 0:
            self.draw(stem + "0", x - width, y)
        while value and digits:
            x -= width
            self.draw(stem + str(value % 10), x, y)
            value //= 10
            digits -= 1

    def hash(self, palette):
        h = 14695981039346656037
        for row in self.rows:
            for index in row:
                for byte in (palette[index * 3], palette[index * 3 + 1], palette[index * 3 + 2], 255):
                    h = ((h ^ byte) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
        return h


FACES = []
for pain in range(5):
    FACES += [f"STFST{pain}0", f"STFST{pain}1", f"STFST{pain}2", f"STFTR{pain}0",
              f"STFTL{pain}0", f"STFOUCH{pain}", f"STFEVL{pain}", f"STFKILL{pain}"]
FACES += ["STFGOD0", "STFDEAD0"]


def render(wad, health, armor, bullets, shells, shotgun, keys, face):
    bar = Bar(wad)
    bar.draw("STBAR", 0, ST_Y)
    bar.draw("STARMS", ARMS_BG_X, ARMS_BG_Y)
    bar.number("STTNUM", bullets, 3, AMMO_X, AMMO_Y)
    bar.number("STTNUM", health, 3, HEALTH_X, HEALTH_Y)
    bar.draw("STTPRCNT", HEALTH_X, HEALTH_Y)
    bar.number("STTNUM", armor, 3, ARMOR_X, ARMOR_Y)
    bar.draw("STTPRCNT", ARMOR_X, ARMOR_Y)
    owned = [True, shotgun, False, False, False, False]      # weapons 2 to 7
    for slot in range(6):
        stem = "STYSNUM" if owned[slot] else "STGNUM"
        bar.draw(f"{stem}{slot + 2}", ARMS_X + (slot % 3) * ARMS_DX, ARMS_Y + (slot // 3) * ARMS_DY)
    bar.draw(FACES[face], FACE_X, FACE_Y)
    for row, card in enumerate(keys):                         # blue, yellow, red
        if card:
            bar.draw(f"STKEYS{row}", KEY_X, KEY_Y[row])
    ammo = (bullets, shells, 0, 0)
    for kind in range(4):
        bar.number("STYSNUM", ammo[kind], 3, SMALL_AMMO_X, SMALL_AMMO_Y[kind])
        bar.number("STYSNUM", MAX_AMMO[kind], 3, SMALL_MAX_X, SMALL_AMMO_Y[kind])
    return bar.hash(bar.lumps["PLAYPAL"])


def main():
    wad = sys.argv[1] if len(sys.argv) > 1 else ROOT / "test" / "fixtures" / "e1m1.wad"
    print("start  ", render(wad, 100, 0, 50, 0, False, (False, False, False), 0))
    print("wounded", render(wad, 57, 0, 123, 8, True, (True, True, False), 17))
    print("shot   ", render(wad, 100, 0, 49, 0, False, (False, False, False), 2))
    print("dead   ", render(wad, 0, 0, 7, 0, False, (False, True, False), 41))


if __name__ == "__main__":
    main()
