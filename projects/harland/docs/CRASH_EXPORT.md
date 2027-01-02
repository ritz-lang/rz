# Harland Crash-Ring Export

| | |
|---|---|
| Status | Decided (AGAST #5453); the boot-stick sink built (AGAST #5468) |
| Audience | Harland kernel, boot tests |
| Seat | `net/crash_export.ritz` sends; `drivers/usb/crash_usb.ritz` writes the stick on a panic, `drivers/usb/kernel_log.ritz` without one; `klog.ritz` owns the ring and the hooks |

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

- `klog.ritz` holds registered crash sinks, functions like the console
  sink and the clock, so klog stays a leaf and a host test still links it
  alone. `klog_crash_export()` invokes each, in the order they registered:
  this one, then the boot stick's.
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
`net_stack_release` clears the stack, so `crash_export_ring` checks
`net_is_ready()` and no-ops rather than fault. That window is the boot
stick's.

## The boot stick

The durable sink, option (a): the kernel writes the ring over a file on
the USB stick it booted from. It covers every panic once the stick is
found, the seat handoff included, and needs no network.

- **The file is made with the image.** `indium/tools/mkuefi.py` reserves
  `\harland\crash.log`, 32 KiB of zeros, beside `\harland\kernel.elf`,
  where the loader's ESP reader finds it too. The kernel never creates,
  grows or moves it, and never writes the FAT or a directory: a panic
  overwrites the file's own sectors and nothing else, so it cannot leave
  the stick's filesystem inconsistent.
- **It is found at boot, not at the panic.** `drivers/usb/msc.ritz` takes
  a Bulk-Only SCSI stick from enumeration (docs/USB.md "Mass storage"),
  configures its bulk pair, waits for TEST UNIT READY, reads its capacity,
  and feeds `fat_abi`'s locator one sector per READ (10), on events like
  the rest of the driver. The locator (`fat_abi/src/locate.ritz`, a leaf
  with host tests) takes a superfloppy volume, an MBR or a GPT partition,
  walks FAT32 directories to the file and returns the sectors it occupies.
  The log says `crash file \harland\crash.log ready (N bytes at LBA L, E
  extent(s))`. It then looks for `\harland\kernel.log` the same way (below);
  a stick with neither is left alone.
- **The panic writes, polling.** `drivers/usb/crash_usb.ritz` is klog's
  second sink. It snapshots the newest ring bytes, at most the file's size
  (and at most 64 KiB), and `msc_crash_write` sends WRITE (10)s of up to
  eight sectors: the CBW and the data on the bulk OUT ring, then, once the
  data is sent, the CSW read on the bulk IN ring, reading the controller's
  event ring until each stage lands, under a 2 s TSC deadline per command.
  The file holds the ring's newest bytes, oldest first, and zeros after
  them. A refused or short write is sensed and written again, smaller if it
  keeps failing, as a log save's is (below); a broken transport gets
  Bulk-Only reset recovery, polled under its own 2 s deadline. A command or
  a recovery the panic interrupted, such as the search for `kernel.log` once
  the crash file is known, is ended the same way first. Like the network sink
  it logs nothing.
- **Only on the BSP.** The USB driver is BSP-owned (docs/USB.md
  "Concurrency"): a panic on an AP could have interrupted nothing, but the
  BSP may be inside `xhci_irq` at that moment, so the sink writes only when
  the BSP is the CPU that panicked. A panic inside the driver itself (the
  BSP mid-event) is written on a best-effort basis: the rings may be
  mid-update.

## The log of a boot that did not panic

A laptop with no serial port and no working keyboard can neither show its
log nor be asked for it, and it need not panic. `\harland\kernel-log` (GRUB
word `kernel-log`) makes the kernel save its log to the stick by itself.

- **The file** is `\harland\kernel.log`, reserved with the image as the crash
  file is, and overwritten in place under the same rules. `make laptop-img`
  and `laptop-prism-img` put the marker and 48 KiB on the
  stick, the whole ring of a machine with up to 16 CPUs. It holds the newest log bytes, oldest first, then zeros.
- **When** (`drivers/usb/log_save_timer.ritz`, host-tested): once a process
  sleeps in a console read, which is the shell at its prompt; 30 s after init
  starts, if no shell is up by then (a desktop boot has none), and again when
  one does come up; and 2 s after a USB port changes, so the save holds what
  the device logged as it enumerated. A save that falls due with no stick to
  take it waits for one.
- **How.** The BSP's tick copies the ring under `klog_lock` and starts the
  first WRITE (10); each CSW's event starts the next. Nothing waits for the
  stick and interrupts stay on between commands. A panic during a save lets
  the command in flight finish, or resets a stick that does not answer, then
  writes the crash file.
- **Reading it.** Give the machine 40 s at the prompt, or 5 s after a hotplug,
  power it off, and mount the stick elsewhere. The save says so only in the
  log (`\harland\kernel.log written (N bytes)`, with the transfer size when
  it is under eight sectors), not on the screen, where the line would land
  on the prompt. The line follows its own save, so the file shows it only
  for the save before.

### A write the stick refuses

A real stick need not take what QEMU's does: it can refuse a WRITE (10),
stall it, take part of it, or drop it and never send the CSW. A save that
stopped there would leave the file at the pages before it, and one left
waiting for a CSW would hold off every later save.
`drivers/usb/stick_write.ritz` (pure;
`test/test_stick_write.ritz` drives it against model sticks) plans each
command from the last one's end:

- **Refused** (the CSW says Failed): REQUEST SENSE, whose key and codes go to
  the log (`... kernel.log sense key K, ASC 0xAA, ASCQ 0xQQ`), then the run
  again.
- **Broken** (a STALL or other transfer error, a phase error, a bad CSW, or
  no CSW within 5 s, which `msc_tick` checks on the BSP's tick): Bulk-Only
  reset recovery (docs/USB.md "Mass storage"), then the run again.
- **Short** (Passed with a residue): the run again.

Each failure is logged as `... kernel.log WRITE (10) of N sector(s) at byte
B: <why>`. A run that fails twice at one size is written in halves, down to
one sector, and later runs and saves keep the size that landed. A run that
fails twice at one sector ends the save with `... kernel.log save stopped:
B of N bytes written (<why>)`. A stopped save leaves the stick Ready: the
next save rewrites the whole file. Only a failed recovery stops the stick,
until it is plugged in again, which is itself a hotplug and saves the log.

## Boot option

`\harland\crash-export` (GRUB word `crash-export`) raises a kernel #UD from
`network_dhcp_ping` once the stack is as up as that boot gets. The test
boot also carries `\harland\net-selftest`, so a NIC stack is up when the
#UD is raised.

The sink also refuses the frame-ring seat (`net_on_ring`): there the
kernel's I/O is a ring drained by a process, and a halted kernel will never
run it.

`\harland\crash-usb` (GRUB word `crash-usb`) raises the same #UD from
`kernel_tail` right after `net_seat_handoff`, once a stick's crash file is
found (or 20 s have passed). On a boot whose NIC went to netd, the
network sink has nothing left to send it with.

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

`tools/test_crash_usb_boot.sh` (`make test-crash-usb`) boots the stick
image `mkuefi.py` builds, on QEMU's `usb-storage` behind a `qemu-xhci`,
with `\harland\crash-usb` on it, on q35 with `intel-iommu` so the
virtio-net goes to netd and the seat handoff runs. After the halt it reads
`\harland\crash.log` back from the image with mtools. The boot passes
when the serial log shows the crash file found, the seat handed to netd
and then the panic, and the file carries the panic banner, the exception
report and the `[crash-usb]` trigger line, ends with `System halted.`,
and its last 12 non-empty lines each appear in the serial log, byte for
byte. A failure names its half: the stick's bring-up or the panic's write.
`STICK=stalls` throttles the stick's reads so that a READ (10) of the search for
`crash.log` outlasts the driver's deadline, and `STICK=stalls-late` one of the
search for `kernel.log`, which the panic then meets in flight: the driver, then
the panic, must reset the stick and go on. QEMU's own usb-storage now and then
(a few boots in 100, at 20 boots at a time) takes the read of a CSW and never
completes it, which a boot of the sound stick recovers from the same way.

`tools/test_laptop_klog_boot.sh` (`make test-laptop-klog`) boots a copy of the
laptop stick on the Acer's machine with no keyboard and no serial port. It
polls `\harland\kernel.log` in the image until it holds the `[i8042]` probe
line and rzsh waiting for input, plugs a USB mouse in and waits for the
mouse's lines, then kills QEMU and checks the file again. `STICK=slow`
throttles the stick's writes until a page's WRITE (10) outlasts the
deadline: the save must still hold the whole log, through reset recovery
and smaller writes, and the save after it must hold the timeouts and the
transfer size it came down to.

The framing's chunk count, chunk length and header bytes are host tests:
`test/test_crash_export_frame.ritz`. The klog hooks (both sinks run, in
order; a full table refuses) are `test/test_klog.ritz`. The BOT and SCSI
encoding is `usb_abi/test/test_msc.ritz`; a write's retries, recovery and
smaller sizes are `test/test_stick_write.ritz`; the FAT32 locator is
`fat_abi/test/test_locate.ritz`.

## References

- [`RING2_NET.md`](RING2_NET.md) — netd's placement and the frame-seat handoff
- [`USB.md`](USB.md) — the xHCI driver, and the stick under "Mass storage"
- [`TCP.md`](TCP.md) — netd's TCP, unavailable to a halted kernel
- `kernel/src/net/crash_export.ritz`, `crash_export_frame.ritz`, `klog.ritz`,
  `arch/x86_64/exceptions.ritz`, `drivers/usb/msc.ritz`, `drivers/usb/crash_usb.ritz`,
  `drivers/usb/kernel_log.ritz`, `drivers/usb/log_save_timer.ritz`
