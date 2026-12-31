# Tap-bridge and internet rows for rperf's matrix.
#
# The bridge is a Linux bridge the runner creates and deletes. It is not
# attached to the host's uplink, wifi, wireguard, or docker bridge. A guest
# that has to reach a remote peer is NATed out the interface that already
# routes there; the rule is removed when the row ends.
#
# Pure checks (the 15% ratchet, the bridge ratios) live here so a test can
# call them without QEMU.

from __future__ import annotations

import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import time
from pathlib import Path

# More than this far the wrong way, against the previous result for the
# same host, is a regression. Exactly the boundary is not.
REGRESSION_PERCENT = 15

# Criterion bars for the tap bridge. Throughput balance is the slower
# direction over the faster. Bulk fractions are Harland over the Linux
# guest on the same bridge. Latency multiples are Harland over that guest.
TX_BALANCE_MIN = 0.80
BULK_MIN_FRACTION = 0.50
RR_MAX_TIMES = 2.0

# One virtio RX buffer is 32768 bytes. The guest takes a larger host
# frame over several buffers (MRG_RXBUF) and copies it whole; the cap
# keeps each skb in one buffer, which is how the committed Harland rows
# were measured. gso_max_size is the skb the tap sends: the virtio
# header and the Ethernet header sit in front of that skb. The Linux
# guest row stays at the host default; its committed baseline was
# measured that way.
_VNET_BUF = 32768
_VNET_HDR = 12
_ETH_HEADER = 14
HARLAND_GSO_MAX = _VNET_BUF - _VNET_HDR - _ETH_HEADER
HARLAND_GSO_ROWS = frozenset({
    "bridge-harland-host",
    "bridge-harland-harland",
    "internet-harland",
})


def harland_gso_max(row_key: str) -> int | None:
    """GSO cap for a Harland bridge and its taps, or None when the row stays uncapped."""
    if row_key in HARLAND_GSO_ROWS:
        if HARLAND_GSO_MAX > _VNET_BUF - _VNET_HDR - _ETH_HEADER:
            raise ValueError(f"HARLAND_GSO_MAX {HARLAND_GSO_MAX} exceeds one virtio buffer")
        return HARLAND_GSO_MAX
    return None


def gso_cap_commands(bridge: str, taps: tuple[str, ...], gso_max_size: int | None) -> list[list[str]]:
    """`ip link` commands that cap `bridge` and `taps` to one virtio buffer.

    The host route to a guest is the bridge, and TCP sizes each skb from
    that device. Capping only the tap leaves the socket at the bridge
    default, about 64KB, and the tap then software-segments every skb
    down to one MSS. None leaves every device alone, which is the Linux
    guest baseline.
    """
    if gso_max_size is None:
        return []
    return [
        ["ip", "link", "set", dev, "gso_max_size", str(gso_max_size)]
        for dev in (bridge, *taps)
    ]

DIR_HOST_TO_HARLAND = "host Linux → Harland"
DIR_HARLAND_TO_HOST = "Harland → host Linux"
DIR_HARLAND_HARLAND = "Harland ↔ Harland"
DIR_LINUX_TO_HOST = "Linux guest → host Linux"
DIR_HOST_TO_LINUX = "host Linux → Linux guest"
DIR_LINUX_TO_HARLAND = "Linux guest → Harland"
DIR_HARLAND_TO_LINUX = "Harland → Linux guest"
DIR_LINUX_LINUX = "Linux guest ↔ Linux guest"
DIR_HOST_TO_REMOTE = "host Linux → remote Linux"
DIR_REMOTE_TO_HOST = "remote Linux → host Linux"
DIR_HARLAND_TO_REMOTE = "Harland → remote Linux"
DIR_REMOTE_TO_HARLAND = "remote Linux → Harland"

PERFORMANCE_ROWS = frozenset({
    "bridge-harland-host",
    "bridge-harland-harland",
    "bridge-linux-guest",
    "bridge-harland-linux",
    "bridge-linux-linux",
    "internet-harland",
    "internet-linux",
})

# Rows that boot a Harland guest and therefore need the OS image.
OS_ROWS = frozenset({
    "harland-linux",
    "harland-harland",
    "native-lx",
    "bridge-harland-host",
    "bridge-harland-harland",
    "bridge-harland-linux",
    "internet-harland",
})

LEASE_RE = re.compile(r"\[netd\] configured (\d+\.\d+\.\d+\.\d+)")

# The bridge addresses. .1 is the host, .20 and .21 are the Linux guests
# (static, outside the DHCP pool Harland draws from).
BR = "rperfbr0"
# Fixed: a bridge without one takes the lowest of its taps', so a tap that
# joins later would leave every guest with a stale ARP entry for the host.
BR_MAC = "02:52:50:00:00:01"
HOST_IP = "10.99.0.1"
PREFIX = "10.99.0.0/24"
LINUX_GUEST_IP = "10.99.0.20"
LINUX_PEER_IP = "10.99.0.21"
DHCP_RANGE = "10.99.0.50,10.99.0.250,255.255.255.0,1h"


def regressed(old: int, new: int, *, higher_is_worse: bool) -> bool:
    """True when `new` is more than REGRESSION_PERCENT worse than `old`.

    Throughput falls as the number falls. A latency rises as the number
    rises. The comparison is integer, so a change of exactly the boundary
    is not a regression.
    """
    if old <= 0:
        return False
    if higher_is_worse:
        return new * 100 > old * (100 + REGRESSION_PERCENT)
    return new * 100 < old * (100 - REGRESSION_PERCENT)


# What the ratchet holds in each mode: (field, higher is worse, label).
RATCHET = {
    "tcp-bulk": ("bits_per_sec", False, ""),
    "tcp-rr": ("p50_ns", True, " p50"),
    "udp-rr": ("p50_ns", True, " p50"),
}


def regression_reasons(old: dict, new: dict) -> list[str]:
    """Where a bulk rate or a request/response p50 regressed between two documents."""
    reasons = []
    previous = {(r["direction"], r["mode"]): r for r in old.get("runs", [])}
    for run in new.get("runs", []):
        prev = previous.get((run["direction"], run["mode"]))
        if prev is None or prev.get("status") != "ok" or run.get("status") != "ok":
            continue
        key, higher_is_worse, label = RATCHET[run["mode"]]
        a, b = prev["client"][key], run["client"][key]
        if regressed(a, b, higher_is_worse=higher_is_worse):
            reasons.append(f"{run['direction']} {run['mode']}{label} {a} -> {b}")
    return reasons


def ratchet_baseline(docs: list[dict], new: dict) -> dict:
    """What `new` is held to: for each direction and mode, the newest passing
    run in `docs` (oldest first) of the same row, host, accelerator, profile
    and message size. A document that measured only some modes does not drop
    the others' baselines."""
    def where(doc: dict) -> tuple:
        host = doc["host"]
        return (doc["row"], host["name"], host["virt"], host["accel"],
                doc.get("profile"), doc.get("rr_size"))

    kept: dict[tuple[str, str], dict] = {}
    for doc in docs:
        if where(doc) == where(new):
            for run in doc["runs"]:
                if run["status"] == "ok":
                    kept[(run["direction"], run["mode"])] = run
    return {"runs": list(kept.values())}


def ratchet_failures(docs: list[dict], new: dict) -> list[str]:
    """Why the ratchet fails `new` against the committed `docs`. A
    correctness-only row has no performance to hold."""
    if new.get("correctness_only"):
        return []
    return regression_reasons(ratchet_baseline(docs, new), new)


def median_runs(rounds: list[list[dict]]) -> list[dict]:
    """One run per (direction, mode) out of several rounds: the median by the
    ratchet's metric, the slower middle one of an even count. A failure in
    any round is the result, so repeating a run cannot hide it."""
    grouped: dict[tuple[str, str], list[dict]] = {}
    for runs in rounds:
        for run in runs:
            grouped.setdefault((run["direction"], run["mode"]), []).append(run)
    out = []
    for (_, mode), runs in grouped.items():
        failed = [r for r in runs if r["status"] != "ok"]
        if failed:
            out.append(failed[0])
            continue
        key, higher_is_worse, _ = RATCHET[mode]
        ranked = sorted(runs, key=lambda r: r["client"][key], reverse=higher_is_worse)
        pick = ranked[(len(ranked) - 1) // 2]
        if len(runs) > 1:
            pick = dict(pick, rounds=[r["client"][key] for r in runs])
        out.append(pick)
    return out


def _client(doc: dict, direction: str, mode: str) -> dict | None:
    for run in doc.get("runs", []):
        if run.get("direction") == direction and run.get("mode") == mode and run.get("status") == "ok":
            return run.get("client")
    return None


def bridge_ratios(harland: dict, linux_guest: dict) -> dict:
    """Criterion 2-4 numbers for one tap bridge.

    Keys are absent when a side did not report. `tx_balance` is the slower
    Harland direction over the faster. Bulk ratios are Harland over the
    Linux guest in the matching direction. RR ratios are the same for p50
    and p99 (Harland over the guest: above 1 is slower).
    """
    out: dict[str, float] = {}
    h_tx = _client(harland, DIR_HARLAND_TO_HOST, "tcp-bulk")
    h_rx = _client(harland, DIR_HOST_TO_HARLAND, "tcp-bulk")
    l_tx = _client(linux_guest, DIR_LINUX_TO_HOST, "tcp-bulk")
    l_rx = _client(linux_guest, DIR_HOST_TO_LINUX, "tcp-bulk")
    if h_tx and h_rx and h_tx["bits_per_sec"] > 0 and h_rx["bits_per_sec"] > 0:
        a = h_tx["bits_per_sec"]
        b = h_rx["bits_per_sec"]
        out["tx_balance"] = min(a, b) / max(a, b)
        out["harland_to_host_bits"] = float(a)
        out["host_to_harland_bits"] = float(b)
    if h_tx and l_tx and l_tx["bits_per_sec"] > 0:
        out["bulk_harland_to_host_over_linux"] = h_tx["bits_per_sec"] / l_tx["bits_per_sec"]
    if h_rx and l_rx and l_rx["bits_per_sec"] > 0:
        out["bulk_host_to_harland_over_linux"] = h_rx["bits_per_sec"] / l_rx["bits_per_sec"]
    pairs = (
        ("rr_harland_to_host", DIR_HARLAND_TO_HOST, DIR_LINUX_TO_HOST),
        ("rr_host_to_harland", DIR_HOST_TO_HARLAND, DIR_HOST_TO_LINUX),
    )
    for label, hd, ld in pairs:
        h = _client(harland, hd, "tcp-rr")
        l = _client(linux_guest, ld, "tcp-rr")
        if h and l and l["p50_ns"] > 0 and l["p99_ns"] > 0:
            out[f"{label}_p50_times"] = h["p50_ns"] / l["p50_ns"]
            out[f"{label}_p99_times"] = h["p99_ns"] / l["p99_ns"]
    return out


def guest_ratios(harland: dict, linux: dict) -> dict:
    """Harland's bulk rate with a Linux guest over two Linux guests' on the
    same bridge, for each direction that reported."""
    base = _client(linux, DIR_LINUX_LINUX, "tcp-bulk")
    out: dict[str, float] = {}
    if not base or base["bits_per_sec"] <= 0:
        return out
    for key, direction in (("bulk_harland_to_guest_over_linux", DIR_HARLAND_TO_LINUX),
                           ("bulk_guest_to_harland_over_linux", DIR_LINUX_TO_HARLAND)):
        got = _client(harland, direction, "tcp-bulk")
        if got:
            out[key] = got["bits_per_sec"] / base["bits_per_sec"]
    return out


def ratio_failures(ratios: dict) -> list[str]:
    """Which criterion bars `ratios` misses. An absent key is not a miss."""
    bad = []
    bal = ratios.get("tx_balance")
    if bal is not None and bal < TX_BALANCE_MIN:
        bad.append(f"tx balance {bal:.4f} < {TX_BALANCE_MIN}")
    for key in ("bulk_harland_to_host_over_linux", "bulk_host_to_harland_over_linux",
                "bulk_harland_to_guest_over_linux", "bulk_guest_to_harland_over_linux"):
        if key in ratios and ratios[key] < BULK_MIN_FRACTION:
            bad.append(f"{key} {ratios[key]:.4f} < {BULK_MIN_FRACTION}")
    for key, value in ratios.items():
        if key.endswith("_times") and value > RR_MAX_TIMES:
            bad.append(f"{key} {value:.4f} > {RR_MAX_TIMES}")
    return bad


def archive_before(path: Path) -> Path | None:
    """Copy `path`'s document aside under a `-before` row name.

    The second measurement of the same day would otherwise overwrite the
    first. A `-before` file that already exists is left as it is: that is
    the original, and a later remeasure must not replace it.
    """
    src = Path(path)
    doc = json.loads(src.read_text(encoding="utf-8"))
    if str(doc.get("row", "")).endswith("-before"):
        return None
    doc["row"] = doc["row"] + "-before"
    dest = src.with_name(f"{doc['started'][:10]}-{doc['host']['name']}-{doc['row']}.json")
    if not dest.exists():
        dest.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return dest


# Set for the runner inside its own user and network namespaces, where it
# is root over the bridge it makes and nothing else.
ROOTLESS_ENV = "RPERF_ROOTLESS"


def rootless() -> bool:
    return os.environ.get(ROOTLESS_ENV) == "1"


def enter_rootless(argv: list[str]) -> None:
    """Start the runner again in user and network namespaces of its own. A
    bridge, its taps and vhost need no privilege there, and no other run on
    the host can meet its names or addresses. It has no uplink."""
    os.environ[ROOTLESS_ENV] = "1"
    os.execvp("unshare", ["unshare", "-Urn", "--kill-child", "--fork", *argv])


def _sudo(mx, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    as_root = [] if rootless() else ["sudo", "-n"]
    res = subprocess.run([*as_root, *args], capture_output=True, text=True)
    if check and res.returncode != 0:
        raise mx.SetupError(f"sudo {' '.join(args)}: {(res.stderr or res.stdout).strip()[-400:]}")
    return res


def default_iface(mx, peer: str) -> str:
    """The interface the host already uses to reach `peer`. Not modified."""
    res = subprocess.run(["ip", "route", "get", peer], capture_output=True, text=True)
    parts = res.stdout.split()
    if res.returncode != 0 or "dev" not in parts:
        raise mx.SetupError(f"no route to {peer}: {res.stdout.strip()} {res.stderr.strip()}")
    return parts[parts.index("dev") + 1]


def lease_ip(serial: Path) -> str | None:
    match = LEASE_RE.search(serial.read_text(encoding="utf-8", errors="replace"))
    return match.group(1) if match else None


def public_ip() -> str:
    res = subprocess.run(
        ["curl", "-4", "-s", "--max-time", "8", "https://ifconfig.me"],
        capture_output=True, text=True)
    text = res.stdout.strip()
    if res.returncode != 0 or not re.fullmatch(r"\d+\.\d+\.\d+\.\d+", text):
        return ""
    return text


class TapBridge:
    """One bridge, its DHCP server, and the taps QEMU opens.

    `nat_iface` masquerades the bridge prefix out that interface so a
    guest can open connections the host can already open. Nothing here
    enslaves wlp*, wg*, or docker0.
    """

    def __init__(self, mx, b, nat_iface: str | None = None, gso_max_size: int | None = None):
        if rootless():
            if nat_iface is not None:
                raise mx.SetupError("a rootless bridge has no uplink to NAT to")
        elif not mx.sudo_ok():
            raise mx.SetupError("a tap bridge needs passwordless sudo, or `run --rootless`")
        self.mx = mx
        self.b = b
        self.nat_iface = nat_iface
        self.gso_max_size = gso_max_size
        self.taps: dict[str, str] = {}
        self._rules: list[list[str]] = []
        self._fwd_old: str | None = None
        self._ufw = False
        self._dnatted: set[tuple[str, int]] = set()
        self._up()

    def _up(self) -> None:
        mx = self.mx
        # A crashed run leaves the name behind. Removing our bridge does
        # not touch any other device.
        _sudo(mx, "ip", "link", "del", BR, check=False)
        _sudo(mx, "ip", "link", "add", BR, "address", BR_MAC, "type", "bridge")
        try:
            _sudo(mx, "ip", "addr", "add", f"{HOST_IP}/24", "dev", BR)
            _sudo(mx, "ip", "link", "set", BR, "up")
            # Before any socket exists. The route device is this bridge.
            self._cap_gso(())
            if rootless():
                _sudo(mx, "ip", "link", "set", "lo", "up")
                self._udhcpd()
                return
            pid = self.b.scratch / "dnsmasq.pid"
            log = self.b.scratch / "dnsmasq.log"
            leases = self.b.scratch / "dnsmasq.leases"
            _sudo(mx, "dnsmasq",
                  "--conf-file=/dev/null",
                  "--bind-interfaces",
                  "--except-interface=lo",
                  "--port=0",
                  f"--interface={BR}",
                  f"--pid-file={pid}",
                  f"--dhcp-leasefile={leases}",
                  f"--log-facility={log}",
                  f"--dhcp-range={DHCP_RANGE}",
                  f"--dhcp-option=3,{HOST_IP}",
                  f"--dhcp-option=6,{HOST_IP}",
                  "--dhcp-authoritative")
            self._pid = pid
            ufw = _sudo(mx, "ufw", "status", check=False)
            if "Status: active" in (ufw.stdout or ""):
                _sudo(mx, "ufw", "allow", "in", "on", BR)
                self._ufw = True
            if self.nat_iface:
                self._nat_up()
        except Exception:
            self.close()
            raise

    def _udhcpd(self) -> None:
        """busybox's DHCP server: the namespace has no users for dnsmasq to
        drop its privileges to."""
        first, last, mask, _ = DHCP_RANGE.split(",")
        conf = self.b.scratch / "udhcpd.conf"
        leases = self.b.scratch / "udhcpd.leases"
        leases.write_text("")
        conf.write_text(
            f"start {first}\nend {last}\ninterface {BR}\nlease_file {leases}\n"
            f"pidfile {self.b.scratch / 'udhcpd.pid'}\nopt subnet {mask}\n"
            f"opt router {HOST_IP}\nopt dns {HOST_IP}\nopt lease 86400\n", encoding="utf-8")
        self._dhcpd = subprocess.Popen(
            ["busybox", "udhcpd", "-f", str(conf)],
            stdout=open(self.b.scratch / "udhcpd.log", "a"), stderr=subprocess.STDOUT)

    def _nat_up(self) -> None:
        iface = self.nat_iface
        assert iface is not None
        current = Path("/proc/sys/net/ipv4/ip_forward").read_text(encoding="utf-8").strip()
        self._fwd_old = current
        if current != "1":
            _sudo(self.mx, "sysctl", "-w", "net.ipv4.ip_forward=1")
        adds = [
            ["iptables", "-t", "nat", "-A", "POSTROUTING", "-s", PREFIX, "-o", iface, "-j", "MASQUERADE"],
            ["iptables", "-I", "FORWARD", "-i", BR, "-o", iface, "-j", "ACCEPT"],
            ["iptables", "-I", "FORWARD", "-i", iface, "-o", BR, "-m", "conntrack",
             "--ctstate", "RELATED,ESTABLISHED", "-j", "ACCEPT"],
        ]
        deletes = [
            ["iptables", "-t", "nat", "-D", "POSTROUTING", "-s", PREFIX, "-o", iface, "-j", "MASQUERADE"],
            ["iptables", "-D", "FORWARD", "-i", BR, "-o", iface, "-j", "ACCEPT"],
            ["iptables", "-D", "FORWARD", "-i", iface, "-o", BR, "-m", "conntrack",
             "--ctstate", "RELATED,ESTABLISHED", "-j", "ACCEPT"],
        ]
        for add in adds:
            _sudo(self.mx, *add)
        self._rules = deletes

    def add_dnat(self, guest_ip: str, port: int) -> None:
        """Forward `port` on the uplink to the guest. Removed in `close`."""
        if (guest_ip, port) in self._dnatted:
            return
        self._dnatted.add((guest_ip, port))
        iface = self.nat_iface
        if iface is None:
            raise self.mx.SetupError("DNAT needs the NAT uplink")
        for proto in ("tcp", "udp"):
            add_nat = ["iptables", "-t", "nat", "-A", "PREROUTING", "-i", iface,
                       "-p", proto, "--dport", str(port), "-j", "DNAT",
                       "--to-destination", f"{guest_ip}:{port}"]
            add_fwd = ["iptables", "-I", "FORWARD", "-i", iface, "-o", BR,
                       "-p", proto, "--dport", str(port), "-d", guest_ip, "-j", "ACCEPT"]
            _sudo(self.mx, *add_nat)
            _sudo(self.mx, *add_fwd)
            self._rules.append(["iptables", "-t", "nat", "-D", "PREROUTING", "-i", iface,
                                "-p", proto, "--dport", str(port), "-j", "DNAT",
                                "--to-destination", f"{guest_ip}:{port}"])
            self._rules.append(["iptables", "-D", "FORWARD", "-i", iface, "-o", BR,
                                "-p", proto, "--dport", str(port), "-d", guest_ip, "-j", "ACCEPT"])

    def _cap_gso(self, taps: tuple[str, ...]) -> None:
        for cmd in gso_cap_commands(BR, taps, self.gso_max_size):
            _sudo(self.mx, *cmd)

    def nic(self, which: str) -> list[str]:
        """virtio-net arguments for tap `which` (created on first use)."""
        if which not in self.taps:
            name = f"rperf{which}"
            owner = [] if rootless() else ["user", os.environ.get("USER") or "aaron"]
            _sudo(self.mx, "ip", "tuntap", "add", "dev", name, "mode", "tap", *owner)
            _sudo(self.mx, "ip", "link", "set", name, "master", BR)
            _sudo(self.mx, "ip", "link", "set", name, "up")
            self._cap_gso((name,))
            self.taps[which] = name
        mac = self.mx.MAC_A if which == "a" else self.mx.MAC_B
        return self.mx.virtio_nic(
            f"tap,id=nic0,ifname={self.taps[which]},script=no,downscript=no,vhost=on",
            mac)

    def close(self) -> None:
        for name in self.taps.values():
            _sudo(self.mx, "ip", "link", "del", name, check=False)
        self.taps.clear()
        dhcpd = getattr(self, "_dhcpd", None)
        if dhcpd is not None:
            dhcpd.kill()
            dhcpd.wait()
        pid = getattr(self, "_pid", None)
        if pid is not None and Path(pid).is_file():
            text = Path(pid).read_text(encoding="utf-8", errors="replace").strip()
            if text.isdigit():
                _sudo(self.mx, "kill", text, check=False)
        for rule in self._rules:
            _sudo(self.mx, *rule, check=False)
        self._rules = []
        if self._fwd_old == "0":
            _sudo(self.mx, "sysctl", "-w", "net.ipv4.ip_forward=0", check=False)
            self._fwd_old = None
        if self._ufw:
            _sudo(self.mx, "ufw", "delete", "allow", "in", "on", BR, check=False)
            self._ufw = False
        _sudo(self.mx, "ip", "link", "del", BR, check=False)


def _report_pattern(mode: str) -> str:
    return "bits/sec sent" if mode == "tcp-bulk" else "rperf: rr "


def run_bridge_harland_host(mx, b, mode: str, bridge: TapBridge) -> list[dict]:
    """Both directions between one Harland guest and the host, on the bridge."""
    runs = []
    name = f"br-h2l-{mode}"
    qemu, serial = b.guest(
        name, ["-s", "-p", str(mx.GUEST_PORT), *mx.server_args(mode)], bridge.nic("a"))
    client_text = ""
    try:
        if mx.wait_text(serial, "rperf: listening", b.boot_timeout, qemu):
            ip = lease_ip(serial)
            if ip is None:
                b.note(f"{name}: the guest listened but logged no DHCP address")
            else:
                client, cout = b.host_rperf(
                    name + "-c",
                    ["-c", ip, "-p", str(mx.GUEST_PORT), *mx.client_args(mode, b.seconds, b.size)])
                mx.stop(client, b.seconds + 120)
                client_text = cout.read_text(encoding="utf-8", errors="replace")
        else:
            b.note(f"{name}: the guest never listened (see {serial})")
    finally:
        mx.stop(qemu, 60)
    runs.append(mx.outcome(mode, DIR_HOST_TO_HARLAND, client_text,
                           serial.read_text(encoding="utf-8", errors="replace")))

    port = mx.free_port_both()
    name = f"br-l2h-{mode}"
    server, sout = b.host_rperf(name + "-s", ["-s", "-p", str(port), *mx.server_args(mode)])
    if not mx.wait_text(sout, "rperf: listening", 10, server):
        mx.stop(server, 1)
        raise mx.RunFailed(f"{name}: the host server did not listen")
    qemu, serial = b.guest(
        name,
        ["-c", HOST_IP, "-p", str(port), *mx.client_args(mode, b.seconds, b.size)],
        bridge.nic("a"))
    mx.stop(qemu, b.boot_timeout)
    mx.stop(server, 30)
    runs.append(mx.outcome(
        mode, DIR_HARLAND_TO_HOST,
        serial.read_text(encoding="utf-8", errors="replace"),
        sout.read_text(encoding="utf-8", errors="replace")))
    return runs


def run_bridge_harland_harland(mx, b, mode: str, bridge: TapBridge) -> list[dict]:
    """Two Harland guests on the one bridge. The client dials the server's lease."""
    name = f"br-hh-{mode}"
    qemu_s, serial_s = b.guest(
        name + "-s", ["-s", "-p", str(mx.GUEST_PORT), *mx.server_args(mode)], bridge.nic("a"))
    client_text = ""
    try:
        if mx.wait_text(serial_s, "rperf: listening", b.boot_timeout, qemu_s):
            ip = lease_ip(serial_s)
            if ip is None:
                b.note(f"{name}: the server guest logged no DHCP address")
            else:
                qemu_c, serial_c = b.guest(
                    name + "-c",
                    ["-c", ip, "-p", str(mx.GUEST_PORT), *mx.client_args(mode, b.seconds, b.size)],
                    bridge.nic("b"))
                mx.stop(qemu_c, b.boot_timeout)
                client_text = serial_c.read_text(encoding="utf-8", errors="replace")
        else:
            b.note(f"{name}: the server guest never listened (see {serial_s})")
    finally:
        mx.stop(qemu_s, 60)
    return [mx.outcome(mode, DIR_HARLAND_HARLAND, client_text,
                       serial_s.read_text(encoding="utf-8", errors="replace"))]


def _guest_vmlinuz(mx) -> Path:
    """The Linux guest's kernel: RPERF_GUEST_KERNEL, else the host's. Ubuntu ships it root-only; QEMU runs as the user,
    so an unreadable file is copied once to a user-readable cache."""
    given = os.environ.get("RPERF_GUEST_KERNEL")
    if given:
        if not os.access(given, os.R_OK):
            raise mx.SetupError(f"RPERF_GUEST_KERNEL {given} is not readable")
        return Path(given)
    path = Path(f"/boot/vmlinuz-{platform.release()}")
    if not path.is_file():
        raise mx.SetupError(f"no host kernel at {path}")
    if os.access(path, os.R_OK):
        return path
    dest = Path.home() / ".cache" / "rperf" / path.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.is_file() or dest.stat().st_size != path.stat().st_size:
        res = subprocess.run(
            ["sudo", "-n", "cp", "--", str(path), str(dest)],
            capture_output=True, text=True)
        if res.returncode != 0:
            raise mx.SetupError(f"could not copy {path}: {res.stderr.strip()[-300:]}")
        subprocess.run(["sudo", "-n", "chmod", "a+r", str(dest)], check=False)
    if not os.access(dest, os.R_OK):
        raise mx.SetupError(f"{path} is not readable and the copy at {dest} is not either")
    return dest


def _elf_deps(mx, binary: Path) -> list[Path]:
    res = subprocess.run(["ldd", str(binary)], capture_output=True, text=True)
    if res.returncode != 0:
        raise mx.SetupError(f"ldd {binary}: {res.stderr.strip()[-300:]}")
    found = []
    for line in res.stdout.splitlines():
        text = line.strip()
        if "=>" in text:
            parts = text.split()
            if "not" in parts:
                raise mx.SetupError(f"{binary} is missing a library: {text}")
            found.append(Path(parts[2]))
        elif text.startswith("/"):
            found.append(Path(text.split()[0]))
    return found


def _c_string(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def cpio_newc(files: list[tuple[str, bytes, int]]) -> bytes:
    """A newc cpio archive. `files` is (name, data, mode), mode the st_mode bits."""
    out = bytearray()
    inode = 1

    def emit(name: str, data: bytes, mode: int) -> None:
        nonlocal inode
        name_b = name.encode("utf-8") + b"\0"
        header = (
            f"070701{inode:08x}{mode:08x}{0:08x}{0:08x}{1:08x}{0:08x}"
            f"{len(data):08x}{0:08x}{0:08x}{0:08x}{0:08x}{len(name_b):08x}{0:08x}"
        ).encode("ascii")
        inode += 1
        blob = header + name_b
        blob += b"\0" * ((4 - (len(blob) % 4)) % 4)
        blob += data
        blob += b"\0" * ((4 - (len(data) % 4)) % 4)
        out.extend(blob)

    seen: set[str] = set()
    for name, data, mode in files:
        parts = name.split("/")
        for i in range(1, len(parts)):
            directory = "/".join(parts[:i])
            if directory not in seen:
                emit(directory, b"", 0o040755)
                seen.add(directory)
        emit(name, data, mode)
        seen.add(name)
    emit("TRAILER!!!", b"", 0)
    return bytes(out)


def linux_guest_init_c(rperf_args: list[str], ip: str = LINUX_GUEST_IP) -> str:
    """C source for the Linux guest's /init.

    The host kernel does not apply `ip=` (CONFIG_IP_PNP is off), so this
    program gives eth0 its address before it starts rperf. rperf stays a
    child: when PID 1 exits, the kernel panics and the UART drops the
    summary that was still queued. The kernel's TCP counters follow the
    summary on the console: retransmissions explain a slow bulk run.
    """
    argv = ", ".join(_c_string(a) for a in ["rperf", *rperf_args])
    return (
        "#include <arpa/inet.h>\n"
        "#include <fcntl.h>\n"
        "#include <net/if.h>\n"
        "#include <stdio.h>\n"
        "#include <string.h>\n"
        "#include <sys/ioctl.h>\n"
        "#include <sys/mount.h>\n"
        "#include <sys/socket.h>\n"
        "#include <sys/wait.h>\n"
        "#include <unistd.h>\n"
        "static int if_up(void) {\n"
        "    int i;\n"
        "    for (i = 0; i < 50; i++) {\n"
        "        if (access(\"/sys/class/net/eth0\", F_OK) == 0)\n"
        "            break;\n"
        "        usleep(100000);\n"
        "    }\n"
        "    int fd = socket(AF_INET, SOCK_DGRAM, 0);\n"
        "    struct ifreq ifr;\n"
        "    if (fd < 0)\n"
        "        return 1;\n"
        "    memset(&ifr, 0, sizeof ifr);\n"
        "    strncpy(ifr.ifr_name, \"eth0\", IFNAMSIZ - 1);\n"
        "    ifr.ifr_addr.sa_family = AF_INET;\n"
        f"    inet_pton(AF_INET, \"{ip}\", &((struct sockaddr_in *)&ifr.ifr_addr)->sin_addr);\n"
        "    if (ioctl(fd, SIOCSIFADDR, &ifr) < 0) {\n"
        "        close(fd);\n"
        "        return 2;\n"
        "    }\n"
        "    inet_pton(AF_INET, \"255.255.255.0\", &((struct sockaddr_in *)&ifr.ifr_netmask)->sin_addr);\n"
        "    ioctl(fd, SIOCSIFNETMASK, &ifr);\n"
        "    if (ioctl(fd, SIOCGIFFLAGS, &ifr) < 0) {\n"
        "        close(fd);\n"
        "        return 3;\n"
        "    }\n"
        "    ifr.ifr_flags |= IFF_UP | IFF_RUNNING;\n"
        "    if (ioctl(fd, SIOCSIFFLAGS, &ifr) < 0) {\n"
        "        close(fd);\n"
        "        return 4;\n"
        "    }\n"
        "    close(fd);\n"
        "    return 0;\n"
        "}\n"
        "static void tcp_counters(const char *path) {\n"
        "    char line[4096];\n"
        "    FILE *f = fopen(path, \"r\");\n"
        "    while (f && fgets(line, sizeof line, f))\n"
        "        if (strncmp(line, \"Tcp\", 3) == 0)\n"
        "            printf(\"%s\", line);\n"
        "    if (f)\n"
        "        fclose(f);\n"
        "}\n"
        "int main(void) {\n"
        "    pid_t child;\n"
        "    int status;\n"
        "    mount(\"proc\", \"/proc\", \"proc\", 0, \"\");\n"
        "    mount(\"sysfs\", \"/sys\", \"sysfs\", 0, \"\");\n"
        "    if (if_up() != 0)\n"
        "        return 2;\n"
        f"    char *av[] = {{{argv}, 0}};\n"
        "    child = fork();\n"
        "    if (child < 0)\n"
        "        return 3;\n"
        "    if (child == 0) {\n"
        "        execv(\"/rperf\", av);\n"
        "        _exit(127);\n"
        "    }\n"
        "    waitpid(child, &status, 0);\n"
        "    tcp_counters(\"/proc/net/snmp\");\n"
        "    tcp_counters(\"/proc/net/netstat\");\n"
        "    fflush(stdout);\n"
        "    for (;;) {\n"
        "        pause();\n"
        "    }\n"
        "}\n"
    )


def linux_initrd(mx, b, rperf_args: list[str], ip: str = LINUX_GUEST_IP) -> Path:
    """An initramfs whose /init brings eth0 up, then execs rperf.

    The guest kernel is the host's, which has virtio-net built in. Dynamic
    libraries are copied next to the path the binaries name.
    """
    cc = shutil.which("cc") or shutil.which("gcc")
    if cc is None:
        raise mx.SetupError("no C compiler for the Linux guest init")
    stage = b.scratch / "linux-init-src.c"
    stage.write_text(linux_guest_init_c(rperf_args, ip), encoding="utf-8")
    init = b.scratch / "linux-init"
    res = subprocess.run([cc, "-O2", "-o", str(init), str(stage)], capture_output=True, text=True)
    if res.returncode != 0:
        raise mx.SetupError(f"building the Linux guest init failed: {res.stderr.strip()[-400:]}")
    files: list[tuple[str, bytes, int]] = [
        ("init", init.read_bytes(), 0o100755),
        ("rperf", Path(b.linux_rperf).read_bytes(), 0o100755),
        ("proc", b"", 0o040755),
        ("sys", b"", 0o040755),
    ]
    seen = {"init", "rperf", "proc", "sys"}
    for binary in (init, Path(b.linux_rperf)):
        for dep in _elf_deps(mx, binary):
            rel = str(dep).lstrip("/")
            if rel in seen:
                continue
            files.append((rel, dep.read_bytes(), 0o100755))
            seen.add(rel)
    blob = cpio_newc(files)
    out = b.scratch / "linux-initrd.cpio"
    out.write_bytes(blob)
    return out


def boot_linux_guest(mx, b, name: str, rperf_args: list[str], nic: list[str],
                     ip: str = LINUX_GUEST_IP):
    """Boot the Linux guest on `nic` (the same virtio flags Harland uses)."""
    initrd = linux_initrd(mx, b, rperf_args, ip)
    kernel = _guest_vmlinuz(mx)
    dest = b.scratch / name
    dest.mkdir(parents=True, exist_ok=True)
    serial = dest / "serial.log"
    serial.write_text("")
    cpu = "host" if b.accel == "kvm" else "Haswell-v1"
    append = (
        "console=ttyS0 net.ifnames=0 biosdevname=0 intel_iommu=on "
        f"ip={ip}::{HOST_IP}:255.255.255.0::eth0:off"
    )
    argv = [
        "timeout", str(b.boot_timeout), *mx.QEMU_BOOT,
        "-machine", "q35,kernel-irqchip=split", "-accel", b.accel,
        "-cpu", cpu, "-smp", "2", "-m", "2G",
        "-device", "intel-iommu,intremap=on,eim=on",
        "-display", "none", "-no-reboot", "-monitor", "none",
        "-kernel", str(kernel), "-initrd", str(initrd), "-append", append,
        *nic, "-serial", f"file:{serial}",
    ]
    (dest / "qemu.argv").write_text(" ".join(argv) + "\n", encoding="utf-8")
    err = open(dest / "qemu.err", "w")
    proc = subprocess.Popen(argv, stdout=err, stderr=subprocess.STDOUT)
    return proc, serial


def run_bridge_linux_guest(mx, b, mode: str, bridge: TapBridge) -> list[dict]:
    """Both directions between a Linux guest and the host, on the same bridge."""
    runs = []
    port = mx.free_port_both()
    name = f"br-lg-{mode}"
    server, sout = b.host_rperf(name + "-s", ["-s", "-p", str(port), *mx.server_args(mode)])
    if not mx.wait_text(sout, "rperf: listening", 10, server):
        mx.stop(server, 1)
        raise mx.RunFailed(f"{name}: the host server did not listen")
    qemu, serial = boot_linux_guest(
        mx, b, name + "-c",
        ["-c", HOST_IP, "-p", str(port), *mx.client_args(mode, b.seconds, b.size)],
        bridge.nic("a"))
    mx.wait_text(serial, _report_pattern(mode), b.seconds + b.boot_timeout, qemu)
    mx.stop(qemu, 30)
    mx.stop(server, 30)
    runs.append(mx.outcome(
        mode, DIR_LINUX_TO_HOST,
        serial.read_text(encoding="utf-8", errors="replace"),
        sout.read_text(encoding="utf-8", errors="replace")))

    name = f"br-gl-{mode}"
    qemu, serial = boot_linux_guest(
        mx, b, name + "-s",
        ["-s", "-p", str(mx.GUEST_PORT), *mx.server_args(mode)],
        bridge.nic("a"))
    client_text = ""
    try:
        if mx.wait_text(serial, "rperf: listening", b.boot_timeout, qemu):
            client, cout = b.host_rperf(
                name + "-c",
                ["-c", LINUX_GUEST_IP, "-p", str(mx.GUEST_PORT),
                 *mx.client_args(mode, b.seconds, b.size)])
            mx.stop(client, b.seconds + 120)
            client_text = cout.read_text(encoding="utf-8", errors="replace")
        else:
            b.note(f"{name}: the Linux guest never listened (see {serial})")
    finally:
        mx.stop(qemu, 30)
    runs.append(mx.outcome(mode, DIR_HOST_TO_LINUX, client_text,
                           serial.read_text(encoding="utf-8", errors="replace")))
    return runs


def run_bridge_harland_linux(mx, b, mode: str, bridge: TapBridge) -> list[dict]:
    """Both directions between a Harland guest (tap a) and a Linux guest (tap b)."""
    runs = []
    port = str(mx.GUEST_PORT)
    name = f"br-lgh-{mode}"
    qemu, serial = b.guest(name + "-s", ["-s", "-p", port, *mx.server_args(mode)], bridge.nic("a"))
    client_text = ""
    try:
        ip = lease_ip(serial) if mx.wait_text(serial, "rperf: listening", b.boot_timeout, qemu) else None
        if ip is None:
            b.note(f"{name}: the Harland guest never listened on an address (see {serial})")
        else:
            client_text = _linux_client(mx, b, name + "-c", ip, mode, bridge.nic("b"), LINUX_GUEST_IP)
    finally:
        mx.stop(qemu, 60)
    runs.append(mx.outcome(mode, DIR_LINUX_TO_HARLAND, client_text,
                           serial.read_text(encoding="utf-8", errors="replace")))

    name = f"br-hlg-{mode}"
    qemu, serial = boot_linux_guest(mx, b, name + "-s", ["-s", "-p", port, *mx.server_args(mode)],
                                    bridge.nic("b"))
    client_text = ""
    try:
        if mx.wait_text(serial, "rperf: listening", b.boot_timeout, qemu):
            client, clog = b.guest(
                name + "-c",
                ["-c", LINUX_GUEST_IP, "-p", port, *mx.client_args(mode, b.seconds, b.size)],
                bridge.nic("a"))
            mx.stop(client, b.boot_timeout)
            client_text = clog.read_text(encoding="utf-8", errors="replace")
        else:
            b.note(f"{name}: the Linux guest never listened (see {serial})")
        _settle(mx, serial, mode)
    finally:
        mx.stop(qemu, 0)
    runs.append(mx.outcome(mode, DIR_HARLAND_TO_LINUX, client_text,
                           serial.read_text(encoding="utf-8", errors="replace")))
    return runs


def run_bridge_linux_linux(mx, b, mode: str, bridge: TapBridge) -> list[dict]:
    """Two Linux guests on the bridge: the baseline for bridge-harland-linux."""
    name = f"br-ll-{mode}"
    qemu, serial = boot_linux_guest(
        mx, b, name + "-s", ["-s", "-p", str(mx.GUEST_PORT), *mx.server_args(mode)], bridge.nic("a"))
    client_text = ""
    try:
        if mx.wait_text(serial, "rperf: listening", b.boot_timeout, qemu):
            client_text = _linux_client(mx, b, name + "-c", LINUX_GUEST_IP, mode,
                                        bridge.nic("b"), LINUX_PEER_IP)
        else:
            b.note(f"{name}: the server guest never listened (see {serial})")
        _settle(mx, serial, mode)
    finally:
        mx.stop(qemu, 0)
    return [mx.outcome(mode, DIR_LINUX_LINUX, client_text,
                       serial.read_text(encoding="utf-8", errors="replace"))]


def _linux_client(mx, b, name: str, server_ip: str, mode: str, nic: list[str], ip: str) -> str:
    """The console of a Linux guest at `ip` that measured `server_ip`. Its
    init outlives rperf, so the guest is ended once the report is out."""
    qemu, serial = boot_linux_guest(
        mx, b, name, ["-c", server_ip, "-p", str(mx.GUEST_PORT), *mx.client_args(mode, b.seconds, b.size)],
        nic, ip)
    mx.wait_text(serial, _report_pattern(mode), b.seconds + b.boot_timeout, qemu)
    time.sleep(0.5)
    mx.stop(qemu, 0)
    return serial.read_text(encoding="utf-8", errors="replace")


def _settle(mx, serial: Path, mode: str) -> None:
    """Give a serving Linux guest's console time for its own bulk summary."""
    if mode == "tcp-bulk":
        mx.wait_text(serial, "bits/sec received", 10)


class Peer:
    """A remote Linux rperf, reached over ssh. The client dials `ip` directly."""

    def __init__(self, ip: str, ssh_dest: str, remote_bin: str, ssh_config: str, inbound_ip: str):
        self.ip = ip
        self.remote_bin = remote_bin
        self.inbound_ip = inbound_ip
        self._inbound_known = False
        self._reverse_ok = None
        self.ssh = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8"]
        if ssh_config:
            self.ssh += ["-F", ssh_config]
        self.ssh.append(ssh_dest)

    def start(self, args: list[str], out: Path, limit: int | None = None) -> subprocess.Popen:
        out.parent.mkdir(parents=True, exist_ok=True)
        cmd = [self.remote_bin, *args]
        if limit is not None:
            cmd = ["timeout", str(limit), *cmd]
        remote = " ".join(shlex.quote(a) for a in cmd)
        handle = open(out, "w")
        return subprocess.Popen([*self.ssh, "-n", remote], stdout=handle, stderr=subprocess.STDOUT)

    def stop_remote(self) -> None:
        subprocess.run([*self.ssh, "-n", "pkill -x rperf || true"],
                       capture_output=True, text=True)

    def resolve_inbound(self) -> str:
        """The address the peer would connect back to, or '' when unknown."""
        if self._inbound_known:
            return self.inbound_ip
        self._inbound_known = True
        if not self.inbound_ip:
            self.inbound_ip = public_ip()
        return self.inbound_ip


def _remote_listen(mx, b, peer: Peer, mode: str, name: str):
    peer.stop_remote()
    time.sleep(0.2)
    out = b.scratch / name
    out.mkdir(parents=True, exist_ok=True)
    log = out / "remote.out"
    proc = peer.start(["-s", "-p", str(mx.GUEST_PORT), *mx.server_args(mode)], log)
    if not mx.wait_text(log, "rperf: listening", 20, proc):
        mx.stop(proc, 2)
        peer.stop_remote()
        raise mx.RunFailed(f"{name}: the remote server did not listen (see {log})")
    return proc, log


def _keep_reverse(mx, b, peer: Peer, mode: str, direction: str,
                  client_text: str, server_text: str) -> dict | None:
    """The reverse run when it reported, else None. A filtered path is not
    stored as a failure, and later modes skip it."""
    run = mx.outcome(mode, direction, client_text, server_text)
    if run["status"] == "ok":
        peer._reverse_ok = True
        return run
    peer._reverse_ok = False
    b.note(f"{direction} {mode}: reverse path produced no report; omitted")
    return None


def run_internet_linux(mx, b, mode: str, peer: Peer) -> list[dict]:
    """Host Linux against the remote Linux. The reverse direction is recorded
    only when the peer's client reports; a filtered return path is omitted."""
    runs = []
    name = f"inet-l2r-{mode}"
    remote, rlog = _remote_listen(mx, b, peer, mode, name)
    client, clog = b.host_rperf(
        name + "-c",
        ["-c", peer.ip, "-p", str(mx.GUEST_PORT), *mx.client_args(mode, b.seconds, b.size)])
    mx.stop(client, b.seconds + 90)
    mx.stop(remote, 30)
    runs.append(mx.outcome(
        mode, DIR_HOST_TO_REMOTE,
        clog.read_text(encoding="utf-8", errors="replace"),
        rlog.read_text(encoding="utf-8", errors="replace")))

    if peer._reverse_ok is False:
        return runs
    inbound = peer.resolve_inbound()
    if not inbound:
        b.note(f"{name}: no address for the reverse direction")
        peer._reverse_ok = False
        return runs
    port = mx.free_port_both()
    name = f"inet-r2l-{mode}"
    server, slog = b.host_rperf(name + "-s", ["-s", "-p", str(port), *mx.server_args(mode)])
    if not mx.wait_text(slog, "rperf: listening", 10, server):
        mx.stop(server, 1)
        raise mx.RunFailed(f"{name}: the host server did not listen")
    remote_log = b.scratch / name / "remote.out"
    remote_c = peer.start(
        ["-c", inbound, "-p", str(port), *mx.client_args(mode, b.seconds, b.size)],
        remote_log, limit=b.seconds + 25)
    mx.stop(remote_c, b.seconds + 40)
    mx.stop(server, 15)
    kept = _keep_reverse(
        mx, b, peer, mode, DIR_REMOTE_TO_HOST,
        remote_log.read_text(encoding="utf-8", errors="replace"),
        slog.read_text(encoding="utf-8", errors="replace"))
    if kept is not None:
        runs.append(kept)
    return runs


def run_internet_harland(mx, b, mode: str, bridge: TapBridge, peer: Peer) -> list[dict]:
    """A Harland guest on the bridge, NATed out to the remote Linux.

    The reverse direction forwards the peer's connection to the guest's
    lease. It is omitted when that connection produces no report.
    """
    runs = []
    name = f"inet-h2r-{mode}"
    remote, rlog = _remote_listen(mx, b, peer, mode, name)
    qemu, serial = b.guest(
        name,
        ["-c", peer.ip, "-p", str(mx.GUEST_PORT), *mx.client_args(mode, b.seconds, b.size)],
        bridge.nic("a"))
    mx.wait_text(serial, _report_pattern(mode), b.boot_timeout, qemu)
    mx.stop(qemu, 30)
    mx.stop(remote, 20)
    runs.append(mx.outcome(
        mode, DIR_HARLAND_TO_REMOTE,
        serial.read_text(encoding="utf-8", errors="replace"),
        rlog.read_text(encoding="utf-8", errors="replace")))

    if peer._reverse_ok is False:
        return runs
    inbound = peer.resolve_inbound()
    if not inbound:
        b.note(f"{name}: no address for the reverse direction")
        peer._reverse_ok = False
        return runs
    name = f"inet-r2h-{mode}"
    qemu, serial = b.guest(
        name, ["-s", "-p", str(mx.GUEST_PORT), *mx.server_args(mode)], bridge.nic("a"))
    client_text = ""
    try:
        if not mx.wait_text(serial, "rperf: listening", b.boot_timeout, qemu):
            b.note(f"{name}: the guest never listened; reverse omitted")
            peer._reverse_ok = False
            return runs
        ip = lease_ip(serial)
        if ip is None:
            b.note(f"{name}: the guest logged no address; reverse omitted")
            peer._reverse_ok = False
            return runs
        bridge.add_dnat(ip, mx.GUEST_PORT)
        remote_log = b.scratch / name / "remote.out"
        remote_c = peer.start(
            ["-c", inbound, "-p", str(mx.GUEST_PORT), *mx.client_args(mode, b.seconds, b.size)],
            remote_log, limit=b.seconds + 25)
        mx.stop(remote_c, b.seconds + 40)
        client_text = remote_log.read_text(encoding="utf-8", errors="replace")
    finally:
        mx.stop(qemu, 30)
    kept = _keep_reverse(
        mx, b, peer, mode, DIR_REMOTE_TO_HARLAND, client_text,
        serial.read_text(encoding="utf-8", errors="replace"))
    if kept is not None:
        runs.append(kept)
    return runs
