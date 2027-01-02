"""tcpdump on the guest, its files read on the host (session_suite.py;
docs/TRACING.md section 7).

  a ping saved, clipped  the host reads a pcap file: a request and its reply
  a capture killed       its file is whole, and netd takes the next
  a ping printed         a line for each packet
  a bad expression       a usage error
  no right to capture    refused
"""

from __future__ import annotations

import re
import shutil
import struct
from dataclasses import dataclass
from pathlib import Path

from session_guest import Guest
from ssh_logins_session import LISTENING, Login, ssh_argv

GATEWAY = "10.0.2.2"
SNAPLEN = 48
SNAPLEN_DEFAULT = 128
ICMP_CUT = 36                       # two bytes into the ICMP header
COPY_WAIT = 60.0
LINKTYPE_ETHERNET = 1
ETHERTYPE_IPV4 = 0x0800
IPPROTO_ICMP = 1
ECHO_REPLY, ECHO_REQUEST = 0, 8

# netd's own queries may draw an ICMP error, so a ping's lines are looked for
# among others.
ECHO_LINE = re.compile(
    r"^\d\d:\d\d:\d\d\.\d{6} IP (\S+) > (\S+): ICMP echo (request|reply), "
    r"id (\d+), seq (\d+), length \d+\r?$", re.M)


@dataclass(frozen=True)
class Record:
    seconds: int
    orig_len: int
    data: bytes


@dataclass(frozen=True)
class Echo:
    """An ICMP echo; a request and its reply differ in `kind` and swap ends."""
    kind: int
    src: bytes
    dst: bytes
    ident: int
    seq: int


def read_pcap(raw: bytes) -> tuple[int, list[Record]]:
    """A classic little-endian pcap file's snaplen and records. Raises
    ValueError when it is not one, or does not end with a record."""
    if len(raw) < 24:
        raise ValueError(f"{len(raw)} bytes hold no file header")
    magic, major, minor, _zone, _sigfigs, snaplen, link = struct.unpack_from("<IHHiIII", raw)
    if (magic, major, minor, link) != (0xA1B2C3D4, 2, 4, LINKTYPE_ETHERNET):
        raise ValueError(f"magic {magic:#x}, version {major}.{minor}, link type {link}")
    records = []
    at = 24
    while at < len(raw):
        if len(raw) - at < 16:
            raise ValueError(f"a record header is cut off at {at}")
        seconds, micros, kept, orig_len = struct.unpack_from("<IIII", raw, at)
        at += 16
        if micros >= 1_000_000 or not kept <= min(snaplen, orig_len) or kept > len(raw) - at:
            raise ValueError(f"the record before {at}: {micros} us, {kept} of {orig_len} bytes")
        records.append(Record(seconds, orig_len, raw[at:at + kept]))
        at += kept
    return snaplen, records


def echo_in(frame: bytes) -> Echo | None:
    """The ICMP echo an Ethernet frame holds, whole or clipped."""
    if len(frame) < 34 or struct.unpack_from("!H", frame, 12)[0] != ETHERTYPE_IPV4:
        return None
    icmp = 14 + (frame[14] & 15) * 4
    if frame[23] != IPPROTO_ICMP or len(frame) < icmp + 8:
        return None
    kind, _code, _sum, ident, seq = struct.unpack_from("!BBHHH", frame, icmp)
    if kind not in (ECHO_REPLY, ECHO_REQUEST):
        return None
    return Echo(kind, frame[26:30], frame[30:34], ident, seq)


def answered(echoes: list[Echo]) -> int:
    """How many requests have their reply after them."""
    return sum(Echo(ECHO_REPLY, e.dst, e.src, e.ident, e.seq) in echoes[i:]
               for i, e in enumerate(echoes) if e.kind == ECHO_REQUEST)


def tcpdump_checks(guest: Guest, port: int, admin: tuple[str, Path], other: tuple[str, Path],
                   work: Path) -> None:
    """`admin` may capture, `other` may not; each is an account and its key."""
    guest.wait_for(LISTENING, "sshd did not listen")
    guest.settle()
    login = Login(guest, port, *admin)

    start = len(login.out)
    _begin(guest, login, f"tcpdump -c 4 -s {SNAPLEN} -w ping.pcap icmp", SNAPLEN)
    login.run(f"ping -c 3 {GATEWAY}")
    ended = login.run("wait")
    counts = login.said(b"packets dropped", start)
    guest.verdict("over-0" in ended and "4 packets captured" in counts
                  and "0 packets dropped" in counts,
                  "tcpdump -c 4 -w ends at the fourth packet, and counts them", counts)
    records = _saved(guest, port, admin, "ping.pcap", work, SNAPLEN)
    guest.verdict(len(records) == 4, "the file holds four packets", str(records))
    guest.verdict(_echoes(records) >= 1, "a ping's request and its reply among them", str(records))
    guest.verdict(any(len(r.data) == SNAPLEN < r.orig_len for r in records),
                  f"clipped to {SNAPLEN} bytes, their length on the wire kept", str(records))

    pid = _begin(guest, login, "tcpdump -w cut.pcap icmp", SNAPLEN_DEFAULT)
    # The second ping leaves tcpdump a second with nothing to read: the first
    # one's packets are in the file by the time it is killed.
    login.run(f"ping -c 2 {GATEWAY}")
    killed = login.run(f"kill {pid} ; wait")
    guest.verdict("captured" not in killed, "a capture is killed before it ends", killed)
    records = _saved(guest, port, admin, "cut.pcap", work, SNAPLEN_DEFAULT)
    guest.verdict(_echoes(records) >= 1, "its file holds a ping", str(records))

    _begin(guest, login, f"tcpdump -n -c 4 icmp and host {GATEWAY}", SNAPLEN_DEFAULT)
    start = len(login.out)
    login.run(f"ping -c 3 {GATEWAY}")
    login.run("wait")
    printed = login.out[start:].decode(errors="replace")
    lines = ECHO_LINE.findall(printed)
    guest.verdict(any((dst, src, "reply", ident, seq) in lines
                      for src, dst, kind, ident, seq in lines if kind == "request"),
                  "without -w, a request and its reply are a line each", printed)

    start = len(login.out)
    _begin(guest, login, f"tcpdump -c 2 -s {ICMP_CUT} icmp", ICMP_CUT)
    login.run(f"ping -c 1 {GATEWAY}")
    login.run("wait")
    printed = login.out[start:].decode(errors="replace")
    guest.verdict("[|icmp]" in printed, "-s that cuts a header off prints it as cut", printed)

    bad = login.run("tcpdump -w bad.pcap icmp or arp")
    guest.verdict("over-2" in bad, "an expression it cannot read is a usage error", bad)
    absent = login.run("ls bad.pcap")
    guest.verdict("over-0" not in absent, "which makes no file", absent)
    login.leave()

    r = guest.host(ssh_argv(port, *other, "tcpdump -c 1 -w no.pcap"), COPY_WAIT)
    guest.verdict(r.returncode == 1 and "no right to capture packets" in r.stdout + r.stderr,
                  f"{other[0]} may not capture",
                  f"exit {r.returncode}, {r.stdout!r} {r.stderr!r}")


def _begin(guest: Guest, login: Login, command: str, snaplen: int) -> str:
    """Start `command` in the background; its pid, once it is capturing."""
    start = len(login.out)
    login.run(f"{command} &")
    said = login.said(rb"tcpdump: .*\n", start)
    job = re.search(r"\[\d+\] (\d+)", said)
    guest.verdict(job is not None and f"listening, {snaplen} bytes" in said,
                  f"`{command}` listens", said)
    return job[1] if job else ""


def _saved(guest: Guest, port: int, who: tuple[str, Path], name: str, work: Path,
           snaplen: int) -> list[Record]:
    """The records of the guest's file `name`, copied to the host and checked
    there; none when it is no pcap file."""
    copy = work / name
    # Through the host's shell: Guest.host reads what a command prints as text.
    r = guest.host(["sh", "-c", 'out=$1; shift; exec "$@" > "$out"', "sh", str(copy),
                    *ssh_argv(port, *who, f"cat {name}")], COPY_WAIT)
    try:
        said, records = read_pcap(copy.read_bytes())
    except ValueError as e:
        guest.verdict(False, f"{name} is a pcap file", f"{e}; exit {r.returncode}, {r.stderr!r}")
        return []
    guest.verdict(said == snaplen, f"{name} is a pcap file of snaplen {snaplen}", str(said))
    if tcpdump := shutil.which("tcpdump"):
        # Piped: where AppArmor confines tcpdump it may not open `work`.
        r = guest.host(["sh", "-c", 'cat "$1" | "$2" -n -r -', "sh", str(copy), tcpdump],
                       COPY_WAIT)
        guest.verdict(r.returncode == 0 and len(r.stdout.splitlines()) == len(records),
                      f"the host's tcpdump reads {name}", f"{r.stdout!r} {r.stderr!r}")
    return records


def _echoes(records: list[Record]) -> int:
    return answered([e for r in records if (e := echo_in(r.data))])
