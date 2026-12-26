#!/usr/bin/env python3
"""Drive the Linux rperf under /bin/lx in an Indium shell, over each network tier.

    lx_net2g_session.py LOG TIMEOUT HOST_RPERF GUEST_RPERF BYTES RESULTS FWD FWD_UDP -- QEMU_ARGV...

Waits for rzsh's prompt and netd's lease, then for each tier types

  export LX_EXITS=1 (and LX_NET=1g for the hypercall tier)
  /bin/lx GUEST_RPERF -c 10.0.2.2 -p P -n BYTES ; echo $?

against HOST_RPERF -s on the host's loopback (slirp's 10.0.2.2). The mapped
exchange (2g) runs first, then the hypercall path (1g). For each: the
guest client and the host server report BYTES, the guest exits 0, and lx
names the tier it used and the VM exits its guest made. 2g must make at
most a quarter of 1g's exits. Then, on the same tier, the guest serves:

  /bin/lx GUEST_RPERF -s -p GUEST_PORT &

and HOST_RPERF sends SERVE_BYTES to it through the host's port FWD (a
QEMU hostfwd to GUEST_PORT); both ends must report every byte. Last, on
the same tier, the guest serves UDP:

  /bin/lx GUEST_RPERF -s --rr udp -p GUEST_UDP_PORT &

and, after a quiet spell longer than one of lx's wait slices, HOST_RPERF
runs a UDP request/response client through FWD_UDP (a UDP hostfwd): the
guest must answer every datagram, count them, and stop at the client's
closing empty datagram. A second UDP server,
sent nothing, must give up at its 5 s receive timeout. Each run's numbers go to
RESULTS as one JSON document. Every check prints one PASS or FAIL line. Exit 0 when every check
passed, 1 otherwise, 3 when QEMU could not be started.
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time

TOOLS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS)
from shell_session import (  # noqa: E402
    Console, NETD_CONFIGURED, PROMPT, before_prompt, _lines, _listing, _ok,
)

SUMMARY = re.compile(r"rperf: (\d+) bytes (\d+\.\d{3}) s (\d+) bits/sec")
EXITS = re.compile(r"lx: vm exits (\d+) net (1g|2g)")
# An OSC sequence, `ESC ] ... BEL` or `ESC ] ... ESC \`: lx retitles the
# terminal around a guest.
OSC = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
# 2g makes at most this fraction of 1g's exits over the same transfer.
EXIT_SHARE = 4
# The port the guest's server listens on, and what the host sends it: the
# serving leg checks accept and receive, not throughput.
GUEST_PORT = 5201
SERVE_BYTES = 8 * 1024 * 1024
# How long the serving leg may take under TCG, well past a slow run, so a
# server that never accepts fails the check instead of the boot's timeout.
SERVE_TIMEOUT = 300.0
# The port the guest's UDP server binds, and how long the host stays quiet
# after it listens: past lx's WAIT_SLICE_MS (1 s), inside the server's own
# 5 s receive timeout, so a receive that gives up at a slice boundary
# instead of at its timeout fails the check.
GUEST_UDP_PORT = 5202
UDP_QUIET_S = 2.0
UDP_COUNT = re.compile(r"rperf: rr server udp count (\d+)")
# rperf's UDP server gives up after this long with no datagram (its
# SO_RCVTIMEO), and how long the idle check waits for that before failing.
UDP_RCVTIMEO_S = 5.0
UDP_GIVE_UP_S = 60.0


def summary(text: str) -> tuple[int, float, int] | None:
    """The last summary line's bytes, seconds and bits/sec, or None."""
    found = SUMMARY.findall(text)
    if not found:
        return None
    n, secs, bps = found[-1]
    return int(n), float(secs), int(bps)


def exits(text: str) -> tuple[int, str] | None:
    found = EXITS.findall(text)
    if not found:
        return None
    n, tier = found[-1]
    return int(n), tier


def host_server(rperf: str) -> tuple[subprocess.Popen, int] | None:
    """HOST_RPERF -s on a port the kernel picks, and that port."""
    proc = subprocess.Popen([rperf, "-s", "-p", "0"], stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)
    line = proc.stdout.readline()
    m = re.match(r"rperf: listening (\d+)", line)
    if m is None:
        proc.kill()
        proc.wait()
        return None
    return proc, int(m.group(1))


def one_tier(con: Console, tier: str, host_rperf: str, guest_rperf: str,
             n_bytes: int, timeout: float) -> tuple[int, dict]:
    """One transfer over `tier`: the checks' status and what it measured."""
    rc = 0
    started = host_server(host_rperf)
    if started is None:
        return _ok(False, f"{tier}: the host rperf listens"), {}
    server, port = started
    con.type_line(f"/bin/lx {guest_rperf} -c 10.0.2.2 -p {port} -n {n_bytes} ; echo $?")
    out = con.expect(PROMPT, timeout)
    try:
        host_out, _ = server.communicate(timeout=60)
    except subprocess.TimeoutExpired:
        server.kill()
        host_out, _ = server.communicate()
    clean = OSC.sub("", before_prompt(out).decode(errors="replace")) if out is not None else ""
    ls = _listing(_lines(clean.encode()))
    text = "\n".join(ls)
    sent = summary(text)
    counted = exits(text)
    rc |= _ok(out is not None and sent is not None and sent[0] == n_bytes and ls[-1] == "0",
              f"{tier}: the lx guest's client reports {n_bytes} bytes and exits 0", text.encode())
    got = summary(host_out)
    rc |= _ok(got is not None and got[0] == n_bytes and server.returncode == 0,
              f"{tier}: the host server received every byte", host_out.encode())
    rc |= _ok(counted is not None and counted[1] == tier,
              f"{tier}: lx's sockets went over {tier} and it counted the guest's exits",
              text.encode())
    row = {
        "tier": tier,
        "bytes": n_bytes,
        "seconds": sent[1] if sent else None,
        "bits_per_sec": sent[2] if sent else None,
        "vm_exits": counted[0] if counted else None,
    }
    print(f"bench: {json.dumps(row)}")
    return rc, row


def serve_tier(con: Console, tier: str, host_rperf: str, guest_rperf: str,
               fwd: int, timeout: float) -> int:
    """The guest's rperf accepts the host's connection over `tier` and
    receives SERVE_BYTES: the checks' status."""
    timeout = min(timeout, SERVE_TIMEOUT)
    con.type_line(f"/bin/lx {guest_rperf} -s -p {GUEST_PORT} &")
    if con.expect(b"rperf: listening", timeout) is None:
        return _ok(False, f"{tier}: the lx guest's server listens")
    con.drain(1.0)
    try:
        host = subprocess.run([host_rperf, "-c", "127.0.0.1", "-p", str(fwd), "-n", str(SERVE_BYTES)],
                              capture_output=True, text=True, timeout=timeout)
        host_out, host_rc = host.stdout + host.stderr, host.returncode
    except subprocess.TimeoutExpired:
        host_out, host_rc = "the host client timed out", -1
    # The server's summary before `wait` is typed, so its echo can't split the line.
    out = con.expect(b"bits/sec received", timeout)
    con.type_line("wait")
    con.expect(PROMPT, timeout)
    clean = OSC.sub("", out.decode(errors="replace")) if out is not None else ""
    sent = summary(host_out)
    rc = _ok(host_rc == 0 and sent is not None and sent[0] == SERVE_BYTES,
             f"{tier}: the host client sent {SERVE_BYTES} bytes to the lx guest's server",
             host_out.encode())
    got = summary(clean)
    rc |= _ok(got is not None and got[0] == SERVE_BYTES,
              f"{tier}: the lx guest's server accepted and received every byte", clean.encode())
    return rc


def serve_udp_tier(con: Console, tier: str, host_rperf: str, guest_rperf: str,
                   fwd_udp: int, timeout: float) -> int:
    """The guest's rperf answers the host's UDP requests over `tier`: the
    checks' status."""
    timeout = min(timeout, SERVE_TIMEOUT)
    con.type_line(f"/bin/lx {guest_rperf} -s --rr udp -p {GUEST_UDP_PORT} &")
    if con.expect(b"rperf: listening", timeout) is None:
        return _ok(False, f"{tier}: the lx guest's UDP server binds")
    # A server that gives up early prints its count here.
    quiet = con.drain(UDP_QUIET_S)
    try:
        host = subprocess.run([host_rperf, "-c", "127.0.0.1", "--rr", "udp", "-p", str(fwd_udp),
                               "--duration", "1"],
                              capture_output=True, text=True, timeout=timeout)
        host_out, host_rc = host.stdout + host.stderr, host.returncode
    except subprocess.TimeoutExpired:
        host_out, host_rc = "the host client timed out", -1
    # The client's last datagram is empty: the server stops at it.
    client_done = time.monotonic()
    out = b""
    if b"rperf: rr server udp count" not in quiet:
        out = con.expect(b"rperf: rr server udp count", timeout) or b""
        out += con.expect(b"\n", timeout) or b""
    stopped = time.monotonic() - client_done
    if out or b"rperf: rr server udp count" in quiet:
        con.type_line("wait")
        con.expect(PROMPT, timeout)
    clean = OSC.sub("", (quiet + out).decode(errors="replace"))
    counted = UDP_COUNT.findall(clean)
    rc = _ok(host_rc == 0, f"{tier}: the host's UDP client got an answer to every request",
             host_out.encode())
    rc |= _ok(bool(counted) and int(counted[-1]) > 0,
              f"{tier}: the lx guest's UDP server received and answered datagrams", clean.encode())
    rc |= _ok(bool(out) and stopped < UDP_RCVTIMEO_S - 1.0,
              f"{tier}: the lx guest's UDP server stopped {stopped:.1f} s after the host's empty "
              f"datagram, before its {UDP_RCVTIMEO_S:.0f} s receive timeout")
    return rc


def udp_timeout_tier(con: Console, tier: str, guest_rperf: str, timeout: float) -> int:
    """An idle guest UDP server's receive times out at its SO_RCVTIMEO over
    `tier`, neither at one of lx's wait slices nor never: the check's status."""
    con.type_line(f"/bin/lx {guest_rperf} -s --rr udp -p {GUEST_UDP_PORT} &")
    if con.expect(b"rperf: listening", min(timeout, SERVE_TIMEOUT)) is None:
        return _ok(False, f"{tier}: the idle lx guest's UDP server binds")
    start = time.monotonic()
    out = con.expect(b"rperf: rr server udp count", UDP_GIVE_UP_S)
    waited = time.monotonic() - start
    if out is not None:
        # A server that never times out would hold `wait` past the boot's limit.
        con.type_line("wait")
        con.expect(PROMPT, timeout)
    return _ok(out is not None and waited >= UDP_RCVTIMEO_S - 1.0,
               f"{tier}: an idle lx guest UDP server's receive timed out after "
               f"{waited:.1f} s, at its {UDP_RCVTIMEO_S:.0f} s SO_RCVTIMEO")


def session(con: Console, host_rperf: str, guest_rperf: str, n_bytes: int,
            fwd: int, fwd_udp: int, timeout: float) -> tuple[int, list[dict]]:
    rc = 0
    rows = []
    con.type_line("export LX_EXITS=1")
    con.expect(PROMPT, timeout)
    r, row = one_tier(con, "2g", host_rperf, guest_rperf, n_bytes, timeout)
    rc |= r
    rows.append(row)
    rc |= serve_tier(con, "2g", host_rperf, guest_rperf, fwd, timeout)
    rc |= serve_udp_tier(con, "2g", host_rperf, guest_rperf, fwd_udp, timeout)
    rc |= udp_timeout_tier(con, "2g", guest_rperf, timeout)
    con.type_line("export LX_NET=1g")
    con.expect(PROMPT, timeout)
    r, row = one_tier(con, "1g", host_rperf, guest_rperf, n_bytes, timeout)
    rc |= r
    rows.append(row)
    rc |= serve_tier(con, "1g", host_rperf, guest_rperf, fwd, timeout)
    rc |= serve_udp_tier(con, "1g", host_rperf, guest_rperf, fwd_udp, timeout)
    rc |= udp_timeout_tier(con, "1g", guest_rperf, timeout)
    fast, slow = rows[0].get("vm_exits"), rows[1].get("vm_exits")
    rc |= _ok(fast is not None and slow is not None and fast * EXIT_SHARE <= slow,
              f"2g's {fast} exits are at most 1/{EXIT_SHARE} of 1g's {slow}")
    return rc, rows


def main(argv: list[str]) -> int:
    if len(argv) < 10 or argv[8] != "--":
        print("usage: lx_net2g_session.py LOG TIMEOUT HOST_RPERF GUEST_RPERF BYTES RESULTS FWD FWD_UDP -- QEMU_ARGV...",
              file=sys.stderr)
        return 2
    log_path, timeout, host_rperf, guest_rperf = argv[0], float(argv[1]), argv[2], argv[3]
    n_bytes, results, fwd, fwd_udp = int(argv[4]), argv[5], int(argv[6]), int(argv[7])
    qemu = argv[9:]

    # Under /tmp, not TMPDIR: a gate's TMPDIR can overrun sun_path.
    sock_dir = tempfile.mkdtemp(prefix="rz_lx2g_", dir=os.environ.get("SOCK_DIR", "/tmp"))
    con_path = os.path.join(sock_dir, "con.sock")
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(con_path)
    srv.listen(1)
    srv.settimeout(30)
    qemu += ["-chardev", f"socket,id=con,path={con_path}",
             "-serial", "none",
             "-device", "isa-serial,chardev=con,iobase=0x3f8,irq=4,baudbase=921600",
             "-monitor", "none"]
    try:
        proc = subprocess.Popen(qemu, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except OSError as e:
        print(f"SETUP ERROR: could not start QEMU: {e}", file=sys.stderr)
        return 3
    try:
        try:
            conn, _ = srv.accept()
        except TimeoutError:
            print("FAIL: QEMU never connected its serial port")
            return 1
        with open(log_path, "wb") as log:
            con = Console(conn, log)
            if con.expect(PROMPT, timeout) is None:
                print(f"FAIL: no rzsh prompt within {timeout:.0f}s")
                return 1
            if NETD_CONFIGURED not in con.seen and con.expect(NETD_CONFIGURED, timeout) is None:
                print(f"FAIL: netd logged no DHCP lease within {timeout:.0f}s")
                return 1
            time.sleep(1.0)          # let the lease line and its prompt redraw land
            rc, rows = session(con, host_rperf, guest_rperf, n_bytes, fwd, fwd_udp, timeout)
            with open(results, "w") as out:
                json.dump({"rows": rows}, out, indent=2)
                out.write("\n")
            return rc
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        srv.close()
        try:
            os.unlink(con_path)
            os.rmdir(sock_dir)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
