"""harland/tools/wifi_ap.py, the test access point of the simulated radio: the
frames it builds and how it reads the guest's."""

import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "projects" / "harland" / "tools"))
import wifi_ap  # noqa: E402

STATION = bytes.fromhex("52540012 3456")


def heard(band: int, channel: int, frame: bytes) -> wifi_ap.Heard:
    return wifi_ap.Heard(band, channel, frame)


def probe(name: bytes) -> bytes:
    return (struct.pack("<HH", 0x0040, 0) + b"\xff" * 6 + STATION + b"\xff" * 6 + b"\0\0"
            + bytes([0, len(name)]) + name)


def test_bss_words():
    bss = wifi_ap.parse_bss("harland,2.4/6,wpa2,-42", 0)
    assert (bss.ssid, bss.band, bss.channel, bss.security, bss.signal, bss.quiet) \
        == (b"harland", 1, 6, "wpa2", -42, False)
    assert wifi_ap.parse_bss("\\x1b[31m,5/36,open,-60,quiet", 1).ssid == b"\x1b[31m"
    assert wifi_ap.parse_bss("a,5/36,open,-60,quiet", 1).quiet


@pytest.mark.parametrize("word", [
    "harland", "a,6/1,open,-1", "a,2.4/x,open,-1", "a,2.4/1,wpa9,-1", "a,2.4/1,open,-1,loud",
    "a" * 33 + ",2.4/1,open,-1",
])
def test_bad_bss_words_are_refused(word):
    with pytest.raises(ValueError):
        wifi_ap.parse_bss(word, 0)


def test_a_wpa2_beacon_byte_for_byte():
    bss = wifi_ap.parse_bss("ab,2.4/6,wpa2,-42", 0)
    assert bss.elements() == bytes.fromhex(
        "00026162" "01048c129824" "030106"
        "3014" "0100" "000fac04" "0100" "000fac04" "0100" "000fac02" "0000"
        "3d1606") + bytes(21)


def test_air_header():
    bss = wifi_ap.parse_bss("ab,5/36,open,-60", 2)
    datagram = wifi_ap.air(bss, b"frame")
    assert len(datagram) == 60
    assert datagram[:6] == b"\xff" * 6 and datagram[6:12] == bss.bssid
    assert datagram[12:27] == bytes.fromhex("88b5" "01" "02" "24" "c4" "0005" "0000") + b"frame"
    assert wifi_ap.parse_air(datagram) == heard(2, 36, b"frame")


def test_stray_frames_are_not_radio():
    assert wifi_ap.parse_air(b"") is None
    arp = bytes(12) + b"\x08\x06" + bytes(46)
    assert wifi_ap.parse_air(arp) is None
    assert wifi_ap.describe(arp, None) == "stray frame, ethertype 0806, 60 bytes"
    assert wifi_ap.describe(bytes(52), None) == "blank frame, 52 bytes"
    past_the_end = bytes(12) + bytes.fromhex("88b5" "01" "01" "06" "00" "0100" "0000")
    assert wifi_ap.parse_air(past_the_end) is None


def test_a_probe_draws_the_channels_networks():
    networks = [wifi_ap.parse_bss(w, i) for i, w in enumerate(
        ("one,2.4/6,open,-40", "two,2.4/6,open,-41,quiet", "other,2.4/11,open,-42"))]
    assert len(wifi_ap.answers(heard(1, 6, probe(b"")), networks)) == 2
    assert len(wifi_ap.answers(heard(1, 6, probe(b"two")), networks)) == 1
    assert wifi_ap.answers(heard(1, 6, probe(b"other")), networks) == []
    assert wifi_ap.answers(heard(2, 6, probe(b"")), networks) == []
    assert wifi_ap.answers(heard(1, 6, probe(b"one")[:24]), networks) == []
    reply = wifi_ap.parse_air(wifi_ap.answers(heard(1, 6, probe(b"one")), networks)[0])
    assert reply.frame[0] == 0x50 and reply.frame[4:10] == STATION


def test_malformed_frames_name_themselves():
    """All but the first carry a readable name, so a station that lists one shows."""
    frames = wifi_ap.malformed(wifi_ap.parse_bss("a,2.4/6,open,-40", 0))
    assert len(frames) == 7 and len(frames[0]) == 30
    for n, frame in enumerate(frames[1:], start=2):
        assert b"malformed-%d" % n in frame


def dwell(band: int, channel: int, visit: int, ms: int) -> bytes:
    return bytes(6) + STATION + struct.pack(">HBBBBHH", 0x88B6, 1, band, channel, 0, visit, ms)


def kinds(datagrams: list[bytes]) -> list[int | str]:
    """Each frame's first 802.11 byte, or `over` for a dwell's end."""
    return ["over" if wifi_ap.parse_dwell(d) else wifi_ap.parse_air(d).frame[0] for d in datagrams]


def test_a_dwell_ends_when_its_time_has_passed():
    on_air = wifi_ap.Air([], False, 10.0)
    on_air.due(10.0)
    asked = dwell(2, 36, 7, 40)
    assert on_air.hear(asked, 10.0) == []
    assert on_air.due(10.039) == []
    assert on_air.wait(10.0) == pytest.approx(0.040)
    assert on_air.due(10.041) == [asked], "its own frame back"
    assert on_air.due(10.042) == [], "once"


def test_a_passive_dwell_hears_a_beacon_however_late_the_host_is():
    """The radio's 120 ms is past one beacon interval. Whenever the AP gets to
    run again, the beacon due in it goes out before the dwell's end."""
    for woke in (10.121, 10.5, 12.0):
        on_air = wifi_ap.Air([wifi_ap.parse_bss("a,5/36,open,-60", 0)], False, 10.0)
        assert kinds(on_air.due(10.0)) == [0x80]
        on_air.hear(dwell(2, 36, 7, 120), 10.001)
        assert kinds(on_air.due(woke)) == [0x80, "over"]


def test_dwell_frames_are_logged_as_what_they_are():
    asked = dwell(2, 36, 7, 120)
    assert wifi_ap.describe(asked, None) == "listens on 5/36 for 120 ms"
    assert wifi_ap.parse_dwell(asked[:21]) is None
    assert wifi_ap.parse_dwell(asked[:14] + b"\x02" + asked[15:]) is None
    assert wifi_ap.parse_dwell(bytes(12) + b"\x88\xb5" + asked[14:]) is None
