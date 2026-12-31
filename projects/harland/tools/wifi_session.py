#!/usr/bin/env python3
"""Drive the wifi command over the serial console of a guest whose NIC is
the simulated radio.

    wifi_session.py LOG AP_LOG TIMEOUT -- QEMU_ARGV...

Starts QEMU with COM1 on a unix socket, appends NIC_TAKEN to the access
point's log when the kernel takes the NIC from the firmware, waits for rzsh's prompt and for
wifid to hold the radio of the netd svcd started, then types:

  wifi status       the radio is ready on both bands, the link is down
  wifi list         nothing yet: nobody has scanned
  wifi scan         each network test_wifi_boot.sh's access point announces,
                    with its channel, security and signal, and nothing else
  wifi list         the same table, with no new scan
  /test/wifi_refused  a session may not be the WiFi service or hold the
                    radio, and a process with no capability may not ask
  svc restart netd, wifi scan   wifid takes the radio of the next netd
  ifconfig          no address: the link never came up

Every check prints one PASS or FAIL line. Exit 0 when every check passed, 1
otherwise, 3 when QEMU could not be started.
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from shell_session import (  # noqa: E402
    Console, EXIT_MARKERS, PROMPT, before_prompt, _in_order, _lines, _listing, _ok,
    kernel_lines_apart,
)

# The kernel's line as it takes the NIC. The firmware's IPv6 stack has sent
# frames of its own by then; every later frame is Harland's.
KERNEL_PROBES_NIC = b"[virtio-net] Probing device"
NIC_TAKEN = "session: Harland has the NIC"
RADIO_OURS = b"[wifid] the radio is ours"
# resolvd's last line once it has a netd: with RADIO_OURS, the last of what
# the services say about a new one.
RESOLVD_SETTLED = b"[resolvd] lease servers:"
RESTART_STATUS = "/tmp/restart-status"
RESTART_OVER = "restart-over"
SVCD_NETD = re.compile(rb"\[svcd\] (?:re)?started netd pid (\d+)")

# What test_wifi_boot.sh's access point sends: name as `wifi` prints it,
# band, channel, security, signal.
NETWORKS = {
    "harland-lab": ("2.4", "6", "wpa2", "-42"),
    "cafe": ("5", "36", "open", "-60"),
    "asked-for": ("2.4", "11", "wpa3", "-55"),
    "both ways": ("5", "149", "wpa2/wpa3", "-70"),
    "\\x1b[31mred": ("2.4", "1", "wpa", "-80"),
    "(hidden)": ("2.4", "13", "enterprise", "-65"),
}
ROW = re.compile(r"^ *(-?\d+)  (2\.4|5) +(\d+)  (\S+) +([0-9a-f]{2}(?::[0-9a-f]{2}){5})  (.+)$")


def table(lines: list[str]) -> dict[str, tuple[str, str, str, str]]:
    """The rows of a `wifi scan` listing, by network name."""
    rows = {}
    for line in lines:
        m = ROW.match(line)
        if m:
            signal, band, channel, security, _, name = m.groups()
            rows[name] = (band, channel, security, signal)
    return rows


def signals_fall(lines: list[str]) -> bool:
    signals = [int(m.group(1)) for m in map(ROW.match, lines) if m]
    return signals == sorted(signals, reverse=True)


def netd_starts(seen: bytes) -> list[re.Match[bytes]]:
    """svcd's line for each netd it started, in `seen` with its kernel lines apart."""
    return list(SVCD_NETD.finditer(seen))


def netds_started(seen: bytes) -> int:
    """How many netds svcd has said it started, in all the guest has sent."""
    return len(netd_starts(kernel_lines_apart(seen)))


def radio_settled(seen: bytes, starts: int) -> bool:
    """Whether resolvd and wifid have both settled on the `starts`th netd svcd
    started.

    Each service prints as it gets there, so a restarted netd's lines may come
    before svcd's `started` line or after it. Each line counts from where the
    previous netd ended, the earliest line that says so; the first netd's
    count from its start, past what was said of the kernel's netd.
    """
    seen = kernel_lines_apart(seen)
    netds = netd_starts(seen)
    if len(netds) < starts:
        return False
    if starts == 1:
        since = netds[0].end()
    else:
        previous = netds[starts - 2]
        ended = netd_ended(previous.group(1)).search(seen, previous.end())
        if ended is None:
            return False
        since = ended.end()
    return RADIO_OURS in seen[since:] and RESOLVD_SETTLED in seen[since:]


def netd_ended(pid: bytes) -> re.Pattern[bytes]:
    """The kernel's line as netd `pid` dies, or svcd's as it stops it."""
    return re.compile(rb"\[net\] netd pid %s died|\[svcd\] stopped netd pid %s\b" % (pid, pid))


class Session:
    def __init__(self, con: Console, timeout: float):
        self.con = con
        self.timeout = timeout
        self.rc = 0

    def check(self, passed: bool, what: str, got: bytes | None = None) -> None:
        self.rc |= _ok(passed, what, got)

    def run(self, command: str, what: str, check) -> None:
        """Type `command` and hold its lines, exit status last, to `check`."""
        self.con.type_line(f"{command} ; echo status $?")
        out = self.con.expect(PROMPT, self.timeout)
        if out is None:
            print(f"FAIL: `{command}`: no prompt afterwards within {self.timeout:.0f}s")
            self.rc = 1
            return
        self.check(check(_listing(_lines(before_prompt(out)))), what, out)

    def wait_for_log(self, what: str, found) -> bool:
        """Wait until `found` is true of everything the guest has sent."""
        deadline = time.monotonic() + self.timeout
        while not found(self.con.seen):
            if time.monotonic() > deadline or not self.con._recv():
                self.check(False, what, self.con.seen[-2000:])
                return False
        time.sleep(1.0)              # let the lines and the prompt's redraw land
        self.con.buf = b""
        return True

    def radio_under_svcd(self, starts: int) -> bool:
        """Wait until wifid holds the radio of the `starts`th netd svcd started."""
        return self.wait_for_log(f"wifid takes the radio of svcd's netd number {starts}",
                                 lambda seen: radio_settled(seen, starts))

    def networks(self) -> None:
        self.run("wifi scan", "wifi scan lists the access point's networks and no malformed one",
                 lambda ls: table(ls) == NETWORKS and signals_fall(ls) and ls[-1] == "status 0")

    def play(self) -> None:
        if not self.radio_under_svcd(1):
            return
        self.run("wifi status", "wifi status: ready on both bands, link down",
                 lambda ls: any(x.startswith("radio: ready, 2.4 and 5 GHz, address ") for x in ls)
                 and "link: down, not connected" in ls and ls[-1] == "status 0")
        self.run("wifi list", "wifi list: beacons nobody asked for are not kept",
                 lambda ls: "no networks heard" in ls and ls[-1] == "status 0")
        self.networks()
        self.run("wifi list", "wifi list shows the same networks without a scan",
                 lambda ls: table(ls) == NETWORKS and ls[-1] == "status 0")
        self.run("wifi join", "an unknown word is a usage error",
                 lambda ls: any("usage: wifi" in x for x in ls) and ls[-1] == "status 2")
        self.run("/test/wifi_refused",
                 "a session may not serve or hold the radio, and one with no capability may not attach",
                 lambda ls: all(f"wifi_refused: {call}: EPERM" in ls
                                for call in ("serve", "radio", "attach"))
                 and ls[-1] == "status 0")
        starts = netds_started(self.con.seen)
        # The kernel logs in the middle of the shell's lines during a restart,
        # so its status is read from a file afterwards.
        self.con.type_line(f"svc restart netd ; echo $? > {RESTART_STATUS}")
        if not self.radio_under_svcd(starts + 1):
            return
        # The restart's own prompt may come before or after the services have
        # settled: the prompt that counts is the one after this echo's output.
        self.con.type_line(f"echo {RESTART_OVER}")
        self.con.expect(f"\n{RESTART_OVER}".encode(), self.timeout)
        self.con.expect(PROMPT, self.timeout)
        self.run(f"cat {RESTART_STATUS}", "svc restarted netd", lambda ls: ls == ["0", "status 0"])
        self.networks()
        self.run("ifconfig", "the link stayed down: no address",
                 lambda ls: not any("inet 1" in x for x in ls))


def main(argv: list[str]) -> int:
    if len(argv) < 5 or argv[3] != "--":
        print("usage: wifi_session.py LOG AP_LOG TIMEOUT -- QEMU_ARGV...", file=sys.stderr)
        return 2
    log_path, ap_log, timeout, qemu = argv[0], argv[1], float(argv[2]), argv[4:]

    # Under /tmp, not TMPDIR: a gate's TMPDIR can overrun sun_path.
    with tempfile.TemporaryDirectory(prefix="rz_wifi_", dir=os.environ.get("SOCK_DIR", "/tmp")) as d:
        path = os.path.join(d, "con.sock")
        with socket.socket(socket.AF_UNIX) as srv:
            srv.bind(path)
            srv.listen(1)
            srv.settimeout(30)
            qemu += ["-chardev", f"socket,id=con,path={path}", "-serial", "none",
                     "-device", "isa-serial,chardev=con,iobase=0x3f8,irq=4,baudbase=921600"]
            try:
                proc = subprocess.Popen(qemu, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            except OSError as e:
                print(f"SETUP ERROR: could not start QEMU: {e}", file=sys.stderr)
                return 3
            try:
                return drive(srv, proc, log_path, ap_log, timeout)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()


def drive(srv: socket.socket, proc: subprocess.Popen, log_path: str, ap_log: str,
          timeout: float) -> int:
    try:
        conn, _ = srv.accept()
    except TimeoutError:
        err = proc.stderr.read().decode(errors="replace") if proc.poll() is not None else ""
        print(f"FAIL: QEMU never connected its serial port {err.strip()}")
        return 1
    with open(log_path, "wb") as log:
        con = Console(conn, log)
        if con.expect(KERNEL_PROBES_NIC, timeout) is None:
            print(f"FAIL: the kernel did not take the NIC within {timeout:.0f}s")
            return 1
        with open(ap_log, "a", encoding="utf-8") as heard:
            print(NIC_TAKEN, file=heard)
        if con.expect(PROMPT, timeout) is None:
            print(f"FAIL: no rzsh prompt within {timeout:.0f}s")
            return 1
        session = Session(con, timeout)
        session.play()
        con.type_line("exit")
        tail = con.drain(timeout)
        try:
            status = proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            status = None
        session.check(_in_order(tail, EXIT_MARKERS) and status == 0,
                      "`exit` returns to init and the VM powers off", tail)
        return session.rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
