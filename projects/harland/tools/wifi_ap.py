#!/usr/bin/env python3
"""A WiFi access point for the simulated radio (docs/WIFI.md "The simulated
radio").

    wifi_ap.py --listen PORT --guest PORT [--log FILE] [--malformed] BSS...

The guest's NIC is a virtio-net on QEMU's `-netdev dgram`, so one Ethernet
frame is one UDP datagram on loopback, and this needs no root. An Ethernet
frame with ethertype 0x88B5 carries one 802.11 frame and the channel and
signal it is heard with. This beacons each BSS every 102.4 ms, answers
probe requests on its channel, and logs what it hears.

It also times how long the guest's radio stays on a channel. The radio sends
a dwell frame, of ethertype 0x88B6, as it tunes, and gets it back once that
long has passed here, behind every beacon and answer due by then. So a scan
hears the same networks however long the host stops either side.

BSS is NAME,BAND/CHANNEL,SECURITY,SIGNAL[,quiet], as in
`harland,2.4/6,wpa2,-42`. NAME may use \\xNN escapes. SECURITY is open, wep,
wpa, wpa2, wpa2/wpa3, wpa3, owe or enterprise. A quiet BSS sends no
beacons: only a probe finds it. --malformed also sends frames that are
broken in ways a station must refuse, each naming itself `malformed-N`.

This is written from IEEE 802.11 and shares no code or tables with the
guest, so a mistake on one side shows.
"""

from __future__ import annotations

import argparse
import dataclasses
import select
import socket
import struct
import sys
import time

ETHERTYPE = 0x88B5
DWELL_ETHERTYPE = 0x88B6
AIR_VERSION = 1
BANDS = {"2.4": 1, "5": 2}
BROADCAST = b"\xff" * 6
BEACON_TU = 100
BEACON_SECONDS = BEACON_TU * 1024 / 1_000_000

FC_PROBE_REQUEST = 0x40
FC_PROBE_RESPONSE = 0x50
FC_BEACON = 0x80

RSN_OUI = b"\x00\x0f\xac"
WPA_OUI = b"\x00\x50\xf2"
CCMP = 4
TKIP = 2
# The AKM suites of an RSN element, by the word --security names it with.
RSN_AKMS = {"wpa2": [2], "wpa2/wpa3": [2, 8], "wpa3": [8], "owe": [18], "enterprise": [1]}
SECURITIES = ("open", "wep", "wpa", *RSN_AKMS)


def element(number: int, body: bytes) -> bytes:
    return bytes([number, len(body)]) + body


def suites(oui: bytes, numbers: list[int]) -> bytes:
    return struct.pack("<H", len(numbers)) + b"".join(oui + bytes([n]) for n in numbers)


def rsn(akms: list[int]) -> bytes:
    return struct.pack("<H", 1) + RSN_OUI + bytes([CCMP]) + suites(RSN_OUI, [CCMP]) \
        + suites(RSN_OUI, akms) + b"\x00\x00"


def wpa() -> bytes:
    return WPA_OUI + b"\x01" + struct.pack("<H", 1) + WPA_OUI + bytes([TKIP]) \
        + suites(WPA_OUI, [TKIP]) + suites(WPA_OUI, [2])


@dataclasses.dataclass(frozen=True)
class Bss:
    ssid: bytes
    band: int
    channel: int
    security: str
    signal: int
    quiet: bool
    bssid: bytes

    def elements(self) -> bytes:
        out = element(0, self.ssid) + element(1, bytes([0x8C, 0x12, 0x98, 0x24]))
        if self.band == BANDS["2.4"]:
            out += element(3, bytes([self.channel]))
        if self.security in RSN_AKMS:
            out += element(48, rsn(RSN_AKMS[self.security]))
        out += element(61, bytes([self.channel]) + bytes(21))
        if self.security == "wpa":
            out += element(221, wpa())
        return out


def parse_bss(text: str, index: int) -> Bss:
    """The BSS a command-line word describes; ValueError says what is wrong."""
    fields = text.split(",")
    if len(fields) not in (4, 5) or (len(fields) == 5 and fields[4] != "quiet"):
        raise ValueError(f"{text!r} is not NAME,BAND/CHANNEL,SECURITY,SIGNAL[,quiet]")
    band, _, channel = fields[1].partition("/")
    if band not in BANDS or not channel.isdigit():
        raise ValueError(f"{fields[1]!r} is not 2.4/CHANNEL or 5/CHANNEL")
    if fields[2] not in SECURITIES:
        raise ValueError(f"{fields[2]!r} is not one of {', '.join(SECURITIES)}")
    ssid = fields[0].encode("ascii").decode("unicode_escape").encode("latin-1")
    if len(ssid) > 32:
        raise ValueError(f"{fields[0]!r} is over 32 bytes")
    return Bss(ssid, BANDS[band], int(channel), fields[2], int(fields[3]), len(fields) == 5,
               bytes([0x02, 0x00, 0x00, 0x57, 0x1F, index + 1]))


def management(kind: int, to: bytes, bss: Bss, body: bytes) -> bytes:
    """A beacon or probe response from `bss`, with `body` as its elements."""
    capabilities = 0x0001 | (0x0010 if bss.security != "open" else 0)
    fixed = struct.pack("<QHH", int(time.monotonic() * 1e6), BEACON_TU, capabilities)
    return struct.pack("<HH", kind, 0) + to + bss.bssid + bss.bssid + b"\x00\x00" + fixed + body


def air(bss: Bss, frame: bytes) -> bytes:
    """`frame` in the Ethernet frame that carries it to the guest."""
    header = struct.pack(">BBBbHH", AIR_VERSION, bss.band, bss.channel, bss.signal, len(frame), 0)
    return (BROADCAST + bss.bssid + struct.pack(">H", ETHERTYPE) + header + frame).ljust(60, b"\0")


def malformed(bss: Bss) -> list[bytes]:
    """Frames on `bss`'s channel that describe no network. Each but the
    first has a readable name, so a station that skips a check lists it."""
    def name(n: int) -> bytes:
        return element(0, b"malformed-%d" % n)

    def beacon(body: bytes) -> bytes:
        return management(FC_BEACON, BROADCAST, bss, body)

    group = dataclasses.replace(bss, bssid=b"\x03" + bss.bssid[1:])
    return [
        beacon(b"")[:30],                                            # cut in its fixed fields
        beacon(name(2) + b"\xdd"),                                   # an id with no length
        beacon(name(3) + bytes([221, 200]) + b"short"),              # an element past the end
        beacon(element(0, b"malformed-4".ljust(33, b"!"))),          # a 33-byte name
        beacon(name(5) + element(48, rsn([2])[:9])),                 # RSN cut inside a suite
        beacon(name(6) + element(48, b"\x01\x00" + RSN_OUI + b"\x04\xff\xff")),  # 65535 ciphers
        management(FC_BEACON, BROADCAST, group, name(7)),            # a group address as BSSID
    ]


@dataclasses.dataclass(frozen=True)
class Heard:
    band: int
    channel: int
    frame: bytes


def parse_air(datagram: bytes) -> Heard | None:
    """The 802.11 frame an Ethernet frame carries, or None if it is not one."""
    if len(datagram) < 22 or datagram[12:14] != struct.pack(">H", ETHERTYPE):
        return None
    version, band, channel, _, length, reserved = struct.unpack(">BBBbHH", datagram[14:22])
    if version != AIR_VERSION or reserved != 0 or length > len(datagram) - 22:
        return None
    return Heard(band, channel, datagram[22:22 + length])


@dataclasses.dataclass(frozen=True)
class Dwell:
    band: int
    channel: int
    ms: int


def parse_dwell(datagram: bytes) -> Dwell | None:
    """The dwell an Ethernet frame asks for, or None if it is not one."""
    if len(datagram) < 22 or datagram[12:14] != struct.pack(">H", DWELL_ETHERTYPE):
        return None
    version, band, channel, reserved, _, ms = struct.unpack(">BBBBHH", datagram[14:22])
    return Dwell(band, channel, ms) if version == AIR_VERSION and reserved == 0 else None


def probed_name(frame: bytes) -> bytes | None:
    """The name a probe request asks for, empty for any; None if it is not one."""
    if len(frame) < 26 or frame[0] != FC_PROBE_REQUEST or frame[24] != 0:
        return None
    if frame[25] > len(frame) - 26:
        return None
    return frame[26:26 + frame[25]]


def answers(heard: Heard, networks: list[Bss]) -> list[bytes]:
    """The probe responses `heard` draws."""
    name = probed_name(heard.frame)
    if name is None:
        return []
    return [air(b, management(FC_PROBE_RESPONSE, heard.frame[10:16], b, b.elements()))
            for b in networks
            if (b.band, b.channel) == (heard.band, heard.channel) and name in (b"", b.ssid)]


def band_name(band: int) -> str:
    return {v: k for k, v in BANDS.items()}.get(band, "?")


def describe(datagram: bytes, heard: Heard | None) -> str:
    if not any(datagram):
        return f"blank frame, {len(datagram)} bytes"
    dwell = parse_dwell(datagram)
    if dwell is not None:
        return f"listens on {band_name(dwell.band)}/{dwell.channel} for {dwell.ms} ms"
    if heard is None:
        return f"stray frame, ethertype {datagram[12:14].hex()}, {len(datagram)} bytes"
    what = "probe request" if probed_name(heard.frame) is not None else "802.11 frame"
    return f"{what} on {band_name(heard.band)}/{heard.channel} from {heard.frame[10:16].hex(':')}"


class Air:
    """What the access point sends, and when, by the clock its caller reads."""

    def __init__(self, networks: list[Bss], broken: bool, now: float):
        self.networks = networks
        self.broken = broken
        self.beacon_at = now
        self.dwells: list[tuple[float, bytes]] = []      # when each ends, and its frame

    def hear(self, datagram: bytes, now: float) -> list[bytes]:
        """What the guest's `datagram` draws at once."""
        dwell = parse_dwell(datagram)
        if dwell is not None:
            self.dwells.append((now + dwell.ms / 1000, datagram))
        heard = parse_air(datagram)
        return [] if heard is None else answers(heard, self.networks)

    def due(self, now: float) -> list[bytes]:
        """What is due by `now`: beacons, then the dwells that are over, which
        end behind every frame their channel had."""
        out = []
        if now >= self.beacon_at:
            self.beacon_at = now + BEACON_SECONDS
            for bss in self.networks:
                if not bss.quiet:
                    out.append(air(bss, management(FC_BEACON, BROADCAST, bss, bss.elements())))
                if self.broken:
                    out += [air(bss, frame) for frame in malformed(bss)]
        out += [frame for at, frame in self.dwells if now >= at]
        self.dwells = [(at, frame) for at, frame in self.dwells if now < at]
        return out

    def wait(self, now: float) -> float:
        """Seconds until something is due."""
        return max(0.0, min([self.beacon_at, *(at for at, _ in self.dwells)]) - now)


def serve(sock: socket.socket, guest: tuple[str, int], networks: list[Bss], broken: bool,
          log) -> None:
    def send(datagrams: list[bytes]) -> None:
        for datagram in datagrams:
            try:
                sock.sendto(datagram, guest)
            except ConnectionRefusedError:
                pass                             # QEMU is not up yet, or has gone

    on_air = Air(networks, broken, time.monotonic())
    while True:
        # Everything the guest has sent is heard before a dwell ends.
        while select.select([sock], [], [], 0)[0]:
            try:
                datagram = sock.recv(65536)
            except ConnectionRefusedError:
                continue
            print(f"ap: {describe(datagram, parse_air(datagram))}", file=log, flush=True)
            send(on_air.hear(datagram, time.monotonic()))
        send(on_air.due(time.monotonic()))
        select.select([sock], [], [], on_air.wait(time.monotonic()))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--listen", type=int, required=True, help="UDP port to hear the guest on")
    parser.add_argument("--guest", type=int, required=True, help="UDP port the guest hears on")
    parser.add_argument("--log", default="-", help="where to append what is heard (default stdout)")
    parser.add_argument("--malformed", action="store_true", help="also send broken frames")
    parser.add_argument("bss", nargs="+", metavar="BSS")
    args = parser.parse_args(argv)
    try:
        networks = [parse_bss(text, i) for i, text in enumerate(args.bss)]
    except ValueError as e:
        parser.error(str(e))
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", args.listen))
    log = sys.stdout if args.log == "-" else open(args.log, "a", encoding="utf-8")
    print(f"ap: {len(networks)} networks", file=log, flush=True)
    serve(sock, ("127.0.0.1", args.guest), networks, args.malformed, log)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
