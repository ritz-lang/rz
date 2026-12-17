#!/usr/bin/env python3
"""Regenerate the Ogg fixtures in projects/media/test/fixtures.

Every file is laid out here, page by page, by a small Ogg writer (RFC 3533),
so the expected packets come from this layout and not from the reader under
test. Packet k of a stream holds bytes `(seed + 31*k + i) & 0xFF`, i = 0..size.

    ogg_span.ogg          serial 0x5EED, five pages:
                          page 0  BOS, P0 (30 B), granule 0
                          page 1  P1 (20 B), the first 255 B of P2, granule 100
                          page 2  continued, 510 B more of P2, granule -1
                          page 3  continued, the last 235 B of P2 (1000 B in
                                  all, over three pages), P3 (7 B), P4 (255 B,
                                  ended by a 0 lacing value), granule 400
                          page 4  EOS, P5 (12 B), granule 500
    ogg_mux.ogg           two streams multiplexed, serials 0xA and 0xB: both
                          BOS pages, then A's and B's pages alternate; each
                          stream's P1 (600 B) spans two of its pages with the
                          other stream's page between them
    ogg_chain.ogg         two streams chained: all of 0xA (BOS to EOS), then
                          all of 0xB
    ogg_chain_reused.ogg  0xA chained to itself: a second link reusing the
                          serial after the first's EOS page
    ogg_bos_pair.ogg      serial 0x5EED: a BOS page holding P0 (4 B) and P1
                          (5 B), then an EOS page with P2 (6 B)
    bad_ogg_crc.ogg       ogg_span.ogg with one byte of page 2's body flipped
    bad_ogg_truncated.ogg ogg_span.ogg cut 5 bytes into page 4's body
    bad_ogg_lost_page.ogg ogg_span.ogg without page 2
    bad_ogg_broken.ogg    ogg_span.ogg with page 2's continued flag cleared
    bad_ogg_eos_open.ogg  a BOS page with P0 (4 B), then an EOS page whose
                          only packet is left open by a 255 lacing value
    bad_ogg_capture.ogg   ogg_span.ogg with 3 junk bytes before page 2
    bad_ogg_version.ogg   ogg_span.ogg with page 1's version set to 1

The small files seed the fuzz corpus (fuzz/ogg/corpus). Run from anywhere:
`python3 projects/media/tools/make_ogg_fixtures.py`. With libogg's tools
on the host, `ogginfo test/fixtures/ogg_span.ogg` lists the same pages.
"""

import hashlib
import os
import struct

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "test", "fixtures")
CORPUS = os.path.join(HERE, "..", "fuzz", "ogg", "corpus")

CONTINUED = 0x01
BOS = 0x02
EOS = 0x04
HEADER = 27


def crc_table():
    table = []
    for i in range(256):
        r = i << 24
        for _ in range(8):
            r = ((r << 1) ^ 0x04C11DB7) if r & 0x80000000 else (r << 1)
            r &= 0xFFFFFFFF
        table.append(r)
    return table


TABLE = crc_table()


def ogg_crc(data):
    crc = 0
    for b in data:
        crc = ((crc << 8) & 0xFFFFFFFF) ^ TABLE[((crc >> 24) ^ b) & 0xFF]
    return crc


def packet(seed, k, size):
    return bytes((seed + 31 * k + i) & 0xFF for i in range(size))


def page(flags, granule, serial, seq, laces, body, version=0):
    """One page; `laces` is its segment table, which must sum to len(body)."""
    assert sum(laces) == len(body) and len(laces) <= 255
    head = b"OggS" + struct.pack("<BBqIII", version, flags, granule, serial, seq, 0)
    head += bytes([len(laces)]) + bytes(laces)
    crc = ogg_crc(head + body)
    return head[:22] + struct.pack("<I", crc) + head[26:] + body


def span_pages():
    s, seed = 0x5EED, 0
    p = [packet(seed, k, n) for k, n in enumerate((30, 20, 1000, 7, 255, 12))]
    return [
        page(BOS, 0, s, 0, [30], p[0]),
        page(0, 100, s, 1, [20, 255], p[1] + p[2][:255]),
        page(CONTINUED, -1, s, 2, [255, 255], p[2][255:765]),
        page(CONTINUED, 400, s, 3, [235, 7, 255, 0], p[2][765:] + p[3] + p[4]),
        page(EOS, 500, s, 4, [12], p[5]),
    ]


def stream_pages(serial, seed):
    """Four pages of one stream: P0 alone (BOS), P1 (600 B) over pages 1 and
    2, P2 (9 B) alone (EOS)."""
    p = [packet(seed, k, n) for k, n in enumerate((16, 600, 9))]
    return [
        page(BOS, 0, serial, 0, [16], p[0]),
        page(0, -1, serial, 1, [255, 255], p[1][:510]),
        page(CONTINUED, 300, serial, 2, [90], p[1][510:]),
        page(EOS, 350, serial, 3, [9], p[2]),
    ]


def with_byte(data, at, value):
    return data[:at] + bytes([value]) + data[at + 1:]


def refresh_crc(pg):
    blank = pg[:22] + b"\0\0\0\0" + pg[26:]
    return pg[:22] + struct.pack("<I", ogg_crc(blank)) + pg[26:]


def main():
    os.makedirs(OUT, exist_ok=True)
    span = span_pages()
    a, b = stream_pages(0xA, 0x40), stream_pages(0xB, 0x80)
    whole = b"".join(span)
    at2 = len(span[0]) + len(span[1])
    at4 = len(b"".join(span[:4]))
    files = {
        "ogg_span.ogg": whole,
        "ogg_mux.ogg": b"".join([a[0], b[0], a[1], b[1], a[2], b[2], a[3], b[3]]),
        "ogg_chain.ogg": b"".join(a + b),
        "ogg_chain_reused.ogg": b"".join(a + a),
        "ogg_bos_pair.ogg": b"".join([
            page(BOS, 0, 0x5EED, 0, [4, 5], packet(0, 0, 4) + packet(0, 1, 5)),
            page(EOS, 10, 0x5EED, 1, [6], packet(0, 2, 6)),
        ]),
        "bad_ogg_crc.ogg": with_byte(whole, at2 + HEADER + 2 + 9, whole[at2 + HEADER + 2 + 9] ^ 0x01),
        "bad_ogg_truncated.ogg": whole[: at4 + HEADER + 1 + 5],
        "bad_ogg_lost_page.ogg": b"".join([span[0], span[1], span[3], span[4]]),
        "bad_ogg_broken.ogg": b"".join(span[:2] + [refresh_crc(with_byte(span[2], 5, 0))] + span[3:]),
        "bad_ogg_eos_open.ogg": b"".join([
            page(BOS, 0, 0x5EED, 0, [4], packet(0, 0, 4)),
            page(EOS, 10, 0x5EED, 1, [255], packet(0, 1, 255)),
        ]),
        "bad_ogg_capture.ogg": b"".join(span[:2]) + b"xyz" + b"".join(span[2:]),
        "bad_ogg_version.ogg": b"".join([span[0], refresh_crc(with_byte(span[1], 4, 1))] + span[2:]),
    }
    for name, data in files.items():
        with open(os.path.join(OUT, name), "wb") as f:
            f.write(data)
    os.makedirs(CORPUS, exist_ok=True)
    for name in ("ogg_span.ogg", "ogg_mux.ogg", "bad_ogg_truncated.ogg", "bad_ogg_broken.ogg"):
        data = files[name]
        digest = hashlib.sha256(data).hexdigest()[:16]
        with open(os.path.join(CORPUS, "0x" + digest + ".bin"), "wb") as f:
            f.write(data)
    offsets, at = [], 0
    for pg in span:
        offsets.append(at)
        at += len(pg)
    print("ogg_span.ogg page offsets:", offsets, "length", at)
    mux = [a[0], b[0], a[1], b[1], a[2], b[2], a[3], b[3]]
    offsets, at = [], 0
    for pg in mux:
        offsets.append(at)
        at += len(pg)
    print("ogg_mux.ogg page offsets:", offsets, "length", at)


if __name__ == "__main__":
    main()
