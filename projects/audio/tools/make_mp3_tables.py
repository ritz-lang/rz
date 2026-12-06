#!/usr/bin/env python3
"""Write the Layer III tables: lib/mp3_huffman_tables.ritz, the Huffman code
trees, and lib/mp3_synth_tables.ritz, the filter banks' windows and cosines,
from the ISO 11172-3 reference tables.

The source is PDMP3 (public domain, https://github.com/technosaurus/PDMP3),
whose `g_huffman_table` is the ISO reference decoder's tree layout and whose
`g_synth_dtbl` is the standard's window D[i] (Table 3-B.3) to nine places:

    curl -sSfL -o /tmp/pdmp3/pdmp3.c \
        https://raw.githubusercontent.com/technosaurus/PDMP3/master/pdmp3.c
    python3 projects/audio/tools/make_mp3_tables.py /tmp/pdmp3/pdmp3.c

Every code tree is walked into its (code, value) list and checked to be a
complete prefix code (its Kraft sum is exactly 1) before it is written, and
every window value is checked to be a whole number of 2^-16 steps, which is
how the standard defines it, so it is written exactly as that integer.

The cosines of the IMDCTs and the synthesis matrix, the four block windows
and the alias-reduction butterflies are computed here from their
definitions in the standard, so the decoder builds nothing at run time. Each
cosine table holds one period, cos(n pi / m) for n below 2m, since every
matrix entry is one of those.

Count1 table B (33) is not taken from the source: it is the fixed 4-bit code
whose value is the bitwise complement of the code, and the decoder reads it
directly.
"""

import math
import os
import re
import sys
from fractions import Fraction

LIB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib")
HUFFMAN_OUT = os.path.join(LIB, "mp3_huffman_tables.ritz")
SYNTH_OUT = os.path.join(LIB, "mp3_synth_tables.ritz")

# (table number, offset into g_huffman_table, tree length, linbits), as the
# ISO reference decoder lays them out. Tables 16..23 share one tree, as do
# 24..31; table 0 codes nothing and 4 and 14 do not exist.
TREES = [
    (1, 0, 7), (2, 7, 17), (3, 24, 17), (5, 41, 31), (6, 72, 31),
    (7, 103, 71), (8, 174, 71), (9, 245, 71), (10, 316, 127),
    (11, 443, 127), (12, 570, 127), (13, 697, 511), (15, 1208, 511),
    (16, 1719, 511), (24, 2230, 512), (32, 2742, 31),
]
TREE_OF = {1: 1, 2: 2, 3: 3, 5: 5, 6: 6, 7: 7, 8: 8, 9: 9, 10: 10, 11: 11,
           12: 12, 13: 13, 15: 15, 32: 32}
for t in range(16, 24):
    TREE_OF[t] = 16
for t in range(24, 32):
    TREE_OF[t] = 24
LINBITS = {16: 1, 17: 2, 18: 3, 19: 4, 20: 6, 21: 8, 22: 10, 23: 13,
           24: 4, 25: 5, 26: 6, 27: 7, 28: 8, 29: 9, 30: 11, 31: 13}
# The tree walk in the reference decoder: a byte of 250 or more chains to a
# further offset.
FAR = 250


def array_body(src, name):
    m = re.search(name + r"\s*\[[^\]]*\]\s*=\s*\{(.*?)\};", src, re.S)
    if m is None:
        sys.exit(f"no {name} in the source")
    body = re.sub(r"//[^\n]*", "", m.group(1))
    return [t for t in re.split(r"[\s,]+", body) if t]


def walk(ht, treelen):
    """Every (code, value) the reference tree decodes, by the reference walk."""
    codes = []

    def step(point, code):
        if len(code) > 32:
            sys.exit("a code longer than 32 bits")
        if (ht[point] & 0xFF00) == 0:
            codes.append((code, ht[point] & 0xFF))
            return
        for bit in "01":
            p = point
            if bit == "1":
                while (ht[p] & 0xFF) >= FAR:
                    p += ht[p] & 0xFF
                p += ht[p] & 0xFF
            else:
                while (ht[p] >> 8) >= FAR:
                    p += ht[p] >> 8
                p += ht[p] >> 8
            if p >= treelen:
                sys.exit("a tree walk leaves the tree")
            step(p, code + bit)

    step(0, "")
    kraft = sum(Fraction(1, 2 ** len(c)) for c, _ in codes)
    if kraft != 1:
        sys.exit(f"not a complete prefix code: Kraft sum {kraft}")
    values = [v for _, v in codes]
    if len(set(values)) != len(values):
        sys.exit("a value with two codes")
    return codes


def build_nodes(codes, nodes):
    """Appends the binary tree of `codes` to `nodes`, two slots per node (the
    0 and the 1 child); returns the root's node index. A slot holds a leaf as
    LEAF | value, else the child's node index."""
    root = len(nodes) // 2
    nodes.extend([None, None])
    for code, value in codes:
        node = root
        for i, bit in enumerate(code):
            slot = 2 * node + int(bit)
            if i == len(code) - 1:
                nodes[slot] = LEAF | value
            else:
                if nodes[slot] is None:
                    nodes[slot] = len(nodes) // 2
                    nodes.extend([None, None])
                node = nodes[slot]
    if any(n is None for n in nodes):
        sys.exit("an empty slot in a complete code")
    return root


LEAF = 0x8000


# The alias-reduction coefficients c[i] of ISO 11172-3 Table 3-B.9.
ALIAS_C = [-0.6, -0.535, -0.33, -0.185, -0.095, -0.041, -0.0142, -0.0037]


def emit_f64(lines, name, values, doc=None):
    if doc is not None:
        lines.append("")
        lines.extend(doc.split("\n"))
    lines.append(f"pub const {name}: [{len(values)}]f64 = [")
    for i in range(0, len(values), 4):
        row = ", ".join(repr(float(v)) for v in values[i:i + 4])
        lines.append("    " + row + ("," if i + 4 < len(values) else ""))
    lines.append("]")


def cos_period(m):
    """cos(n pi / m) for n in 0..2m."""
    return [math.cos(n * math.pi / m) for n in range(2 * m)]


def emit_ints(lines, name, kind, values, per_row):
    lines.append(f"pub const {name}: [{len(values)}]{kind} = [")
    for i in range(0, len(values), per_row):
        row = ", ".join(values[i:i + per_row])
        lines.append("    " + row + ("," if i + per_row < len(values) else ""))
    lines.append("]")


def block_windows():
    def long_w(i):
        return math.sin(math.pi / 36 * (i + 0.5))

    def short_w(i):
        return math.sin(math.pi / 12 * (i + 0.5))

    normal = [long_w(i) for i in range(36)]
    start = ([long_w(i) for i in range(18)] + [1.0] * 6 +
             [short_w(i - 18) for i in range(24, 30)] + [0.0] * 6)
    short = [short_w(i) for i in range(12)] + [0.0] * 24
    stop = ([0.0] * 6 + [short_w(i - 6) for i in range(6, 12)] + [1.0] * 6 +
            [long_w(i) for i in range(18, 36)])
    return normal + start + short + stop


def antialias():
    cs = [1 / math.sqrt(1 + c * c) for c in ALIAS_C]
    ca = [c / math.sqrt(1 + c * c) for c in ALIAS_C]
    return cs, ca


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    src = open(sys.argv[1], encoding="utf-8").read()
    ht = [int(t, 16) for t in array_body(src, "g_huffman_table")]
    window = [float(t) for t in array_body(src, "g_synth_dtbl")]
    if len(window) != 512:
        sys.exit("the window has 512 values")
    steps = []
    for w in window:
        s = round(w * 65536)
        if abs(s - w * 65536) > 0.01:
            sys.exit(f"{w} is not a whole number of 2^-16 steps")
        steps.append(s)

    nodes = []
    roots = {}
    for table, offset, treelen in TREES:
        codes = walk(ht[offset:offset + treelen], treelen)
        roots[table] = build_nodes(codes, nodes)
    if len(nodes) // 2 >= LEAF:
        sys.exit("too many nodes for a u16 index")

    lines = [
        "# lib/mp3_huffman_tables.ritz - the Layer III Huffman code trees. Written by",
        "# tools/make_mp3_tables.py from the ISO 11172-3 reference tables; do not edit.",
        "",
        "# A slot of HUFF_NODES with this bit set is a decoded value (x << 4 | y,",
        "# or a count1 quadruple's v w x y bits); otherwise it is the next node.",
        f"pub const HUFF_LEAF: u16 = 0x{LEAF:04X}",
        "",
        "# The code trees, two slots per node: the slot for a 0 bit, then for a 1.",
    ]
    emit_ints(lines, "HUFF_NODES", "u16", [f"0x{n:04X}" for n in nodes], 12)
    lines.append("")
    lines.append("# Each big-values table's root node in HUFF_NODES, by table number;")
    lines.append("# -1 for table 0, which codes only zeros, and for 4 and 14, which do")
    lines.append("# not exist.")
    emit_ints(lines, "HUFF_ROOT", "i64",
              [str(roots[TREE_OF[t]]) if t in TREE_OF else "-1" for t in range(32)], 16)
    lines.append("")
    lines.append("# The extra bits after a 15 in each big-values table.")
    emit_ints(lines, "HUFF_LINBITS", "i64", [str(LINBITS.get(t, 0)) for t in range(32)], 16)
    lines.append("")
    lines.append("# Count1 table A's root node in HUFF_NODES.")
    lines.append(f"pub const COUNT1_A_ROOT: i64 = {roots[32]}")
    write(HUFFMAN_OUT, lines)

    lines = [
        "# lib/mp3_synth_tables.ritz - the Layer III filter banks' windows and",
        "# cosines. Written by tools/make_mp3_tables.py from ISO 11172-3; do not edit.",
        "",
        "# The synthesis window D[i] of ISO 11172-3 Table 3-B.3: whole 2^-16 steps.",
    ]
    emit_f64(lines, "SYNTH_WINDOW", [st / 65536 for st in steps])
    emit_f64(lines, "SYNTH_COS", cos_period(64),
             "# cos(n pi / 64): the synthesis matrix N[i][k] = cos((16 + i)(2k + 1) pi / 64)\n"
             "# is SYNTH_COS[(16 + i)(2k + 1) mod 128].")
    emit_f64(lines, "IMDCT_LONG_COS", cos_period(72),
             "# cos(n pi / 72): the 36-point IMDCT's cos(pi / 72 (2i + 1 + 18)(2k + 1)) is\n"
             "# IMDCT_LONG_COS[(2i + 19)(2k + 1) mod 144].")
    emit_f64(lines, "IMDCT_SHORT_COS", cos_period(24),
             "# cos(n pi / 24): the 12-point IMDCT's cos(pi / 24 (2i + 1 + 6)(2k + 1)) is\n"
             "# IMDCT_SHORT_COS[(2i + 7)(2k + 1) mod 48].")
    emit_f64(lines, "BLOCK_WINDOWS", block_windows(),
             "# The window of each block type (normal, start, short, stop), 36 values\n"
             "# each; a short block uses the first 12 of its row.")
    cs, ca = antialias()
    emit_f64(lines, "ALIAS_CS", cs, "# The alias-reduction butterfly: 1 / sqrt(1 + c^2) ...")
    emit_f64(lines, "ALIAS_CA", ca, "# ... and c / sqrt(1 + c^2), for the eight c of Table 3-B.9.")
    write(SYNTH_OUT, lines)


def write(path, lines):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    print(f"wrote {path}: {len(lines)} lines")


if __name__ == "__main__":
    main()
