#!/usr/bin/env python3
"""Regenerate the tag fixtures, projects/audio/test/fixtures/tag_*.

Each file is written here byte by byte from the tag layouts, not by a
tagging library, so what test/test_tags.ritz expects follows from the
specifications:

  ID3v2.3.0 and ID3v2.4.0 (id3.org): the 10-byte header with its syncsafe
      size, the extended header, frames (TIT2, TPE1, TALB, TRCK) with text
      encodings 0 (ISO-8859-1), 1 (UTF-16 with BOM), 2 (UTF-16BE) and
      3 (UTF-8), unsynchronisation of the whole tag (2.3) or of one frame
      (2.4, with its data length indicator), padding.
  ID3v1 / ID3v1.1: the 128 bytes at the end of the file, `TAG` first.
  FLAC (RFC 9639 §8): `fLaC`, STREAMINFO, then a VORBIS_COMMENT block
      (the Vorbis I comment header without its framing bit).
  Ogg Vorbis (RFC 3533; Vorbis I spec §4.2, §5): pages of the three header
      packets, the comment header second; no audio packets follow.

The tags carry no audio, the tag reader reads tags only, except
`tag_playable.mp3`, which puts one in front of `l3_notag.mp3`. `bad_tag_*`
files are damaged on purpose; the reader must name what is wrong.

Run with plain python3 from anywhere:
`python3 projects/audio/tools/make_tag_fixtures.py`.
"""

import os
import struct

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "test", "fixtures")

ENC_LATIN1 = 0
ENC_UTF16 = 1
ENC_UTF16BE = 2
ENC_UTF8 = 3

FLAG_UNSYNC = 0x80
FLAG_EXTENDED = 0x40
FLAG_FOOTER = 0x10

# ID3v2.4 frame format flags (the second flag byte).
FRAME24_UNSYNC = 0x02
FRAME24_DATA_LEN = 0x01

FLAC_STREAMINFO = 0
FLAC_PADDING = 1
FLAC_VORBIS_COMMENT = 4
FLAC_LAST = 0x80

OGG_CONTINUED = 0x01
OGG_BOS = 0x02
OGG_SERIAL = 0x6922
OGG_SEGMENT = 255
# Few enough lacing values that a comment header of a few kB spans pages.
OGG_PAGE_SEGMENTS = 8

# lib/tags.ritz's MAX_COMMENTS and MAX_COMMENT_TEXT.
MAX_COMMENTS = 4096
MAX_COMMENT_TEXT = 4096


def syncsafe(n):
    assert n < (1 << 28)
    return bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])


def unsync(data):
    """Insert 0x00 after every 0xFF that precedes 0xE0 or above, or 0x00,
    or ends the data (ID3v2.4 §6.1)."""
    out = bytearray()
    for i, b in enumerate(data):
        out.append(b)
        if b == 0xFF:
            nxt = data[i + 1] if i + 1 < len(data) else 0x00
            if nxt >= 0xE0 or nxt == 0x00:
                out.append(0x00)
    return bytes(out)


def text(enc, s):
    if enc == ENC_LATIN1:
        body = s.encode("latin-1")
    elif enc == ENC_UTF16:
        body = b"\xff\xfe" + s.encode("utf-16-le")
    elif enc == ENC_UTF16BE:
        body = s.encode("utf-16-be")
    else:
        body = s.encode("utf-8")
    return bytes([enc]) + body


def frame23(fid, data, flags=b"\x00\x00"):
    return fid.encode() + struct.pack(">I", len(data)) + flags + data


def frame24(fid, data, flags=0):
    if flags & FRAME24_DATA_LEN:
        plain = data
        if flags & FRAME24_UNSYNC:
            data = unsync(data)
        data = syncsafe(len(plain)) + data
    return fid.encode() + syncsafe(len(data)) + bytes([0, flags]) + data


def id3v2(version, frames, flags=0, extended=b"", padding=0, footer=False):
    body = extended + frames + bytes(padding)
    if footer:
        flags |= FLAG_FOOTER
    head = b"ID3" + bytes([version, 0, flags]) + syncsafe(len(body))
    tail = b"3DI" + bytes([version, 0, flags]) + syncsafe(len(body)) if footer else b""
    return head + body + tail


def id3v1(title, artist, album, track=None):
    def field(s, n):
        raw = s.encode("latin-1")
        assert len(raw) <= n
        return raw + bytes(n - len(raw))

    comment = field("", 30) if track is None else field("", 28) + bytes([0, track])
    return b"TAG" + field(title, 30) + field(artist, 30) + field(album, 30) + b"1999" + comment + b"\x0c"


# Stands in for audio after the tag: an MPEG frame sync the reader must
# not mistake for anything.
AUDIO = b"\xff\xfb\x90\x64" + bytes(60)


def write(name, data):
    with open(os.path.join(OUT, name), "wb") as f:
        f.write(data)


def flac_block(kind, body, last=False):
    head = (kind | (FLAC_LAST if last else 0)).to_bytes(1, "big") + len(body).to_bytes(3, "big")
    return head + body


def vorbis_comment(vendor, comments):
    out = struct.pack("<I", len(vendor)) + vendor.encode()
    out += struct.pack("<I", len(comments))
    for c in comments:
        raw = c.encode("utf-8")
        out += struct.pack("<I", len(raw)) + raw
    return out


def streaminfo():
    # 4096-sample blocks, 44.1 kHz, stereo, 16 bits, length unknown, no MD5.
    return (struct.pack(">HH", 4096, 4096) + bytes(6)
            + ((44100 << 44) | (1 << 41) | (15 << 36)).to_bytes(8, "big") + bytes(16))


def ogg_crc(data):
    r = 0
    for b in data:
        r ^= b << 24
        for _ in range(8):
            r = ((r << 1) ^ 0x04C11DB7 if r & 0x80000000 else r << 1) & 0xFFFFFFFF
    return r


def ogg_page(flags, serial, sequence, laces, body):
    head = b"OggS" + struct.pack("<BBqII", 0, flags, 0, serial, sequence)
    tail = bytes([len(laces)]) + bytes(laces) + body
    return head + struct.pack("<I", ogg_crc(head + bytes(4) + tail)) + tail


def ogg_packets(packets, serial=OGG_SERIAL):
    """The pages of a stream: `packets` in order, the first alone on its BOS
    page, a new page every OGG_PAGE_SEGMENTS lacing values after it."""
    pages = [ogg_page(OGG_BOS, serial, 0, [len(packets[0])], packets[0])]
    segments = []
    for p in packets[1:]:
        for at in range(0, len(p) + 1, OGG_SEGMENT):
            segments.append(p[at:at + OGG_SEGMENT])
    continued = False
    for at in range(0, len(segments), OGG_PAGE_SEGMENTS):
        part = segments[at:at + OGG_PAGE_SEGMENTS]
        pages.append(ogg_page(OGG_CONTINUED if continued else 0, serial, len(pages),
                              [len(x) for x in part], b"".join(part)))
        continued = len(part[-1]) == OGG_SEGMENT
    return pages


# A stereo 44.1 kHz identification header, and the start of a setup header.
VORBIS_IDENT = b"\x01vorbis" + struct.pack("<IBIiiiBB", 0, 2, 44100, 0, 128000, 0, 0xB8, 1)
VORBIS_SETUP = b"\x05vorbis" + bytes(16)


def ogg_vorbis(comment_body):
    """An Ogg Vorbis file whose comment header holds `comment_body`."""
    comment = b"\x03vorbis" + comment_body + b"\x01"
    return b"".join(ogg_packets([VORBIS_IDENT, comment, VORBIS_SETUP]))


def main():
    os.makedirs(OUT, exist_ok=True)

    write("tag_v23_latin1.mp3", id3v2(3, frame23("TIT2", text(ENC_LATIN1, "Café del Mar"))
                                       + frame23("TPE1", text(ENC_LATIN1, "Energy 52"))
                                       + frame23("TALB", text(ENC_LATIN1, "Trance"))
                                       + frame23("TRCK", text(ENC_LATIN1, "3/12") + b"\x00"),
                                       padding=64) + AUDIO)

    # UTF-16 with a BOM, a character outside the BMP (a surrogate pair) and
    # a terminating NUL code unit.
    write("tag_v23_utf16.mp3", id3v2(3, frame23("TIT2", text(ENC_UTF16, "Naïve \U0001F3B5") + b"\x00\x00")
                                      + frame23("TPE1", text(ENC_UTF16, "Émilie"))) + AUDIO)

    # The whole tag unsynchronised: 0xFF (ÿ) followed by 0xE0 (à) gets a 0x00
    # between them, and the frame size counts the bytes before that.
    frames = frame23("TIT2", text(ENC_LATIN1, "ÿà la mode")) + frame23("TPE1", text(ENC_LATIN1, "Sync"))
    write("tag_v23_unsync.mp3", id3v2(3, unsync(frames), flags=FLAG_UNSYNC) + AUDIO)

    # An extended header (2.3: a 4-byte size that excludes itself, 6 bytes
    # of flags and padding size), and a frame of a kind the reader skips.
    ext23 = struct.pack(">I", 6) + bytes(6)
    write("tag_v23_extended.mp3", id3v2(3, frame23("COMM", b"\x00eng\x00a comment")
                                         + frame23("TIT2", text(ENC_LATIN1, "Extended")),
                                         flags=FLAG_EXTENDED, extended=ext23) + AUDIO)

    write("tag_v24_utf16be.mp3", id3v2(4, frame24("TIT2", text(ENC_UTF16BE, "日本"))
                                        + frame24("TPE1", text(ENC_UTF16BE, "Artist"))
                                        + frame24("TRCK", text(ENC_UTF16BE, "7"))) + AUDIO)

    # UTF-8, two values in one frame (2.4 separates them with NUL: the
    # first is the title), an extended header (2.4: a syncsafe size that
    # includes itself), a footer, and one ISO-8859-1 frame unsynchronised
    # (its 0xFF 0xE0 needs it) with its data length indicator.
    ext24 = syncsafe(6) + b"\x01\x00"
    write("tag_v24_utf8.mp3", id3v2(4, frame24("TIT2", text(ENC_UTF8, "Søren\x00Second"))
                                     + frame24("TPE1", text(ENC_LATIN1, "Möÿà"),
                                               flags=FRAME24_UNSYNC | FRAME24_DATA_LEN)
                                     + frame24("TALB", text(ENC_UTF8, "Album")),
                                     flags=FLAG_EXTENDED, extended=ext24, footer=True) + AUDIO)

    write("tag_v1.mp3", AUDIO + id3v1("Old Song", "Old Band", "Old Album", track=9))

    # ID3v2 names the title only; ID3v1 at the end fills in the rest.
    write("tag_v2_and_v1.mp3", id3v2(3, frame23("TIT2", text(ENC_LATIN1, "New Title")))
          + AUDIO + id3v1("Old Title", "Old Band", "Old Album"))

    vc = vorbis_comment("reference libFLAC 1.4.3 20230623",
                        ["title=Flac Song", "Artist=Flac Band", "ALBUM=Lossless",
                         "TRACKNUMBER=04", "TITLE=Second Title", "GENRE=Test"])
    write("tag_vorbis.flac", b"fLaC" + flac_block(FLAC_STREAMINFO, streaminfo())
          + flac_block(FLAC_VORBIS_COMMENT, vc) + flac_block(FLAC_PADDING, bytes(32), last=True)
          + AUDIO)

    write("tag_none.mp3", AUDIO)

    # A stream that plays, under a tag: l3_notag.mp3 (make_mp3_fixtures.py)
    # with an ID3v2.3 tag in front, for jamz's playlist.
    with open(os.path.join(OUT, "l3_notag.mp3"), "rb") as f:
        stream = f.read()
    write("tag_playable.mp3", id3v2(3, frame23("TIT2", text(ENC_LATIN1, "Caf\u00e9 del Mar"))
                                     + frame23("TPE1", text(ENC_LATIN1, "Energy 52"))) + stream)

    # A frame whose size runs past the end of its tag.
    good = frame23("TIT2", text(ENC_LATIN1, "Fine"))
    over = b"TPE1" + struct.pack(">I", 1000) + b"\x00\x00" + text(ENC_LATIN1, "Liar")
    write("bad_tag_frame_size.mp3", id3v2(3, good + over) + AUDIO)

    # A tag that says it is longer than the file.
    whole = id3v2(3, frame23("TIT2", text(ENC_LATIN1, "Cut short")), padding=500)
    write("bad_tag_truncated.mp3", whole[:40])

    write("bad_tag_encoding.mp3", id3v2(3, frame23("TIT2", b"\x07Seven")) + AUDIO)

    # A comment whose length runs past the end of its block.
    bad_vc = struct.pack("<I", 3) + b"abc" + struct.pack("<I", 1) + struct.pack("<I", 4000) + b"TITLE=x"
    write("bad_tag_vorbis.flac", b"fLaC" + flac_block(FLAC_STREAMINFO, streaminfo())
          + flac_block(FLAC_VORBIS_COMMENT, bad_vc, last=True) + AUDIO)

    ogg_comments = ["title=Ogg S\u00f6ng", "Artist=Ogg Band", "ALBUM=Free", "TrackNumber=5/11",
                    "DATE=2002-07-19", "TITLE=Second Title", "no equals sign", "GENRE=Test"]
    vendor = "Xiph.Org libVorbis I 20200704"
    write("tag_vorbis.ogg", ogg_vorbis(vorbis_comment(vendor, ogg_comments)))

    # Cover art, longer than any text the reader keeps, before the tags: the
    # comment header spans pages.
    art = "METADATA_BLOCK_PICTURE=" + "A" * (MAX_COMMENT_TEXT + 1000)
    write("tag_vorbis_spans_pages.ogg", ogg_vorbis(vorbis_comment(vendor, [art] + ogg_comments)))

    # A Theora stream opens first, its pages between the Vorbis stream's.
    video = ogg_packets([b"\x80theora" + bytes(35), b"\x81theora" + bytes(8)], serial=1)
    audio = ogg_packets([VORBIS_IDENT, b"\x03vorbis" + vorbis_comment(vendor, ogg_comments) + b"\x01",
                         VORBIS_SETUP])
    write("tag_vorbis_after_theora.ogg", video[0] + audio[0] + video[1] + b"".join(audio[1:]))

    write("tag_vorbis_none.ogg", ogg_vorbis(vorbis_comment(vendor, [])))
    write("tag_vorbis_blank.ogg", ogg_vorbis(vorbis_comment(vendor, ["TITLE=", "ARTIST=Ogg Band",
                                                                    "TRACKNUMBER=five"])))
    write("tag_opus.ogg", b"".join(ogg_packets([b"OpusHead" + bytes(11),
                                                b"OpusTags" + vorbis_comment(vendor, ogg_comments)])))

    # The most comments, and the longest text, the reader takes.
    many = ["X=y"] * (MAX_COMMENTS - 1) + ["TITLE=Last"]
    write("tag_vorbis_most_comments.ogg", ogg_vorbis(vorbis_comment(vendor, many)))
    write("tag_vorbis_longest_text.ogg", ogg_vorbis(vorbis_comment(vendor, ["TITLE=" + "a" * MAX_COMMENT_TEXT])))

    # One more of each.
    write("bad_tag_ogg_too_many.ogg", ogg_vorbis(vorbis_comment(vendor, ["X=y"] + many)))
    write("bad_tag_ogg_long_text.ogg",
          ogg_vorbis(vorbis_comment(vendor, ["TITLE=" + "a" * (MAX_COMMENT_TEXT + 1)])))

    # Lengths and a count the packet does not hold.
    huge = struct.pack("<I", 0xFFFFFFFF)
    no_vendor = struct.pack("<I", 0)
    write("bad_tag_ogg_vendor_length.ogg", ogg_vorbis(huge + b"abc"))
    write("bad_tag_ogg_comment_length.ogg",
          ogg_vorbis(no_vendor + struct.pack("<I", 1) + struct.pack("<I", 4000) + b"TITLE=x"))
    write("bad_tag_ogg_huge_comment_length.ogg",
          ogg_vorbis(no_vendor + struct.pack("<I", 1) + huge + b"TITLE=x"))
    write("bad_tag_ogg_count.ogg",
          ogg_vorbis(no_vendor + struct.pack("<I", 2) + struct.pack("<I", 7) + b"TITLE=x"))
    write("bad_tag_ogg_huge_count.ogg", ogg_vorbis(no_vendor + huge))

    # A file cut inside the comment header's page, one that ends before that
    # page, one with a byte of it changed, and one without a comment header.
    whole = ogg_packets([VORBIS_IDENT, b"\x03vorbis" + vorbis_comment(vendor, ogg_comments) + b"\x01",
                         VORBIS_SETUP])
    write("bad_tag_ogg_cut.ogg", (whole[0] + whole[1])[:-20])
    write("bad_tag_ogg_ends_early.ogg", whole[0])
    write("bad_tag_ogg_crc.ogg", whole[0] + whole[1][:-1] + bytes([whole[1][-1] ^ 1]))
    write("bad_tag_ogg_no_comment_header.ogg", b"".join(ogg_packets([VORBIS_IDENT, VORBIS_SETUP])))


if __name__ == "__main__":
    main()
