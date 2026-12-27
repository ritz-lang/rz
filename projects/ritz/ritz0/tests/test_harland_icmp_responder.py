"""The kernel's network edge answers a peer's ping, counts it and logs it (AGAST #1851).

The EC2 acceptance for #1851 is a peer instance pinging harland: the serial
log must show the request arriving from the peer's address and the reply
leaving. The pre-init responder window (``network_wait_for_peer_ping``)
reads two counters to tell "no peer yet" (keep polling) from "answered"
(stop), and prints them so the serial evidence reports totals, not claims.

The kernel's IPv4 host (``net/host.ritz``) is a function from frame to
frame, unit-tested in ``projects/harland/test/test_net_host.ritz``. This
test is the edge around it, ``net/stack.ritz``: the NIC, the clock, the
counters and the log lines the boot scripts grep. It compiles both real
modules, ``drivers/netdev.ritz`` under them and the netstack codecs they
are built on, against a virtio-net driver that is a one-frame queue, a
clock that is a variable and a klog that keeps its text:

  * the probe registers the virtio-net NIC and logs its MAC;

  * DISCOVER, a server's OFFER and ACK bind a lease, and say so in the log;
  * an echo request increments both counters, sends exactly one frame (the
    whole message, to the station that sent the request) and logs two lines;
  * an echo reply from the peer increments neither and sends nothing;
  * with the echo log off (the latency window) the counters still count;
  * a request whose reply the NIC refuses is counted, its reply is not;
  * an unanswered ARP request is repeated by net_poll once its second is up;
  * a ping asks ARP for the gateway, then goes to the gateway's station,
    and its reply is counted;
  * a broadcast datagram leaves from the leased address;
  * the DHCPRELEASE goes to the station the ACK came from and ends the lease.
"""

import os
import re
import struct
import subprocess
from pathlib import Path

import pytest

import fast_link
from ritz0_inproc import run_ritz0


RITZ0_DIR = Path(__file__).resolve().parents[1]
RITZ_ROOT = RITZ0_DIR.parent
HARLAND = RITZ_ROOT.parent / "harland"
KERNEL_SRC = HARLAND / "kernel" / "src"

# The harland packages the kernel's host is built on: real sources, not
# stubs. ritzlib is real too, compiled where it lives.
PACKAGES = {
    "netstack": HARLAND / "netstack" / "src",
    "driver_abi": HARLAND / "driver_abi" / "src",
}
# The kernel's own modules under test. Everything else of the kernel that
# they import is a stub below.
REAL = ["net.host", "net.stack", "drivers.netdev"]

GUEST_MAC = bytes.fromhex("525400123456")
PEER_MAC = bytes.fromhex("52550a000202")
BROADCAST_MAC = b"\xff" * 6
OUR_IP = bytes([10, 0, 2, 15])
PEER_IP = bytes([10, 0, 2, 2])         # the DHCP server, the router and the pinging peer
NETMASK = bytes([255, 255, 255, 0])

SERIAL_STUB = """\
pub import ritzlib.strview { StrView }
"""

# klog with the kernel's signatures; it keeps the text instead of writing
# COM1, so the program can read the lines back.
KLOG_STUB = """\
import ritzlib.span
import ritzlib.strview { strview_from_bytes }
import ritzlib.fmt.digits { fmt_i64_into }
import serial { StrView }

const LOG_CAP: i64 = 8192

var g_log: [8192]u8
var g_log_len: i64 = 0

pub fn klog(s: StrView)
    for i in 0..s.len()
        if g_log_len < LOG_CAP
            g_log[g_log_len] = s.get(i)
            g_log_len += 1

pub fn klog_dec(n: i64)
    var buf: [20]u8
    klog(fmt_i64_into(@buf, n))

pub fn klog_hex_width(n: u64, width: i32)
    let digits: StrView = "0123456789ABCDEF"
    let count: i64 = width as i64
    var buf: [16]u8
    for i in 0..count
        let shift: u64 = ((count - 1 - i) * 4) as u64
        buf[i] = digits.get(((n >> shift) & 0xF) as i64)
    let all: [u8] = @buf
    klog(strview_from_bytes(all[0..count]))

pub fn klog_text() -> StrView
    let all: [u8] = @g_log
    strview_from_bytes(all[0..g_log_len])

pub fn klog_forget()
    g_log_len = 0
"""

TSC_STUB = """\
var g_now_ns: u64 = 5000000000

pub fn time_ns() -> u64
    g_now_ns

pub fn delay_us(us: u64)
    g_now_ns += us * 1000
"""

# The in-kernel virtio-net driver as a one-frame queue: wire_put is the
# frame the next poll returns, wire_last the last frame a send took.
VIRTIO_STUB = """\
var g_rx: [1600]u8
var g_rx_len: i64 = 0
var g_tx: [1600]u8
var g_tx_len: i64 = 0
var g_tx_count: i32 = 0
var g_refuse: bool = false

pub fn wire_put(frame: [u8])
    for i in 0..frame.len
        g_rx[i] = frame[i]
    g_rx_len = frame.len

pub fn wire_sent() -> i32
    g_tx_count

pub fn wire_last() -> [u8]
    let tx: [u8] = @g_tx
    tx[0..g_tx_len]

pub fn wire_refuse(on: bool)
    g_refuse = on

pub fn virtio_net_ring1_boot() -> bool
    false

pub fn virtio_net_init() -> i32
    0

pub fn virtio_net_get_mac(mac_out: *u8)
    let mac: [6]u8 = [%(mac)s]
    for i in 0..6
        *(mac_out + i) = mac[i]

pub fn virtio_net_wait_rx() -> bool
    g_rx_len > 0

pub fn virtio_net_poll(buf: *u8, max_len: u32) -> i32
    let n: i64 = g_rx_len
    g_rx_len = 0
    if n > max_len as i64
        return -1
    for i in 0..n
        *(buf + i) = g_rx[i]
    n as i32

pub fn virtio_net_send(data: *u8, len: u32) -> i32
    if g_refuse
        return -1
    let n: i64 = len as i64
    for i in 0..n
        g_tx[i] = *(data + i)
    g_tx_len = n
    g_tx_count += 1
    0
""" % {"mac": ", ".join(str(b) for b in GUEST_MAC)}

# No ENA on this machine.
ENA_STUB = """\
pub fn ena_init() -> i32
    -1

pub fn ena_get_mac(mac_out: *u8)
    pass

pub fn ena_wait_rx() -> bool
    false

pub fn ena_poll(buf: *u8, max_len: u32) -> i32
    -1

pub fn ena_send(data: *u8, len: u32) -> i32
    -1
"""

# No ENA handed to the ring-1 driver.
ENA_RING1_STUB = """\
pub fn ena_ring1_boot() -> bool
    false
"""

# No ring-1 driver: the NetDevice is the NIC.
RING_STUB = """\
import driver_abi.spsc { FrameBytes }

pub enum RxWait
    Frame(u32)
    Timeout
    NoDriver

pub enum Send
    Sent
    NoDriver
    BadLength
    Full

pub fn take_rx(deadline: u64, dst: @&FrameBytes) -> RxWait
    RxWait.NoDriver

pub fn ring_poll(dst: @&FrameBytes) -> RxWait
    RxWait.NoDriver

pub fn ring_send(frame: [u8]) -> Send
    Send.NoDriver
"""

NET_RT_STUB = """\
import ritzlib.option { Option }
import driver_abi.link { NetInfo }

pub fn ring_driver_published() -> bool
    false

pub fn net_info_snapshot() -> Option<NetInfo>
    None
"""

STUBS = {
    "serial": SERIAL_STUB,
    "klog": KLOG_STUB,
    "arch.x86_64.tsc": TSC_STUB,
    "drivers.virtio.net": VIRTIO_STUB,
    "drivers.ena.device": ENA_STUB,
    "drivers.ena.ring1": ENA_RING1_STUB,
    "net.ring": RING_STUB,
    "syscall.runtime.net": NET_RT_STUB,
}


# --- the peer's frames ---------------------------------------------------------

def _checksum(data: bytes) -> int:
    if len(data) % 2:
        data += b"\0"
    total = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return ~total & 0xFFFF


def _ipv4_frame(dst_mac: bytes, proto: int, src: bytes, dst: bytes, body: bytes) -> bytes:
    head = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(body), 0, 0x4000, 64, proto, 0, src, dst)
    head = head[:10] + struct.pack("!H", _checksum(head)) + head[12:]
    return dst_mac + PEER_MAC + b"\x08\x00" + head + body


def _dhcp_reply(kind: int) -> bytes:
    """A server's OFFER (2) or ACK (5) of OUR_IP. Its transaction id is 0:
    the program copies the client's own in. The UDP checksum is 0 (none),
    so the frame stays valid when it does."""
    bootp = struct.pack("!BBBBIHH4s4s4s4s", 2, 1, 6, 0, 0, 0, 0x8000, bytes(4), OUR_IP, PEER_IP, bytes(4))
    bootp += GUEST_MAC + bytes(10) + bytes(64) + bytes(128) + bytes([99, 130, 83, 99])
    options = bytes([53, 1, kind]) + bytes([54, 4]) + PEER_IP + bytes([51, 4]) + struct.pack("!I", 3600)
    options += bytes([1, 4]) + NETMASK + bytes([3, 4]) + PEER_IP + bytes([255])
    payload = bootp + options
    udp = struct.pack("!HHHH", 67, 68, 8 + len(payload), 0) + payload
    return _ipv4_frame(BROADCAST_MAC, 17, PEER_IP, bytes([255] * 4), udp)


def _echo(kind: int, ident: int, seq: int) -> bytes:
    """A standard Linux ping: a 56-byte payload behind the 8-byte ICMP
    header, 98 bytes on the wire."""
    payload = bytes(range(56))
    icmp = struct.pack("!BBHHH", kind, 0, 0, ident, seq) + payload
    icmp = icmp[:2] + struct.pack("!H", _checksum(icmp)) + icmp[4:]
    return _ipv4_frame(GUEST_MAC, 1, PEER_IP, OUR_IP, icmp)


def _arp_reply() -> bytes:
    """The peer's answer to the guest's ARP request for it."""
    arp = struct.pack("!HHBBH6s4s6s4s", 1, 0x0800, 6, 4, 2, PEER_MAC, PEER_IP, GUEST_MAC, OUR_IP)
    return GUEST_MAC + PEER_MAC + b"\x08\x06" + arp


def _array(name: str, frame: bytes) -> str:
    return f"var {name}: [{len(frame)}]u8 = [{', '.join(map(str, frame))}]\n"


XID_AT = 14 + 20 + 8 + 4    # Ethernet, IPv4 and UDP headers, then BOOTP's op/htype/hlen/hops
ICMP_AT = 14 + 20
ECHO_LEN = 98
UNKNOWN_IP = (10 << 24) | (0 << 16) | (2 << 8) | 99    # on-link, and nobody's
PEER_U32 = int.from_bytes(PEER_IP, "big")
OUR_U32 = int.from_bytes(OUR_IP, "big")
IP_SRC_AT = 14 + 12
PING_ID = 1                             # net/host.ritz PING_ID
GUEST_MAC_TEXT = GUEST_MAC.hex(":").upper()

PROGRAM = f"""\
import ritzlib.span
import klog {{ klog_text, klog_forget }}
import drivers.virtio.net {{ wire_put, wire_sent, wire_last, wire_refuse }}
import net.host {{ Release }}
import net.stack {{ net_stack_init, net_poll, net_lease_ask, net_is_configured, net_echo_log }}
import net.stack {{ net_echo_request_count, net_echo_reply_count, net_resolve, Resolved }}
import net.stack {{ Pinged, net_gateway, net_ping, net_ping_reply_count }}
import net.stack {{ net_broadcast, net_release_frame }}
import arch.x86_64.tsc {{ delay_us }}

{_array("g_offer", _dhcp_reply(2))}
{_array("g_ack", _dhcp_reply(5))}
{_array("g_ping", _echo(8, 7, 1))}
{_array("g_pong", _echo(0, 7, 1))}
{_array("g_arp_reply", _arp_reply())}
{_array("g_our_pong", _echo(0, PING_ID, 1))}

# Put `frame` on the wire and let the stack take it.
fn hears(frame: [u8]) -> bool
    wire_put(frame)
    net_poll()

fn main() -> i32
    if not net_stack_init()
        return 10
    if not klog_text().contains("[netdev] Registered VirtIO-net device, MAC: {GUEST_MAC_TEXT}\\n")
        return 16
    net_lease_ask()
    if wire_sent() != 1
        return 11
    # The server answers the client's own transaction.
    let discover: [u8] = wire_last()
    let offer: [u8] = @g_offer
    let ack: [u8] = @g_ack
    for i in 0..4
        offer[{XID_AT} + i] = discover[{XID_AT} + i]
        ack[{XID_AT} + i] = discover[{XID_AT} + i]
    if net_is_configured()
        return 12
    if not hears(offer) or wire_sent() != 2
        return 13
    if not hears(ack) or not net_is_configured()
        return 14
    if not klog_text().contains("[dhcp] ACK: 10.0.2.15\\n[dhcp] Configured!\\n")
        return 15
    klog_forget()

    let ping: [u8] = @g_ping
    if not hears(ping)
        return 20
    if net_echo_request_count() != 1
        return 21
    if net_echo_reply_count() != 1
        return 22
    if wire_sent() != 3
        return 23
    let reply: [u8] = wire_last()
    if reply.len != {ECHO_LEN}
        return 24
    for i in 0..6
        if reply[i] != ping[6 + i]
            return 25
    if reply[{ICMP_AT}] != 0
        return 26
    for i in {ICMP_AT + 4}..{ECHO_LEN}
        if reply[i] != ping[i]
            return 27
    if not klog_text().contains("[icmp] Echo request from 10.0.2.2\\n[icmp] Sent reply to 10.0.2.2\\n")
        return 28

    # An echo reply from the peer is not a request.
    hears(@g_pong)
    if net_echo_request_count() != 1 or net_echo_reply_count() != 1
        return 30
    if wire_sent() != 3
        return 31

    # The latency window turns the two lines off; the counters still count.
    klog_forget()
    net_echo_log(false)
    hears(ping)
    net_echo_log(true)
    if net_echo_request_count() != 2 or net_echo_reply_count() != 2
        return 40
    if not klog_text().is_empty()
        return 41

    # A reply the NIC refuses did not leave.
    wire_refuse(true)
    hears(ping)
    if net_echo_request_count() != 3
        return 50
    if net_echo_reply_count() != 2
        return 51
    wire_refuse(false)

    # Nobody has 10.0.2.99: the first resolve asks, a poll inside the
    # second asks nothing, a poll after it repeats the request.
    let before: i32 = wire_sent()
    if net_resolve({UNKNOWN_IP}) != Resolved.Resolving or wire_sent() != before + 1
        return 60
    net_poll()
    if wire_sent() != before + 1
        return 61
    delay_us(1000000)
    net_poll()
    if wire_sent() != before + 2
        return 62
    let again: [u8] = wire_last()
    if again[12] != 0x08 or again[13] != 0x06
        return 63

    # A ping to the lease's gateway: ARP first, then the echo request to
    # the gateway's station, and its reply is counted once.
    let gateway: u32 = net_gateway().unwrap_or(0)
    if gateway != {PEER_U32}
        return 70
    let asked: i32 = wire_sent()
    if net_ping(gateway) != Pinged.Resolving or wire_sent() != asked + 1
        return 71
    let arp: [u8] = @g_arp_reply
    if not hears(arp)
        return 72
    if net_ping(gateway) != Pinged.Sent or wire_sent() != asked + 2
        return 73
    let echo: [u8] = wire_last()
    for i in 0..6
        if echo[i] != arp[6 + i]
            return 74
    if echo[{ICMP_AT}] != 8
        return 74
    hears(@g_our_pong)
    hears(@g_our_pong)
    if net_ping_reply_count() != 1
        return 75

    # A broadcast datagram: to every station, from the leased address.
    var note: [8]u8
    for i in 0..8
        note[i] = i as u8
    let cast_before: i32 = wire_sent()
    if net_broadcast(7004, 7004, @note).is_err() or wire_sent() != cast_before + 1
        return 80
    let cast: [u8] = wire_last()
    for i in 0..6
        if cast[i] != 0xFF
            return 81
    for i in 0..4
        if cast[{IP_SRC_AT} + i] != ack[{14 + 20 + 8 + 16} + i]
            return 82

    # The handoff's DHCPRELEASE: to the station the ACK came from, and the
    # lease is gone.
    var frame: [576]u8
    let f: [u8] = @frame
    match net_release_frame(f)
        Release.Frame(n, leased) =>
            if leased != {OUR_U32} or n <= 0
                return 90
            for i in 0..6
                if f[i] != arp[6 + i]
                    return 91
        Release.NoLease => return 90
        Release.TooSmall => return 90
    if net_is_configured()
        return 92
    0
"""

CHECKS = {
    10: "the stack did not start on the NetDevice",
    11: "DISCOVER did not send exactly one frame",
    12: "the stack is configured before any server answered",
    13: "an OFFER did not send a REQUEST",
    14: "an ACK did not bind the lease",
    15: "the ACK was not logged as '[dhcp] ACK: <addr>' and '[dhcp] Configured!'",
    16: "the probe did not log '[netdev] Registered VirtIO-net device, MAC: <mac>'",
    20: "the echo request was ignored",
    21: "an echo request was not counted",
    22: "an echo request did not produce a counted reply",
    23: "an echo request did not send exactly one frame",
    24: "the reply dropped ICMP payload bytes (a 64-byte echo did not fit)",
    25: "the reply's destination MAC was not the source MAC of the request",
    26: "the reply was not an ICMP echo reply",
    27: "the reply's id, sequence number or payload is not the request's",
    28: "the request and its reply were not logged with the peer's address",
    30: "an echo reply was counted as a request or as a reply sent",
    31: "an echo reply sent a frame",
    40: "with the echo log off a request was not counted and answered",
    41: "with the echo log off the echo was logged",
    50: "a request whose reply the NIC refused was not counted",
    51: "a reply the NIC refused was counted as sent",
    60: "resolving an unknown on-link address did not send one ARP request",
    61: "a poll repeated an ARP request before its second was up",
    62: "a poll did not repeat an unanswered ARP request after a second",
    63: "the repeated frame is not an ARP frame",
    70: "the lease's gateway is not the router the ACK named",
    71: "a ping to an unresolved gateway did not send one ARP request",
    72: "the gateway's ARP reply was not taken",
    73: "a ping to a resolved gateway did not send one frame",
    74: "the ping is not an echo request to the gateway's station",
    75: "two copies of one echo reply were not counted as one",
    80: "a broadcast datagram did not send one frame",
    81: "the broadcast datagram did not go to the broadcast MAC",
    82: "the broadcast datagram did not come from the leased address",
    90: "the bound lease gave no DHCPRELEASE for its address",
    91: "the DHCPRELEASE did not go to the station the ACK came from",
    92: "the lease outlived its release",
}

_IMPORT = re.compile(r"^(?:pub\s+)?import ([\w.]+)", re.MULTILINE)


def _source(module: str) -> str:
    """`module`'s text: a stub, a package's own file, ritzlib's, or the kernel's."""
    if module in STUBS:
        return STUBS[module]
    package, _, rest = module.partition(".")
    if package == "ritzlib":
        return (RITZ_ROOT / _rel(module)).read_text()
    if package in PACKAGES:
        return (PACKAGES[package] / _rel(rest)).read_text()
    assert module in REAL, f"the stack, the host or netdev now imports {module}: stub it here"
    return (KERNEL_SRC / _rel(module)).read_text()


def _rel(module: str) -> str:
    return module.replace(".", "/") + ".ritz"


def _closure(program: str) -> dict:
    """Every module `program` imports, transitively: its name and its text."""
    seen, todo = {}, _IMPORT.findall(program)
    while todo:
        module = todo.pop()
        if module not in seen:
            seen[module] = _source(module)
            todo += _IMPORT.findall(seen[module])
    return dict(sorted(seen.items()))


def _compile(tmp_path, path, name, extra=()):
    ll = tmp_path / f"{name}.ll"
    env = dict(os.environ, RITZ_PATH=f"{tmp_path / 'tree'}:{RITZ_ROOT}:{tmp_path}")
    proc = run_ritz0([str(path), "-o", str(ll), *extra],
                     cwd=tmp_path, env=env, timeout=300)
    assert proc.returncode == 0 and ll.exists(), (
        f"ritz0 rejected {name}:\n{proc.stdout}{proc.stderr}"
    )
    return ll


def _run(tmp_path):
    tree = tmp_path / "tree"
    # A real build compiles each module to its own object, and so does this.
    # ritzlib compiles where it lives: a copy in the tree would be a second
    # ritzlib, and a type of one is not that type of the other.
    paths = {}
    for module, text in _closure(PROGRAM).items():
        paths[module] = RITZ_ROOT / _rel(module)
        if not module.startswith("ritzlib."):
            paths[module] = tree / _rel(module)
            paths[module].parent.mkdir(parents=True, exist_ok=True)
            paths[module].write_text(text)
    objs = [str(_compile(tmp_path, path, module.replace(".", "_"), ("--no-runtime",)))
            for module, path in paths.items()]
    # The program supplies _start.
    (tmp_path / "t.ritz").write_text(PROGRAM)
    objs.insert(0, str(_compile(tmp_path, tmp_path / "t.ritz", "t")))
    exe = tmp_path / "t"
    link = fast_link.clang(
        ["clang", "--target=x86_64-unknown-linux-gnu", *objs, "-o", str(exe),
         "-nostdlib", "-no-pie"],
        capture_output=True, text=True,
    )
    assert link.returncode == 0, f"link failed:\n{link.stderr[-3000:]}"
    return subprocess.run([str(exe)], capture_output=True, timeout=60).returncode


@pytest.mark.integration
def test_echo_requests_are_answered_and_counted(tmp_path):
    rc = _run(tmp_path)
    assert rc == 0, f"check {rc}: {CHECKS.get(rc, 'crashed or unknown exit code')}"


def test_the_stack_builds_frames_in_one_static_buffer():
    """The stack builds every frame in net_tx_buf, a whole frame slot, so a
    reply is bounded by the link's MTU and not by a stack array: the first
    responder's 64-byte on-stack buffer overflowed on a standard ping and
    corrupted the frame (AGAST #1851)."""
    stack = (KERNEL_SRC / "net" / "stack.ritz").read_text()
    host = (KERNEL_SRC / "net" / "host.ritz").read_text()
    assert "var net_tx_buf: FrameBytes" in stack
    assert "let out: [u8] = @net_tx_buf" in stack[stack.index("fn dispatch("):]
    assert not re.search(r"^\s+var \w+: \[\d+\]u8", host, re.MULTILINE), "host.ritz builds a frame on the stack"
