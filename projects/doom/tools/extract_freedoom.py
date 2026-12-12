# Build test/fixtures/e1m1.wad from a Freedoom Phase 1 IWAD.
#
# The committed wad is E1M1 plus the palette, the textures and flats that
# map uses, every frame of each monster and weapon sprite, the standing
# frame of each pickup, the status bar's pictures and the game's sound
# effects, the music of E1M1 and the GENMIDI instrument bank. Freedoom is
# 3-clause BSD; FREEDOOM-COPYING.txt sits next to the wad. id's doom1.wad
# is never written here.
#
#   python3 projects/doom/tools/extract_freedoom.py PATH/TO/freedoom1.wad

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "test" / "fixtures" / "e1m1.wad"

# Every frame: the monsters the sim knows and the player's weapons.
ANIMATED_PREFIXES = (
    "POSS", "SPOS", "TROO", "SARG", "PISG", "PISF", "SHTG", "SHTF",
)

# Standing frame only: the byte after the four-character sprite name.
SPRITE_PREFIXES = (
    "CLIP", "SHEL", "SHOT",
    "BON1", "BON2", "STIM", "MEDI", "BKEY", "YKEY", "RKEY",
    "BSKU", "YSKU", "RSKU",
)

# The sound effects lib/sfx.ritz names, in its order.
SOUNDS = (
    "DSPISTOL", "DSSHOTGN", "DSDOROPN", "DSDORCLS", "DSITEMUP", "DSWPNUP", "DSPLPAIN", "DSPLDETH",
    "DSPOSIT1", "DSPOSIT2", "DSPOSIT3", "DSBGSIT1", "DSBGSIT2", "DSSGTSIT", "DSPOPAIN", "DSDMPAIN",
    "DSPODTH1", "DSPODTH2", "DSPODTH3", "DSBGDTH1", "DSBGDTH2", "DSSGTDTH", "DSSGTATK", "DSCLAW",
    "DSFIRSHT", "DSSLOP", "DSSWTCHN", "DSSWTCHX", "DSPSTART", "DSPSTOP", "DSSTNMOV", "DSBDOPN",
    "DSBDCLS", "DSNOWAY", "DSOOF",
)

# The music the map plays and the OPL2 patches that voice it.
MUSIC = ("D_E1M1", "GENMIDI")

# The status bar: its background, the arms panel, the numbers, the keys and
# every face.
STATUS_PREFIXES = (
    "STBAR", "STARMS", "STTNUM", "STTPRCNT", "STTMINUS", "STYSNUM", "STGNUM",
    "STKEYS", "STF",
)


def name_of(raw: bytes) -> str:
    return raw.split(b"\0", 1)[0].decode("latin1").rstrip(" ")


def name8(text: str) -> bytes:
    raw = text.encode("latin1")[:8]
    return raw + b"\0" * (8 - len(raw))


def read_lumps(data: bytes):
    if data[:4] not in (b"IWAD", b"PWAD"):
        raise SystemExit("not a wad")
    count, diroff = struct.unpack_from("<ii", data, 4)
    lumps = []
    for i in range(count):
        at = diroff + i * 16
        pos, size = struct.unpack_from("<ii", data, at)
        name = name_of(data[at + 8:at + 16])
        lumps.append((name, pos, size))
    return lumps


def map_window(lumps):
    start = None
    for i, (name, _pos, size) in enumerate(lumps):
        if size == 0 and len(name) == 4 and name[0] == "E" and name[2] == "M":
            start = i
            break
    if start is None:
        raise SystemExit("no episode map")
    end = len(lumps)
    for i in range(start + 1, len(lumps)):
        name, _pos, size = lumps[i]
        if size != 0:
            continue
        if len(name) >= 4 and name[0] == "E" and name[2] == "M":
            end = i
            break
        if name.startswith("MAP") and len(name) == 5:
            end = i
            break
    return start, end


def lump_bytes(data, lumps, name):
    found = None
    for lump_name, pos, size in lumps:
        if lump_name == name:
            found = data[pos:pos + size]
    if found is None:
        raise SystemExit(f"missing {name}")
    return found


def texture_patches(table: bytes, wanted: set):
    count = struct.unpack_from("<i", table, 0)[0]
    used = []
    patches = set()
    for i in range(count):
        offset = struct.unpack_from("<i", table, 4 + i * 4)[0]
        name = name_of(table[offset:offset + 8])
        if name not in wanted:
            continue
        patch_count = struct.unpack_from("<h", table, offset + 20)[0]
        for p in range(patch_count):
            at = offset + 22 + p * 10
            patches.add(struct.unpack_from("<h", table, at + 4)[0])
        used.append(name)
    return used, patches


def pnames_of(blob: bytes):
    count = struct.unpack_from("<i", blob, 0)[0]
    names = []
    for i in range(count):
        at = 4 + i * 8
        names.append(name_of(blob[at:at + 8]))
    return names


# The other face of a switch texture: SW1 is up, SW2 pressed.
def switched(wall: str) -> str:
    return ("SW2" if wall.startswith("SW1") else "SW1") + wall[3:]


def build(data: bytes) -> bytes:
    lumps = read_lumps(data)
    start, end = map_window(lumps)
    by_name = {}
    for name, pos, size in lumps:
        by_name[name] = data[pos:pos + size]

    wanted_walls = set()
    wanted_flats = set()
    sides = by_name_in_window(lumps, start, end, "SIDEDEFS", data)
    for i in range(0, len(sides), 30):
        for off in (4, 12, 20):
            wall = name_of(sides[i + off:i + off + 8])
            if wall and wall != "-":
                wanted_walls.add(wall)
                if wall.startswith(("SW1", "SW2")):
                    wanted_walls.add(switched(wall))
    sectors = by_name_in_window(lumps, start, end, "SECTORS", data)
    for i in range(0, len(sectors), 26):
        for off in (4, 12):
            flat = name_of(sectors[i + off:i + off + 8])
            if flat and flat != "-":
                wanted_flats.add(flat)

    tables = [(t, lump_bytes(data, lumps, t)) for t in ("TEXTURE1", "TEXTURE2") if t in by_name]
    pnames_blob = lump_bytes(data, lumps, "PNAMES")
    patch_ids = set()
    for _t, table in tables:
        patch_ids |= texture_patches(table, wanted_walls)[1]
    pnames = pnames_of(pnames_blob)

    out_lumps = []
    for i in range(start, end):
        name, pos, size = lumps[i]
        if name in ("SEGS", "SSECTORS", "NODES", "REJECT", "BLOCKMAP"):
            continue
        out_lumps.append((name, data[pos:pos + size]))
    out_lumps.append(("PLAYPAL", lump_bytes(data, lumps, "PLAYPAL")[:768]))
    out_lumps.append(("PNAMES", pnames_blob))
    out_lumps.extend(tables)
    for sound in SOUNDS:
        out_lumps.append((sound, lump_bytes(data, lumps, sound)))
    for music in MUSIC:
        out_lumps.append((music, lump_bytes(data, lumps, music)))
    seen = {name for name, _blob in out_lumps}
    for pid in sorted(patch_ids):
        if pid < 0 or pid >= len(pnames):
            continue
        patch = pnames[pid]
        if patch in seen or patch not in by_name:
            continue
        out_lumps.append((patch, by_name[patch]))
        seen.add(patch)
    for flat in sorted(wanted_flats):
        if flat in seen or flat not in by_name:
            continue
        blob = by_name[flat]
        if len(blob) >= 4096:
            out_lumps.append((flat, blob[:4096]))
            seen.add(flat)
    for name, blob in by_name.items():
        if name[:4] in ANIMATED_PREFIXES and name not in seen:
            out_lumps.append((name, blob))
            seen.add(name)
    for name, blob in by_name.items():
        if len(name) < 4 or name[:4] not in SPRITE_PREFIXES:
            continue
        frame = name[4] if len(name) > 4 else "A"
        if frame not in ("A", "\0"):
            continue
        if name in seen:
            continue
        out_lumps.append((name, blob))
        seen.add(name)
    for name, blob in by_name.items():
        if name in seen or not name.startswith(STATUS_PREFIXES):
            continue
        out_lumps.append((name, blob))
        seen.add(name)

    directory = bytearray()
    body = bytearray()
    for lump_name, blob in out_lumps:
        directory += struct.pack("<ii", 12 + len(body), len(blob)) + name8(lump_name)
        body += blob
    header = b"PWAD" + struct.pack("<ii", len(out_lumps), 12 + len(body))
    print(f"{len(out_lumps)} lumps, {12 + len(body) + len(directory)} bytes, {len(wanted_walls)} walls, {len(wanted_flats)} flats")
    return header + bytes(body) + bytes(directory)


def by_name_in_window(lumps, start, end, want, data):
    for i in range(start, end):
        name, pos, size = lumps[i]
        if name == want:
            return data[pos:pos + size]
    raise SystemExit(f"map has no {want}")


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: extract_freedoom.py FREEDOOM1.wad")
    data = Path(sys.argv[1]).read_bytes()
    OUT.write_bytes(build(data))
    print(OUT)


if __name__ == "__main__":
    main()
