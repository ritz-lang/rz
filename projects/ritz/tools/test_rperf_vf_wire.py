#!/usr/bin/env python3
"""The wire check of the SR-IOV VF boot, projects/rperf/tools/vf_wire.py.

The boot feeds it QEMU's capture. These tests feed it captures built here:
one where every request goes to its VF passes whatever else is on the wire,
and one frame of a VF's traffic under another MAC, or one request to
another address, fails.

Run with:
    python3 -m pytest projects/ritz/tools/test_rperf_vf_wire.py -q
"""

from __future__ import annotations

import importlib.util
import struct
from pathlib import Path

from case_table import assert_rows

ROOT = Path(__file__).resolve().parents[3]
VF_WIRE = ROOT / "projects" / "rperf" / "tools" / "vf_wire.py"


def _load():
    spec = importlib.util.spec_from_file_location("rperf_vf_wire", VF_WIRE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


vf_wire = _load()

HOST, NETD = ("52:55:0a:00:02:02", "10.0.2.2"), ("52:54:00:12:34:56", "10.0.2.15")
VF0, VF1 = ("52:54:00:92:34:56", "10.0.2.16"), ("52:54:00:93:34:56", "10.0.2.17")
BROADCAST = "ff:ff:ff:ff:ff:ff"
PORT, CLIENT = 5201, 40000


def _mac(text):
    return bytes.fromhex(text.replace(":", ""))


def _ipv4(src, dst, body, fragment=0):
    addresses = bytes(int(n) for ip in (src[1], dst[1]) for n in ip.split("."))
    header = struct.pack(">BBHHHBBH", 0x45, 0, 20 + len(body), 0, fragment, 64, 17, 0)
    return _mac(dst[0]) + _mac(src[0]) + b"\x08\x00" + header + addresses + body


def _udp(src, dst, sport, dport, payload=b"x" * 64):
    return _ipv4(src, dst, struct.pack(">HHHH", sport, dport, 8 + len(payload), 0) + payload)


def _rr(vf, count):
    pair = [_udp(HOST, vf, CLIENT, PORT), _udp(vf, HOST, PORT, CLIENT)]
    return pair * count + [_udp(HOST, vf, CLIENT, PORT, b"")]


# netd's own traffic: any amount of it says nothing about the VFs'.
BACKGROUND = [
    _mac(BROADCAST) + _mac(HOST[0]) + b"\x08\x06" + bytes(46),
    _udp(NETD, HOST, 123, 123),
    _udp(HOST, NETD, 123, 123),
    _udp(HOST, (BROADCAST, "255.255.255.255"), 67, 68),
] * 50
GOOD = BACKGROUND + _rr(VF0, 3) + _rr(VF1, 2)


def _run(tmp_path, capsys, frames, cut=0):
    capture = struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 128, 1)
    for f in frames:
        kept = f[:128]
        capture += struct.pack("<IIII", 0, 0, len(kept), len(f)) + kept
    path = tmp_path / "wire.pcap"
    path.write_bytes(capture[:len(capture) - cut])
    code = vf_wire.main([str(path), str(PORT), f"{VF0[0]},{VF0[1]},3", f"{VF1[0]},{VF1[1]},2"])
    return code, capsys.readouterr().out


def test_a_capture_with_every_request_on_its_vf_passes(tmp_path, capsys):
    assert _run(tmp_path, capsys, GOOD) == (0, "")


def test_vf_traffic_off_its_vf_fails(tmp_path, capsys):
    def check(frames, want, cut=0):
        code, out = _run(tmp_path, capsys, frames, cut)
        assert code == 1 and want in out, out

    netd_as_vf0 = (NETD[0], VF0[1])
    assert_rows(check, [
        ("request to netd's address", (GOOD + [_udp(HOST, NETD, CLIENT, PORT)], "1 frame")),
        ("reply from netd's address", (GOOD + [_udp(NETD, HOST, PORT, CLIENT)], "1 frame")),
        ("VF address behind netd's MAC", (GOOD + [_udp(HOST, netd_as_vf0, CLIENT, PORT)], "1 frame")),
        ("VF reply sent by netd", (GOOD + [_udp(netd_as_vf0, HOST, PORT, CLIENT)], "1 frame")),
        ("the other VF's MAC", (GOOD + [_udp(HOST, (VF1[0], VF0[1]), CLIENT, PORT)], "1 frame")),
        ("later fragment behind netd's MAC", (GOOD + [_ipv4(HOST, netd_as_vf0, b"x" * 64, 185)], "1 frame")),
        ("a request the capture lacks", (BACKGROUND + _rr(VF0, 2) + _rr(VF1, 2), "2 of the 3 requests")),
        ("no traffic", (BACKGROUND, "0 of the 3 requests")),
        ("a capture cut short", (GOOD, "cut short", 5)),
    ])
