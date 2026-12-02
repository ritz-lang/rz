# Harland Crash-Ring Export

| | |
|---|---|
| Status | Decided (AGAST #5453) |
| Audience | Harland kernel, boot tests |
| Seat | `net/crash_export.ritz` sends; `klog.ritz` owns the ring and the hook |

A panic ends the machine, but the crash ring — the log up to the halt
banner — is the evidence the next boot needs. This document records which
sink exports it off the machine at run time, why that sink, and the limit
it leaves for a follow-up.

## The two sinks the task named, and what they can do

**(b) POST it over netd.** `/bin/netd` is a CPL-3 process
([`RING2_NET.md`](RING2_NET.md) "Drivers inside netd"). A kernel panic
halts the kernel and the machine; netd does not run again. By the time
netd owns the NIC the kernel has also called `net_stack_release`, so the
kernel stack it would use is gone. A userspace HTTP client cannot export a
panic. This sink is not buildable as written.

**(a) Write it to the boot USB stick.** Durable and independent of the
network, but it needs a USB mass-storage BOT driver and a FAT32 writer,
neither of which exists: [`USB.md`](USB.md) lists mass storage as out of
scope. That is the larger option, not the cheapest.

## Decision: the kernel broadcasts the ring over the stack it owns

The cheapest sink that meets the goal is the kernel's own UDP path. The
kernel already has IPv4, ARP, DHCP and UDP (`net/`), and the panic path can
call it directly. No new driver, no filesystem write, and no userspace:

- `klog.ritz` gains a registered crash sink, a function like the console
  sink and the clock, so klog stays a leaf and a host test still links it
  alone. `klog_crash_export()` invokes it.
- `exceptions.ritz` calls it as the last act of the panic, after
  `klog("System halted.\n")` and before `halt_loop()`. The export therefore
  holds the same newest lines the serial log ends with, including the
  `*** KERNEL PANIC ***` banner.
- `net/crash_export.ritz` snapshots the newest `CRASH_EXPORT_BYTES` (8 KiB)
  of the ring once, then sends it as broadcast UDP datagrams to
  `CRASH_EXPORT_PORT` (7004). It logs nothing: a log line would feed the
  ring it is reading.

Broadcast needs no ARP and no configured address, so it also works on a
link whose DHCP never completed. Chunks are sent newest first: a link that
drops partway still delivers the halt banner, and the receiver orders the
rest by index.

## Wire format

`net/crash_export_frame.ritz` defines it; a host test pins it.

| Offset | Bytes | Field |
|---|---|---|
| 0 | 4 | magic `HCE1` ("Harland Crash Export", version 1) |
| 4 | 2 | chunk index, big-endian (0 = oldest byte) |
| 6 | 2 | chunk count, big-endian |
| 8 | ≤400 | ring bytes |

Chunk 0 through count-1 concatenate to the newest 8 KiB of the ring. The
datagram is one IPv4/UDP frame; 400 data bytes leave the stack's fixed
buffers comfortable room.

## The window it does not cover

The export runs only while the kernel owns a ready NIC: the network
self-test window and any panic before `net_seat_handoff`. After the handoff
`net_stack_release` clears the stack, so a later panic exports nothing and
falls back to the serial and framebuffer log.

The durable answer for that window is the USB-stick sink (a), tracked as
AGAST #5468. It is the follow-up this decision defers, not a silent gap:
`crash_export_ring` checks `net_is_ready()` and no-ops rather than fault.

## Boot option

`\harland\crash-export` (GRUB word `crash-export`) raises a kernel #UD from
`network_dhcp_ping` once the stack is as up as that boot gets. The test
boot also carries `\harland\net-selftest`, so a NIC stack is up when the
#UD is raised.

The sink also refuses the frame-ring seat (`net_on_ring`): there the
kernel's I/O is a ring drained by a process, and a halted kernel will never
run it.

## Tests

`tools/test_crash_export_boot.sh` (`make test-crash-export`) boots the
kernel under OVMF with a virtio-net on a QEMU `-netdev dgram` port and the
two markers. `tools/crash_export_wire.py` is the guest's DHCP server and
ARP peer and the export's receiver. The boot passes when:

- the serial log shows the network self-test configured and the kernel
  panic;
- the reassembled export carries `!!! EXCEPTION !!!`,
  `*** KERNEL PANIC ***`, the `[crash-export]` trigger line and
  `System halted.`, and its newest line is the halt line; and
- the last 12 non-empty exported lines each appear in the serial log,
  byte for byte (uptime stamps included).

The framing's chunk count, chunk length and header bytes are host tests:
`test/test_crash_export_frame.ritz`. The klog hook is
`test/test_klog.ritz`.

## References

- [`RING2_NET.md`](RING2_NET.md) — netd's placement and the frame-seat handoff
- [`USB.md`](USB.md) — why mass storage is not yet a driver
- [`TCP.md`](TCP.md) — netd's TCP, unavailable to a halted kernel
- `kernel/src/net/crash_export.ritz`, `crash_export_frame.ritz`, `klog.ritz`,
  `arch/x86_64/exceptions.ritz`
