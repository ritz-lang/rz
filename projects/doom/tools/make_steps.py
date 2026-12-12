# Build the steps fixture: a 64-wide hall east from the start, in four
# 128-long rooms whose floors climb 24, 24, then 25, and a fifth that drops
# 133 below the fourth. The sixth is exactly the player's 56 high, the
# seventh one lower. The sim's step and fall tests walk it. Run from anywhere:
#   python3 projects/doom/tools/make_steps.py
import struct
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "test" / "fixtures" / "steps.wad"
FLOORS = [0, 24, 48, 73, -60, -60, -60]
ROOM = 128
WIDTH = 64
CEILINGS = [200, 200, 200, 200, 200, -4, -5]
TWO_SIDED = 4
BLOCKING = 1


def name8(text: str) -> bytes:
    return text.encode("ascii").ljust(8, b"\0")


def build() -> bytes:
    rooms = len(FLOORS)
    end = ROOM * rooms
    verts = []

    def vert(x: int, y: int) -> int:
        if (x, y) not in verts:
            verts.append((x, y))
        return verts.index((x, y))

    sides = []
    lines = []

    def side(sector: int) -> int:
        sides.append(struct.pack("<hh8s8s8sh", 0, 0, name8("-"), name8("-"), name8("-"), sector))
        return len(sides) - 1

    def line(a: tuple, b: tuple, flags: int, front: int, back: int = -1) -> None:
        side0 = side(front)
        side1 = side(back) if back >= 0 else -1
        lines.append(struct.pack("<hhhhhhh", vert(*a), vert(*b), flags, 0, 0, side0, side1))

    for room in range(rooms):
        x0, x1 = room * ROOM, (room + 1) * ROOM
        line((x1, 0), (x0, 0), BLOCKING, room)
        line((x0, WIDTH), (x1, WIDTH), BLOCKING, room)
    line((0, 0), (0, WIDTH), BLOCKING, 0)
    line((end, WIDTH), (end, 0), BLOCKING, rooms - 1)
    for room in range(1, rooms):
        line((room * ROOM, 0), (room * ROOM, WIDTH), TWO_SIDED, room, room - 1)

    sectors = b"".join(
        struct.pack("<hh8s8shhh", floor, ceiling, name8("FLOOR"), name8("CEIL"), 160, 0, 0)
        for floor, ceiling in zip(FLOORS, CEILINGS)
    )
    things = struct.pack("<hhhhh", 32, WIDTH // 2, 0, 1, 7)
    lumps = [
        ("E1M1", b""),
        ("THINGS", things),
        ("LINEDEFS", b"".join(lines)),
        ("SIDEDEFS", b"".join(sides)),
        ("VERTEXES", b"".join(struct.pack("<hh", x, y) for x, y in verts)),
        ("SECTORS", sectors),
    ]
    body = bytearray()
    directory = bytearray()
    for lump, data in lumps:
        directory += struct.pack("<ii", 12 + len(body), len(data)) + name8(lump)
        body += data
    return b"PWAD" + struct.pack("<ii", len(lumps), 12 + len(body)) + bytes(body) + bytes(directory)


if __name__ == "__main__":
    PATH.write_bytes(build())
    print(f"wrote {PATH}")
