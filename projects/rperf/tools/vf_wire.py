#!/usr/bin/env python3
"""Did every request to a VF's server go to that VF, on the wire?

    vf_wire.py CAPTURE PORT MAC,IP,COUNT...

CAPTURE is QEMU's filter-dump of the NIC's netdev. Each MAC,IP,COUNT is a VF,
its server's address and the requests that server answered on UDP PORT.

A frame is astray when it carries a VF's address without that VF's MAC, or
PORT at a guest address that is no VF's: something other than the VF sent it
or was sent it. One is a failure, however many requests there were. So is a
capture with fewer requests to a VF than its server answered: it did not see
the traffic it is to judge.

Exit: 0 = every request went to its VF; 1 = not so, or an unreadable capture.
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

PCAP_MAGIC = 0xA1B2C3D4
PCAP_HEADER = 24
RECORD_HEADER = 16
ETH_HEADER = 14
ETHERTYPE_IPV4 = 0x0800
IPPROTO_UDP = 17
UDP_HEADER = 8
FRAGMENT_OFFSET = 0x1FFF
SHOWN = 5


class BadCapture(Exception):
    """A capture that can't be judged."""


def frames(capture: bytes):
    """Each captured frame's bytes."""
    if len(capture) < PCAP_HEADER or struct.unpack_from("<I", capture)[0] != PCAP_MAGIC:
        raise BadCapture("not a little-endian pcap file")
    at = PCAP_HEADER
    while at < len(capture):
        if at + RECORD_HEADER > len(capture):
            raise BadCapture("the capture is cut short")
        size = struct.unpack_from("<I", capture, at + 8)[0]
        at += RECORD_HEADER
        if at + size > len(capture):
            raise BadCapture("the capture is cut short")
        yield capture[at:at + size]
        at += size


def survey(capture: bytes, port: int, macs: dict[str, str]):
    """The requests sent to each VF address, and a line per astray frame."""
    requests = dict.fromkeys(macs, 0)
    astray = []
    for frame in frames(capture):
        if len(frame) < ETH_HEADER + 20 or struct.unpack_from(">H", frame, 12)[0] != ETHERTYPE_IPV4:
            continue
        eth_dst, eth_src = frame[:6].hex(":"), frame[6:12].hex(":")
        ip = frame[ETH_HEADER:]
        src, dst = (".".join(map(str, ip[i:i + 4])) for i in (12, 16))
        sport = dport = length = None
        first = struct.unpack_from(">H", ip, 6)[0] & FRAGMENT_OFFSET == 0
        udp = ip[(ip[0] & 0xF) * 4:]
        if ip[9] == IPPROTO_UDP and first and len(udp) >= UDP_HEADER:
            sport, dport, length = struct.unpack_from(">HHH", udp)
        to_vf = macs.get(dst) == eth_dst
        from_vf = macs.get(src) == eth_src
        if ((dst in macs or dport == port) and not to_vf) or ((src in macs or sport == port) and not from_vf):
            astray.append(f"{eth_src} {src} -> {eth_dst} {dst}")
        elif to_vf and dport == port and length > UDP_HEADER:
            requests[dst] += 1
    return requests, astray


def main(argv: list[str]) -> int:
    path, port, *vfs = argv
    macs, answered = {}, {}
    for vf in vfs:
        mac, ip, count = vf.split(",")
        macs[ip], answered[ip] = mac, int(count)
    try:
        requests, astray = survey(Path(path).read_bytes(), int(port), macs)
    except (BadCapture, OSError) as e:
        print(f"FAIL: {path}: {e}")
        return 1
    ok = True
    if astray:
        ok = False
        print(f"FAIL: {len(astray)} frame(s) of the VF servers' traffic did not go through their VF:")
        for line in astray[:SHOWN]:
            print(f"  {line}")
    for ip, count in answered.items():
        if requests[ip] < count:
            ok = False
            print(f"FAIL: the capture has {requests[ip]} of the {count} requests {ip} answered")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
