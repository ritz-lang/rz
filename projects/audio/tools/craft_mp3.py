"""Crafted Layer III streams for the coding tools LAME never uses: intensity
stereo (MPEG-1 and MPEG-2), mixed blocks, dual channel, and the linbits of
tables 22 and 23. Imported by make_mp3_fixtures.py, which decodes each with
FFmpeg for its expected samples.

Each frame is written field by field from the standard's syntax with random
but legal content: block types, gains, scale factors, Huffman tables and
values, count1 quadruples. Main data never uses the bit reservoir. The code
trees come from the same source as lib/mp3_huffman_tables.ritz, through
make_mp3_tables.py.
"""

import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_mp3_tables as tables  # noqa: E402

LONG = {  # long band widths by rate index (lib/mp3_bands.ritz)
    0: [4, 4, 4, 4, 4, 4, 6, 6, 8, 8, 10, 12, 16, 20, 24, 28, 34, 42, 50, 54, 76, 158],
    2: [4, 4, 4, 4, 4, 4, 6, 6, 8, 10, 12, 16, 20, 24, 30, 38, 46, 56, 68, 84, 102, 26],
    3: [6, 6, 6, 6, 6, 6, 8, 10, 12, 14, 16, 20, 24, 28, 32, 38, 46, 52, 60, 68, 58, 54],
    7: [6, 6, 6, 6, 6, 6, 8, 10, 12, 14, 16, 20, 24, 28, 32, 38, 46, 52, 60, 68, 58, 54],
    4: [6, 6, 6, 6, 6, 6, 8, 10, 12, 14, 16, 18, 22, 26, 32, 38, 46, 54, 62, 70, 76, 36],
}
SHORT = {
    0: [4, 4, 4, 4, 6, 8, 10, 12, 14, 18, 22, 30, 56],
    2: [4, 4, 4, 4, 6, 8, 12, 16, 20, 26, 34, 42, 12],
    3: [4, 4, 4, 6, 6, 8, 10, 14, 18, 26, 32, 42, 18],
    7: [4, 4, 4, 6, 8, 10, 12, 14, 18, 24, 30, 40, 18],
    4: [4, 4, 4, 6, 8, 10, 12, 14, 18, 24, 32, 44, 12],
}
# Header fields per (version, rate index).
VERSION_BITS = {1: 3, 2: 2, 25: 0}
RATE_BITS = {0: 0, 2: 2, 3: 0, 4: 1, 7: 1}
MAX_VALUE = {1: 1, 2: 2, 3: 2, 5: 3, 6: 3, 7: 5, 8: 5, 9: 5, 10: 7, 11: 7, 12: 7, 13: 15, 15: 15}
SLEN = [(0, 0), (0, 1), (0, 2), (0, 3), (3, 0), (1, 1), (1, 2), (1, 3),
        (2, 1), (2, 2), (2, 3), (3, 1), (3, 2), (3, 3), (4, 2), (4, 3)]
LSF_COUNTS = [
    [[6, 5, 5, 5], [9, 9, 9, 9], [6, 9, 9, 9]],
    [[6, 5, 7, 3], [9, 9, 12, 6], [6, 9, 12, 6]],
    [[11, 10, 0, 0], [18, 18, 0, 0], [15, 18, 0, 0]],
    [[7, 7, 7, 0], [12, 12, 12, 0], [6, 15, 12, 0]],
    [[6, 6, 6, 3], [12, 9, 9, 6], [6, 12, 9, 6]],
    [[8, 8, 5, 0], [15, 12, 9, 0], [6, 18, 9, 0]],
]


def codebooks(pdmp3):
    """{table: {value: code}} for every big-values table and count1 table A."""
    src = open(pdmp3, encoding="utf-8").read()
    ht = [int(t, 16) for t in tables.array_body(src, "g_huffman_table")]
    books = {}
    for table, offset, treelen in tables.TREES:
        books[table] = {v: c for c, v in tables.walk(ht[offset:offset + treelen], treelen)}
    for t in range(32):
        if t in tables.TREE_OF:
            books[t] = books[tables.TREE_OF[t]]
    return books


class Bits:
    def __init__(self):
        self.bits = []

    def put(self, v, n):
        for i in range(n - 1, -1, -1):
            self.bits.append((v >> i) & 1)

    def code(self, s):
        self.bits.extend(int(c) for c in s)

    def bytes(self):
        b = self.bits + [0] * (-len(self.bits) % 8)
        return bytes(int("".join(map(str, b[i:i + 8])), 2) for i in range(0, len(b), 8))


def long_start(ri, sfb):
    return sum(LONG[ri][:sfb])


class Granule:
    """One granule of one channel: its side information and main data."""

    def __init__(self, rng, ri, lsf, block, books, top, intensity_channel, scfsi_reuse=None):
        self.block = block  # "normal", "start", "short", "mixed", "stop"
        self.switched = block != "normal"
        self.global_gain = rng.randrange(130, 165)
        self.scalefac_scale = rng.randrange(2)
        self.count1_b = rng.randrange(2)
        self.preflag = 0 if lsf else rng.randrange(2)
        self.subblock_gain = [rng.randrange(8) for _ in range(3)]
        self.lsf = lsf
        main = Bits()
        self.write_scale_factors(rng, main, lsf, intensity_channel, scfsi_reuse)
        part2 = len(main.bits)
        # Big values, in pairs, up to line `top`; then count1 quadruples.
        pairs = rng.randrange(0, top // 2 + 1)
        self.big_values = pairs
        if self.switched:
            self.tables = [self.pick_table(rng), self.pick_table(rng)]
            self.region0, self.region1 = 0, 0
            if block in ("short", "mixed"):
                r1 = 3 * sum(SHORT[ri][:3])
            else:
                r1 = long_start(ri, 8)
            bounds = [r1, 576]
        else:
            self.tables = [self.pick_table(rng) for _ in range(3)]
            self.region0 = rng.randrange(0, 10)
            self.region1 = rng.randrange(0, 6)
            bounds = [long_start(ri, self.region0 + 1), long_start(ri, self.region0 + self.region1 + 2)]
        for i in range(0, 2 * pairs, 2):
            region = 0 if i < bounds[0] else (1 if i < bounds[1] else 2)
            t = self.tables[region]
            self.write_pair(rng, main, books, t)
        quads = 0 if 2 * pairs >= top else rng.randrange(0, (top - 2 * pairs) // 4 + 1)
        for _ in range(quads):
            vals = [rng.randrange(2) if rng.random() < 0.4 else 0 for _ in range(4)]
            v = (vals[0] << 3) | (vals[1] << 2) | (vals[2] << 1) | vals[3]
            if self.count1_b:
                main.put(15 - v, 4)
            else:
                main.code(books[32][v])
            for x in vals:
                if x:
                    main.put(rng.randrange(2), 1)
        self.main = main
        self.part2_3_length = len(main.bits)
        assert part2 <= self.part2_3_length

    @staticmethod
    def pick_table(rng):
        return rng.choice([0, 1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 12, 13, 15, 16, 17, 20, 22, 23, 24, 26, 31])

    def write_pair(self, rng, main, books, t):
        if t == 0:
            return
        top = MAX_VALUE.get(t, 15)
        linbits = tables.LINBITS.get(t, 0)
        vals = []
        for _ in range(2):
            v = rng.randrange(top + 1) if rng.random() < 0.6 else 0
            ext = 0
            if linbits and v == 15:
                ext = rng.randrange(min(1 << linbits, 64))
            vals.append((v, ext))
        main.code(books[t][(vals[0][0] << 4) | vals[1][0]])
        for v, ext in vals:
            if linbits and v == 15:
                main.put(ext, linbits)
            if v:
                main.put(rng.randrange(2), 1)

    def bands(self):
        if self.block == "short":
            return "short"
        return "mixed" if self.block == "mixed" else "long"

    def write_scale_factors(self, rng, main, lsf, intensity_channel, scfsi_reuse):
        kind = self.bands()
        if not lsf:
            self.scalefac_compress = rng.randrange(16)
            s1, s2 = SLEN[self.scalefac_compress]
            if kind == "long":
                bounds = [0, 6, 11, 16, 21]
                for g in range(4):
                    if scfsi_reuse and scfsi_reuse[g]:
                        continue
                    n = s1 if g < 2 else s2
                    for _ in range(bounds[g], bounds[g + 1]):
                        main.put(rng.randrange(1 << n), n)
            else:
                low = 17 if kind == "mixed" else 18
                for _ in range(low):
                    main.put(rng.randrange(1 << s1), s1)
                for _ in range(18):
                    main.put(rng.randrange(1 << s2), s2)
            return
        sfc = rng.randrange(512)
        if intensity_channel:
            # Positions FFmpeg and ISO 13818-3 agree on: no zero-width
            # group, no field at its largest (illegal) value, and none
            # over 15, past the end of FFmpeg's table.
            c = rng.choice([c for c in range(180) if c // 36 and (c % 36) // 6 and (c % 36) % 6])
            sfc = 2 * c + rng.randrange(2)
        self.scalefac_compress = sfc
        if intensity_channel:
            c = sfc >> 1
            if c < 180:
                slen, t = [c // 36, (c % 36) // 6, (c % 36) % 6, 0], 3
            elif c < 244:
                d = c - 180
                slen, t = [(d & 63) >> 4, (d & 15) >> 2, d & 3, 0], 4
            else:
                d = c - 244
                slen, t = [d // 3, d % 3, 0, 0], 5
        else:
            if sfc < 400:
                slen, t = [(sfc >> 4) // 5, (sfc >> 4) % 5, (sfc & 15) >> 2, sfc & 3], 0
            elif sfc < 500:
                d = sfc - 400
                slen, t = [(d >> 2) // 5, (d >> 2) % 5, d & 3, 0], 1
            else:
                d = sfc - 500
                slen, t = [d // 3, d % 3, 0, 0], 2
        k = {"long": 0, "short": 1, "mixed": 2}[kind]
        for g in range(4):
            for _ in range(LSF_COUNTS[t][k][g]):
                n = slen[g]
                top = min((1 << n) - 1, 16) if intensity_channel else 1 << n
                main.put(rng.randrange(top) if n else 0, n)

    def side(self, out):
        out.put(self.part2_3_length, 12)
        out.put(self.big_values, 9)
        out.put(self.global_gain, 8)
        out.put(self.scalefac_compress, 9 if self.lsf else 4)
        out.put(1 if self.switched else 0, 1)
        if self.switched:
            bt = {"start": 1, "short": 2, "mixed": 2, "stop": 3}[self.block]
            out.put(bt, 2)
            out.put(1 if self.block == "mixed" else 0, 1)
            for t in self.tables:
                out.put(t, 5)
            for g in self.subblock_gain:
                out.put(g, 3)
        else:
            for t in self.tables:
                out.put(t, 5)
            out.put(self.region0, 4)
            out.put(self.region1, 3)
        if not self.lsf:
            out.put(self.preflag, 1)
        out.put(self.scalefac_scale, 1)
        out.put(self.count1_b, 1)


def frame(rng, books, version, ri, mode, mode_ext, blocks, right_top):
    """One whole frame. `blocks` picks each granule's block; `right_top` is
    the last line the right channel may code (the rest is intensity coded)."""
    lsf = version != 1
    channels = 1 if mode == 3 else 2
    bitrate_index = 14
    bitrate = (320 if not lsf else 160) * 1000
    rate = {0: 44100, 2: 32000, 3: 22050, 4: 24000, 7: 12000}[ri]
    length = (72 if lsf else 144) * bitrate // rate
    side_len = (9 if channels == 1 else 17) if lsf else (17 if channels == 1 else 32)
    room = (length - 4 - side_len) * 8
    intensity = mode == 1 and (mode_ext & 1)
    before = blocks.prev
    while True:
        blocks.prev = before
        granules = []
        scfsi = [[0] * 4 for _ in range(channels)]
        for gr in range(1 if lsf else 2):
            block = blocks(rng)
            row = []
            for ch in range(channels):
                top = right_top if (ch == 1 and intensity) else 576
                reuse = None
                if gr == 1 and block == "normal" and granules[0][ch].block == "normal":
                    scfsi[ch] = [rng.randrange(2) for _ in range(4)]
                    reuse = scfsi[ch]
                row.append(Granule(rng, ri, lsf, block, books, top, intensity and ch == 1, reuse))
            granules.append(row)
        if sum(g.part2_3_length for row in granules for g in row) <= room:
            break
    out = Bits()
    head = (0x7FF << 21) | (VERSION_BITS[version] << 19) | (1 << 17) | (1 << 16)
    head |= (bitrate_index << 12) | (RATE_BITS[ri] << 10) | (mode << 6) | (mode_ext << 4)
    out.put(head, 32)
    if lsf:
        out.put(0, 8)
        out.put(0, 1 if channels == 1 else 2)
    else:
        out.put(0, 9)
        out.put(0, 5 if channels == 1 else 3)
        for ch in range(channels):
            for g in range(4):
                out.put(scfsi[ch][g], 1)
    for row in granules:
        for g in row:
            g.side(out)
    for row in granules:
        for g in row:
            out.bits.extend(g.main.bits)
    data = out.bytes()
    assert len(data) <= length
    return data + bytes(length - len(data))


SHORT_KINDS = ("short", "mixed")


class BlockSequence:
    """Block types as a conforming encoder switches them: a start block
    before short (or mixed) ones and a stop block after. Decoders may rely
    on it: FFmpeg's short IMDCT drops the overlap a long window would leave
    in the last six slots, so a short block follows only a start, short or
    stop, and never after a mixed block, whose low subbands are long."""

    def __init__(self, choices):
        self.short = [b for b in choices if b in SHORT_KINDS]
        self.long = [b for b in choices if b not in SHORT_KINDS + ("start", "stop")] or ["normal"]
        self.prev = "normal"

    def __call__(self, rng):
        if self.prev == "mixed":
            nxt = rng.choice(["mixed", "stop"] if "mixed" in self.short else ["stop"])
        elif self.prev in SHORT_KINDS:
            nxt = rng.choice(self.short + ["stop"])
        elif self.prev == "start":
            nxt = rng.choice(self.short)
        elif self.short and rng.random() < 0.4:
            nxt = "start"
        else:
            nxt = rng.choice(self.long)
        self.prev = nxt
        return nxt


def stream(seed, pdmp3, version, ri, mode, mode_ext, block_choices, frames=12, right_top=120):
    rng = random.Random(seed)
    books = codebooks(pdmp3)
    blocks = BlockSequence(block_choices)
    return b"".join(frame(rng, books, version, ri, mode, mode_ext, blocks, right_top) for _ in range(frames))
