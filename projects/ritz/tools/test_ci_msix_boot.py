#!/usr/bin/env python3
"""CI must boot harland with PCI devices on MSI-X (AGAST #1852).

projects/harland/tools/test_msix_boot.sh boots the kernel under OVMF with a
virtio-net NIC and an NVMe controller. It passes only if the NVMe's MSI-X
table is found, virtio-net comes up in MSI-X mode, the NIC's interrupt
counter is > 0, and init's Tier-1 suite still reports ALL TESTS PASSED. The
NVMe controller must come up in MSI-X mode too (AGAST #3630): its admin and
I/O completion queues on vectors, a read of the disk's last 200 sectors with
interrupts on that returns the pattern the script wrote, an interrupt counter
> 0, commands that waited for their interrupt and none that completed without
it. The NIC is modern-only with a 1024-entry RX queue (AGAST #3576), so it
must also come up over the MMIO transport, cap that queue at 256 and get a
DHCP lease. It boots twice (AGAST #4723): pc, then q35 with intel-iommu and
the NIC behind it, where every check holds again with DMA translated
("[vtd] translation on") and the NIC on VIRTIO_F_ACCESS_PLATFORM. On pc,
which has no IOMMU, /bin/netd owns the NIC with trusted DMA (AGAST #7327):
the kernel logs the trusted owner, every DrvDmaAlloc run at its physical
address and the first frame inside one, and netd parks, takes the seat and
answers the busy-BSP window as on the translating boots.

It is a build-all step after the Tier-1 boot, so every room's gate runs it.
Like that boot (test_ci_harland_boot.py), these tests pin:

  * the wiring: the step exists, gates for real, has a timeout, and keeps
    its serial log with the uploaded boot logs;
  * the verdicts: a missing tool is a SETUP ERROR (ci_local's exit 3, never
    anything else -- run-gate.sh relies on that, see
    test_ci_local.test_real_build_all_job_is_rz_build_all_then_the_e2e), and
    every failed check is exit 1. The script runs against a stub QEMU (the
    one test_ci_harland_boot.py uses), so no QEMU, OVMF or kernel build is
    needed.

Run with:
    python3 -m pytest projects/ritz/tools/test_ci_msix_boot.py -q
"""

from __future__ import annotations

import importlib.util
import re
import os
import shutil
import socket
import struct
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import ci_local  # noqa: E402
from case_table import assert_rows  # noqa: E402

REPO = ci_local.REPO_ROOT
MSIX_SCRIPT = "projects/harland/tools/test_msix_boot.sh"
TIER1_SCRIPT = "projects/harland/tools/test_tier1_boot.sh"
SESSION_SCRIPT = "projects/harland/tools/shell_session.py"

# The script's default BOOTS (seven). A real
# pass needs every boot, but a test that asserts one verdict must not pay for
# all seven: each boot is a QEMU start, a 1 s poll and (the three shell boots)
# a shell_session.py run. Running them all in all 145 tests would add
# ~100 s to tools-unit.
# `_run` therefore names the boots a test asserts.
ALL_BOOTS = "pc vtd vtd-shell e1000e e1000e-shell e1000e-msi e1000e-msi-shell"

# The same stubs as test_ci_harland_boot.py (kept local: tools/ test modules
# don't import each other). The QEMU stub writes $FAKE_SERIAL to the
# `-serial file:PATH` it was given and idles until killed; every argv goes
# to $STUB_LOG, and its boot volume's harland/cmdline ("(none)" without one)
# to $STUB_LOG.cmdline, a line a boot. The translating boot (an intel-iommu
# on the command line, gets $FAKE_SERIAL_VTD instead: since the cutover
# its NIC has another owner, so its log is its own.
QEMU_STUB = r"""#!/usr/bin/env bash
echo "$@" >> "$STUB_LOG"
for a in "$@"; do
    case "$a" in *fat:rw:*)
        cat "${a#*fat:rw:}/harland/cmdline" 2>/dev/null >> "$STUB_LOG.cmdline" \
            || echo "(none)" >> "$STUB_LOG.cmdline" ;;
    esac
done
# The vtd-shell boot (AGAST #4752): shell_session.py puts the serial port
# on its unix socket, and NET_GUEST plays rzsh there.
# The e1000e boots (AGAST #4893) have their own log and banner.
case " $* " in *" e1000e,netdev="*) FAKE_SHELL_BANNER="$FAKE_SHELL_BANNER_E1000E" ;; esac
case " $* " in *",eim=off "*) FAKE_SHELL_BANNER="$FAKE_SHELL_BANNER_E1000E_MSI" ;; esac
case " $* " in *" socket,id=con,"*) exec python3 "$(dirname "$0")/net_guest.py" "$@" ;; esac
log="$FAKE_SERIAL"
case " $* " in *" intel-iommu,"*) log="$FAKE_SERIAL_VTD" ;; esac
case " $* " in *" e1000e,netdev="*) log="$FAKE_SERIAL_E1000E" ;; esac
# ... and the e1000e-msi boots (AGAST #4895), on the X99's APIC mode.
case " $* " in *",eim=off "*) log="$FAKE_SERIAL_E1000E_MSI" ;; esac
prev="" out=""
for a in "$@"; do
    if [ "$prev" = "-serial" ]; then out="${a#file:}"; fi
    prev="$a"
done
if [ -n "$out" ]; then
    : > "$out"
    # $FAKE_SLOW "K:S": a slow guest, K lines S seconds apart before the log.
    if [ -n "${FAKE_SLOW:-}" ]; then
        for i in $(seq 1 "${FAKE_SLOW%%:*}"); do
            echo "[slow] $i" >> "$out"
            sleep "${FAKE_SLOW#*:}"
        done
    fi
    printf '%b' "$log" >> "$out"
    # $FAKE_CHATTER: a guest that never stops printing and never finishes.
    if [ -n "${FAKE_CHATTER:-}" ]; then
        while :; do echo "[chatter]" >> "$out"; sleep 0.5; done
    fi
fi
sleep 30
"""
# The vtd-shell boot's guest, for the real shell_session.py
# --net: connects to the -chardev socket, sends $FAKE_SHELL_BANNER (the seat
# handoff and netd's lease), then answers rzsh's net session with real UDP
# on the hostfwd's host port, as QEMU's slirp would. Each typed line is
# `CMD ; echo [TAG=]$?` or `CMD &`: udp-send sends to the host listener;
# udp-recv binds the hostfwd port and prints the first datagram it gets; a
# background `udp-recv` holds the port until `wait`, and a second bind
# meanwhile prints Errno.Exist and exits 17. Knobs, each one guest bug:
# $FAKE_PING replaces ping's output, $FAKE_EXIST the second bind's
# error line.
NET_GUEST = r"""import os, re, socket, sys
args = sys.argv[1:]
path = [a for a in args if a.startswith("socket,id=con,")][0].split("path=")[1].split(",")[0]
port = int(re.search(r"hostfwd=udp:127\.0\.0\.1:([0-9]+)-:", " ".join(args)).group(1))
con = socket.socket(socket.AF_UNIX)
con.connect(path)
PROMPT = b"/> "  # rzsh's prompt in the root directory
EXIST = "udp-recv: net_bind: Errno.Exist (port in use) (-17)"
job = None  # the background udp-recv's socket
rx = [0]    # /sys/net's rx_packets: a ping's reply frames


def bind():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", port))
    return s


def recv(s):
    data, (_, sport) = s.recvfrom(4096)
    s.close()
    return "from 10.0.2.2:%d: %d bytes: %s" % (sport, len(data), data.decode())


def run(cmd):
    # (output lines, status)
    global job
    argv = cmd.split()
    if argv == ["ping", "-c", "3", "10.0.2.2"]:
        fake = os.environ.get("FAKE_PING")
        if fake:
            return [fake], 0
        rx[0] += 3
        return [
            "9 bytes from 10.0.2.2: icmp_seq=1 time=0.512 ms",
            "9 bytes from 10.0.2.2: icmp_seq=2 time=0.613 ms",
            "9 bytes from 10.0.2.2: icmp_seq=3 time=0.714 ms",
            "3 packets transmitted, 3 received, 0% packet loss",
            "rtt min/avg/max = 0.512/0.613/0.714 ms",
        ], 0
    if argv == ["ping", "-c", "1", "10.0.2.2"]:
        rx[0] += 1
        return [
            "9 bytes from 10.0.2.2: icmp_seq=1 time=0.512 ms",
            "1 packets transmitted, 1 received, 0% packet loss",
            "rtt min/avg/max = 0.512/0.512/0.512 ms",
        ], 0
    if argv == ["ping", "-6", "-c", "3", "fec0::2"]:
        fake = os.environ.get("FAKE_PING6")
        if fake:
            return [fake], 0
        rx[0] += 3
        return [
            "8 bytes from fec0::2: icmp_seq=1 time=0.512 ms",
            "8 bytes from fec0::2: icmp_seq=2 time=0.613 ms",
            "8 bytes from fec0::2: icmp_seq=3 time=0.714 ms",
            "3 packets transmitted, 3 received, 0% packet loss",
            "rtt min/avg/max = 0.512/0.613/0.714 ms",
        ], 0
    # /sys/net, served by netd through the kernel's service mount (#5097).
    if argv == ["cat", "/sys/net/eth0/addr6"]:
        return ["fe80::5c3d:730a:251a:56a7", "fec0::375a:8941:c03c:4a56"], 0
    if argv == ["sleep", "1"]:
        return [], 0
    if argv == ["cat", "/sys/net/eth0/rx_packets"]:
        return [str(rx[0])], 0
    if argv == ["cat", "/sys/net/eth0/mac"]:
        return ["52:54:00:12:34:56"], 0
    if argv == ["cat", "/sys/net/arp"]:
        return ["10.0.2.2 52:55:0a:00:02:02"], 0
    if argv == ["cat", "/sys/net/tcp"]:
        return [
            "active_opens 0", "passive_opens 0", "established 0", "closed 0",
            "retransmits 0", "rto_expiries 0", "keepalive_probes 0",
            "zero_window_probes 0", "resets_sent 0", "resets_received 0",
            "drops_checksum 0", "drops_no_listener 0", "drops_backlog_full 0",
            "drops_half_open_full 0", "drops_malformed 0", "connections 0",
            "time_wait 0", "bytes_in 0", "bytes_out 0",
        ], 0
    if argv == ["ip", "-6", "addr"]:
        return ["1: eth0: <UP> mtu 1500", "link/ether 52:54:00:12:34:56",
                "inet6 fec0::375a:8941:c03c:4a56/64 scope global",
                "inet6 fe80::5c3d:730a:251a:56a7/64 scope link"], 0
    if argv == ["ip", "-6", "route"]:
        return ["fec0::/64 dev eth0", "fe80::/64 dev eth0", "default via fe80::2 dev eth0"], 0
    if argv == ["ip", "-4", "neigh"]:
        return ["10.0.2.2 dev eth0 lladdr 52:55:0a:00:02:02 REACHABLE"], 0
    if argv == ["ls", "-1", "/sys/net"]:
        return ["arp", "eth0", "links", "ndp", "procs", "sockets", "tcp", "version"], 0
    if argv == ["cat", "/sys/net/links"]:
        return ["eth0 1680 14 1024 12 0"], 0
    if argv == ["ls", "-1", "/sys"]:
        # The parent lists netd's prefix (AGAST #5439): every child that
        # opens, net included.
        return ["boot", "cpu", "irq", "job", "klog", "mem", "net", "pci", "pool", "proc", "storage",
                "syscall", "vm"], 0
    if argv == ["ls", "-1", "/sys/net/eth0"]:
        return ["addr", "addr6", "dns6", "drops", "mac", "rx_bytes", "rx_otherhost", "rx_packets",
                "tx_bytes", "tx_packets"], 0
    if argv[:2] == ["udp-send", "10.0.2.2"]:
        u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        u.sendto(argv[3].encode(), ("127.0.0.1", int(argv[2])))
        u.close()
        return [], 0
    if argv == ["udp-recv", str(port)]:
        if job is not None:
            return [os.environ.get("FAKE_EXIST", EXIST)], 17
        return [recv(bind())], 0
    if argv == ["wait"]:
        out, job = ([recv(job)] if job else []), None
        return out, 0
    return ["rzsh: %s: command not found" % argv[0]], 127


con.sendall(os.environ.get("FAKE_SHELL_BANNER", "").encode() + PROMPT)
line = b""
while True:
    b = con.recv(1)
    if not b:
        sys.exit(1)
    if b != b"\r":
        con.sendall(b)
        line += b
        continue
    cmd, line = line.decode(), b""
    con.sendall(b"\r\n")
    if cmd == "exit":
        con.sendall(b"Goodbye!\r\n[init] Shell exited\r\n[exit] init exited with code 0, powering off\r\n"
                    b"[keys] home keys wiped before poweroff: 0 held\r\n"
                    b"[fde] block keys wiped before poweroff: none installed\r\n")
        con.close()
        sys.exit(0)
    if cmd.endswith(" &"):
        job = bind()
        con.sendall(b"[1] 7\r\n" + PROMPT)
        continue
    cmd, _, echo = cmd.partition(" ; echo ")
    out, status = run(cmd)
    out.append(echo.replace("$?", str(status)))
    con.sendall("".join(o + "\r\n" for o in out).encode() + PROMPT)
"""
QEMU_IMG_STUB = """#!/usr/bin/env bash
for a in "$@"; do last="$a"; done
: > "$last"
"""
# The mkinitramfs stand-in also keeps its arguments, in $HOME/mkinitramfs.argv.
MKINITRAMFS_STUB = """import os, sys
out = sys.argv[sys.argv.index("--output") + 1]
open(out, "wb").close()
open(os.path.join(os.environ["HOME"], "mkinitramfs.argv"), "a").write(" ".join(sys.argv[1:]) + "\\n")
"""
SUITE_PASSED = r"[test] hello ... PASS (exit=0)\n  Results: 10 passed, 0 failed\n  ALL TESTS PASSED\n"

# the pc machine has no MCFG, so PCI stays on port I/O. Logged before
# any driver's MSI-X set-up, so every fixture that reaches NVMe carries it.
PCI_PORT_IO = r"[pci] no MCFG: segment 0 only, port I/O\n"
NVME_TABLE = PCI_PORT_IO + r"[msix] 00:05.00 1B36:0010: 65 vectors, table BAR0+0x2000\n"
NIC_ON = r"[msix] virtio-net: MSI-X on, vectors config=64 rx=65 tx=66\n"


def interrupts(n: int) -> str:
    return rf"[msix] virtio-net interrupts: {n}\n"


NET_MODERN = r"[virtio-net] Transport: modern (MMIO)\n"
RX_CAPPED = r"[virtio-net] Queue 0: size=256 (device max 1024)\n"
DHCP_OK = r"[dhcp] Configured!\n"
TX_BURST_OK = r"[net] TX burst: sent=300/300 replies=300\n"
MODERN_OK = NET_MODERN + RX_CAPPED + DHCP_OK + TX_BURST_OK


def _nvme_pattern_fnv() -> int:
    """FNV-1a (32-bit) of the last 200 512-byte sectors (32568-32767) of the
    16 MiB NVMe image the script writes: sector N is ("LBA" + N as u32 LE +
    "!") * 64, as in test_nvme_boot.sh."""
    h = 0x811C9DC5
    for n in range(32568, 32768):
        for b in (b"LBA" + struct.pack("<I", n) + b"!") * 64:
            h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h


NVME_FNV = _nvme_pattern_fnv()
NVME_ON = r"[msix] nvme harland-msix: MSI-X on, vectors admin=67 io=68\n"
NVME_READ = rf"[msix] nvme harland-msix nsid 1: LBA 32568-32767 fnv1a={NVME_FNV}\n"


def nvme_interrupts(n: int, missed: int = 0, waited: int = 3) -> str:
    return (
        rf"[msix] nvme interrupts: {n}, commands waited: {waited}, "
        rf"completions without one: {missed}\n"
    )


# hlts the commands' interrupt waits slept in: only logged, 0 is legal when
# QEMU raises the interrupt before the wait checks
NVME_HALTED = r"[msix] nvme waits halted: 3\n"


def nvme_idle(p: int) -> str:
    """hlts of one watchdog round of the same wait with no command
    outstanding: it slept in hlt rather than spinning (AGAST #4212, #4246)"""
    return rf"[msix] nvme idle wait halted: {p}\n"


NVME_OK = NVME_ON + NVME_READ + nvme_interrupts(5) + NVME_HALTED + nvme_idle(1)

# virtio-blk and virtio-input on MSI-X over the modern transport; blk reads
# and the DHCP window sleep on their vectors
BLK_MODERN = r"[virtio-blk] Device 0 initialized (16 MB, modern, queue 256)\n"
BLK_ON = r"[msix] virtio-blk: MSI-X on, vector 65\n"
INPUT_ON = r"[msix] virtio-input: MSI-X on, vector 64\n"


# The disk's write-back cache negotiated, and the boot's flush request's
# verdict; "" for a disk that did not negotiate it.
BLK_CACHES = r"[virtio-blk] Device 0 caches writes; flushes them on request\n"


def blk_waits(n: int = 17, waited: int = 8, data: str = "same",
              caches: str = BLK_CACHES, flush: str = "ok") -> str:
    return (
        rf"[msix] virtio-blk interrupts: {n}, requests waited: {waited}, "
        rf"halted: 8, data: {data}\n"
        + caches
        + rf"[virtio-blk] flush: {flush}\n"
    )


def net_rx_waits(waits: int = 880, halts: int = 880) -> str:
    """The in-kernel owner's RX-wait count: no boot keeps that owner since
    AGAST #7327, and its halts are no proof that netd parks."""
    return rf"[msix] virtio-net rx waits: {waits}, halted: {halts}\n"


WAITS_OK = BLK_MODERN + BLK_ON + INPUT_ON + blk_waits()

# The old verdict without an IOMMU: the owner stayed in the kernel.
NIC_REFUSED = r"[nic-dma] ring-1 owner refused: the NIC is not isolated on this boot; the owner stays in the kernel\n"

# The translating boot's own lines: interrupt remapping, TE
# with identity contexts, and the NIC's bit 33.
IR_ON = r"      Interrupt remapping: VT-d on, 1 unit(s), table at 0x7E000, 8-bit xAPIC destinations\n"
# the line also counts the requesters held for a private domain.
TE_ON = (
    r"      [vtd] translation on: identity domain for every requester on 1 PCI segment(s), RAM below 0x80000000, "
    r"0 RMRR(s), 1 requester(s) held for a private domain\n"
)
NET_PLATFORM = (
    r"[virtio-net] VIRTIO_F_ACCESS_PLATFORM negotiated: DMA through the IOMMU\n"
)
# The NIC's private domain: held out of identity at TE, its
# own domain before bus master, the fault probe, a frame DMA'd into a
# granted IOVA, and net_ring1_allowed.
NIC_DOMAIN = r"[nic-dma] private domain 2 for 0000:00:04.0 and 0 alias(es), never in the identity map; bus master on\n"
NIC_FAULT_RECORD = (
    r"[nic-dma] fault record: source 0000:00:04.0 IOVA 0x1000006000 reason 6 (read)\n"
)
NIC_FAULT = r"[nic-dma] fault probe: the NIC's DMA to unmapped IOVA 0x1000006000 faulted with its source ID 0000:00:04.0\n"
NIC_ALLOWED = (
    r"[nic-dma] ring-1 owner allowed: translation on, remapping on, compatibility format blocked (read from the unit), "
    r"NIC isolated; the owner is /bin/netd\n"
)
# The cutover: on the translating boot /bin/netd owns
# the NIC, its driver a library inside it (D9). Its rings and pools are
# DrvDmaAlloc runs in the NIC's domain (the kernel logs each), and the frame
# it received lands in one of them (netd's NIC library logs the IOVA in
# decimal: 0x1000007000 + 0x800).
DMA_RUN_RING = r"[nic-dma] DrvDmaAlloc: pid 2, 3 page(s) at IOVA 0x1000004000 in domain 2 phys 0x7F3000, 3 IOMMU entries\n"
DMA_RUN_POOL = r"[nic-dma] DrvDmaAlloc: pid 2, 16 page(s) at IOVA 0x1000007000 in domain 2 phys 0x7F6000, 16 IOMMU entries\n"
# A buffer pool of two whole 2 MiB leaves (mm/dma.ritz dma_alloc_aligned_2m):
# one IOMMU entry per leaf.
DMA_RUN_LEAVES = r"[nic-dma] DrvDmaAlloc: pid 2, 1024 page(s) at IOVA 0x1000200000 in domain 2 phys 0x1000000, 2 IOMMU entries\n"
NIC_DMA = r"[virtio-net] device DMA: 602 bytes received into granted IOVA 68719507456\n"
NIC_DMA_OK = (
    NIC_DOMAIN
    + NIC_FAULT_RECORD
    + NIC_FAULT
    + NIC_ALLOWED
    + DMA_RUN_RING
    + DMA_RUN_POOL
    + DMA_RUN_LEAVES
    + NIC_DMA
)
RING1_PARKED = r"[net-ring1] /bin/netd pid 2 parked: generation 2 published\n"
# netd on a dedicated AP: the kernel pins it to the last AP
# (cpu 3 at -smp 4), aims the NIC's MSI-X there, and netd polls there; in
# the busy-BSP window (\\harland\\netd-busy) the wire's echoes are all
# answered while the BSP spins with interrupts off.
NETD_ON_AP = r"[net-ring1] /bin/netd pid 2 on cpu 3\n"
NETD_AIMED = r"[msix] NIC entries 0-2 aimed at cpu 3 (APIC ID 3) for netd\n"
NETD_POLLS = r"[netd] polling on cpu 3: parks after 75 us idle\n"
BUSY_DONE = (
    r"[net-latency] done owner=netd-busy switches=13 cr3=0 syscalls=13 parks=13\n"
)
NETD_AP_OK = NETD_ON_AP + NETD_AIMED + NETD_POLLS + BUSY_DONE
# The wire's verdict (tools/net_latency_wire.py's JSON line): the stub in
# the tree prints $FAKE_BUSY_JSON, or this.
BUSY_ANSWERED = '{"owner": "netd-busy", "ip": "10.0.2.15", "warmup": 2, "sent": 10, "received": 10, "lost": 0}'
WIRE_STUB = (
    r"""import os, sys
with open(os.environ["STUB_WIRE_LOG"], "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\n")
print(os.environ.get("FAKE_BUSY_JSON", %r))
"""
    % BUSY_ANSWERED
)
DRIVER_UP = r"[virtio-net] up: MAC published, 32 RX buffers posted\n"
# The frame-seat handoff: after the self-test window
# the kernel spawns nothing, tries one DHCPRELEASE, and hands the seat to
# the netd of the "[net-ring1]" line; netd then runs DHCP itself and logs
# its own lease.
SEAT_RELEASE = r"[net] DHCPRELEASE sent for 10.0.2.15\n"
SEAT_NETD = r"[net] seat -> netd pid 2\n"
NETD_CONFIGURED = r"[netd] configured 10.0.2.15\n"
SEAT_OK = SEAT_RELEASE + SEAT_NETD + NETD_CONFIGURED
def crlf(lines: str) -> str:
    """printf-escaped serial lines as the shell session's console sends them."""
    return lines.replace(r"\n", "\r\n")


def nic_reset(pid: int, status: int = 0) -> str:
    return rf"[quiesce] pid {pid} status {status}\n"


# A shell boot's svcd starts a netd of its own (pid 4), which takes the NIC
# from the kernel's (pid 2) once that one's death has reset it.
NIC_TAKEN = r"[device] nic -> pid 4: a new owner, its reset checked\n"
TAKEOVER_OK = nic_reset(2) + NIC_TAKEN + NETD_CONFIGURED
# svcd's netd keeps the CPU the kernel pinned the NIC to: svcd logs its
# home, it polls there as the kernel's netd did, and the busy-BSP window
# opens on it ("netd-busy-taken") once it has a lease.
SVCD_NETD = r"[svcd] started netd pid 4 job 3 from /bin/netd\n"
SVCD_NETD_HOME = r"[svcd] netd pid 4 is homed on cpu 3\n"
TAKEN_BUSY = r"[net-busy] netd pid 4 on cpu 3: the BSP spins with interrupts off\n"
TAKEN_DONE = (
    r"[net-latency] done owner=netd-busy-taken switches=13 cr3=0 syscalls=13 parks=13\n"
)
TAKEN_OK = (
    NETD_ON_AP + NETD_POLLS + SVCD_NETD + SVCD_NETD_HOME + NETD_POLLS + TAKEN_BUSY + TAKEN_DONE
)


def driver_parks(p: int) -> str:
    return rf"[msix] virtio-net driver parks: {p}\n"


# What the in-kernel owner logs, and the ring-1 owner must not beside it
KERNEL_NETDEV = r"[netdev] Registered VirtIO-net device, MAC: 52:54:00:12:34:56\n"
KERNEL_NIC_UP = r"[virtio-net] Initialization complete!\n"
# The whole translating boot: the same storage, NVMe and NIC checks, the
# NIC brought up by the ring-1 driver (modern transport from the kernel
# probe, bit 33 and the capped RX queue from the driver), and its parks in
# place of the in-kernel RX waits.
# The vtd-shell boot's console before rzsh's prompt: the seat
# handoff and netd's lease, which seat_checks and the net session wait for.
# (The fixtures' r"\n" is for the serial stub's printf %b; this one is sent
# as is.)
SHELL_OK = (RING1_PARKED + SEAT_OK + TAKEOVER_OK + TAKEN_OK).replace(r"\n", "\r\n")
# /sys/pci reports the ring NIC's bound driver as netd; indium's
# sys_test prints the device with its vendor ID, which separates the two NIC
# kinds.
SYS_NETD_VIRTIO = r"[sys_test] pci 0000:00:04.0 driver netd vendor 0x1af4\n"
SYS_NETD_E1000E = r"[sys_test] pci 0000:00:04.0 driver netd vendor 0x8086\n"
# /sys/net is served by netd through the kernel's service mount:
# sys_net_test read its counters, pinged the gateway and saw
# rx_packets grow.
SYS_NET_TEST = r"[sys_net_test] PASS: /sys/net rx_packets 3 -> 4\n"

# The pc boot, no IOMMU (RING1_DRIVER.md "Trusted DMA"):
# /bin/netd owns the NIC with trusted DMA. The kernel says so, netd brings
# the NIC up without ACCESS_PLATFORM, every DrvDmaAlloc run is logged at its
# physical address, and the first frame lands in one (decimal: 0x7F6000 +
# 0x800). netd parks, takes the seat and answers the busy-BSP window as on
# the translating boots.
NIC_TRUSTED = (
    r"[nic-dma] ring-1 owner trusted: no DMA translation on this machine; the owner is /bin/netd\n"
)
NET_TRUSTED = r"[virtio-net] DMA trusted: no translation, the rings hold physical addresses\n"
DMA_TRUSTED_RING = r"[nic-dma] DrvDmaAlloc: pid 2, 3 page(s) trusted at phys 0x7F3000\n"
DMA_TRUSTED_POOL = r"[nic-dma] DrvDmaAlloc: pid 2, 16 page(s) trusted at phys 0x7F6000\n"
PC_NIC_DMA = r"[virtio-net] device DMA: 602 bytes received into granted IOVA 8349696\n"
PC_NETD_OK = (
    NIC_TRUSTED
    + DMA_TRUSTED_RING
    + DMA_TRUSTED_POOL
    + RING1_PARKED
    + NET_TRUSTED
    + DRIVER_UP
    + PC_NIC_DMA
    + driver_parks(41)
    + SEAT_OK
    + NETD_AP_OK
)

PASSED = (
    NVME_TABLE
    + MODERN_OK
    + NIC_ON
    + interrupts(8)
    + NVME_OK
    + WAITS_OK
    + PC_NETD_OK
    + SUITE_PASSED
)

VTD_OK = (
    NVME_TABLE.replace(PCI_PORT_IO, "")
    + IR_ON
    + TE_ON
    + NET_MODERN
    + NIC_DMA_OK
    + NIC_ON
    + RING1_PARKED
    + NET_PLATFORM
    + RX_CAPPED
    + DRIVER_UP
    + DHCP_OK
    + TX_BURST_OK
    + interrupts(8)
    + driver_parks(41)
    + NVME_OK
    + BLK_MODERN
    + BLK_ON
    + INPUT_ON
    + blk_waits()
    + SEAT_OK
    + NETD_AP_OK
    + SYS_NETD_VIRTIO
    + SYS_NET_TEST
    + SUITE_PASSED
)


# The e1000e boot: the same machine as vtd with QEMU's 82574L
# in the virtio-net's place. The kernel probes it (no virtio-net probe: one
# NIC a boot), grants BAR0 as one window, and netd's e1000e library brings
# it up; MSI-X, the domain, the fault probe, DHCP, the TX burst, the seat
# are the virtio boot's lines. No first-DMA line: E1000eNic
# keeps no record of its first frame.
E1000E_PROBE = r"[e1000e] Probing 8086:10D3 at 0:4.0 for the ring-1 driver\n"
E1000E_BAR0 = r"[e1000e] BAR0 0x81020000 granted as one window of 128 KiB; the MSI-X table stays the kernel's\n"
E1000E_ON = r"[msix] e1000e: MSI-X on, vector 66 for rx, tx and other (entries 0-2), routed to the BSP\n"
E1000E_UP = r"[e1000e] up: MAC published, 31 RX buffers posted\n"
# The lines an X99 boot log is read by: the DMAR unit the NIC is
# behind, and the link's speed and duplex.
# QEMU's DRHD lists its devices; the X99's adds " (INCLUDE_PCI_ALL)".
E1000E_DMAR = r"[nic-dma] e1000e is behind the DMAR unit at 0xFED90000\n"
E1000E_LINK = r"[e1000e] link up, 1000 Mb/s full duplex\n"
E1000E_DMA_OK = (
    NIC_DOMAIN
    + NIC_FAULT_RECORD
    + NIC_FAULT
    + NIC_ALLOWED
    + DMA_RUN_RING
    + DMA_RUN_POOL
)


def e1000e_interrupts(n: int) -> str:
    return rf"[msix] e1000e interrupts: {n}\n"


def e1000e_parks(p: int) -> str:
    return rf"[msix] e1000e driver parks: {p}\n"


E1000E_OK = (
    NVME_TABLE.replace(PCI_PORT_IO, "")
    + IR_ON
    + TE_ON
    + E1000E_PROBE
    + E1000E_DMA_OK
    + E1000E_DMAR
    + E1000E_ON
    + E1000E_BAR0
    + RING1_PARKED
    + E1000E_UP
    + E1000E_LINK
    + DHCP_OK
    + TX_BURST_OK
    + e1000e_interrupts(9)
    + e1000e_parks(24)
    + NVME_OK
    + BLK_MODERN
    + BLK_ON
    + INPUT_ON
    + blk_waits()
    + SEAT_OK
    + NETD_AP_OK
    + SYS_NETD_E1000E
    + SYS_NET_TEST
    + SUITE_PASSED
)
SHELL_E1000E_OK = (
    RING1_PARKED + E1000E_UP + SEAT_OK + TAKEOVER_OK + TAKEN_OK
).replace(r"\n", "\r\n")

# The e1000e-msi boots: the e1000e boots with nic-msi, on the
# X99's APIC mode. The 82574L's one MSI message in place of its MSI-X
# entries, the LAPIC in xAPIC mode (IR_ON is already 8-bit destinations).
E1000E_MSI_ON = (
    r"[msix] e1000e: MSI on, MSI-X off, vector 66 for rx, tx and link (one message, 64-bit, "
    r"no per-vector masking), routed to the BSP through IRTE 194\n"
)
LAPIC_XAPIC = r"      LAPIC mode: xAPIC\n"
# On MSI the one message follows netd to its AP, through its IRTE.
NETD_MSI_AIMED = r"[msix] NIC MSI aimed at cpu 3 (APIC ID 3) for netd\n"
E1000E_MSI_OK = LAPIC_XAPIC + E1000E_OK.replace(E1000E_ON, E1000E_MSI_ON).replace(
    NETD_AIMED, NETD_MSI_AIMED
)
SHELL_E1000E_MSI_OK = (
    LAPIC_XAPIC + IR_ON + E1000E_MSI_ON + RING1_PARKED + E1000E_UP + SEAT_OK + TAKEOVER_OK
    + TAKEN_OK
).replace(r"\n", "\r\n")


# --------------------------------------------------------------------------
# Wiring: main.yml
# --------------------------------------------------------------------------


def _build_all() -> list[dict]:
    return ci_local.workflow_job_steps("build-all")


def _step_index(steps: list[dict], script: str) -> int:
    hits = [i for i, s in enumerate(steps) if script in str(s.get("run", ""))]
    assert len(hits) == 1, (
        f"want exactly one build-all step running {script}, got {hits}"
    )
    return hits[0]


def test_msix_boot_script_exists():
    assert (REPO / MSIX_SCRIPT).is_file()


def test_msix_boot_runs_after_the_tier1_boot_and_before_the_log_upload():
    steps = _build_all()
    msix = _step_index(steps, MSIX_SCRIPT)
    tier1 = [j for j, s in enumerate(steps) if TIER1_SCRIPT in str(s.get("run", ""))]
    assert tier1 and msix > max(tier1)
    uploads = [
        i for i, s in enumerate(steps) if "upload-artifact" in str(s.get("uses", ""))
    ]
    assert uploads and min(uploads) > msix, "msix.log must be uploaded too"


def test_msix_step_is_a_real_gate_with_a_timeout():
    step = _build_all()[_step_index(_build_all(), MSIX_SCRIPT)]
    assert "continue-on-error" not in step
    assert "|| true" not in step["run"]
    assert step.get("timeout-minutes")
    assert "boot-logs" in step["run"]
    # A self-contained step: ci_local may one day run steps out of order.
    assert "SKIP_BUILD=1" in step["run"], (
        "the step must consume the OS image, not build it"
    )
    [parsed] = [s for s in ci_local.load_steps() if MSIX_SCRIPT in s.run]
    assert not parsed.is_setup


# --------------------------------------------------------------------------
# Verdicts: the script against a stub QEMU
# --------------------------------------------------------------------------


def _make_tree(tmp_path: Path) -> dict:
    """The repo copy, stubs and OVMF one boot runs against, under tmp_path."""
    root = tmp_path / "repo"
    tools = root / "projects" / "harland" / "tools"
    tools.mkdir(parents=True)
    shutil.copy(REPO / MSIX_SCRIPT, tools / "test_msix_boot.sh")
    shutil.copy(REPO / SESSION_SCRIPT, tools / "shell_session.py")
    shutil.copy(REPO / "projects/harland/tools/lines_whole.py", tools / "lines_whole.py")
    (tools / "net_latency_wire.py").write_text(WIRE_STUB)
    (tools / "mkinitramfs.py").write_text(MKINITRAMFS_STUB)
    shutil.copy(REPO / "projects/harland/tools/os_out.sh", tools / "os_out.sh")
    shutil.copy(REPO / "projects/harland/tools/accel.sh", tools / "accel.sh")
    shutil.copy(REPO / "projects/harland/tools/kernel_complaints.sh", tools / "kernel_complaints.sh")
    shutil.copy(REPO / "projects/harland/tools/qemu_epoll.sh", tools / "qemu_epoll.sh")
    (root / "projects/indium/tools").mkdir(parents=True, exist_ok=True)
    shutil.copy(
        REPO / "projects/indium/tools/os_build.py",
        root / "projects/indium/tools/os_build.py",
    )
    shutil.copy(
        REPO / "projects/indium/tools/build_os.sh",
        root / "projects/indium/tools/build_os.sh",
    )
    _plant_image(root)

    # ...and stages the image through indium's planner, which ships every
    # Harland [[bin]] of the workspace: here, indium's init.
    (root / "projects/indium/tools").mkdir(parents=True, exist_ok=True)
    for name in ("elf_strip.py", "indium_build.py", "indium_version.py", "package_pool.py", "src_layer.py",
                 "phase.py"):
        shutil.copy(
            REPO / "projects/indium/tools" / name, root / "projects/indium/tools" / name
        )
    (root / "projects/ritz/tools").mkdir(parents=True, exist_ok=True)
    shutil.copy(REPO / "projects/ritz/tools/job_sizing.py", root / "projects/ritz/tools")
    (root / "rz.toml").write_text('[workspace]\nmembers = ["projects/*"]\n')
    (root / "projects/indium/ritz.toml").write_text(
        '[package]\nname = "indium"\n\n[[bin]]\nname = "init"\ntarget_os = "harland"\n'
    )
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    ovmf = tmp_path / "OVMF_CODE.fd"
    ovmf.write_bytes(b"")
    return {
        "root": root,
        "script": tools / "test_msix_boot.sh",
        "stubs": stubs,
        "ovmf": ovmf,
        "tmp": tmp_path,
    }


@pytest.fixture
def tree(tmp_path):
    return _make_tree(tmp_path)


# The tests that check a full passing run, each against a different part of
# it (stdout, the QEMU argv log, the wire log, the boot volumes' cmdlines),
# share one: a run of all seven boots is ~25 s of QEMU stubs and ~2.5 CPU-s,
# and they ran it six times over with the same inputs. None of them writes
# to the tree. KEEP_WORK only copies the work logs out at exit.
ALL_BOOTS_GROUP = pytest.mark.xdist_group("msix_all_boots")


@pytest.fixture(scope="module")
def all_boots(tmp_path_factory):
    """(tree, result) of one passing run of ALL_BOOTS, logs kept in tmp/logs."""
    tree = _make_tree(tmp_path_factory.mktemp("all_boots"))
    keep = tree["tmp"] / "logs"
    keep.mkdir()
    return tree, _run(tree, PASSED, env_extra={"KEEP_WORK": str(keep)}, boots=ALL_BOOTS)


def _isolated(tmp_path: Path, table) -> list:
    """Case-table rows, each with its own tree directory under tmp_path.

    A row's tree holds its stub log, wire log and work files: one directory a
    row keeps one row's run from reading another's (AGAST #5629).
    """
    return [(row[0], (tmp_path / row[0], *row[1:])) for row in table]


def _stub(stubs: Path, name: str, body: str) -> None:
    p = stubs / name
    p.write_text(body)
    p.chmod(0o755)


def _run(
    tree,
    serial: str = "",
    *,
    qemu=True,
    qemu_img=True,
    full_path=True,
    env_extra=None,
    boots: str = "pc",
) -> subprocess.CompletedProcess:
    """Run the script against the stub QEMU with only `boots` (AGAST #5059).

    Default "pc": most tests assert a check on the primary boot. A test that
    needs another variant names it, or ALL_BOOTS; env_extra can override too.
    """
    stubs = tree["stubs"]
    if qemu:
        _stub(stubs, "qemu-system-x86_64", QEMU_STUB)
        _stub(stubs, "net_guest.py", NET_GUEST)
    if qemu_img:
        _stub(stubs, "qemu-img", QEMU_IMG_STUB)
    if full_path:
        path = f"{stubs}{os.pathsep}{os.environ['PATH']}"
    else:
        os.symlink(shutil.which("dirname"), stubs / "dirname")
        path = str(stubs)
    env = {
        "PATH": path,
        "HOME": str(tree["tmp"]),
        "SKIP_BUILD": "1",
        "ACCEL": "kvm",
        "BOOT_TIMEOUT": "3",
        # A boot with no verdict ends on silence: 2 s of it, not 90.
        "BOOT_STALL": "2",
        "BOOT_CAP": "20",
        "BOOTS": boots,
        "OVMF_CODE": str(tree["ovmf"]),
        "STUB_LOG": str(tree["tmp"] / "stub.log"),
        "STUB_WIRE_LOG": str(tree["tmp"] / "wire.log"),
        "FAKE_SERIAL": serial,
        "FAKE_SERIAL_VTD": VTD_OK,
        "FAKE_SERIAL_E1000E": E1000E_OK,
        "FAKE_SERIAL_E1000E_MSI": E1000E_MSI_OK,
        "FAKE_SHELL_BANNER": SHELL_OK,
        "FAKE_SHELL_BANNER_E1000E": SHELL_E1000E_OK,
        "FAKE_SHELL_BANNER_E1000E_MSI": SHELL_E1000E_MSI_OK,
        # shell_session.py's wait for netd is for a real guest
        "SHELL_NET_SETTLE": "0",
        **(env_extra or {}),
    }
    return subprocess.run(
        ["/bin/bash", str(tree["script"])],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.integration
def test_missing_qemu_is_a_setup_error(tree):
    r = _run(tree, qemu=False, qemu_img=False, full_path=False)
    assert r.returncode == ci_local.EXIT_SETUP, r.stdout + r.stderr
    assert "SETUP ERROR" in r.stderr and "qemu-system-x86_64" in r.stderr


@pytest.mark.integration
def test_missing_qemu_img_is_a_setup_error(tree):
    r = _run(tree, qemu_img=False, full_path=False)
    assert r.returncode == ci_local.EXIT_SETUP, r.stdout + r.stderr
    assert "SETUP ERROR" in r.stderr and "qemu-img" in r.stderr


@pytest.mark.integration
def test_missing_ovmf_is_a_setup_error(tree):
    r = _run(tree, PASSED, env_extra={"OVMF_CODE": str(tree["tmp"] / "nope.fd")})
    assert r.returncode == ci_local.EXIT_SETUP, r.stdout + r.stderr
    assert "SETUP ERROR" in r.stderr and "OVMF" in r.stderr


@pytest.mark.integration
def test_build_missing_a_toolchain_binary_is_a_setup_error(tree):
    shutil.rmtree(tree["root"] / "out")
    _stub(tree["root"], "rz",
          f'#!/usr/bin/env bash\n[ "$2" = --help ] || exit {ci_local.EXIT_SETUP}\n')
    r = _run(tree, PASSED, env_extra={"SKIP_BUILD": "0"})
    assert r.returncode == ci_local.EXIT_SETUP, r.stdout + r.stderr


@pytest.mark.integration
def test_build_failure_is_a_failure(tree):
    shutil.rmtree(tree["root"] / "out")
    _stub(tree["root"], "rz", '#!/usr/bin/env bash\n[ "$2" = --help ] || exit 1\n')
    r = _run(tree, PASSED, env_extra={"SKIP_BUILD": "0"})
    assert r.returncode == 1, r.stdout + r.stderr


@pytest.mark.integration
@ALL_BOOTS_GROUP
def test_all_checks_pass_and_the_serial_log_is_kept(all_boots):
    tree, r = all_boots
    keep = tree["tmp"] / "logs"
    assert r.returncode == 0, r.stdout + r.stderr
    assert "PASS: virtio-net delivered 8 interrupts on its vector" in r.stdout
    assert "interrupts: 8" in (keep / "msix.log").read_text()
    assert "[vtd] translation on" in (keep / "msix-vtd.log").read_text()
    assert (
        "9 bytes from 10.0.2.2: icmp_seq=1" in (keep / "msix-vtd-shell.log").read_text()
    )
    assert "PASS: VT-d DMA translation is on" in r.stdout
    assert "PASS: no translation: the NIC goes to /bin/netd with trusted DMA" in r.stdout


@pytest.mark.integration
def test_a_test_runs_only_the_boot_it_asks_for_by_default(tree):
    """AGAST #5059: the stub ran all seven boots in every one of the file's
    145 tests, and BOOTS grew 3 -> 5 -> 7 in the four trains that added the
    e1000e and e1000e-msi variants (#4893, #4895). Each boot is a QEMU start
    and a 1 s poll (and the shells a shell_session.py run): the suite grew
    ~100 s for checks that only ever read the primary boot. Default: one."""
    r = _run(tree, PASSED)
    assert r.returncode == 0, r.stdout + r.stderr
    boots = (tree["tmp"] / "stub.log").read_text().splitlines()
    assert len(boots) == 1, boots


@pytest.mark.integration
def test_boot_attaches_a_nic_on_user_net_through_the_wire_hub_and_an_nvme(tree):
    """The pc boot's NIC is on the hub with slirp and the busy-BSP wire too
    (AGAST #7327): its netd answers that window."""
    r = _run(tree, PASSED)
    assert r.returncode == 0, r.stdout + r.stderr
    argv = (tree["tmp"] / "stub.log").read_text()
    assert (
        "virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024"
        in argv
    )
    assert "-netdev hubport,id=net0,hubid=0 -netdev user,id=slirp0 " in argv
    assert "-netdev user,id=net0" not in argv
    assert "-device nvme," in argv
    # Modern-only disk and keyboard: their MSI-X goes through common_cfg
    assert "virtio-blk-pci,drive=initramfs,disable-legacy=on" in argv
    assert "-device virtio-keyboard-pci" in argv


@pytest.mark.integration
@pytest.mark.parametrize(
    "drop, want",
    [
        (NET_MODERN, "was not driven over the modern (MMIO) transport"),
        (RX_CAPPED, "RX queue was not capped from 1024 to 256"),
        (DHCP_OK, "DHCP got no lease"),
    ],
    ids=["legacy-transport", "queue-not-capped", "no-dhcp-lease"],
)
def test_modern_nic_check_missing_fails(tree, drop, want):
    r = _run(tree, PASSED.replace(drop, ""))
    assert r.returncode == 1, r.stdout + r.stderr
    assert want in r.stdout


# test_tx_burst_check_fails: (row id, burst, want).
TX_BURST_BREAKS = [
    ("missing", "", "no TX burst result"),
    # Every send past the 256 TX descriptors failed: none reclaimed
    (
        "tx-ring-exhausted",
        r"[net] TX burst: sent=256/300 replies=256\n",
        "sent 256 of 300",
    ),
    # Too small a burst can't cross the ring
    (
        "burst-too-small",
        r"[net] TX burst: sent=200/200 replies=200\n",
        "sent 200 of 200",
    ),
    # All sent, but frames overwritten in a shared TX buffer
    (
        "tx-buffer-reused",
        r"[net] TX burst: sent=300/300 replies=75\n",
        "75 distinct replies",
    ),
]


@pytest.mark.integration
def test_tx_burst_check_fails(tmp_path):
    def check(work, burst, want):
        tree = _make_tree(work)
        r = _run(tree, PASSED.replace(TX_BURST_OK, burst))
        assert r.returncode == 1, r.stdout + r.stderr
        assert want in r.stdout

    assert_rows(check, _isolated(tmp_path, TX_BURST_BREAKS))


@pytest.mark.integration
def test_a_slow_boot_whose_log_keeps_growing_passes(tree):
    # A loaded gate host runs the guest 3x slower: a boot past
    # BOOT_TIMEOUT that never goes quiet for BOOT_STALL is slow, not stuck.
    r = _run(tree, PASSED, env_extra={"FAKE_SLOW": "10:0.5", "BOOT_STALL": "4"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert "PASS: init Tier-1 suite: ALL TESTS PASSED" in r.stdout, r.stdout


@pytest.mark.integration
def test_a_stuck_boot_fails_on_silence_and_says_what_it_was_running(tree):
    stuck = NVME_TABLE + MODERN_OK + r"[test] hello ... PASS (exit=0)\n[test] spin ... "
    r = _run(tree, stuck)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: hung: serial output stopped for 2s (BOOT_STALL)" in r.stdout, r.stdout
    assert "--- running Tier-1 test spin; the last " in r.stdout, r.stdout
    assert "  | [test] spin ... " in r.stdout, r.stdout
    assert "did not report ALL TESTS PASSED" in r.stdout


@pytest.mark.integration
def test_a_stuck_boot_between_tests_names_the_last_one(tree):
    # A result on the [test] line or on a line of its own ends the test.
    for done in (r"[test] hello ... PASS (exit=0)\n",
                 r"[test] hello ... \n[hello] PASS: x\nFAIL (expected 0, got 1)\n"):
        r = _run(tree, NVME_TABLE + done)
        assert "--- between Tier-1 tests, after hello; " in r.stdout, r.stdout


@pytest.mark.integration
def test_a_stuck_boot_before_tier1_says_so(tree):
    r = _run(tree, NVME_TABLE)
    assert "--- no Tier-1 test had started; the last " in r.stdout, r.stdout


@pytest.mark.integration
def test_a_boot_that_never_stops_printing_hits_the_cap(tree):
    r = _run(tree, NVME_TABLE, env_extra={"FAKE_CHATTER": "1", "BOOT_CAP": "4"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: no verdict within 4s (BOOT_CAP), serial output still growing" in r.stdout, r.stdout
    assert "  | [chatter]" in r.stdout, r.stdout
    assert "BOOT_STALL" not in r.stdout, r.stdout


@pytest.mark.integration
def test_zero_interrupts_fails(tree):
    """The NIC in MSI-X mode but nothing delivered: the mutation that drops
    msix_dispatch from irq_handler, or leaves the table entries masked."""
    r = _run(tree, NVME_TABLE + MODERN_OK + NIC_ON + interrupts(0) + SUITE_PASSED)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "counter is 0, want > 0" in r.stdout


@pytest.mark.integration
def test_missing_counter_fails(tree):
    r = _run(tree, NVME_TABLE + MODERN_OK + NIC_ON + SUITE_PASSED)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "counter is missing" in r.stdout


@pytest.mark.integration
def test_nic_not_in_msix_mode_fails(tree):
    r = _run(tree, NVME_TABLE + MODERN_OK + interrupts(3) + SUITE_PASSED)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "did not come up in MSI-X mode" in r.stdout


@pytest.mark.integration
def test_no_nvme_msix_table_fails(tree):
    r = _run(tree, MODERN_OK + NIC_ON + interrupts(3) + SUITE_PASSED)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "NVMe controller" in r.stdout


@pytest.mark.integration
def test_exception_fails_even_if_everything_else_passed(tree):
    r = _run(tree, r"EXCEPTION: #GP\nRIP=0x1\nCR2=0\n" + PASSED)
    assert r.returncode == 1, r.stdout + r.stderr


@pytest.mark.integration
@ALL_BOOTS_GROUP
def test_boots_pc_then_q35_with_the_nic_behind_intel_iommu(all_boots):
    """AGAST #4723: the second boot is the translating one: q35 with the
    split irqchip, intel-iommu with interrupt remapping, the NIC created
    with iommu_platform=on. The first stays pc with no IOMMU."""
    tree, r = all_boots
    assert r.returncode == 0, r.stdout + r.stderr
    pc, vtd, _shell, _e1k, _e1k_shell, _msi, _msi_shell = (
        (tree["tmp"] / "stub.log").read_text().splitlines()
    )
    assert "-machine pc " in pc and "iommu" not in pc
    assert "-machine q35,kernel-irqchip=split " in vtd
    assert "-device intel-iommu,intremap=on,eim=on " in vtd
    # before the PCI devices it translates
    assert vtd.index("intel-iommu") < vtd.index("virtio-blk-pci")
    assert (
        "virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on"
        in vtd
    )
    # the same devices on both
    for dev in (
        "virtio-blk-pci,drive=initramfs,disable-legacy=on",
        "-device virtio-keyboard-pci",
        "-device nvme,serial=harland-msix",
    ):
        assert dev in pc and dev in vtd, dev
    assert "-netdev user,id=slirp0" in pc


@pytest.mark.integration
@ALL_BOOTS_GROUP
def test_every_tier1_boot_puts_the_nic_on_a_hub_with_the_wire(all_boots):
    """AGAST #4877: the vtd, e1000e and e1000e-msi (#4895) boots' NIC sits
    on a QEMU hub with slirp and a dgram netdev, the busy-BSP window's wire,
    which is told the same two ports and waits for the netd-busy ready line.
    Since #7327 the pc boot's netd answers that window too. The shell boots'
    NIC is on the hub as well, slirp keeping their hostfwd, and their wire
    waits for the netd-busy-taken window on svcd's netd."""
    tree, r = all_boots
    assert r.returncode == 0, r.stdout + r.stderr
    pc, vtd, shell, e1k, e1k_shell, msi, msi_shell = (
        (tree["tmp"] / "stub.log").read_text().splitlines()
    )
    wires = (tree["tmp"] / "wire.log").read_text().splitlines()
    assert len(wires) == 7
    boots = (pc, vtd, shell, e1k, e1k_shell, msi, msi_shell)
    shells = (shell, e1k_shell, msi_shell)
    for boot, wire in zip(boots, wires):
        assert "-netdev hubport,id=net0,hubid=0 " in boot
        assert "-netdev user,id=slirp0" in boot
        assert "-netdev hubport,id=hp1,hubid=0,netdev=slirp0 " in boot
        m = re.search(
            r"dgram,id=wire0,local.type=inet,local.host=127.0.0.1,local.port=(\d+),"
            r"remote.type=inet,remote.host=127.0.0.1,remote.port=(\d+)",
            boot,
        )
        assert m, boot
        assert f"--listen {m.group(2)} --qemu {m.group(1)} " in wire
        owner = "netd-busy-taken" if boot in shells else "netd-busy"
        assert f"--owner {owner} " in wire, wire
    for boot in shells:
        assert re.search(r"-netdev user,id=slirp0,hostfwd=udp:127\.0\.0\.1:\d+-:\d+ ", boot), boot


# test_netd_on_its_ap_check_fails: (row id, serial, wire, want).
NETD_ON_AP_BREAKS = [
    (
        "netd-on-the-bsp",
        VTD_OK.replace(NETD_ON_AP, r"[net-ring1] /bin/netd pid 2 on cpu 0\n"),
        None,
        "netd was not pinned to an AP",
    ),
    (
        "msix-not-aimed",
        VTD_OK.replace(NETD_AIMED, ""),
        None,
        "the NIC's MSI-X was not aimed at netd's cpu 3",
    ),
    (
        "netd-spins-by-default",
        VTD_OK.replace(
            NETD_POLLS, r"[netd] polling on cpu 3: never parks (netd-spin)\n"
        ),
        None,
        "netd did not report polling on cpu 3",
    ),
    (
        "no-busy-window",
        VTD_OK.replace(BUSY_DONE, ""),
        None,
        "the busy-BSP window did not open and close",
    ),
    (
        "echoes-lost-while-the-bsp-is-busy",
        VTD_OK,
        BUSY_ANSWERED.replace('"received": 10, "lost": 0', '"received": 0, "lost": 10'),
        "netd did not answer every echo while the BSP was busy",
    ),
    (
        "no-ready-line",
        VTD_OK,
        '{"owner": "netd-busy", "error": "no ready line"}',
        "netd did not answer every echo while the BSP was busy",
    ),
]


@pytest.mark.integration
def test_netd_on_its_ap_check_fails(tmp_path):
    """AGAST #4877: each part of netd on a dedicated AP is its own verdict."""

    def check(work, serial, wire, want):
        tree = _make_tree(work)
        extra = {"FAKE_SERIAL_VTD": serial}
        if wire is not None:
            extra["FAKE_BUSY_JSON"] = wire
        r = _run(tree, PASSED, env_extra=extra, boots="vtd")
        assert r.returncode == 1, r.stdout + r.stderr
        assert want in r.stdout

    assert_rows(check, _isolated(tmp_path, NETD_ON_AP_BREAKS))


# test_translating_boot_check_missing_fails: (row id, drop, want).
TRANSLATING_BOOT_DROPS = [
    ("no-interrupt-remapping", IR_ON, "VT-d interrupt remapping did not come on"),
    ("no-translation", TE_ON, 'no "[vtd] translation on"'),
    ("nic-without-bit-33", NET_PLATFORM, "did not negotiate VIRTIO_F_ACCESS_PLATFORM"),
]


@pytest.mark.integration
def test_translating_boot_check_missing_fails(tmp_path):
    def check(work, drop, want):
        tree = _make_tree(work)
        r = _run(
            tree,
            PASSED,
            env_extra={"FAKE_SERIAL_VTD": VTD_OK.replace(drop, "")},
            boots="vtd",
        )
        assert r.returncode == 1, r.stdout + r.stderr
        assert want in r.stdout

    assert_rows(check, _isolated(tmp_path, TRANSLATING_BOOT_DROPS))


@pytest.mark.integration
def test_translating_boot_keeps_every_device_check(tree):
    """A check that fails only on the translating boot fails the script: the
    storage, NVMe and NIC assertions run on both boots."""
    r = _run(
        tree,
        PASSED.replace(blk_waits(), ""),
        env_extra={"FAKE_SERIAL_VTD": VTD_OK.replace(blk_waits(), "")},
        boots="pc vtd",
    )
    assert r.returncode == 1
    # both boots report it, each under its own header
    assert r.stdout.count("no virtio-blk MSI-X read check logged") == 2
    assert (
        "===== msix boot (pc) =====" in r.stdout
        and "===== msix boot (vtd) =====" in r.stdout
    )


# test_translating_boot_keeps_every_nic_check: (row id, drop).
TRANSLATING_NIC_DROPS = [
    ("no-dhcp", DHCP_OK),
    ("no-burst", TX_BURST_OK),
    ("no-msix", NIC_ON),
    ("no-interrupts", interrupts(8)),
    ("legacy", NET_MODERN),
    ("queue-not-capped", RX_CAPPED),
]


@pytest.mark.integration
def test_translating_boot_keeps_every_nic_check(tmp_path):
    """AGAST #4735: the NIC checks hold through the ring-1 driver: a lease,
    the burst, MSI-X on with interrupts delivered, modern, RX capped."""

    def check(work, drop):
        tree = _make_tree(work)
        r = _run(
            tree,
            PASSED,
            env_extra={"FAKE_SERIAL_VTD": VTD_OK.replace(drop, "")},
            boots="vtd",
        )
        assert r.returncode == 1, r.stdout + r.stderr
        assert "===== msix boot (vtd) =====" in r.stdout.split("FAIL:")[0]

    assert_rows(check, _isolated(tmp_path, TRANSLATING_NIC_DROPS))


@pytest.mark.integration
def test_translation_claimed_on_pc_fails(tree):
    r = _run(tree, PASSED + TE_ON)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "on the pc machine, which has no IOMMU" in r.stdout


@pytest.mark.integration
def test_pci_left_port_io_without_an_mcfg_fails(tree):
    r = _run(tree, PASSED.replace(PCI_PORT_IO, ""))
    assert r.returncode == 1, r.stdout + r.stderr
    assert (
        'FAIL: no "[pci] no MCFG: segment 0 only, port I/O" on the pc machine'
        in r.stdout
    )


@pytest.mark.integration
def test_no_verdict_before_the_timeout_fails(tree):
    r = _run(tree, NVME_TABLE + NIC_ON + interrupts(8))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "did not report ALL TESTS PASSED" in r.stdout


# --------------------------------------------------------------------------
# NVMe in MSI-X mode
# --------------------------------------------------------------------------


@pytest.mark.integration
def test_nvme_interrupts_pass(tree):
    r = _run(tree, PASSED)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "PASS: NVMe is in MSI-X mode" in r.stdout
    assert (
        "PASS: NVMe delivered 5 MSI-X interrupts, 3 commands waited for theirs, none missed"
        in r.stdout
    )
    assert (
        "PASS: NVMe idle interrupt wait slept: halted 1 times in one watchdog round"
        in r.stdout
    )
    # The script computed the pattern's fingerprint itself and it matched
    assert (
        f"PASS: NVMe read LBAs 32568-32767 under MSI-X (fnv1a={NVME_FNV})" in r.stdout
    )


@pytest.mark.integration
def test_nvme_commands_that_never_halted_still_pass(tree):
    """Every command's interrupt beat its wait's first check (H = 0): legal,
    the idle wait still proves the wait sleeps (AGAST #4246)"""
    serial = PASSED.replace(NVME_HALTED, r"[msix] nvme waits halted: 0\n")
    assert serial != PASSED
    r = _run(tree, serial)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "PASS: NVMe idle interrupt wait slept" in r.stdout


# test_nvme_msix_check_fails: (row id, nvme, want).
NVME_MSIX_BREAKS = [
    # Still polled: no table programmed
    ("polled", NVME_READ + nvme_interrupts(5), "NVMe did not come up in MSI-X mode"),
    # Entries programmed but nothing delivered (masked, or no IEN on the CQ)
    (
        "zero-interrupts",
        NVME_ON + NVME_READ + nvme_interrupts(0),
        "NVMe MSI-X interrupt counter is 0, want > 0",
    ),
    ("no-counter", NVME_ON + NVME_READ, "NVMe MSI-X interrupt counter is missing"),
    # Some completions only seen by polling: e.g. the I/O CQ without IEN
    (
        "completions-without-interrupt",
        NVME_ON + NVME_READ + nvme_interrupts(2, 3),
        "3 NVMe completions arrived without an interrupt",
    ),
    # Interrupts delivered but the driver never waited for one: still polled
    (
        "never-waited",
        NVME_ON + NVME_READ + nvme_interrupts(5, 0, 0),
        "no NVMe command waited for its MSI-X interrupt",
    ),
    # The idle wait was not run or logged
    (
        "no-idle-wait",
        NVME_ON + NVME_READ + nvme_interrupts(5) + NVME_HALTED,
        "no NVMe idle interrupt wait logged",
    ),
    # The idle wait spun on the counter instead of sleeping in hlt...
    (
        "idle-never-halted",
        NVME_ON + NVME_READ + nvme_interrupts(5) + nvme_idle(0),
        "NVMe idle interrupt wait never halted",
    ),
    # ...or spun while still counting its rounds as hlts
    (
        "idle-spun-counting",
        NVME_ON + NVME_READ + nvme_interrupts(5) + nvme_idle(550028),
        "NVMe idle interrupt wait halted 550028 times (> 64)",
    ),
    # The read under MSI-X failed or returned the wrong data
    ("no-read", NVME_ON + nvme_interrupts(5), "no NVMe read under MSI-X"),
    (
        "read-failed",
        NVME_ON
        + r"[msix] nvme harland-msix nsid 1: LBA 32568-32767 read failed\n"
        + nvme_interrupts(5),
        "no NVMe read under MSI-X",
    ),
    (
        "wrong-data",
        NVME_ON
        + r"[msix] nvme harland-msix nsid 1: LBA 32568-32767 fnv1a=12345\n"
        + nvme_interrupts(5),
        f"want fnv1a={NVME_FNV}",
    ),
]


@pytest.mark.integration
def test_nvme_msix_check_fails(tmp_path):
    def check(work, nvme, want):
        tree = _make_tree(work)
        serial = NVME_TABLE + MODERN_OK + NIC_ON + interrupts(8) + nvme + SUITE_PASSED
        r = _run(tree, serial)
        assert r.returncode == 1, r.stdout + r.stderr
        assert want in r.stdout, r.stdout

    assert_rows(check, _isolated(tmp_path, NVME_MSIX_BREAKS))


# --------------------------------------------------------------------------
# virtio-blk / virtio-input on MSI-X, waits that sleep
# --------------------------------------------------------------------------


@pytest.mark.integration
def test_virtio_waits_pass(tree):
    r = _run(tree, PASSED)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (
        "PASS: virtio-blk delivered 17 MSI-X interrupts, 8 requests waited for theirs"
        in r.stdout
    )
    assert "PASS: virtio-input is in MSI-X mode" in r.stdout
    # No boot keeps the in-kernel NIC owner: netd's parks
    # (ring1_checks) replace its RX-wait count on pc too.
    assert "RX waited on its vector" not in r.stdout
    assert "PASS: netd parked 41 times in DrvIrqWait" in r.stdout


# test_virtio_wait_check_fails: (row id, waits, want).
VIRTIO_WAIT_BREAKS = [
    (
        "blk-legacy",
        BLK_ON + INPUT_ON + blk_waits(),
        "virtio-blk was not driven over the modern (MMIO) transport",
    ),
    (
        "blk-polled",
        BLK_MODERN + INPUT_ON + blk_waits(),
        "virtio-blk did not come up in MSI-X mode",
    ),
    # Requests polled although the vector fired
    (
        "blk-never-waited",
        BLK_MODERN + BLK_ON + INPUT_ON + blk_waits(waited=0),
        "no virtio-blk request waited",
    ),
    (
        "blk-wrong-data",
        BLK_MODERN + BLK_ON + INPUT_ON + blk_waits(data="DIFFERENT"),
        "returned data: DIFFERENT",
    ),
    (
        "input-polled",
        BLK_MODERN + BLK_ON + blk_waits(),
        "virtio-input did not come up in MSI-X mode",
    ),
    # The flush feature refused, or its request failing
    (
        "blk-no-flush",
        BLK_MODERN + BLK_ON + INPUT_ON + blk_waits(caches=""),
        "virtio-blk did not negotiate VIRTIO_BLK_F_FLUSH",
    ),
    (
        "blk-flush-failed",
        BLK_MODERN + BLK_ON + INPUT_ON + blk_waits(flush="FAILED"),
        "flush request did not complete ok",
    ),
]


@pytest.mark.integration
def test_virtio_wait_check_fails(tmp_path):
    def check(work, waits, want):
        tree = _make_tree(work)
        serial = PASSED.replace(WAITS_OK, waits)
        r = _run(tree, serial)
        assert r.returncode == 1, r.stdout + r.stderr
        assert want in r.stdout, r.stdout

    assert_rows(check, _isolated(tmp_path, VIRTIO_WAIT_BREAKS))


# Each claim of the NIC's private domain, broken one at a time on the
# translating boot: (row id, the vtd serial, the verdict it must print).
NIC_DOMAIN_BREAKS = [
    (
        "no-domain",
        VTD_OK.replace(NIC_DOMAIN, ""),
        "the NIC got no private DMA domain before its bus master",
    ),
    (
        "not-held",
        VTD_OK.replace(
            TE_ON, TE_ON.replace("1 requester(s) held", "0 requester(s) held")
        ),
        "was not held out of the identity domain",
    ),
    (
        "no-fault",
        VTD_OK.replace(NIC_FAULT, ""),
        "no fault record with the NIC's source ID (0000:00:04.0)",
    ),
    (
        "fault-from-another-source",
        VTD_OK.replace(
            NIC_FAULT, NIC_FAULT.replace("ID 0000:00:04.0", "ID 0000:00:05.0")
        ),
        "no fault record with the NIC's source ID (0000:00:04.0)",
    ),
    (
        "no-unit-record",
        VTD_OK.replace(NIC_FAULT_RECORD, ""),
        "was not logged from the unit",
    ),
    ("no-device-dma", VTD_OK.replace(NIC_DMA, ""), "no device DMA into a granted page"),
    (
        "dma-in-another-domain",
        VTD_OK.replace(
            DMA_RUN_POOL, DMA_RUN_POOL.replace("in domain 2", "in domain 1")
        ),
        "not its private domain 2",
    ),
    (
        "dma-at-a-ram-address",
        VTD_OK.replace(NIC_DMA, NIC_DMA.replace("IOVA 68719507456", "IOVA 29048832")),
        "below the private IOVA base",
    ),
    (
        "dma-outside-the-runs",
        VTD_OK.replace(DMA_RUN_POOL, ""),
        "is in no run DrvDmaAlloc granted the driver",
    ),
    (
        "pool-in-4k-entries",
        VTD_OK.replace(
            DMA_RUN_LEAVES,
            DMA_RUN_LEAVES.replace("2 IOMMU entries", "1024 IOMMU entries"),
        ),
        "is not one IOMMU entry per 2 MiB leaf: 1024 page(s) in 1024 IOMMU entries",
    ),
    (
        "no-whole-leaf-run",
        VTD_OK.replace(DMA_RUN_LEAVES, ""),
        "no DrvDmaAlloc run of whole 2 MiB leaves",
    ),
    (
        "ring1-not-allowed",
        VTD_OK.replace(NIC_ALLOWED, ""),
        "net_ring1_allowed is false on the translating boot",
    ),
    # the pre-cutover verdict: the owner stayed in the kernel
    (
        "owner-in-the-kernel",
        VTD_OK.replace(
            NIC_ALLOWED,
            NIC_ALLOWED.replace(
                "the owner is /bin/netd", "the owner stays in the kernel"
            ),
        ),
        "net_ring1_allowed is false on the translating boot",
    ),
]


@pytest.mark.integration
def test_nic_private_domain_check_fails(tree):
    """AGAST #4724: each claim of the NIC's private domain is checked on the
    translating boot. One test over a table: a failure names its row."""
    wrong = []
    for row, vtd, want in NIC_DOMAIN_BREAKS:
        r = _run(tree, PASSED, env_extra={"FAKE_SERIAL_VTD": vtd}, boots="vtd")
        if r.returncode != 1 or want not in r.stdout:
            wrong.append(f"{row}: rc={r.returncode}, wanted {want!r}")
    assert not wrong, "\n".join(wrong)


@pytest.mark.integration
def test_nic_private_domain_passes_on_the_translating_boot(tree):
    r = _run(tree, PASSED, boots="pc vtd")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (
        "PASS: the NIC DMA'd a frame into granted IOVA 0x1000007800 (domain 2, the driver's DrvDmaAlloc run "
        "at 0x1000007000)"
    ) in r.stdout
    assert (
        "PASS: 1 DrvDmaAlloc run(s) of whole 2 MiB leaves: 1024 pages in 2 IOMMU entries"
        in r.stdout
    )
    # pc has no domain: its NIC is netd's with trusted DMA
    pc = r.stdout.split("===== msix boot (vtd) =====")[0]
    assert "private DMA domain" not in pc and "granted IOVA" not in pc
    assert (
        "PASS: the NIC DMA'd a frame to physical 0x7F6800, inside netd's trusted run at 0x7F6000"
        in pc
    )


# --------------------------------------------------------------------------
# Trusted DMA: netd owns the NIC on the pc boot, which has no IOMMU
# (RING1_DRIVER.md "Trusted DMA")
# --------------------------------------------------------------------------


@pytest.mark.integration
def test_netd_owns_the_nic_with_trusted_dma_on_pc(tree):
    r = _run(tree, PASSED)
    assert r.returncode == 0, r.stdout + r.stderr
    for want in (
        "PASS: no translation: the NIC goes to /bin/netd with trusted DMA",
        "PASS: netd brought the NIC up trusted, without ACCESS_PLATFORM",
        "PASS: the NIC DMA'd a frame to physical 0x7F6800, inside netd's trusted run at 0x7F6000",
        "PASS: the kernel spawned /bin/netd (pid 2) and it parked with generation 2 published",
        "PASS: virtio_net_init did not run: netd is the NIC's only owner",
        "PASS: netd parked 41 times in DrvIrqWait",
        "PASS: the seat went to the netd the kernel spawned at boot (pid 2): no second spawn",
        "PASS: netd configured 10.0.2.15 itself, after the handoff",
        "PASS: netd on cpu 3 answered 10/10 echoes while the BSP spun with interrupts off",
    ):
        assert want in r.stdout, want


# test_trusted_boot_check_fails: (row id, pc serial, wire, want). Each claim
# of the pc boot's trusted owner, broken one at a time.
TRUSTED_BOOT_BREAKS = [
    (
        "no-trusted-owner",
        PASSED.replace(NIC_TRUSTED, ""),
        None,
        'no "[nic-dma] ring-1 owner trusted" on the machine without an IOMMU',
    ),
    # the old verdict: the owner stayed in the kernel
    (
        "owner-refused",
        PASSED.replace(NIC_TRUSTED, NIC_REFUSED),
        None,
        'no "[nic-dma] ring-1 owner trusted" on the machine without an IOMMU',
    ),
    (
        "not-up-trusted",
        PASSED.replace(NET_TRUSTED, ""),
        None,
        "netd did not bring the NIC up trusted",
    ),
    # ACCESS_PLATFORM with nothing to translate: the device would fail DMA
    (
        "access-platform-instead",
        PASSED.replace(NET_TRUSTED, NET_PLATFORM),
        None,
        "netd did not bring the NIC up trusted",
    ),
    (
        "no-device-dma",
        PASSED.replace(PC_NIC_DMA, ""),
        None,
        "no device DMA into a trusted run",
    ),
    (
        "dma-outside-the-trusted-runs",
        PASSED.replace(DMA_TRUSTED_POOL, ""),
        None,
        "FAIL: the NIC's DMA at 0x7F6800 is in no trusted run DrvDmaAlloc gave netd",
    ),
    # a run at the same address but not trusted: an IOVA is no physical one
    (
        "run-not-trusted",
        PASSED.replace(
            DMA_TRUSTED_POOL,
            r"[nic-dma] DrvDmaAlloc: pid 2, 16 page(s) at IOVA 0x7F6000 in domain 2\n",
        ),
        None,
        "is in no trusted run DrvDmaAlloc gave netd",
    ),
    (
        "domain-on-pc",
        PASSED + NIC_DOMAIN,
        None,
        "a private NIC DMA domain on the pc machine",
    ),
    (
        "netd-not-parked",
        PASSED.replace(RING1_PARKED, ""),
        None,
        "/bin/netd was not spawned, or did not park",
    ),
    # one owner a boot: the in-kernel driver beside netd
    (
        "kernel-driver-too",
        PASSED.replace(DRIVER_UP, DRIVER_UP + KERNEL_NETDEV + KERNEL_NIC_UP),
        None,
        "ran beside netd",
    ),
    (
        "never-parked",
        PASSED.replace(driver_parks(41), driver_parks(0)),
        None,
        "never parked in DrvIrqWait",
    ),
    # the in-kernel owner's halts are no proof netd parks
    (
        "halts-instead-of-parks",
        PASSED.replace(driver_parks(41), net_rx_waits()),
        None,
        "no NIC owner park count logged",
    ),
    (
        "no-seat-handoff",
        PASSED.replace(SEAT_NETD, ""),
        None,
        "the kernel did not hand the frame seat to /bin/netd",
    ),
    (
        "no-netd-lease",
        PASSED.replace(NETD_CONFIGURED, ""),
        None,
        "netd logged no lease of its own",
    ),
    (
        "netd-on-the-bsp",
        PASSED.replace(NETD_ON_AP, r"[net-ring1] /bin/netd pid 2 on cpu 0\n"),
        None,
        "netd was not pinned to an AP",
    ),
    (
        "echoes-lost-while-the-bsp-is-busy",
        PASSED,
        BUSY_ANSWERED.replace('"received": 10, "lost": 0', '"received": 0, "lost": 10'),
        "netd did not answer every echo while the BSP was busy",
    ),
]


@pytest.mark.integration
def test_trusted_boot_check_fails(tmp_path):
    """AGAST #7327: the pc boot requires netd with trusted DMA, and each part
    of it is its own verdict."""

    def check(work, pc, wire, want):
        assert pc != PASSED or wire is not None, "the row breaks nothing"
        tree = _make_tree(work)
        extra = {} if wire is None else {"FAKE_BUSY_JSON": wire}
        r = _run(tree, pc, env_extra=extra)
        assert r.returncode == 1, r.stdout + r.stderr
        assert want in r.stdout, r.stdout

    assert_rows(check, _isolated(tmp_path, TRUSTED_BOOT_BREAKS))


# --------------------------------------------------------------------------
# The cutover: netd owns the NIC on the translating boot, its driver a
# library inside it (RING1_DRIVER.md sections 8-9, D9)
# --------------------------------------------------------------------------


@pytest.mark.integration
def test_ring1_owner_passes_on_the_trusted_and_the_translating_boot(tree):
    """Since AGAST #7327 netd owns the NIC on pc too: the same ring-1 owner
    verdicts on both boots, and no in-kernel RX-wait check on either."""
    r = _run(tree, PASSED, boots="pc vtd")
    assert r.returncode == 0, r.stdout + r.stderr
    pc, vtd = r.stdout.split("===== msix boot (vtd) =====")
    for boot in (pc, vtd):
        assert (
            "PASS: the kernel spawned /bin/netd (pid 2) and it parked with generation 2 published"
            in boot
        )
        assert "PASS: no /bin/virtio-net: the driver is netd's library" in boot
        assert "PASS: netd's virtio-net library brought the NIC up" in boot
        assert "PASS: virtio_net_init did not run: netd is the NIC's only owner" in boot
        assert "PASS: netd parked 41 times in DrvIrqWait" in boot
        assert "RX waited on its vector" not in boot


# test_ring1_owner_check_fails: (row id, vtd, want).
RING1_OWNER_BREAKS = [
    (
        "not-spawned",
        VTD_OK.replace(RING1_PARKED, ""),
        "/bin/netd was not spawned, or did not park",
    ),
    (
        "unpublished",
        VTD_OK.replace(
            RING1_PARKED, RING1_PARKED.replace("generation 2", "generation 0")
        ),
        "/bin/netd was not spawned, or did not park",
    ),
    # D9: the driver binary is gone
    (
        "driver-binary",
        VTD_OK.replace(
            RING1_PARKED, RING1_PARKED.replace("/bin/netd", "/bin/virtio-net")
        ),
        "the log names /bin/virtio-net",
    ),
    (
        "no-driver-banner",
        VTD_OK.replace(DRIVER_UP, ""),
        'no "[virtio-net] up: MAC published"',
    ),
    # both owners on one boot
    (
        "netdev-banner-too",
        VTD_OK.replace(DRIVER_UP, DRIVER_UP + KERNEL_NETDEV),
        "ran beside netd",
    ),
    (
        "kernel-banner-too",
        VTD_OK.replace(DRIVER_UP, DRIVER_UP + KERNEL_NIC_UP),
        "ran beside netd",
    ),
    # the park counter replaces halted > 0
    (
        "no-park-count",
        VTD_OK.replace(driver_parks(41), ""),
        "no NIC owner park count logged",
    ),
    (
        "never-parked",
        VTD_OK.replace(driver_parks(41), driver_parks(0)),
        "never parked in DrvIrqWait",
    ),
    (
        "halts-instead-of-parks",
        VTD_OK.replace(driver_parks(41), net_rx_waits()),
        "no NIC owner park count logged",
    ),
]


@pytest.mark.integration
def test_ring1_owner_check_fails(tmp_path):
    def check(work, vtd, want):
        tree = _make_tree(work)
        r = _run(tree, PASSED, env_extra={"FAKE_SERIAL_VTD": vtd}, boots="vtd")
        assert r.returncode == 1, r.stdout + r.stderr
        assert want in r.stdout

    assert_rows(check, _isolated(tmp_path, RING1_OWNER_BREAKS))


@pytest.mark.integration
def test_ring1_checks_hold_on_the_pc_boot_too(tree):
    """AGAST #7327: the pc run no longer keeps the in-kernel owner. Its
    banners fail there as on vtd, under the pc header, and vtd still
    passes."""
    r = _run(tree, PASSED + KERNEL_NETDEV + KERNEL_NIC_UP, boots="pc vtd")
    assert r.returncode == 1, r.stdout + r.stderr
    pc, vtd = r.stdout.split("===== msix boot (vtd) =====")
    assert "FAIL: the in-kernel virtio-net driver ran beside netd: one owner per boot" in pc
    assert "FAIL" not in vtd


@pytest.mark.integration
def test_seat_handoff_passes_on_the_translating_boot(tree):
    r = _run(tree, PASSED, boots="vtd")
    assert r.returncode == 0, r.stdout + r.stderr
    vtd = r.stdout.split("===== msix boot (vtd) =====")[1]
    assert "PASS: the kernel handed the frame seat to /bin/netd (pid 2)" in vtd
    assert (
        "PASS: the seat went to the netd the kernel spawned at boot (pid 2): no second spawn"
        in vtd
    )
    assert "PASS: netd configured 10.0.2.15 itself, after the handoff" in vtd


# test_seat_handoff_check_fails: (row id, vtd, want).
SEAT_HANDOFF_BREAKS = [
    (
        "no-handoff",
        VTD_OK.replace(SEAT_NETD, ""),
        "the kernel did not hand the frame seat to /bin/netd",
    ),
    # D9: the handoff spawns nothing, so the seat goes to step 2's netd
    (
        "second-spawn",
        VTD_OK.replace(SEAT_NETD, SEAT_NETD.replace("pid 2", "pid 3")),
        "the seat went to pid 3, not the netd spawned at boot (pid 2)",
    ),
    (
        "no-netd-lease",
        VTD_OK.replace(NETD_CONFIGURED, ""),
        "netd logged no lease of its own",
    ),
    # netd's lease must come after the seat moved: before it, the kernel
    # still owned TX
    (
        "lease-before-handoff",
        VTD_OK.replace(SEAT_OK, NETD_CONFIGURED + SEAT_RELEASE + SEAT_NETD),
        "netd logged no lease of its own",
    ),
]


@pytest.mark.integration
def test_seat_handoff_check_fails(tmp_path):
    def check(work, vtd, want):
        tree = _make_tree(work)
        r = _run(tree, PASSED, env_extra={"FAKE_SERIAL_VTD": vtd}, boots="vtd")
        assert r.returncode == 1, r.stdout + r.stderr
        assert want in r.stdout

    assert_rows(check, _isolated(tmp_path, SEAT_HANDOFF_BREAKS))


@pytest.mark.integration
def test_the_release_is_best_effort(tree):
    """DHCPRELEASE is one try (RING2_NET.md "Frame seat"): a release that
    could not be sent still hands the seat over and passes."""
    vtd = VTD_OK.replace(
        SEAT_RELEASE, r"[net] DHCPRELEASE not sent: the TX ring is full\n"
    )
    r = _run(tree, PASSED, env_extra={"FAKE_SERIAL_VTD": vtd}, boots="vtd")
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.integration
def test_an_untranslated_boot_hands_the_seat_to_the_netd_it_spawned(tree):
    """AGAST #7327: pc spawns netd and hands it the seat; a seat that went
    to another pid is a second spawn there too."""
    r = _run(tree, PASSED.replace(SEAT_NETD, SEAT_NETD.replace("pid 2", "pid 3")))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: the seat went to pid 3, not the netd spawned at boot (pid 2)" in r.stdout


@pytest.mark.unit
def test_the_boot_images_carry_the_driver():
    """/bin/netd, the NIC's owner and its driver (D9), is staged by
    build_os.sh by the Indium plan (harland/system); the boot consumes
    out/<compiler>/<profile>/ via os_out.sh instead of its own package list."""
    script = (REPO / MSIX_SCRIPT).read_text()
    assert "os_out.sh" in script
    assert 'USER_PKGS="indium rzsh prism"' not in script


# --------------------------------------------------------------------------
# The vtd-shell boot: ring-3 networking from rzsh. The stub's
# NET_GUEST plays rzsh for the real shell_session.py --net.
# --------------------------------------------------------------------------


@pytest.mark.integration
@ALL_BOOTS_GROUP
def test_vtd_shell_boots_init_in_shell_mode_with_a_udp_hostfwd(all_boots):
    tree, r = all_boots
    assert r.returncode == 0, r.stdout + r.stderr
    _pc, vtd, shell, _e1k, _e1k_shell, _msi, _msi_shell = (
        (tree["tmp"] / "stub.log").read_text().splitlines()
    )
    assert "-device intel-iommu,intremap=on,eim=on " in shell
    assert "initramfs-shell.qcow2" in shell and "initramfs-shell" not in vtd
    assert "esp-shell" in shell
    port = shell.split("hostfwd=udp:127.0.0.1:")[1].split("-:")[0]
    assert f"hostfwd=udp:127.0.0.1:{port}-:{port}" in shell
    assert (
        "-chardev socket,id=con," in shell
        and "baudbase=921600" in shell
        and "isa-serial" in shell
    )
    # below the ephemeral range, so no bind(0), this session's
    # HostUdp or another's, can be handed the hostfwd's port.
    assert int(port) < _ephemeral_low(), port
    # Every boot runs the default /bin/init; the shell boots' command line
    # puts it in shell mode, and the others have none (the Tier-1 suite).
    cmdlines = (tree["tmp"] / "stub.log.cmdline").read_text().splitlines()
    shell_boots = {"vtd-shell", "e1000e-shell", "e1000e-msi-shell"}
    assert cmdlines == [
        "-- mode=shell services-log=console" if b in shell_boots else "(none)" for b in ALL_BOOTS.split()
    ]
    assert "--init" not in (tree["tmp"] / "mkinitramfs.argv").read_text()


def _ephemeral_low() -> int:
    return int(Path("/proc/sys/net/ipv4/ip_local_port_range").read_text().split()[0])


def _session_module():
    spec = importlib.util.spec_from_file_location(
        "shell_session", REPO / SESSION_SCRIPT
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.integration
def test_hostfwd_port_is_held_for_the_session(tmp_path):
    """AGAST #5013: the vtd-shell boot probed a free UDP port, released it,
    and only then gave the number to QEMU, so a bind(0) in the gap (another
    session's HostUdp listener) could take it and get that session's
    datagram-1 feed. shell_session.py now claims the port: below the
    ephemeral range, under a per-port lock held until the session ends."""
    mod = _session_module()
    first = mod.claim_fwd_port(str(tmp_path))
    try:
        assert first.port < _ephemeral_low()
        held = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        held.bind(("127.0.0.1", 0))  # what HostUdp does
        assert held.getsockname()[1] != first.port
        held.close()
        # A second session never gets a port whose lock is held
        others = [mod.claim_fwd_port(str(tmp_path)) for _ in range(20)]
        assert first.port not in [o.port for o in others]
        for o in others:
            o.release()
    finally:
        first.release()
    # Released, the port's lock is free again
    again = mod.claim_fwd_port(str(tmp_path), candidates=[first.port])
    assert again.port == first.port
    again.release()


@pytest.mark.integration
def test_msix_script_does_not_probe_and_release_a_port():
    """The script hands shell_session.py a placeholder, not a probed port."""
    script = (REPO / MSIX_SCRIPT).read_text()
    assert 's.bind(("127.0.0.1", 0))' not in script
    assert "--net auto" in script


@pytest.mark.integration
def test_vtd_shell_net_session_passes(tree):
    r = _run(tree, PASSED, boots="vtd-shell")
    assert r.returncode == 0, r.stdout + r.stderr
    shell = r.stdout.split("===== msix boot (vtd-shell): ring-3 networking =====")[
        1
    ].split("=====")[0]
    assert "PASS: `ping -c 3 10.0.2.2`" in shell
    assert "PASS: `cat /sys/net/eth0/addr6`" in shell
    assert "PASS: `ping -6 -c 3 fec0::2`" in shell
    assert "PASS: the host listener on" in shell and "got one datagram `hello`" in shell
    # The supported inbound path: the host's datagram crosses
    # the hostfwd into the guest. Slirp has no ICMP forward, so this UDP
    # delivery is the inbound reachability check.
    assert "prints the host's datagram through hostfwd=udp" in shell
    assert "the supported inbound path" in shell
    assert "a second bind of live port" in shell and "FAIL" not in shell
    assert shell.count("from a new process rebinds the port") == 6
    assert "PASS: the kernel handed the frame seat to /bin/netd (pid 2)" in shell
    assert (
        "PASS: the seat went to the netd the kernel spawned at boot (pid 2): no second spawn"
        in shell
    )
    assert "PASS: `exit`: rzsh returns to init's shell mode" in shell


# test_vtd_shell_check_fails: (row id, env, want).
VTD_SHELL_BREAKS = [
    ("no-ping-reply", {"FAKE_PING": "ping: timeout"}, "FAIL: `ping -c 3 10.0.2.2`"),
    ("no-ping6-reply", {"FAKE_PING6": "ping: timeout"}, "FAIL: `ping -6 -c 3 fec0::2`"),
    (
        "second-bind-not-exist",
        {"FAKE_EXIST": "udp-recv: net_bind: Errno.Io (-5)"},
        "answered Errno.Exist",
    ),
    (
        "no-seat-handoff",
        {"FAKE_SHELL_BANNER": SHELL_OK.replace("[net] seat -> netd pid 2\r\n", "")},
        "FAIL: the kernel did not hand the frame seat to /bin/netd",
    ),
    ("no-netd-lease", {"FAKE_SHELL_BANNER": ""}, "FAIL: netd logged no lease"),
    # svcd's netd takes a NIC whose reset read back, and brings it up
    (
        "no-reset",
        {"FAKE_SHELL_BANNER": SHELL_OK.replace(crlf(nic_reset(2)), "")},
        "FAIL: the kernel's netd (pid 2) left without quiescing the NIC",
    ),
    (
        "reset-not-zero",
        {"FAKE_SHELL_BANNER": SHELL_OK.replace(crlf(nic_reset(2)), crlf(nic_reset(2, 2)))},
        "FAIL: the kernel's netd's NIC reset did not read back 0",
    ),
    (
        "taken-before-the-reset",
        {
            "FAKE_SHELL_BANNER": SHELL_OK.replace(
                crlf(nic_reset(2) + NIC_TAKEN), crlf(NIC_TAKEN + nic_reset(2))
            )
        },
        "FAIL: svcd's netd was not given the NIC after its reset was checked",
    ),
    (
        "no-lease-after-the-takeover",
        {"FAKE_SHELL_BANNER": SHELL_OK.replace(crlf(TAKEOVER_OK), crlf(nic_reset(2) + NIC_TAKEN))},
        "FAIL: svcd's netd logged no lease on the NIC it took",
    ),
]


# test_svcd_netd_keeps_the_nics_cpu_check_fails: (row id, env, want).
TAKEN_BREAKS = [
    (
        "homed-off-the-nics-cpu",
        {
            "FAKE_SHELL_BANNER": SHELL_OK.replace(
                crlf(SVCD_NETD_HOME), crlf(SVCD_NETD_HOME.replace("cpu 3", "cpu 2"))
            )
        },
        "svcd's netd (pid 4) is homed on cpu 2, not the NIC's cpu 3",
    ),
    (
        "no-polling",
        {
            "FAKE_SHELL_BANNER": SHELL_OK.replace(
                crlf(SVCD_NETD_HOME + NETD_POLLS),
                crlf(SVCD_NETD_HOME + r"[netd] on cpu 3: parks after every pass\n"),
            )
        },
        "svcd's netd did not report polling on cpu 3",
    ),
    (
        "window-on-the-kernels-netd",
        {
            "FAKE_SHELL_BANNER": SHELL_OK.replace(
                crlf(TAKEN_BUSY), crlf(TAKEN_BUSY.replace("pid 4", "pid 2"))
            )
        },
        "the netd-busy-taken window did not open on svcd's netd pid 4 on cpu 3",
    ),
    (
        "window-not-closed",
        {"FAKE_SHELL_BANNER": SHELL_OK.replace(crlf(TAKEN_DONE), "")},
        "the netd-busy-taken window did not close",
    ),
    (
        "echoes-lost",
        {
            "FAKE_BUSY_JSON": BUSY_ANSWERED.replace(
                '"received": 10, "lost": 0', '"received": 7, "lost": 3'
            )
        },
        "svcd's netd missed echoes in the netd-busy-taken window",
    ),
]


@pytest.mark.integration
def test_svcd_netd_keeps_the_nics_cpu_check_fails(tmp_path):
    """Each part of svcd's netd keeping the NIC's pinned CPU is its own
    verdict: its home, its polling there, and the busy-BSP window on it."""

    def check(work, env, want):
        tree = _make_tree(work)
        r = _run(tree, PASSED, env_extra=env, boots="vtd-shell")
        assert r.returncode == 1, r.stdout + r.stderr
        assert want in r.stdout, r.stdout

    assert_rows(check, _isolated(tmp_path, TAKEN_BREAKS))


@pytest.mark.integration
def test_a_kernel_line_inside_netds_polling_line_does_not_hide_it(tree):
    """COM1 as a busy host left it: the busy window's line went out while
    svcd's netd was saying where it polls."""
    at = NETD_POLLS.index("n cpu 3")
    cut = NETD_POLLS[:at] + "[   14.592210] " + TAKEN_BUSY + NETD_POLLS[at:]
    whole = SVCD_NETD_HOME + NETD_POLLS + TAKEN_BUSY
    banner = SHELL_OK.replace(crlf(whole), crlf(SVCD_NETD_HOME + cut))
    assert banner != SHELL_OK
    r = _run(tree, PASSED, env_extra={"FAKE_SHELL_BANNER": banner}, boots="vtd-shell")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "svcd's netd polls on cpu 3" in r.stdout


@pytest.mark.integration
def test_vtd_shell_check_fails(tmp_path):
    def check(work, env, want):
        tree = _make_tree(work)
        r = _run(tree, PASSED, env_extra=env, boots="vtd-shell")
        assert r.returncode == 1, r.stdout + r.stderr
        shell = r.stdout.split("===== msix boot (vtd-shell): ring-3 networking =====")[
            1
        ].split("=====")[0]
        assert want in shell, shell

    assert_rows(check, _isolated(tmp_path, VTD_SHELL_BREAKS))


# --------------------------------------------------------------------------
# The e1000e boots (docs/E1000E.md "Tests")
# --------------------------------------------------------------------------


def _e1000e_section(out: str) -> str:
    return out.split("===== msix boot (e1000e) =====")[1].split(
        "===== msix boot (e1000e-shell)"
    )[0]


def _msi_section(out: str) -> str:
    return out.split("===== msix boot (e1000e-msi) =====")[1].split(
        "===== msix boot (e1000e-msi-shell)"
    )[0]


@pytest.mark.integration
@ALL_BOOTS_GROUP
def test_e1000e_boots_qemus_82574l_behind_the_iommu(all_boots):
    """The fourth and fifth boots are vtd's machine with -device e1000e in
    the virtio-net's place, no option ROM, and no iommu_platform (QEMU's
    e1000e always DMAs through the IOMMU); the fifth is the shell boot."""
    tree, r = all_boots
    assert r.returncode == 0, r.stdout + r.stderr
    _pc, vtd, _shell, e1k, e1k_shell, _msi, _msi_shell = (
        (tree["tmp"] / "stub.log").read_text().splitlines()
    )
    for line in (e1k, e1k_shell):
        assert "-machine q35,kernel-irqchip=split " in line
        assert "-device intel-iommu,intremap=on,eim=on " in line
        assert "-device e1000e,netdev=net0,romfile= " in line
        assert "virtio-net-pci" not in line and "iommu_platform" not in line
    assert (
        "initramfs-shell.qcow2" in e1k_shell and "hostfwd=udp:127.0.0.1:" in e1k_shell
    )
    assert "initramfs-shell" not in e1k
    assert "-device e1000e" not in vtd


@pytest.mark.integration
def test_e1000e_boot_passes(tree):
    r = _run(tree, PASSED, boots="e1000e e1000e-shell")
    assert r.returncode == 0, r.stdout + r.stderr
    e1k = _e1000e_section(r.stdout)
    for want in (
        "PASS: the kernel probed the 82574L (8086:10d3) for netd",
        "PASS: BAR0 is netd's one 128 KiB window; the MSI-X table (BAR3) is not granted",
        "PASS: netd's e1000e library posted the ring's 31 RX buffers",
        "PASS: DHCP got a lease over the e1000e NIC",
        "PASS: TX burst sent 300/300 frames",
        "PASS: e1000e is in MSI-X mode",
        "PASS: e1000e delivered 9 interrupts on its vector",
        "PASS: the NIC's DMA to unmapped IOVA 0x1000006000 faulted with its source ID",
        "PASS: netd's e1000e library brought the NIC up",
        "PASS: netd parked 24 times in DrvIrqWait",
    ):
        assert want in e1k, want
    # virtio-net's own lines are not asked of an e1000e
    assert (
        "FAIL" not in e1k
        and "virtio-net is driven" not in e1k
        and "ACCESS_PLATFORM" not in e1k.split("-----")[-1]
    )
    shell = r.stdout.split("===== msix boot (e1000e-shell): ring-3 networking =====")[
        1
    ].split("===== msix boot (e1000e-msi)")[0]
    assert "PASS: `ping -c 3 10.0.2.2`" in shell
    assert shell.count("from a new process rebinds the port") == 6
    assert "PASS: e1000e-shell: netd's e1000e library drove the NIC" in shell


# test_e1000e_boot_check_fails: (row id, drop, want).
E1000E_DROPS = [
    (
        "no-probe",
        E1000E_PROBE,
        "FAIL: the kernel did not probe the e1000e for the ring-1 driver",
    ),
    (
        "no-bar0-grant",
        E1000E_BAR0,
        "FAIL: the e1000e's BAR0 was not granted as one 128 KiB window",
    ),
    (
        "no-up",
        E1000E_UP,
        "FAIL: netd's e1000e did not come up with 31 RX buffers posted",
    ),
    (
        "no-dmar-unit",
        E1000E_DMAR,
        "FAIL: the kernel did not name the DMAR unit the e1000e is behind",
    ),
    (
        "no-link-speed",
        E1000E_LINK,
        "FAIL: netd did not log the e1000e's link speed and duplex",
    ),
    ("no-msix", E1000E_ON, "FAIL: e1000e did not come up in MSI-X mode"),
    (
        "no-interrupts",
        e1000e_interrupts(9),
        "FAIL: e1000e MSI-X interrupt counter is missing",
    ),
    (
        "no-parks",
        e1000e_parks(24),
        "FAIL: no NIC owner park count logged ([msix] e1000e driver parks: P)",
    ),
    ("no-lease", DHCP_OK, "FAIL: DHCP got no lease over the e1000e NIC"),
    ("no-fault-probe", NIC_FAULT, "FAIL: no fault record with the NIC's source ID"),
]


@pytest.mark.integration
def test_e1000e_boot_check_fails(tmp_path):
    def check(work, drop, want):
        tree = _make_tree(work)
        r = _run(
            tree,
            PASSED,
            env_extra={"FAKE_SERIAL_E1000E": E1000E_OK.replace(drop, "", 1)},
            boots="e1000e",
        )
        assert r.returncode == 1, r.stdout + r.stderr
        assert want in _e1000e_section(r.stdout), r.stdout

    assert_rows(check, _isolated(tmp_path, E1000E_DROPS))


@pytest.mark.integration
def test_e1000e_boot_probing_a_virtio_net_too_fails(tree):
    """One NIC a boot: the e1000e boot has no virtio-net to probe."""
    serial = E1000E_OK.replace(
        E1000E_PROBE,
        E1000E_PROBE + r"[virtio-net] Probing device at 0:3.0 for the ring-1 driver\n",
    )
    r = _run(tree, PASSED, env_extra={"FAKE_SERIAL_E1000E": serial}, boots="e1000e")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "FAIL: the e1000e boot probed a virtio-net too: one NIC a boot" in r.stdout


@pytest.mark.integration
def test_e1000e_shell_without_its_driver_fails(tree):
    banner = SHELL_E1000E_OK.replace(
        "[e1000e] up: MAC published, 31 RX buffers posted\r\n", ""
    )
    r = _run(
        tree,
        PASSED,
        env_extra={"FAKE_SHELL_BANNER_E1000E": banner},
        boots="e1000e-shell",
    )
    assert r.returncode == 1, r.stdout + r.stderr
    assert 'FAIL: e1000e-shell: no "[e1000e] up: MAC published" from netd' in r.stdout


@pytest.mark.integration
def test_boots_runs_only_the_boots_it_names(tree):
    r = _run(tree, PASSED, env_extra={"BOOTS": "e1000e"})
    assert r.returncode == 0, r.stdout + r.stderr
    argv = (tree["tmp"] / "stub.log").read_text().splitlines()
    assert len(argv) == 1 and "e1000e,netdev=net0" in argv[0]
    r = _run(tree, PASSED, env_extra={"BOOTS": "vtd nope"})
    assert r.returncode == 1 and 'FAIL: BOOTS names no boot "nope"' in r.stdout


# --------------------------------------------------------------------------
# The e1000e on MSI (docs/E1000E.md section 1)
# --------------------------------------------------------------------------


@pytest.mark.integration
@ALL_BOOTS_GROUP
def test_e1000e_msi_boots_ask_for_msi_on_the_x99s_apic_mode(all_boots):
    """The sixth and seventh boots are the e1000e boots with the nic-msi
    marker on their own ESP, a CPU with no x2APIC and an IOMMU with
    eim=off: the X99's xAPIC mode, which QEMU's DMAR can't ask for."""
    tree, r = all_boots
    assert r.returncode == 0, r.stdout + r.stderr
    _pc, _vtd, _shell, e1k, e1k_shell, msi, msi_shell = (
        (tree["tmp"] / "stub.log").read_text().splitlines()
    )
    for line in (msi, msi_shell):
        assert "-cpu host,-x2apic " in line
        assert "-device intel-iommu,intremap=on,eim=off " in line
        assert "-device e1000e,netdev=net0,romfile= " in line
    assert (
        "fat:rw:" in msi
        and "/esp-msi " in msi + " "
        and "/esp-msi-shell " in msi_shell + " "
    )
    assert (
        "initramfs-shell.qcow2" in msi_shell and "hostfwd=udp:127.0.0.1:" in msi_shell
    )
    # the other boots keep their machine
    for line in (e1k, e1k_shell):
        assert "-cpu host " in line and "eim=on" in line and "esp-msi" not in line


@pytest.mark.integration
def test_the_msi_esps_carry_the_nic_msi_marker():
    src = (REPO / MSIX_SCRIPT).read_text()
    assert ': > "$WORK/esp-msi/harland/nic-msi"' in src
    assert ': > "$WORK/esp-msi-shell/harland/nic-msi"' in src
    # only theirs: the other boots' ESPs never ask for MSI
    assert (
        '"$WORK/esp/harland/nic-msi"' not in src
        and '"$WORK/esp-shell/harland/nic-msi"' not in src
    )


@pytest.mark.integration
def test_e1000e_msi_boot_passes(tree):
    r = _run(tree, PASSED, boots="e1000e-msi e1000e-msi-shell")
    assert r.returncode == 0, r.stdout + r.stderr
    msi = _msi_section(r.stdout)
    for want in (
        "PASS: the e1000e is on MSI (one 64-bit message, no per-vector masking: the I218-V's shape), "
        "MSI-X off, routed to the BSP through an IRTE",
        "PASS: the e1000e's MSI-X stayed off",
        "PASS: the LAPIC is in xAPIC mode, as the X99's DMAR asks",
        "PASS: remapping is on with 8-bit xAPIC IRTE destinations, the LAPIC's mode",
        "PASS: e1000e delivered 9 interrupts on its vector",
        "PASS: DHCP got a lease over the e1000e NIC",
        "PASS: netd parked 24 times in DrvIrqWait",
        # The one MSI message follows netd to its AP.
        "PASS: the NIC's MSI is aimed at netd's cpu 3",
        "PASS: netd on cpu 3 answered 10/10 echoes while the BSP spun with interrupts off",
    ):
        assert want in msi, want
    assert "FAIL" not in msi and "e1000e is in MSI-X mode" not in msi
    shell = r.stdout.split(
        "===== msix boot (e1000e-msi-shell): ring-3 networking ====="
    )[1]
    assert "PASS: `ping -c 3 10.0.2.2`" in shell
    assert "PASS: the e1000e's MSI-X stayed off" in shell and "FAIL" not in shell


# test_e1000e_msi_boot_check_fails: (row id, old, new, want).
E1000E_MSI_BREAKS = [
    (
        "no-msi",
        E1000E_MSI_ON,
        "",
        "FAIL: the e1000e did not come up on MSI at the BSP through an IRTE",
    ),
    (
        "msi-not-remapped",
        E1000E_MSI_ON,
        E1000E_MSI_ON.replace(" through IRTE 194", ""),
        "FAIL: the e1000e did not come up on MSI at the BSP through an IRTE",
    ),
    (
        "msix-on-too",
        E1000E_MSI_ON,
        E1000E_MSI_ON + E1000E_ON,
        "FAIL: the e1000e's MSI-X came on under nic-msi",
    ),
    (
        "x2apic",
        LAPIC_XAPIC,
        LAPIC_XAPIC.replace("xAPIC", "x2APIC"),
        "FAIL: the LAPIC is not in xAPIC mode",
    ),
    (
        "ir-x2apic-format",
        IR_ON,
        IR_ON.replace("8-bit xAPIC", "32-bit x2APIC"),
        "FAIL: remapping is not on in the xAPIC destination format",
    ),
    (
        "no-interrupts",
        e1000e_interrupts(9),
        "",
        "FAIL: e1000e MSI-X interrupt counter is missing",
    ),
    # The MSI-X entries' line is no proof on MSI.
    (
        "msi-not-aimed",
        NETD_MSI_AIMED,
        NETD_AIMED,
        "FAIL: the NIC's MSI was not aimed at netd's cpu 3",
    ),
]


@pytest.mark.integration
def test_e1000e_msi_boot_check_fails(tmp_path):
    def check(work, old, new, want):
        tree = _make_tree(work)
        r = _run(
            tree,
            PASSED,
            env_extra={"FAKE_SERIAL_E1000E_MSI": E1000E_MSI_OK.replace(old, new, 1)},
            boots="e1000e-msi",
        )
        assert r.returncode == 1, r.stdout + r.stderr
        assert want in _msi_section(r.stdout), r.stdout

    assert_rows(check, _isolated(tmp_path, E1000E_MSI_BREAKS))


@pytest.mark.integration
def test_e1000e_msi_shell_without_msi_fails(tree):
    banner = SHELL_E1000E_MSI_OK.replace(E1000E_MSI_ON.replace(r"\n", "\r\n"), "")
    r = _run(
        tree,
        PASSED,
        env_extra={"FAKE_SHELL_BANNER_E1000E_MSI": banner},
        boots="e1000e-msi-shell",
    )
    assert r.returncode == 1, r.stdout + r.stderr
    shell = r.stdout.split(
        "===== msix boot (e1000e-msi-shell): ring-3 networking ====="
    )[1]
    assert "FAIL: the e1000e did not come up on MSI at the BSP through an IRTE" in shell


def _plant_image(root: Path) -> None:
    """The OS image the boot consumes: out/ritz1/debug/ + MANIFEST (AGAST #5062)."""
    import hashlib
    import json as _json

    out = root / "out" / "ritz1" / "debug"
    (out / "initramfs").mkdir(parents=True, exist_ok=True)
    files = {}
    for rel in (
        "harland.elf",
        "BOOTX64.EFI",
        "HWINV.EFI",
        "initramfs/init.elf",
        "initramfs/rzsh.elf",
        "initramfs/ritz1_bootstrap.elf",
        "initramfs/ritz-lsp.elf",
        "initramfs/ritz_check.elf",
    ):
        p = out / rel
        p.write_bytes(b"\x7fELF")
        files[rel] = hashlib.sha256(b"\x7fELF").hexdigest()
    (out / "MANIFEST").write_text(
        _json.dumps(
            {
                "version": 1,
                "compiler": "ritz1",
                "profile": "debug",
                "source_tree": "",
                "files": files,
            }
        )
    )
