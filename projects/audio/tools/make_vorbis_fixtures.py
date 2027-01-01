#!/usr/bin/env python3
"""Regenerate the Vorbis header fixtures in projects/audio/test/fixtures
(`vorbis_*`).

A Vorbis stream opens with three header packets: identification (type 1),
comment (type 3) and setup (type 5). Each fixture is one raw packet, as an
Ogg page's segments would join it, in a file of its own:

  vorbis_<case>.id        an identification header
  vorbis_<case>.comment   a comment header
  vorbis_<case>.setup     a setup header

The packets are written here from a description, by an LSB-first bit writer
that follows the Vorbis I spec (https://xiph.org/vorbis/doc/Vorbis_I_spec.html,
§2.1.4 bit packing, §3.2.1 codebooks, §4.2 headers, §7.2.2 floor 1, §8.6.1
residues, §9.2.2 float32). No encoder is needed.

Good cases, which test/test_vorbis_setup.ritz checks field by field against
the descriptions below (STEREO_*, MONO_*, COMMENTS):

  stereo   2 channels, 44100 Hz, blocks 256/2048, nominal 128000 bit/s.
           Six codebooks: ordered lengths; flat (unordered) lengths;
           sparse lengths with lookup type 1; ordered lengths with lookup
           type 2 and sequence_p; a residue classbook; a single-entry book.
           Two floor 1s (one with partitions, classes and subclasses, one
           with none), a residue 2 and a residue 1, one mapping with two
           submaps and a coupling step, two modes (short and long).
  mono     1 channel, 22050 Hz, blocks 64/64, the stereo codebooks and a
           seventh with no used entry, a residue 0, one mapping with one
           submap and no coupling, one mode.

  vorbis_stereo.codes  codewords of the stereo setup's books, written as an
           encoder would: book 1's entries 0..7 then 7..0, book 0's entries
           3, 2, 1, 0, then book 5's one entry. The codeword each entry gets
           is assigned here by brute force ("the lowest free codeword of its
           length"), independently of the decoder's algorithm.

Broken cases, `vorbis_bad_<what>.<id|comment|setup>`, change one thing in a
good packet each; the parser must refuse each with the error named in BAD
(the setup ones are parsed with the stereo identification header).

To cross-check against a real encoder on a host that has one: encode any
WAV (`oggenc -o x.ogg in.wav`, or `ffmpeg -i in.wav -c:a libvorbis x.ogg`),
then `python3 make_vorbis_fixtures.py --extract x.ogg /tmp/real` writes the
stream's three header packets as /tmp/real.id, .comment and .setup, which
the Ritz parser must accept (load them as the test loads the stereo ones).
`--describe` on those files is not provided: libvorbis's own `vorbis_info`
or `ogginfo` gives the channels, rate and block sizes to compare.

Run with plain python3 from anywhere:
`python3 projects/audio/tools/make_vorbis_fixtures.py`. The output is
deterministic: running it twice writes the same bytes.
"""

import copy
import math
import os
import sys

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "test", "fixtures")

CODEBOOK_SYNC = 0x564342


class BitWriter:
    """Packs fields least significant bit first, bytes filled from bit 0."""

    def __init__(self):
        self.out = bytearray()
        self.bit = 0

    def write(self, value, n):
        assert 0 <= n <= 32
        assert 0 <= value < (1 << n) or n == 0 and value == 0, (value, n)
        for i in range(n):
            if self.bit % 8 == 0:
                self.out.append(0)
            if (value >> i) & 1:
                self.out[-1] |= 1 << (self.bit % 8)
            self.bit += 1

    def flag(self, b):
        self.write(1 if b else 0, 1)

    def raw(self, data):
        assert self.bit % 8 == 0
        self.out += data
        self.bit += 8 * len(data)

    def codeword(self, code, length):
        """A Huffman codeword: its top bit is read first."""
        for i in range(length - 1, -1, -1):
            self.write((code >> i) & 1, 1)

    def bytes(self):
        return bytes(self.out)


def ilog(v):
    return v.bit_length() if v > 0 else 0


def float32_pack(v):
    """The spec's float32 (§9.2.2) of `v`, which must fit 21 mantissa bits."""
    if v == 0:
        return 0
    sign = 0x80000000 if v < 0 else 0
    m, e = math.frexp(abs(v))       # abs(v) = m * 2^e, 0.5 <= m < 1
    mantissa = int(m * (1 << 21))
    assert mantissa / (1 << 21) == m, "not exact in 21 bits"
    exponent = e - 21 + 788
    return sign | (exponent << 21) | mantissa


def assign_codewords(lengths):
    """Each used entry's codeword: in entry order, the lowest codeword of its
    length that neither has an earlier codeword as a prefix nor is one."""
    taken = []
    codes = []
    for length in lengths:
        if length == 0:
            codes.append(None)
            continue
        for code in range(1 << length):
            ok = True
            for (c, l) in taken:
                short = min(l, length)
                if (c >> (l - short)) == (code >> (length - short)):
                    ok = False
                    break
            if ok:
                break
        else:
            raise ValueError("overspecified lengths")
        taken.append((code, length))
        codes.append(code)
    return codes


def lookup1_values(entries, dims):
    r = 0
    while (r + 1) ** dims <= entries:
        r += 1
    return r


# --- Packets ------------------------------------------------------------


def header(w, packet_type, signature=b"vorbis"):
    w.write(packet_type, 8)
    w.raw(signature)


def ident_packet(d):
    w = BitWriter()
    header(w, d.get("type", 1), d.get("signature", b"vorbis"))
    w.write(d.get("version", 0), 32)
    w.write(d["channels"], 8)
    w.write(d["rate"], 32)
    for key in ("bitrate_max", "bitrate_nominal", "bitrate_min"):
        w.write(d[key] & 0xFFFFFFFF, 32)
    w.write(d["blocksize_0"], 4)
    w.write(d["blocksize_1"], 4)
    w.write(d.get("framing", 1), 1)
    return w.bytes()


def comment_packet(d):
    w = BitWriter()
    header(w, 3)
    w.write(len(d["vendor"]), 32)
    w.raw(d["vendor"])
    w.write(d.get("count", len(d["comments"])), 32)
    for c in d["comments"]:
        w.write(len(c), 32)
        w.raw(c)
    w.write(d.get("framing", 1), 1)
    return w.bytes()


def write_codebook(w, b):
    w.write(b.get("sync", CODEBOOK_SYNC), 24)
    w.write(b["dims"], 16)
    w.write(b["entries"], 24)
    lengths = b["lengths"]
    mode = b["mode"]
    if mode == "ordered":
        w.flag(True)
        runs = b.get("runs")
        start = b.get("start")
        if runs is None:
            start = lengths[0]
            runs = []
            at, length = 0, start
            while at < len(lengths):
                n = 0
                while at + n < len(lengths) and lengths[at + n] == length:
                    n += 1
                runs.append(n)
                at += n
                length += 1
        w.write(start - 1, 5)
        at = 0
        for n in runs:
            w.write(n, ilog(b["entries"] - at))
            at += n
    else:
        w.flag(False)
        sparse = mode == "sparse"
        w.flag(sparse)
        if b.get("header_only"):
            return
        for length in lengths:
            if sparse:
                w.flag(length != 0)
                if length == 0:
                    continue
            w.write(length - 1, 5)
    lookup = b.get("lookup", 0)
    w.write(lookup, 4)
    if lookup in (1, 2):
        w.write(float32_pack(b["minimum"]), 32)
        w.write(float32_pack(b["delta"]), 32)
        w.write(b["value_bits"] - 1, 4)
        w.flag(b["sequence"])
        for m in b["multiplicands"]:
            w.write(m, b["value_bits"])


def write_floor(w, f):
    w.write(f["type"], 16)
    if f["type"] == 0:
        w.write(f["order"], 8)
        w.write(f["rate"], 16)
        w.write(f["bark_map_size"], 16)
        w.write(f["amplitude_bits"], 6)
        w.write(f["amplitude_offset"], 8)
        w.write(len(f["books"]) - 1, 4)
        for book in f["books"]:
            w.write(book, 8)
        return
    if f["type"] != 1:
        return
    w.write(len(f["partition_class"]), 5)
    for c in f["partition_class"]:
        w.write(c, 4)
    for (dims, subclass_bits, masterbook, subbooks) in f["classes"]:
        w.write(dims - 1, 3)
        w.write(subclass_bits, 2)
        if subclass_bits:
            w.write(masterbook, 8)
        for book in subbooks:
            w.write(book + 1, 8)
    w.write(f["multiplier"] - 1, 2)
    w.write(f["range_bits"], 4)
    for x in f["xs"]:
        w.write(x, f["range_bits"])


def write_residue(w, r):
    w.write(r["type"], 16)
    if r["type"] > 2:
        return
    w.write(r["begin"], 24)
    w.write(r["end"], 24)
    w.write(r["partition_size"] - 1, 24)
    w.write(len(r["cascade"]) - 1, 6)
    w.write(r["classbook"], 8)
    for c in r["cascade"]:
        w.write(c & 7, 3)
        w.flag(c >> 3 != 0)
        if c >> 3:
            w.write(c >> 3, 5)
    for c, books in zip(r["cascade"], r["books"]):
        for j in range(8):
            if c & (1 << j):
                w.write(books[j], 8)


def write_mapping(w, m, channels):
    w.write(m.get("type", 0), 16)
    if m.get("type", 0) != 0:
        return
    submaps = m["submaps"]
    w.flag(len(submaps) > 1)
    if len(submaps) > 1:
        w.write(len(submaps) - 1, 4)
    w.flag(len(m["coupling"]) > 0)
    if m["coupling"]:
        w.write(len(m["coupling"]) - 1, 8)
        for (mag, ang) in m["coupling"]:
            w.write(mag, ilog(channels - 1))
            w.write(ang, ilog(channels - 1))
    w.write(m.get("reserved", 0), 2)
    if len(submaps) > 1:
        for x in m["mux"]:
            w.write(x, 4)
    for (time, floor, residue) in submaps:
        w.write(time, 8)
        w.write(floor, 8)
        w.write(residue, 8)


def setup_packet(d, channels):
    w = BitWriter()
    header(w, d.get("type", 5))
    w.write(len(d["books"]) - 1, 8)
    for b in d["books"]:
        write_codebook(w, b)
    w.write(len(d["times"]) - 1, 6)
    for t in d["times"]:
        w.write(t, 16)
    w.write(len(d["floors"]) - 1, 6)
    for f in d["floors"]:
        write_floor(w, f)
    w.write(len(d["residues"]) - 1, 6)
    for r in d["residues"]:
        write_residue(w, r)
    w.write(len(d["mappings"]) - 1, 6)
    for m in d["mappings"]:
        write_mapping(w, m, channels)
    w.write(len(d["modes"]) - 1, 6)
    for (blockflag, window, transform, mapping) in d["modes"]:
        w.flag(blockflag)
        w.write(window, 16)
        w.write(transform, 16)
        w.write(mapping, 8)
    w.write(d.get("framing", 1), 1)
    return w.bytes()


# --- The good streams ---------------------------------------------------

STEREO_IDENT = {
    "channels": 2, "rate": 44100,
    "bitrate_max": 0, "bitrate_nominal": 128000, "bitrate_min": -1,
    "blocksize_0": 8, "blocksize_1": 11,
}

MONO_IDENT = {
    "channels": 1, "rate": 22050,
    "bitrate_max": 0, "bitrate_nominal": 0, "bitrate_min": 0,
    "blocksize_0": 6, "blocksize_1": 6,
}

COMMENTS = {
    "vendor": b"Xiph.Org libVorbis I 20200704 (Reducing Environment)",
    "comments": [b"TITLE=Ritz Overture", b"artist=The Ritz Band", b"ALBUM=Fixtures",
                 b"no equals sign", b"Title=a second title"],
}

BOOKS = [
    # 0: ordered lengths 1, 2, 3, 3: codewords 0, 10, 110, 111.
    {"dims": 1, "entries": 4, "mode": "ordered", "lengths": [1, 2, 3, 3]},
    # 1: flat lengths.
    {"dims": 1, "entries": 8, "mode": "flat", "lengths": [2, 2, 3, 3, 3, 4, 5, 5]},
    # 2: sparse lengths, lookup 1: lookup1_values(6, 2) = 2 shared values.
    {"dims": 2, "entries": 6, "mode": "sparse", "lengths": [1, 0, 2, 0, 0, 2],
     "lookup": 1, "minimum": -1.0, "delta": 1.0, "value_bits": 2, "sequence": False,
     "multiplicands": [0, 2]},
    # 3: ordered lengths, lookup 2 with sequence_p: 4 entries x 2 values.
    {"dims": 2, "entries": 4, "mode": "ordered", "lengths": [2, 2, 2, 2],
     "lookup": 2, "minimum": 0.5, "delta": 0.25, "value_bits": 3, "sequence": True,
     "multiplicands": [1, 2, 3, 4, 5, 6, 7, 0]},
    # 4: a residue classbook: 3 classifications, 2 per classword, 3^2 = 9.
    {"dims": 2, "entries": 9, "mode": "flat", "lengths": [3, 3, 3, 3, 3, 3, 3, 4, 4]},
    # 5: one entry alone.
    {"dims": 1, "entries": 1, "mode": "flat", "lengths": [1]},
]

FLOOR_FULL = {
    "type": 1, "partition_class": [0, 1, 1],
    "classes": [(2, 0, None, [1]), (3, 1, 0, [-1, 5])],
    "multiplier": 2, "range_bits": 7,
    "xs": [64, 32, 16, 96, 8, 112, 48, 4],
}

FLOOR_BARE = {"type": 1, "partition_class": [], "classes": [], "multiplier": 1,
              "range_bits": 4, "xs": []}

RESIDUE_2 = {
    "type": 2, "begin": 0, "end": 512, "partition_size": 32, "classbook": 4,
    "cascade": [0b001, 0b011, 0b10000100],
    "books": [[2] + [None] * 7, [2, 3] + [None] * 6, [None, None, 3, None, None, None, None, 2]],
}

RESIDUE_1 = {
    "type": 1, "begin": 16, "end": 256, "partition_size": 16, "classbook": 4,
    "cascade": [0b001, 0],
    "books": [[3] + [None] * 7, [None] * 8],
}

STEREO_SETUP = {
    "books": BOOKS,
    "times": [0],
    "floors": [FLOOR_FULL, FLOOR_BARE],
    "residues": [RESIDUE_2, RESIDUE_1],
    "mappings": [{"coupling": [(0, 1)], "mux": [0, 1], "submaps": [(0, 0, 0), (0, 1, 1)]}],
    "modes": [(False, 0, 0, 0), (True, 0, 0, 0)],
}

MONO_SETUP = {
    # A seventh book with every entry unused: it parses, and decodes nothing.
    "books": BOOKS + [{"dims": 1, "entries": 3, "mode": "sparse", "lengths": [0, 0, 0]}],
    "times": [0],
    "floors": [FLOOR_BARE],
    "residues": [{"type": 0, "begin": 0, "end": 32, "partition_size": 8, "classbook": 4,
                  "cascade": [1], "books": [[2] + [None] * 7]}],
    "mappings": [{"coupling": [], "mux": [0], "submaps": [(0, 0, 0)]}],
    "modes": [(False, 0, 0, 0)],
}


def codes_packet():
    """Codewords of the stereo books, as an audio packet would hold them."""
    w = BitWriter()
    for book, entries in ((1, list(range(8)) + list(range(7, -1, -1))), (0, [3, 2, 1, 0]), (5, [0])):
        lengths = BOOKS[book]["lengths"]
        codes = assign_codewords(lengths)
        for e in entries:
            w.codeword(codes[e], lengths[e])
    return w.bytes()


# --- The broken ones ----------------------------------------------------


def changed(base, edit):
    d = copy.deepcopy(base)
    edit(d)
    return d


def set_key(key, value):
    def edit(d):
        d[key] = value
    return edit


def book_edit(index, **fields):
    def edit(d):
        d["books"][index].update(fields)
    return edit


def changed_books(edits):
    def edit(d):
        for index, fields in edits.items():
            d["books"][index].update(fields)
    return edit


def floor_edit(index, **fields):
    def edit(d):
        d["floors"][index].update(fields)
    return edit


def residue_edit(index, **fields):
    def edit(d):
        d["residues"][index].update(fields)
    return edit


def mapping_edit(**fields):
    def edit(d):
        d["mappings"][0].update(fields)
    return edit


def bad_ident(name, edit):
    return name, "id", ident_packet(changed(STEREO_IDENT, edit))


def bad_setup(name, edit):
    return name, "setup", setup_packet(changed(STEREO_SETUP, edit), STEREO_IDENT["channels"])


def cut(data, keep):
    return data[:keep]


def bad_cases():
    """(name, packet kind, bytes) for each broken fixture; the error each
    must give is in BAD."""
    stereo_setup = setup_packet(STEREO_SETUP, STEREO_IDENT["channels"])
    cases = [
        bad_ident("ident_type", set_key("type", 3)),
        bad_ident("ident_signature", set_key("signature", b"vorbiz")),
        bad_ident("ident_version", set_key("version", 1)),
        bad_ident("ident_channels", set_key("channels", 0)),
        bad_ident("ident_rate", set_key("rate", 0)),
        bad_ident("ident_blocksize_order", set_key("blocksize_0", 12)),
        bad_ident("ident_blocksize_small", set_key("blocksize_0", 5)),
        bad_ident("ident_blocksize_large", set_key("blocksize_1", 14)),
        bad_ident("ident_framing", set_key("framing", 0)),
        ("ident_truncated", "id", cut(ident_packet(STEREO_IDENT), 20)),
        ("comment_framing", "comment", comment_packet(changed(COMMENTS, set_key("framing", 0)))),
        ("comment_count", "comment", comment_packet(changed(COMMENTS, set_key("count", 0xFFFFFFFF)))),
        bad_setup("setup_type", set_key("type", 1)),
        bad_setup("setup_framing", set_key("framing", 0)),
        ("setup_truncated", "setup", cut(stereo_setup, len(stereo_setup) - 3)),
        bad_setup("codebook_sync", book_edit(1, sync=0x564343)),
        bad_setup("codebook_dimensions", book_edit(1, dims=0)),
        # 2^24 - 1 entries of one dimension: 25 bits between them.
        bad_setup("codebook_too_many_entries",
                  book_edit(1, entries=0xFFFFFF, header_only=True)),
        # Within the limit, but 5 bits each would run far past the packet.
        bad_setup("codebook_entries_past_end",
                  book_edit(1, entries=100000, header_only=True)),
        # Two complete ordered books of 2^17 entries, in a few bytes each:
        # with the other four they pass the 2^18 a setup header may have.
        bad_setup("codebooks_too_many_entries_together", changed_books({
            0: dict(mode="ordered", entries=1 << 17, runs=[1 << 17], start=17),
            1: dict(mode="ordered", entries=1 << 17, runs=[1 << 17], start=17)})),
        bad_setup("codebook_overspecified", book_edit(1, lengths=[1, 1, 1, 3, 3, 4, 5, 5])),
        bad_setup("codebook_underspecified", book_edit(1, lengths=[2, 2, 3, 3, 3, 4, 5, 6])),
        # An ordered run that claims more entries than are left.
        bad_setup("codebook_run_overflow", book_edit(0, runs=[1, 1, 3], start=1)),
        # Ordered lengths that pass 32 bits: 32, then 33.
        bad_setup("codebook_length_33", book_edit(0, runs=[1, 1, 2], start=32)),
        bad_setup("codebook_lookup_type", book_edit(1, lookup=3)),
        bad_setup("time_transform", set_key("times", [0, 1])),
        bad_setup("floor0", floor_edit(1, type=0, order=8, rate=44100, bark_map_size=256,
                                        amplitude_bits=6, amplitude_offset=100, books=[0])),
        bad_setup("floor_type", floor_edit(1, type=2)),
        bad_setup("floor_duplicate_x", floor_edit(0, xs=[64, 32, 16, 96, 8, 112, 32, 4])),
        # 31 partitions of 3 values: 93 X values with the two ends.
        bad_setup("floor_too_many_x", floor_edit(0, partition_class=[1] * 31,
                                                 xs=list(range(1, 94)), range_bits=7)),
        bad_setup("floor_missing_book", floor_edit(0, classes=[(2, 0, None, [1]), (3, 1, 6, [-1, 5])])),
        bad_setup("residue_type", residue_edit(1, type=3)),
        # 258 is 2 in its low byte: the whole 16-bit field is the type.
        bad_setup("residue_type_wide", residue_edit(1, type=258)),
        # 4 classifications need 4^2 = 16 classbook entries; book 4 has 9.
        bad_setup("residue_small_classbook",
                  residue_edit(1, cascade=[1, 0, 0, 0], books=[[3] + [None] * 7] + [[None] * 8] * 3)),
        bad_setup("residue_book_without_values", residue_edit(1, books=[[1] + [None] * 7, [None] * 8])),
        bad_setup("residue_missing_book", residue_edit(1, books=[[6] + [None] * 7, [None] * 8])),
        bad_setup("mapping_type", mapping_edit(type=1)),
        bad_setup("mapping_coupling_same", mapping_edit(coupling=[(1, 1)])),
        bad_setup("mapping_reserved", mapping_edit(reserved=2)),
        bad_setup("mapping_mux", mapping_edit(mux=[0, 2])),
        bad_setup("mapping_missing_floor", mapping_edit(submaps=[(0, 0, 0), (0, 2, 1)])),
        bad_setup("mapping_missing_residue", mapping_edit(submaps=[(0, 0, 0), (0, 1, 2)])),
        bad_setup("mode_window", set_key("modes", [(False, 1, 0, 0), (True, 0, 0, 0)])),
        bad_setup("mode_transform", set_key("modes", [(False, 0, 0, 0), (True, 0, 1, 0)])),
        bad_setup("mode_missing_mapping", set_key("modes", [(False, 0, 0, 0), (True, 0, 0, 1)])),
    ]
    return cases


# The error each broken fixture must give, for the reader of the test.
BAD = {
    "ident_type": "BadPacketType", "ident_signature": "BadSignature",
    "ident_version": "BadVersion", "ident_channels": "BadChannels", "ident_rate": "BadRate",
    "ident_blocksize_order": "BadBlocksize", "ident_blocksize_small": "BadBlocksize",
    "ident_blocksize_large": "BadBlocksize", "ident_framing": "BadFraming",
    "ident_truncated": "Truncated", "comment_framing": "BadFraming", "comment_count": "Truncated",
    "setup_type": "BadPacketType", "setup_framing": "BadFraming", "setup_truncated": "Truncated",
    "codebook_sync": "BadCodebookSync", "codebook_dimensions": "BadCodebookDimensions",
    "codebook_too_many_entries": "TooManyEntries", "codebook_entries_past_end": "TooManyEntries",
    "codebooks_too_many_entries_together": "TooManyEntries",
    "codebook_overspecified": "OverspecifiedCodebook",
    "codebook_underspecified": "UnderspecifiedCodebook",
    "codebook_run_overflow": "BadCodebookLengths", "codebook_length_33": "BadCodebookLengths",
    "codebook_lookup_type": "BadLookupType", "time_transform": "NonzeroTimeTransform",
    "floor0": "UnsupportedFloor0", "floor_type": "BadFloorType",
    "floor_duplicate_x": "BadFloor", "floor_too_many_x": "BadFloor",
    "floor_missing_book": "MissingCodebook", "residue_type": "BadResidueType",
    "residue_type_wide": "BadResidueType",
    "residue_small_classbook": "BadResidue", "residue_book_without_values": "BadResidue",
    "residue_missing_book": "MissingCodebook", "mapping_type": "BadMappingType",
    "mapping_coupling_same": "BadCoupling", "mapping_reserved": "BadMapping",
    "mapping_mux": "BadMapping", "mapping_missing_floor": "MissingFloor",
    "mapping_missing_residue": "MissingResidue", "mode_window": "BadMode",
    "mode_transform": "BadMode", "mode_missing_mapping": "MissingMapping",
}


# --- Real streams -------------------------------------------------------


def extract(ogg_path, stem):
    """The first three packets of the first logical stream in an Ogg file,
    written as `<stem>.id`, `.comment` and `.setup`."""
    data = open(ogg_path, "rb").read()
    packets, current, at, serial = [], bytearray(), 0, None
    while at < len(data) and len(packets) < 3:
        assert data[at:at + 4] == b"OggS", "not an Ogg page"
        page_serial = int.from_bytes(data[at + 14:at + 18], "little")
        segments = data[at + 26]
        table = data[at + 27:at + 27 + segments]
        body = at + 27 + segments
        if serial is None:
            serial = page_serial
        for lacing in table:
            if page_serial == serial:
                current += data[body:body + lacing]
                if lacing < 255:
                    packets.append(bytes(current))
                    current = bytearray()
            body += lacing
        at = body
    for packet, ext in zip(packets, ("id", "comment", "setup")):
        with open(f"{stem}.{ext}", "wb") as f:
            f.write(packet)


def write(name, ext, data):
    with open(os.path.join(OUT, f"vorbis_{name}.{ext}"), "wb") as f:
        f.write(data)


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--extract":
        extract(sys.argv[2], sys.argv[3])
        return
    os.makedirs(OUT, exist_ok=True)
    write("stereo", "id", ident_packet(STEREO_IDENT))
    write("stereo", "comment", comment_packet(COMMENTS))
    write("stereo", "setup", setup_packet(STEREO_SETUP, STEREO_IDENT["channels"]))
    write("stereo", "codes", codes_packet())
    write("mono", "id", ident_packet(MONO_IDENT))
    write("mono", "setup", setup_packet(MONO_SETUP, MONO_IDENT["channels"]))
    cases = bad_cases()
    assert sorted(name for name, _, _ in cases) == sorted(BAD)
    for name, kind, data in cases:
        write("bad_" + name, kind, data)


if __name__ == "__main__":
    main()
