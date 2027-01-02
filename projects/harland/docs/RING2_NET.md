# Harland Ring-2 Network Service

| | |
|---|---|
| Status | Draft |
| Date | 2026-11-25 (placement, respawn, and boot switch decided; D8 = (b): netd runs at CPL 3). 2026-11-27: D9, network drivers live inside netd, decided and built (#4875) |
| Audience | Harland kernel |
| Seat | Ring 2, a tier name: a CPL-3 process with service capabilities. This pass draws the service. It does not build it. |

## Overview

The network service is one ring-2-tier process. Ring 2 is a tier, not a CPU privilege level: `/bin/netd` runs at CPL 3 in its own address space, like every non-kernel process, and what makes it a system service is the capabilities the kernel grants at spawn (D8 in `RING1_DRIVER.md`). It owns Ethernet demux, ARP, IPv4, ICMP, UDP, and DHCP. TCP is a later milestone in the same service, not part of the first cutover. The first cutover is DHCP, ARP, ping, and a ring-3 UDP bind, datagram send, and datagram receive. The service consumes and produces the SPSC frame rings from `RING1_DRIVER.md`. Ring 3 apps talk to it on a separate exchange. The service publishes its own address record. `NetInfo` (224) stays the ring-1 driver's link record and carries no lease. `NetAddr` (225) copies the address snapshot. Numbers 60 and 61 stay free.

**D9 (Aaron, 2026-11-27): network drivers live inside netd.** One process owns the NIC and the stack. The virtio-net driver is a library linked into `/bin/netd`, behind a small NIC interface, and netd holds the NIC's `CAP_TYPE_MMIO`, `CAP_TYPE_IRQ`, and translated DMA domain. `/bin/virtio-net` goes away, and so does every exchange between a driver process and the service. "Drivers inside netd (D9)" below is the specification, and `RING1_DRIVER.md` "Decision D9" records the options and the reason: #4768's latency gate. Where later sections of this draft still name the ring-1 driver and the service as two processes, they describe the cutover as first built (#4735, #4744, #4745). PR 8 in `RING1_DRIVER.md` folded them (#4875, "As built" below), and D9 wins where the two disagree. Ring 1 and ring 2 stay tier names. netd now holds both tiers' grants for its NIC.

Until that process exists, the in-kernel stack in `kernel/src/net/` sits in the consumer seat. Taking the seat later does not change `FrameDesc`. The virtio device ring stays inside the ring-1 driver. `ipc/channel.ritz` stays a copied control queue. Neither is the dataplane. The service gets no port I/O.

`NETWORK_DESIGN.md` still draws syscall 40/41, an IPC channel between the rings, and an IOPORT capability. Those are stale. This draft does not follow them and does not edit that file. `NetInfo` is 224 and `NetAddr` is 225. `net_ping` is not numbered. 60 and 61 stay free for their Linux meanings.

## Who owns which bytes

| Bytes | Owner | Where they move |
|---|---|---|
| Device queues, BAR, virtio header | netd's NIC library (D9) | Virtio avail and used rings, inside netd |
| Ethernet frames, virtio header already stripped on RX | netd, after the seat handoff. The frame rings only while the kernel holds the seat | RX: the NIC library hands netd's stack the frame in its device buffer. TX: the stack builds the frame in a device buffer after the virtio header. Before the handoff the rings carry frames between netd's NIC library and the kernel seat |
| MAC, link up, MTU, device type | netd's NIC library (D9) | `NetInfo` (224) |
| IPv4 address, gateway, netmask, DNS servers and search list | Ring-2 service (netd) | The service's address page. Apps read it with `NetAddr` (225). `resolvd` uses the DNS entries as its default policy servers ([`DNS.md`](DNS.md)) |
| Address snapshot | Ring 0 | A read-only copy of one generation, refreshed only by `NetPublish` (226). Invalidated if the service faults |
| ARP cache, DHCP client state | Ring-2 service | Private to the service |
| TCP connection state | Ring-2 service, later | Not created on the first cutover |
| App payloads, bind and connect requests | App exchange | Ring 3 produces requests, the service produces events |
| IDT, LAPIC EOI, page tables, grants, wakes | Ring 0 | No frames and no addresses |

An ENA goes to netd as a virtio-net does (`ENA.md` "Owner"); only an untranslated `crash-export` boot keeps it an in-kernel `NetDevice`. On that path the service is not the frame consumer. The virtio cutover is the first time the service's seat exists. A boot with no published ring keeps today's "no device" failure.

## Placement

Ring 0 grants shared pages through `CAP_TYPE_SHM` (`CapGrant` 40, `ShmMap` 227, `CapRevoke` 41). Each process has one wait set. Spawn of the driver and of this service is the kernel exercising that path. An app that attaches later uses it again. There is no second sharing mechanism. Ring 0 does not parse a frame and does not parse an app request slot. netd is the only process that programs the NIC, and the only process that answers ARP or runs DHCP (D9). It runs at CPL 3, and its capabilities, not its CPL, are its authority. It is also where TCP will live, once that milestone exists. Ring 3 sees datagrams and the address snapshot. The userspace calls for a byte stream are named below and wait for the TCP milestone. The first cutover is the one named in the overview.

```mermaid
flowchart TB
  subgraph r3 [Ring 3 apps]
    app[App]
  end
  subgraph netd [netd: ring-1 and ring-2 grants, one process, D9]
    svc[Ethernet ARP IPv4 ICMP UDP DHCP]
    addr[Address record]
    nic[NIC library: virtio-net]
    link[Link record NetInfo]
  end
  subgraph r0 [Ring 0]
    kern[Grants wakes IDT LAPIC pages]
  end
  dev[Device MMIO and DMA]

  app -->|request ring| svc
  svc -->|event ring| app
  svc -->|writes| addr
  app -->|NetAddr 225| addr
  svc -->|tx_burst, direct call| nic
  nic -->|rx_burst, direct call| svc
  nic -->|writes| link
  app -->|NetInfo 224| link
  kern -->|maps exchanges, grants MMIO IRQ DMA| netd
  nic -->|queues| dev
```

The frame path is a direct call between netd's stack and its NIC library (D9). The pair of SPSC frame rings carries frames only while the kernel holds the seat, before the handoff. The address path is the service's record, copied out by `NetAddr` (225), beside `NetInfo` (224), so the lease does not travel with the link. `NetInfo` is a separate object mapped only into the driver. Apps do not map the service's address page. The stack writes the address record and the NIC library writes `NetInfo`. Both are in netd, on two pages with one writer each. TCP is not in the box because the first cutover does not expose streams. Its home is still this service. The TCP section draws that later path.

### Privilege level

`netd` is a kernel-spawned CPL-3 process, on the same spawn path as the ring-1-tier driver (`RING1_DRIVER.md` §2). It runs on `GDT_USER_CODE` / `GDT_USER_DATA` (`0x23` / `0x1B`), in its own PML4 with the kernel half `U/S = 0`, and returns with `sysretq` like every process. No descriptor is appended to the GDT, and no selector pair is chosen. User code never chooses its CPL. Its authority is the capabilities the kernel grants. Under D9 those are the NIC's `CAP_TYPE_MMIO` (one per recorded window) and `CAP_TYPE_IRQ`, with the NIC's translated DMA domain behind that IRQ object. The `CAP_TYPE_SHM` handles are the link page, the address page, the frame object while the kernel holds the seat, and each app exchange. Without DMA translation the NIC's runs are at their physical addresses instead (`RING1_DRIVER.md` "Trusted DMA"), and netd is still the NIC's owner.

### Service binary and respawn

The service binary is `/bin/netd`. Its source is `projects/harland/system/src/netd.ritz`, the `[[bin]] netd` target of the Harland system package below. The kernel spawns it on the same path as the driver: `proc_new_child`, `sched_prepare_user` with the ordinary CPL-3 frame (CS `0x23`, SS `0x1B`) and entry arguments the kernel chose, and `proc_start`. It grants the frame object and the address page as `CAP_TYPE_SHM`, and passes those initial handles in the entry arguments.

The kernel writes netd's handles beside its address record, because the frame region's advisory span already holds the driver's `DriverBoot`. Before netd first runs, the kernel maps the address page into it at `DRV_RING_BASE` and writes one `ServiceBoot` (`driver_abi/src/boot.ritz`, magic `NSB1`) at `ADDR_BOOT_OFF` (0x200), past the record and its seqlock word, which are the only bytes `NetPublish` samples. The record holds the frame handle, the address handle and the kernel's TSC rate, `tsc_hz`. Harland has no user clock, and `ShmWait`'s deadline is relative for that reason, so netd times DHCP and ARP with the TSC (CR4.TSD is clear) divided by `tsc_hz / 1000`. netd copies the record once and checks it: the magic, `tsc_hz` of at least 1 MHz, and the address handle's `ShmMap` returning `DRV_RING_BASE`. Then it maps the frame object. Its host-tested loop body is `system/src/netsvc.ritz`.

The kernel does not restart `netd`. A death runs the exit-or-fault path in the frame-seat section: it resets the NIC, invalidates the snapshot, closes every attachment, and retires the frame object, and `NetAddr` returns `Errno.NoDev`. svcd supervises `netd` and starts the next one on its own backoff and crash budget ([SUPERVISOR.md](SUPERVISOR.md) sections 4.3 and 5.3). That netd takes the NIC with `DeviceAssign` and gets a new address page and an empty attachment list, the same as a first spawn. A boot that runs no svcd has no networking after a death until reboot.

Under D9 a death of netd is also the death of the NIC's driver, and the two are one path: netd's, with this budget and this backoff. The NIC is reset before a replacement maps it ("Drivers inside netd (D9)", Death and restart).

Restart policy lives in the kernel for this cutover. A supervisor process, init, owning restart policy is a later option. It needs a privileged spawn-a-service call that this cutover does not add.

### Where the code lives

Indium is a distribution, not the kernel. Code that the kernel spawns, or that defines a kernel boundary, lives in Harland and never in ritzlib. Ring-3 tools are distribution apps and stay in Indium.

| Path | Contents |
|---|---|
| `projects/harland/netstack/` | The protocol leaf package: Ethernet demux, ARP, IPv4, ICMP, UDP, DHCP. No kernel imports. Host-tested. It is the port of `docs/stack_example/`. The TCP milestone's pure core joins it under `src/tcp/`, designed in `docs/TCP.md`. |
| `projects/harland/net_abi/` | `AppDesc`, the request and event records, and the app-exchange layout below. A leaf package on the `boot_abi` / `driver_abi` pattern. |
| `projects/harland/system/` | The package for the programs the kernel spawns. `src/netd.ritz` is `[[bin]] netd`, this service with the NIC's driver inside it. `src/netsvc.ritz` is its stack, generic over the NIC (`Queue + NicControl`), the clock (`NetClock`) and the app wake (`AppWake`), and `src/seat.ritz` its half of the frame seat until the handoff. It uses the same freestanding user target and linker script as Indium's bins. The Indium image build installs it as `/bin/netd`. D9 (#4875) removed `[[bin]] virtio-net`. |
| `projects/harland/nic/` | Added by D9 (#4875): the NIC interface (`src/nic.ritz`: the `Queue` and `NicControl` traits, `RxFrame`, `TxFrame`), its virtio-net implementation (`src/virtio.ritz`, moved from `system/src/virtio_net.ritz` and `system/src/vnet.ritz`), and a loopback NIC the host tests run netd on (`src/loopback.ritz`). A leaf package on the `virtio_abi` pattern, with no kernel imports. Only `src/grants.ritz` makes syscalls: netd maps the windows and allocates the DMA runs through it and passes them to the driver. ENA and e1000e implement the same traits later. |
| `projects/harland/libnet/` | The ring-3 `net_*` library on `net_abi`: `net_bind`, `net_send_to`, `net_recv_from`, `net_ping`, `net_close`. |
| `projects/harland/nettools/`, `projects/dns/harland/` | `ping`, `udp-send`, `udp-recv`, `udp-echo`, `ifconfig`, `ip` and `tcpdump`; and `dig`. All link `libnet`. |

The `SYS_*` numbers for these calls (`NetInfo` 224, `NetAddr` 225, `ShmMap` 227, `NetAttach` 228, and the rest) go in `ritzlib/sys.ritz`, in its `target_os = "harland"` table, beside the other Harland numbers. Only the numbers go there. The `net_*` API is not in ritzlib. It is `libnet`.

### Boot switch

Ring-1-tier and ring-2-tier networking is on by default. Every boot that has a virtio-net device and a translated DMA domain (an IOMMU) spawns `/bin/virtio-net` and `/bin/netd`. Under D9 it spawns `/bin/netd` alone, in `/bin/virtio-net`'s place. A boot with an Intel e1000e and no virtio-net spawns the same `/bin/netd` on it (`E1000E.md`, #4893). No marker file chooses that. A boot without translation spawns the same `/bin/netd` with trusted DMA (`RING1_DRIVER.md` "Trusted DMA"); only an untranslated `crash-export` boot keeps `virtio_net_init`. `\harland\net-selftest` still runs the DHCP and ping self-test, on whichever owner the boot picked. It does not choose the owner. `NET_RESPONDER` keeps the EC2 peer-ping window on ENA. On any other NIC it opens the latency window on each owner, and after netd's a UDP window with `/bin/udp-echo` ("Rollout"). Before this becomes the default, the performance gate in `RING1_DRIVER.md` Rollout runs: ICMP echo and UDP round-trip through the CPL-3 driver and netd against the in-kernel stack. If the gap matters, merging the driver and netd into one process is the first lever, then batching, PCID, and polling. The gate ran on 2026-11-27 ("Rollout"), and D9 takes the first lever.

### Drivers inside netd (D9)

**Decided (Aaron, 2026-11-27, on #4768's latency gate): network drivers live inside netd.** One CPL-3 process owns the NIC and the stack. `RING1_DRIVER.md` "Decision D9" keeps the two-process design as the alternative considered. The reason is #4768's numbers ("Rollout", 2026-11-27). An ICMP echo costs 4 process switches on the ring path: idle to the driver, to the seat, back to the driver, and back to idle. Each switch is a CR3 load. With the driver inside netd an echo costs 2: idle to netd and back. The kernel-ring row bounds what the 2 switches are worth: about 25–50 µs each with the driver's work included, so about 50–100 µs of the 300 µs gap. The rest of the gap is netd's own path, about 150–200 µs and 2 syscalls per echo. Batching (#4876) is the lever for that.

**Authority.** The kernel grants netd the NIC's `CAP_TYPE_MMIO` (one per recorded window), its `CAP_TYPE_IRQ`, and its translated DMA domain, which is bound to that IRQ object as it is today. netd is the recorded owner of the IRQ object, so `driver_quiesce` runs on netd's exit. The kernel also grants the link page with `CAP_RIGHT_PUBLISH`, the address page with `CAP_RIGHT_PUBLISH`, and the frame object while the kernel holds the seat. `DrvMmioMap`, `DrvDmaAlloc`, and `DrvDmaFree` check the same capabilities they check today. A `sys_spawn` from userspace still never receives device capabilities. MMIO and IRQ capabilities still cannot be transferred. Without translation the IRQ object's device is trusted instead of isolated, and the same checks give netd physical addresses (`RING1_DRIVER.md` "Trusted DMA").

**Driver shape.** The virtio-net driver becomes a library in `projects/harland/nic/`, linked into netd. netd's loop is generic over one trait. Ritz traits are static (LANGUAGE_SPEC §12), so this is a bound, not a vtable. One netd binary links the NIC library it serves.

```ritz
# A frame the NIC received. `bytes` start at the Ethernet header and lie in
# the NIC's own DMA buffer: netd's until rx_release returns it to the device.
struct RxFrame
    bytes: [u8]
    token: u32
    csum_ok: bool                        # the device vouched for, or the driver finished, the L4 checksum

# A device buffer for one outgoing frame, past the space for the NIC's own
# header: netd's until tx_burst hands it to the device.
struct TxFrame
    bytes: [u8]
    token: u32
    csum_start: u16                      # virtio csum_start; 0 means the frame's checksum is final
    csum_off: u16                        # virtio csum_offset

# The packet path: bursts of up to BURST_MAX (64) frames, each a view
# into a device buffer.
trait Queue
    fn rx_burst(self: @&Self, frames: [RxFrame]) -> i64  # fills a prefix in arrival order; how many
    fn rx_release(self: @&Self, frames: [RxFrame])       # repost their buffers
    fn tx_buffer(self: @&Self) -> Option<TxFrame>        # reclaims sent buffers first. None: all in flight
    fn tx_free(self: @&Self) -> i64                      # reclaims, then how many buffers are not in flight
    fn tx_burst(self: @&Self, frames: [TxFrame])         # each a prefix of its buffer; adds the NIC header, queues it
    fn tx_return(self: @&Self, frame: TxFrame)           # a buffer back unsent, not counted as refused
    fn kick(self: @&Self)                                # one doorbell for everything reposted and queued
    fn tx_csum_offload(self: @Self) -> bool              # the device can finish a TCP checksum
    fn irq_mask(self: @&Self)                            # no interrupt until irq_arm (#4876)
    fn irq_arm(self: @&Self, on: IrqOn)                  # interrupt on the next completion `on` names

# The device's state, off the packet path.
trait NicControl
    fn link(self: @Self) -> NetInfo                      # MAC, link up, MTU, device type
    fn join_multicast(self: @&Self, mac: MacAddr)
    fn leave_multicast(self: @&Self, mac: MacAddr)

# What irq_arm lets the device interrupt on (#4876). A link change
# interrupts on either.
enum IrqOn
    Rx                               # the next RX completion
    RxAndTx                          # and the next TX completion
```

The calls are direct. The SPSC frame rings do not stay as an in-process queue. A queue between two halves of one loop, on one thread, would cost the two copies the rings cost today, into the arena and out to a private copy. It would also keep the validation of a peer that no longer exists, and it would buy nothing.

The calls do not copy, because the descriptor ownership rules allow it:

- **RX.** Once the device has put a buffer on the used ring, it does not write that buffer again until the driver makes it available again (Virtio 1.2, the used ring). So `rx_burst` returns the frame where the device wrote it, header stripped. The one exception is a frame the device spread over several 32 KiB buffers (`MRG_RXBUF`, which `GUEST_TSO4` needs for a coalesced frame of up to 64 KiB): the driver copies it into the NIC's one merge buffer and reposts those buffers at once, and the next such frame waits on the used ring until that one is released. The stack parses it there and calls `rx_release`, which reposts the buffer, when it is done. Anything the stack keeps past `rx_release` it copies: a datagram into the app's event arena, which is the copy the app exchange already makes, and an ARP entry into the cache. The one-private-copy rule in `RING1_DRIVER.md` section 6 was against a peer process that could rewrite a slot after it was validated. The only other writer of an RX buffer is now the device, which the IOMMU fences (or, trusted, nothing does) and which the in-kernel stack trusts the same way. Ritz slices are bounds-checked, so a device that broke the used-ring rule could produce a wrong frame but not an out-of-bounds read.
- **TX.** The stack builds the frame in the `TxFrame` that `tx_buffer` returned, and `tx_burst` writes the virtio header in front of it. From `tx_burst` until the used ring returns the buffer, it is the device's (the AGAST #4073 rule: the burst sends 300 and requires more than 256 distinct replies). When every TX buffer is in flight, `tx_buffer` returns `None`, and the frame goes on netd's private pending-TX queue. That is the one TX copy, and only under that pressure. It leaves when a TX completion frees a buffer. The completion is an interrupt on netd's own IRQ object, so it replaces the `SPACE` notify the driver sent.
- **Kick and arm.** A busy poll pass rings `kick` once per `TX_KICK_BATCH` submitted frames, not once per frame. The next quiet pass rings a shorter tail, and so does the re-arm before a park. A flush point still rings immediately. `irq_arm` re-enables completion interrupts. After it, netd polls RX once more before it waits, so a frame that landed during the re-arm is not stranded. The fold task (#4875) armed on every pass and never masked, so the IRQ latch held that frame. Since #4876 a pass masks while it drains, and the poll after the arm is what catches it ("The drain loop" below).

ENA and e1000e implement `Nic` later. Neither moved in this decision; both run in netd now (`ENA.md`, `E1000E.md`). The e1000e plan (82574L in QEMU, I218-V on the X99) is `E1000E.md` (#4862).

**What goes away.**

- `/bin/virtio-net`: its `[[bin]]` in `system/ritz.toml`, its line in the Indium image build, and `system/src/virtio_net.ritz` as a program. Its code moves into the `nic` library.
- The exchange between a driver process and the service. That covers `ATTACH` of a replacement frame object on the driver's inbox, `PEER_CLOSE` to the driver on netd's death, the driver's detach and `SHM_DETACH_TIMEOUT_MS` unmap of the old frame object, and `DRIVER_GONE` posted to the service. `DRIVER_GONE` (8) is no longer posted to a process. The bit stays reserved and is not reused. `ATTACH` stays for app exchanges and for the address page (below).
- The driver's own death and restart path. Death and restart become one path, netd's ("Service binary and respawn"). There is no "driver gone: exiting" case left in netd.

**Death and restart.** netd's exit or fault runs `driver_quiesce` first, as the IRQ object's owner, in `sys_exit_impl` after the switch to the kernel PML4 and before `vmm_free_pml4`. It masks the MSI-X entries, writes virtio status 0 and waits `VIRTIO_RESET_TIMEOUT_US` for a 0 readback, invalidates the domain's IOVAs and waits for the IOTLB, and invalidates the `NetInfo` snapshot. Then the service's exit-or-fault path runs: invalidate `NetAddr`, close every attachment, and retire the frame object if the kernel still holds the seat. The NIC is reset before the next netd maps it, and `DeviceAssign` gives it away only if that quiesce finished, with the status read back 0 and the invalidation complete. A NIC with any run on `dma_quarantine` from this death goes to no process: `NetInfo` and `NetAddr` stay `Errno.NoDev`, and networking stays down until reboot. A new owner gets what a first spawn gets: a new IRQ-owner record on the same IRQ object with its MSI-X entries unmasked, one MMIO capability per window, an empty DMA domain, a new link page, and a new address page. It gets no frame object, because the seat was handed over once, before the first death. It resets the device itself, as every bring-up does. A netd that dies before the handoff is a driver death: the kernel seat sees `NoDriver`.

**Boot.** The kernel spawns `/bin/netd` at step 2 of `RING1_DRIVER.md` section 9, where it spawns `/bin/virtio-net` today. netd gets the device grants, the link page, and the frame object. `DriverBoot` moves from the frame region to the link page, past `NetInfo` and `link_seq`, the bytes `NetPublish` samples, as `ServiceBoot` sits past the address record. The link page is netd's first shared mapping, at `DRV_RING_BASE`. A restart, which has no frame object, then boots the same way. The record's frame handle is 0 on a restart. netd brings the NIC up, publishes link generation 2, and parks before pid 1's yield returns (step 3, unchanged). Until the handoff, netd's stack does not run. Its loop moves frames between the device and the frame object exactly as `/bin/virtio-net` does: RX published to the kernel seat, TX consumed from it, `Yield` on a full RX ring.

**Unchanged.**

- The frame-seat handoff from the kernel ("Frame seat"). At step 6a the kernel spawns nothing. It writes `ServiceBoot` into a fresh address page, registers netd as the service, arms the gate, and enqueues the address handle as `ATTACH` on netd's inbox. `NetAttach` returns `Errno.NoDev` until netd is registered as the service, so the first `ATTACH` netd sees is that page. netd maps it, checks `ServiceBoot` at the address `ShmMap` returned, and sends its ready `NetPublish`. Steps 6b–6d run as today: DHCPRELEASE, the kernel stack stops, and the kernel's indexes go into the record before the call returns. netd then finishes the frame object. It sends every TX slot the kernel published, the DHCPRELEASE included, and passes every RX slot the kernel did not consume to its stack. Then it `CapRevoke`s the frame object. From then on there is no frame object, and the stack calls `Nic`. On a restart the kernel enqueues the address page's `ATTACH` before netd first runs, and the ready `NetPublish` returns at once with both seat indexes 0. One netd path covers both.
- `NetInfo` (224), now published by netd's NIC library on the link page, with the same seqlock, generation 2 first, and `NetPublish` as the only refresh. Once there is no frame object, a link `NetPublish` posts no `LINK` bit. netd knows its own link from the config interrupt.
- `NetAddr` (225) and the address record.
- The ring-3 app exchange, `NetAttach` (228), and `libnet`. Apps see no difference.
- D8: netd is a kernel-spawned CPL-3 process in its own PML4. `MAX_PROCS` stays 8. The driver's slot is freed. The cap of five app exchanges stays ("Ring-3 app exchange").

**Waits.** netd now blocks on IRQ and app-exchange events together, in one call: `DrvIrqWait` (220). It is `ShmWait` with the device's IRQ source added, over the same process wait set, and it already scans the inbox. netd no longer calls `ShmWait` (229). The call lists the app exchanges (at most five), and the frame object while the kernel holds the seat. With `out_cap` 8, the IRQ record, six sources, and one inbox record fit. `DrvIrqWait` today ignores `WaitRequest.deadline` and waits `DEVICE_WAIT_MS`. netd needs its protocol timers and its "check once", so under D9 `DrvIrqWait` reads the deadline as `ShmWait` does, in milliseconds from the call with 0 checking once, capped at `DEVICE_WAIT_MS` (1 s), the quiet-link backstop. `kernel/driver_stub.s` passes `DEVICE_WAIT_MS` where its cases relied on the fixed deadline. The PROC_REAP rule stays exact: netd parks in exactly one place. #4746's lint (`test_harland_ring_blocking.py`) changes to one entry, netd, whose one blocking call is `DrvIrqWait`. `ShmWait` in netd is then a failure like any other blocking call, and the virtio-net entry goes. `Yield`, `DrvMmioMap`, `DrvDmaAlloc`, and `DrvDmaFree` join netd's non-blocking set.

The implementation is PR 8 in `RING1_DRIVER.md` (#4875).

**As built (#4875).** Where the code made a choice the text above leaves open:

- **The NIC library.** `nic/src/virtio.ritz` is `VirtioNic`. netd maps the windows and allocates four DMA runs: each queue's rings at the largest size the driver programs (`VIRTQ_MAX_SIZE`), and the two 32-buffer pools. `VirtioNic.up` programs the device over them. An `RxFrame` or `TxFrame` token names the descriptor and the buffer. `tx_buffer` records the buffer as busy on its descriptor when it hands it out, so it is never handed out twice before the device returns it. `tx_burst` refuses a runt or a frame past the buffer and takes the buffer back. `kick` rings each doorbell that has something new, the RX queue's for buffers `rx_release` reposted and the TX queue's for submitted frames. A poll pass rings once per `TX_KICK_BATCH` frames; the re-arm rings a shorter tail. The driver never sets `VRING_AVAIL_F_NO_INTERRUPT`, so `irq_arm` only clears it, and a completion during the pass stays on the IRQ latch: the next `DrvIrqWait` returns at once, and netd needs no second RX poll. (#4876 changes this: "The drain loop" below.)
- **Building in place.** The stack builds each frame in a `TxFrame` the NIC handed out (`NetSvc.out_buf`), and `send_frame` submits it there. While every buffer is in flight or the pending-TX queue is not empty, the frame is built in the private buffer and copied: into the queue, or into a buffer when one is free.
- **The seat.** `system/src/seat.ritz` is netd's half of the frame object until the handoff, generic over `Queue`. It takes RX in bursts; a frame that finds the RX ring full stays on the NIC, not released, and goes first on the next pass. A TX slot with no free device buffer stays on the ring. `seat_hand_over` is the drain: the kernel's TX slots through the stack's send, then every RX slot from the kernel's `rx_read`, and any frame a full ring left on the NIC, through the stack. netd logs `[netd] seat taken: T TX and R RX frames from the kernel`.
- **The records.** `DriverBoot` is at `DRIVER_BOOT_OFF` (0x40) of the link page, the first cache line past `link_seq`. The address page is granted and not mapped. netd `ShmMap`s it when its `ATTACH` arrives and checks `ServiceBoot` there, at whatever address that returns. `ServiceBoot.frame` is 0, because `DriverBoot` names the frame object. App `ATTACH` records that arrive in the same wait as the address page are attached once the service runs.
- **The wait.** With every timer far off, netd's deadline is `WAIT_IDLE_MS`, which `DrvIrqWait` caps at 1 s. A quiet link costs netd one wake a second.
- **Death.** netd holds an IRQ capability, so its death retires each app exchange with `DRIVER_GONE`, not `PEER_CLOSE`. Apps detach on either. `driver_quiesce` records whether the reset read back 0 and nothing was quarantined (`drv_device_fit`, sticky). `DeviceAssign` refuses an unfit NIC and unmasks the MSI-X entries before the grants. The first netd is spawned at step 2 and detached, so its exit leaves no zombie.

**The drain loop (#4876).** A wake-up takes every frame that is waiting, up to a bound, not one. Taking one frame per wake-up means sleeping and being woken straight away, at a switch pair and a syscall each time. `NetSvc.service` (`system/src/netsvc.ritz`) is NAPI-shaped:

- **Mask, then drain.** The pass starts with `irq_mask`. On virtio-net that sets `VRING_AVAIL_F_NO_INTERRUPT` on both queues (a hint, so a stray interrupt is a wake that finds nothing); on the e1000e it clears the queue causes from `IMS`. The config vector, or OTHER and LSC, stays live. RX is then drained with `rx_burst` until it is empty.
- **The budget is a flush point, not a stop.** Every `RX_BUDGET` (64) frames, the replies so far leave: queued frames go into free buffers and one `kick` rings the doorbell. The drain goes on, so the first frame's reply is not held behind a long burst. One kick covers every reply of the batch.
- **Yield after `RX_FLUSHES` flush points.** At the fourth flush point (256 frames, a frame ring's worth) the pass stops with the interrupt still masked. `yield_due` is set, the wait's deadline is 0, so the wait only checks, and netd calls `Yield` after it. A flood cannot starve other processes, and the next pass drains on.
- **Re-arm, then check once more.** Otherwise the pass runs the timers and the app exchanges, rings one `kick` when the send batch is full (the re-arm rings a shorter tail), and arms the interrupt. Then it polls RX once more. A frame that landed while the interrupt was being armed may have raised none (virtio-net reads the flag when it uses a buffer; the e1000e's arm acknowledges `ICR`), so that poll takes it, masks again, and drains on. The arm's flag stores are fenced before that poll reads the used index.
- **TX completions wake netd only while a send waits.** `irq_arm` takes `IrqOn.RxAndTx` only while the pending-TX queue holds a frame; otherwise `IrqOn.Rx`. A reply that went out needs no wake-up to say so: the next `tx_buffer` reclaims its buffer. The TX side has its own re-arm race: a buffer a waiting send needs can complete while the interrupt is masked, raising nothing, and arming afterwards does not raise it. So after the arm a pass with sends waiting moves the queue once more, and arms again for what is left. Without it the queue would sit until the next RX or the backstop while new replies overflow it. This removes the second `DrvIrqWait` return per echo that the D9 entry counted (the TX completion), and the e1000e's TXQ0 wake.
- **One syscall per park.** The pass's `DATA`/`SPACE` notifies to the app exchanges go in the wait's own call, `DrvNotifyWait` (231, `RING1_DRIVER.md` "Wait and notify"), not one `ShmNotify` each before a `DrvIrqWait`. Before the handoff, the seat's `DATA` and `SPACE` go in it too, as one entry. A list the kernel refuses (a handle it already dropped) is posted one `ShmNotify` at a time and the wait made with none, so one stale handle cannot stop netd.

The host tests (`system/test/test_netsvc.ritz`, on `nic.loopback`, which counts masks and arms and can land a frame during an arm) cover the budget's flush point, the stop at the last flush point, the masked drain, the re-arm race and the TX arming. The kernel's done line carries `parks=` (the window's wait parks, each a wake-up), and `net_latency.sh` has a burst mode (`BURST=64`) that reports echoes per second and wake-ups and syscalls per echo ("Rollout").

### Polling on a dedicated core (#4877)

The netd the kernel starts runs on its own AP, and polls there. `SMP_USER.md` section 5 has the placement. This section covers what netd does on that CPU. The CPU goes with the NIC: the kernel pins the NIC to it (`proc/place.ritz place_pin_device`), and a marked service spawned with a DEVICE capability that has ASSIGN on the NIC (svcd's netd, `cpu = "service"`, at boot, and each live swap's successor) is homed there (`syscall/runtime/process.ritz service_home`), beside the netd it replaces. `ring1_take` grants a taker homed on the pinned CPU `Home.Pinned`, with the same poll budget the kernel netd had. Any other taker gets `Home.Shared`: `DriverBoot.poll_us` 0, so it parks after every pass. Either way `DriverBoot.cpu` is the taker's own home, and the MSI-X entries are re-aimed there when they point elsewhere. With no spare core nothing new is taken: at -smp 1 the pin is the BSP, so svcd's netd is `Home.Pinned` on cpu 0, where `netd_poll_us` is 0 and it parks after every pass, as the kernel's netd does there. At -smp 2 it polls on cpu 1 with the kernel netd's budget (75 µs idle, then a park); unmarked spawns keep off that CPU unless the BSP carries more, and another marked service shares it.

- **Placement.** The kernel spawns netd held (`process_spawn_program_held`: made, not started), grants it the NIC and writes `DriverBoot`. Then it aims the NIC's MSI-X entries 0-2 at the home CPU (`nic_msix_aim`) and starts netd there (`process_start_on`). The home is `place_pinned(-1)`: the last started AP, which nothing else is homed on. A pinned spawn that started at once would run netd on its AP before its link page existed. With the entries aimed at netd's CPU, the NIC's interrupt latches netd's IRQ object on the CPU netd runs on, with no cross-CPU kick. A restart goes to the same CPU. At -smp 1 the home is the BSP and nothing changes.
- **The record says how long to poll.** `DriverBoot.cpu` is the home, and `DriverBoot.poll_us` is `netd_poll_us(cpu, spin)` (`driver_abi/src/boot.ritz`). That is 0 on the BSP (park after every pass, as before), `NETD_POLL_US` (75 µs) on an AP, and `NETD_POLL_SPIN` (never park) under the `\harland\netd-spin` boot option (GRUB: `netd-spin`). A spinning vCPU costs its host a whole core for every test VM, and costs battery on a laptop, so spinning is never the default. netd logs where it runs and how: `[netd] polling on cpu 3: parks after 75 us idle`.
- **The poll loop** (`system/src/netd.ritz poll`, policy in `system/src/netpoll.ritz`). `NetSvc.poll` is `service`'s pass with the interrupt left masked. It masks only if a park armed it since. A busy pass rings `kick` when `TX_KICK_BATCH` frames have been submitted since the last doorbell, or `RX_REPOST_BATCH` buffers released. A shorter burst stays unannounced through the busy passes and rings on the next quiet pass, so one reply does not wait out the idle window for the park. The re-arm and `flush_doorbell` still ring a tail a quiet pass has not (the backstop when `netd-spin` never parks, and the park itself). A quiet pass with nothing held writes no register. The pass answers whether it found work: a frame received, sent or queued, an app request taken or an event posted. After each pass the `Poller` picks one of three steps:
  - **Spin**: poll again after a `pause`. The pass's app notifies go out as `ShmNotify` (`SYS_LOCAL`: no switch on netd's CPU). An ICMP echo costs no syscall at all.
  - **Check**: one `DrvNotifyWait` with deadline 0, every `POLL_CHECK_US` (100 ms), even while every pass finds work, and after any pass that finds svcd's request waiting on the control page (`Poller.asked`: a Freeze's deadline is 5 ms). Every live swap runs that path, since svcd's netd polls (above). Polling never sees what only a wait delivers: an `ATTACH` on the inbox, an exchange's `PEER_CLOSE`, the config interrupt of a link change.
  - **Park**: no work for a whole idle window. netd runs a full `service` pass, which re-arms the interrupt and checks RX once more, then makes the usual `DrvNotifyWait` with the protocol-timer deadline. The wake-up starts a fresh window.
- **What the BSP still does for netd.** Only forwarded syscalls: bring-up (`ShmMap`, `DrvMmioMap`, `DrvDmaAlloc`), `NetPublish` on a lease or link change, `CapRevoke` of a closed exchange, and its log lines. None is on the echo path. The kernel's own waits for netd (its first park, the ready publish) yield, and since #4877 `sched_yield` drains the mailbox, so a FORWARD that arrives meanwhile is served. A move off a CPU with no idle context makes one (`sched_move`), so the BSP can return a forwarded netd home before its own `sched_start`. Before that, netd's first forwarded call left it on the BSP for good.
- **The proof** is `tools/test_msix_boot.sh`'s vtd and e1000e boots (-smp 4). netd is on cpu 3 with the MSI-X aimed there. In the busy-BSP window (`\harland\netd-busy`, `net/netd_windows.ritz net_busy_bsp_window`) the BSP spins with interrupts off for 3 s while `tools/net_latency_wire.py` pings netd, and all 10 timed echoes must come back. Only an echo path that never needs the BSP can answer them. The shell boots (vtd-shell, e1000e-shell, e1000e-msi-shell) run the same window on svcd's netd once it has taken the NIC over and has a lease (`net_busy_taken_start`, owner `netd-busy-taken`), and check that svcd homed it on the CPU the kernel pinned the NIC to and that it polls there. `net_latency.sh` reports the same window as its `netd-busy` row, and takes `SMP=1` (the merged netd, on the BSP) and `SPIN=1`.

## What the kernel does today

`net_poll` in `kernel/src/net/stack.ritz` reads one frame from the NIC and hands it to the kernel's IPv4 host, `kernel/src/net/host.ritz`, which is built on the `netstack` codecs the service uses. The host checks a frame as the service does (Ethernet destination, IPv4 header checksum, total length and destination, ICMP and UDP checksums, DHCP option bounds). It answers an ARP request for its address, an ICMP echo request, and DHCP, server port 67 to client port 68. Every other frame is dropped: it has no TCP and no other UDP port. `net_ping` sends one echo request, and returns `Pinged.Resolving` when the next hop is not in the ARP table, having asked for it. The lease is `netstack`'s `DhcpClient`; the boot self-test paces its DISCOVER and its REQUEST until the ACK. The host keeps the address record the client's ACK gives it, without a DNS server: nothing in the kernel resolves a name.

Each protocol section below draws the service's receive path and send path. The caption names where the kernel's host is narrower.

## Service wait

Under D9 the one wait is `DrvIrqWait` (220), with the NIC's IRQ source added to everything below ("Drivers inside netd (D9)", Waits). After the handoff the frame object is not a source. An RX frame or a TX completion is the IRQ record. A pending send waits for a TX completion, not for `SPACE`. The rest of this section is the two-process wait as built.

The service parks with one `ShmWait`. The call lists the frame object and every live app exchange, at most five, one per app process, each with its own mask. `proc_wake(reason)` in `proc/table.ritz` marks every `PROC_BLOCKED` process with that reason runnable, so the service does not use a shared reason. Each holding process has one latch per object, created when the kernel inserts its handle. A notify posts to the peer's latch, including before the peer maps the object or waits on it. The process inbox is scanned on every wait, including a wait that lists no exchanges. The kernel does not read the service's private pending-TX queue. The service builds the pairs. One return copies every matching source that fits in `out_cap` and writes that number to `out_count`.

The call parks only when every listed source is idle and the inbox is empty:

- `DATA` is clear on the frame object's latch, which is an empty RX ring
- `SPACE` is clear, or the service left `SPACE` out of the frame object's mask because the pending-TX queue is empty
- `DATA` is clear on every app attachment in the list
- `LINK` is clear, and `PEER_CLOSE` is clear
- `DRIVER_GONE` is clear on the frame object's id
- the inbox has no `ATTACH` record
- the deadline is still in the future

The check runs under `cli` before the park. A notify that arrived while the service was still running is already on its latch, and the call returns every such handle instead of parking. A wake that matches nothing parks again until the deadline. The service includes `SPACE` only when the pending queue is non-empty and the TX ring has no free slot. A pending send that still fits is not a park: the service does not wait, it publishes. A free TX slot with an empty pending queue is idle, and `SPACE` stays out of the mask. The driver, after it stores its private TX `read_idx`, calls `ShmNotify` with `SPACE`. That wake carries no new frame and is how the pending send leaves. The service stores its private TX index before `ShmNotify` with `DATA`. That posts `DATA` to the driver's mapping, which is the driver's wake, including when the driver has not parked yet. An app does the same on its exchange: a request is `DATA` for the service, an event is `DATA` for the app. An app that posts `PEER_CLOSE` or `DRIVER_GONE` gets `Errno.Inval`, and the service stays attached.

Under D9 the paragraph that follows has no case left between processes. netd's death is the NIC driver's death, the one path in "Drivers inside netd (D9)". `ATTACH` still delivers app exchanges and, once, the address page.

`DRIVER_GONE` is latched on the service's mapping of the retired frame-object id. This cutover does not replace a dead driver. The service detaches and exits, and networking stays down until reboot. A wait that still names the old handle is not completed by some later object. Closing a peer latches `PEER_CLOSE` on that attachment only. The service detaches when it observes either bit. It does not ack a slot boundary first. `ATTACH` on the inbox is how a service with no exchanges yet learns a new app handle, and how a surviving driver learns a replacement frame object after this service exits.

## Ethernet demux

The RX ring delivers one Ethernet frame. The service checks the destination MAC: our MAC, the broadcast MAC, or a multicast group the NIC's filter admitted. A frame to a foreign unicast address is dropped. The service then switches on ethertype. ARP, IPv4 and IPv6 are the types the demux keeps; the service handles ARP, IPv4 and IPv6 (UDP, and the Neighbor Discovery advertisements that feed the neighbour cache, below).

On send, ARP and IPv4 hand the service a payload, a destination MAC, and an ethertype. The service writes the source MAC from the link snapshot, publishes one TX slot, and `ShmNotify`s `DATA` onto the driver's mapping. A full TX ring does not drop a frame that was already accepted, and it does not stop RX. The service keeps a pending-TX queue of depth 32, one virtio posted pool. While that queue has room, a send that finds the TX ring full is queued and the service returns to RX, timers, and app rings. When the queue is full, the new send fails to its caller and RX continues. The driver, when the RX ring toward the service is full, keeps draining TX. That is the ring-1 rule. Scheduling both sides is not enough on its own: if the driver waited only for RX space while the service waited only for TX space, both would stay blocked. The required test fills both rings at once and still fires a protocol timer on an otherwise idle link.

```mermaid
flowchart TB
  subgraph rx [Receive]
    rxIn[RX frame ring] --> mac[Destination MAC]
    mac -->|ours, broadcast or joined group| etype[Ethertype]
    mac -->|foreign unicast| dropMac[Drop]
    etype -->|0x0806 ARP| toArp[ARP]
    etype -->|0x0800 IPv4| toIp[IPv4]
    etype -->|0x86DD IPv6| toV6[IPv6 chain: UDP or NDP]
    etype -->|other| dropType[Drop]
  end
  subgraph tx [Send]
    body[Payload from ARP, IPv4 or IPv6] --> hdr[Source MAC from the link record]
    hdr --> txOut[TX frame ring]
    txOut --> kick[ShmNotify DATA]
  end
```

## ARP

The cache is private to the service. A packet whose sender MAC is a group's is dropped before anything is learned or answered: frames for one station would reach many. An ARP packet updates the sender's MAC when that IP is already cached. A request adds an entry only when the target protocol address is ours. A reply adds an entry only when a request for that sender IP is outstanding. An unsolicited reply does not create an entry, including one whose target is our address. RFC 826 would add that sender. This cutover does not, because an unsolicited reply is the cache-poisoning path. A packet that names some other target does not create an entry either. The kernel's host uses the same `ArpTable`, so it learns by the same rules. A request whose target is our address, and whose address record is configured, is answered with a reply to the sender's MAC. A reply that matches an outstanding request wakes the sends waiting on that next hop. In the kernel's host the waiter is `net_ping`, which returns `Pinged.Resolving` and expects its caller to ping again. The service keeps the pending send and finishes it when the reply arrives.

Pending sends are capped at 16 per next hop. The seventeenth is not queued. One request is in flight for that hop. The service retries it three times, one second apart. After the third retry with no reply, every pending send for that hop is dropped. An app datagram already accepted onto the request ring is included in that drop: the service increments `send_drops` and does not post `EV_ERROR` for `APP_SEND_TO`. A cache entry expires after 60 seconds without use. The next send starts resolution again. Today the cache has no timeout.

On send, a request is a broadcast Ethernet frame. A reply is unicast to the requester. The service sends a request when a next hop is missing. It does not invent a MAC.

```mermaid
flowchart TB
  subgraph rx [Receive]
    rxIn[ARP payload] --> learn[Update an existing entry]
    learn --> op{Operation}
    op -->|request for our address| reply[Add the sender and build a reply]
    op -->|reply for an outstanding request| wake[Add the sender and wake the pending send]
    op -->|other request or unsolicited reply| done[No new entry]
    reply --> txReply[Send the reply]
  end
  subgraph tx [Send]
    need[Next hop missing] --> req[Broadcast request]
    req --> txOut[TX frame ring]
    txReply --> txOut
  end
```

## IPv4

Receive accepts version 4. The header length is at least 20 bytes and no greater than the IPv4 total length. That total length, not the Ethernet frame length, is the end of the packet. Padding past it is ignored. The header checksum is checked, and a bad one is dropped. The kernel's host parses with the same `ipv4_parse`, so it checks both.

An IPv4 fragment, the more-fragments bit set or a non-zero fragment offset, is dropped before the protocol is read. IPv4 is not reassembled; IPv6 is (below).

While the address record is unconfigured, the only admitted packet is the DHCP bootstrap in the UDP section: UDP from port 67 to port 68 whose transaction matches. Once configured, the destination is our address or a broadcast. Other destinations are dropped. A packet whose source is a broadcast (255.255.255.255 or our prefix's) or a group address is dropped, configured or not: no station sends from one. A source of 0.0.0.0 is a DHCP client's and is kept. A /31 has no broadcast (RFC 3021). Today every well-formed IPv4 packet is demuxed, with no destination check.

Protocol 1 is ICMP and 17 is UDP. Protocol 6 is dropped on the first cutover named in the overview. The TCP section is the later milestone. Anything else is dropped.

UDP length must be at least 8 and no greater than the remaining IPv4 payload, and the parser stops there. A non-zero UDP checksum is checked, and a mismatch drops the datagram. A checksum of zero is accepted, which is the RFC 768 "no checksum" encoding. ICMP does not have that exception. A DHCP option length must fit the remaining DHCP payload. An option that does not fit drops the message. `dhcp_parse_options` today reads the length byte and the following data without that check.

Send chooses the next hop with `ip_get_next_hop`: the destination itself when it is on the local network, otherwise the gateway. No prefix, or no gateway, leaves an off-link destination unroutable. The next hop goes to ARP. The header checksum is computed in the service. The outgoing size is the MTU from the link snapshot, already clamped by the driver to `FRAME_MAX - 14`. The 2048-byte ring slot is the storage for one frame, not the packet size. A packet that does not fit that MTU is not sent. There is no IP fragmentation in this draft. TCP, in its own milestone, also caps a segment at the peer MSS.

```mermaid
flowchart TB
  subgraph rx [Receive]
    rxIn[IPv4 payload] --> ver[Version and header length]
    ver -->|bad| dropBad[Drop]
    ver -->|ok| sum[Header checksum]
    sum -->|bad| dropSum[Drop]
    sum -->|ok| frag{Fragment}
    frag -->|yes| dropFrag[Drop]
    frag -->|no| dest{Destination}
    dest -->|ours or broadcast| proto{Protocol}
    dest -->|DHCP bootstrap while unconfigured| toUdp[UDP]
    dest -->|other| dropDest[Drop]
    proto -->|1 ICMP| toIcmp[ICMP]
    proto -->|17 UDP| toUdp
    proto -->|6 or other| dropProto[Drop]
  end
  subgraph tx [Send]
    pkt[Packet from ICMP or UDP] --> mtu[Fit the link MTU]
    mtu --> hop[Next hop]
    hop --> arp[ARP]
    arp --> wrap[Ethernet to that MAC]
    wrap --> txOut[TX frame ring]
  end
```

## ICMP

Receive handles two types, and only after the ICMP checksum matches. A bad checksum is dropped. An echo request is answered with an echo reply, which is the peer-ping path in the kernel's `Host.on_icmp`, unless the IPv4 destination is a broadcast or group address, or the Ethernet destination is a group MAC, the broadcast one included. Those requests are not answered. An echo reply is matched to an outstanding request and recorded. The kernel's host records the sequence number of a reply that comes from the address it pinged, for a number it has sent (`SeqSet.note`). Every other ICMP type is dropped. Those two types are the whole handler in the kernel's host too, and it refuses a broadcast request by the same `icmp_should_reply`.

Send of an echo request builds the ICMP message, asks IPv4 for the next hop, and publishes the frame. Send of an echo reply uses `ip_get_next_hop` on the requester's IPv4 address, the same lookup a request uses. A remote requester is reached through the gateway. The reply does not use the request's Ethernet source MAC. `icmp_send_reply` does that today, and the service does not. The service does not send redirects, and it does not generate destination-unreachable in this draft.

```mermaid
flowchart TB
  subgraph rx [Receive]
    rxIn[ICMP message] --> kind{Type}
    kind -->|echo request| answer[Build an echo reply]
    kind -->|echo reply| note[Record the reply]
    kind -->|other| drop[Drop]
    answer --> hopReply[IPv4 next hop of the requester]
    hopReply --> txOut[TX frame ring]
  end
  subgraph tx [Send]
    ping[Echo request] --> hop[IPv4 next hop]
    hop --> txOut
  end
```

A ring-3 ping is an app request that becomes this echo request. The reply returns on the app exchange. That exchange is drawn in its own section. The ICMP diagram stops at the frame rings.

`APP_PING` is one in-flight echo for that request. The service consumes the request when it has validated the private copy, stores the request `read_idx`, and keeps the owed reply in private per-attachment state. It does not leave the request at the head of the ring. `PING_DEADLINE_MS` is 1000. The deadline starts once, when that echo frame is published to the driver, and it is not restarted. ARP resolution is not that timer. While the next hop is unresolved the ping is one pending operation on that hop, under the pending cap of 16. When ARP installs the entry, the service publishes one echo and starts the deadline. When the third ARP retry fails, the service posts one `EV_ERROR` with `Errno.Io` (-5) and does not publish an echo. A matching echo reply before the deadline posts one `EV_PING_REPLY`, whose `port` is the TTL an IPv4 reply arrived with. The deadline with no reply posts one `EV_ERROR` with `Errno.Io`. The attachment produces exactly one of those two events for that request id. A late reply after the error is dropped. When the attachment is an lx0 port, either event also drops the echo's masquerade mapping, so pings do not use up the port's `NAT_ADDR_CAP`. This kernel's errno set has no timed-out discriminant, and this cutover does not add one. There is no second echo for one `APP_PING` and no interval inside the service; an app that probes repeatedly (`ping -c N`) publishes a new `APP_PING` per probe. An `APP_SEND_TO` published behind the ping is consumed and can reach the TX ring while the echo is still in flight. The deadline bounds the owed reply, not the request ring.

What an lx guest can send through this path: ICMP echo requests, and no other ICMP. For IPv4 the service writes the whole message, so a guest, its kernel included, chooses the destination and up to 1472 bytes of data. It does not choose the type, the code, the identifier, the sequence or the source, which is its port's address on lx0 and the lease beyond it. An lx0 port's IPv6 ping is refused. The limited broadcast and unassigned lx0 addresses are dropped. One echo is in flight for each guest, so its rate is bounded by the peer's round trip. In the guest, `SOCK_DGRAM` ICMP is open to every group in `ping_group_range` and `SOCK_RAW` ICMP to root; a raw socket's message of any other type is `EPERM`, and it reads only the replies to its own echoes.

## UDP and DHCP

DHCP is a client inside the service, because the ACK is what writes the address record. It is not a ring-3 socket. While the address record is unconfigured, this bootstrap is the only IPv4 the service admits, and it is admitted on this path rather than by skipping the destination check.

The states are the ones `dhcp.ritz` already uses, named here with the RFC 2131 states they correspond to: idle (INIT), discover sent (SELECTING), request sent (REQUESTING), configured (BOUND), renewing at T1 (RENEWING), and rebinding at T2 (REBINDING). Discover and request are broadcast UDP from port 68 to port 67, except the T1 renewal, which is unicast to the selected server. Every state checks the transaction id, the client hardware address, and the packet layout. A message that fails those checks is dropped.

SELECTING and REBINDING may accept a new server, REQUESTING and RENEWING pin the selected server, and a valid rebind ACK from a second server refreshes the lease and the timers.

In SELECTING there is no selected server yet. A valid OFFER may be chosen, and option 54 of that offer becomes the selected server. The client then sends the REQUEST. In REQUESTING, an ACK or a NAK must name that server. A matching ACK writes the address record and enters BOUND. A NAK returns the client to idle and clears the address record. In RENEWING, only the selected server is accepted, and a valid ACK refreshes the lease, T1, T2, and the expiry without changing the server. In REBINDING, a valid ACK from a different server is accepted. Option 54 of that ACK becomes the selected server, and the lease and the timers refresh. Any other DHCP message is dropped. A NAK, which today is ignored, returns the client to idle and clears the address record.

Retransmission of discover and request starts at 4 seconds, randomized by one second either way, then doubles, and is capped at 64 seconds. That is the RFC 2131 client schedule. T1 defaults to half the lease when the ACK omits it, and T2 defaults to seven eighths. At T1 the client unicasts a request to the selected server. At T2 it broadcasts. At expiry the service clears the snapshot and returns to discover. Link down, `link_up` of 0 in the link snapshot, clears it and returns to idle. Off-link routing stays unavailable until a later ACK includes a router.

The client asks for options 1, 3, 6, 15, 42, 51 and 119. It keeps every DNS server option 6 lists and every NTP server option 42 lists, up to four each in the server's order, and decodes the option 119 search list, with option 15 as a one-name fallback. Those are what the address record publishes beside the address, gateway and netmask.

Any other UDP datagram is for a ring-3 port. Receive delivers it on the app exchange when an app has bound that destination port, and drops it otherwise. The kernel's host drops every non-DHCP datagram (`Host.on_udp`), so app delivery exists only in the service. Send of an app datagram wraps UDP, then IPv4, then Ethernet. DNS is `resolvd`, its own ring-3 service that is a client of this path ([`DNS.md`](DNS.md)).

```mermaid
flowchart TB
  subgraph rx [Receive]
    rxIn[UDP datagram] --> ports{Ports}
    ports -->|67 to 68| dhcp[DHCP client]
    ports -->|bound app port| appRx[App exchange]
    ports -->|unbound| drop[Drop]
    dhcp --> msg{Message}
    msg -->|offer after discover| save[Store the offer]
    msg -->|ack after request| publish[Write the address record]
    msg -->|nak| clear[Clear the address record]
    save --> req[Send DHCP request]
  end
  subgraph tx [Send]
    disc[DHCP discover or request] --> bcast[Broadcast UDP 68 to 67]
    appTx[App datagram] --> uni[UDP to the app's peer]
    bcast --> ip[IPv4]
    uni --> ip
    req --> bcast
    ip --> txOut[TX frame ring]
  end
```

The service stores only the options the ACK contains. A missing router leaves the gateway unset, and off-link destinations stay unreachable. A missing netmask installs no prefix, so only the host address is on-link. The QEMU user-net fixture supplies 10.0.2.2 and 255.255.255.0 when a test needs those values. Nothing invents them: the kernel's host takes its record from the same client, and a lease without a router leaves it no gateway to ping.

## UDP over IPv6

An `0x86DD` frame goes to `netstack/src/ipv6.ritz`'s `ipv6_chain`, which
walks past the extension headers and hands on the upper layer by next
header. UDP (17) goes to `udp6_parse`, TCP (6) to the connection table
(docs/TCP.md). ICMPv6 (58) is first tried as Neighbor/Router Discovery
(`ndp_parse`) and fed to the neighbour cache and SLAAC; an echo request
or reply, or an error, then goes to `icmpv6_parse`. Any other upper layer
and an ESP payload are dropped and counted.

A fragment joins its datagram in `netstack/src/ipv6_frag.ritz`'s fixed
table (RFC 8200 section 4.5, RFC 5722 overlaps dropped, a 60-second
timer). A completed datagram is rebuilt as one packet, its fragment's
next header in a fresh fixed header, and walked again, so it reaches UDP,
TCP or ICMPv6 like any other packet. A non-final fragment whose length is
not a multiple of eight is answered with a Parameter Problem.

netd sends the ICMPv6 errors RFC 4443 asks of a host: Port Unreachable
for a UDP datagram no attachment serves, and Parameter Problem for a
chain `ipv6_chain` rejects with a pointer (an unrecognised next header,
a bad extension header or option). It sends none for a packet that was
itself an ICMPv6 error, came from an unspecified or multicast source, or
went to a multicast group (except an option that asks for one), and at
most `ICMPV6_ERROR_RATE` (10) a second. A received Packet Too Big about a
packet netd sent lowers that destination's path MTU (RFC 8201, never
under 1280, for ten minutes): TCP connections to it shrink their segments
and resend, a new connection's MSS fits it, and a UDP send over it fails
to its sender, since netd does not fragment what it sends.

The IPv6 UDP checksum is mandatory (RFC 8200 section 8.1): it covers a
pseudo-header of the source and destination addresses, the payload
length and a zero, and a computed value of zero goes on the wire as
`0xFFFF`. A received zero is verified like any other value, so a wrong
or absent checksum drops the datagram with `UdpDrop.Checksum` and a
count. Mixed odd payloads are summed with the trailing zero byte the
pseudo-header requires.

The peer crosses the app exchange as `net_abi`'s family-neutral
`AppAddr` (`family`, sixteen wire bytes, IPv6 `scope_id`), not as a
four-byte IPv4 address; the IPv4 path stays byte-identical. A reply to
`EV_DATAGRAM` is sent from the destination address that arrived, so a
link-local or global IPv6 peer sees the address it addressed.

For IPv6 the next hop's MAC comes from the neighbour cache
(`netstack/src/neighbor.ritz`, #5372) when it holds a resolved entry.
QEMU's user network answers every on-link address itself behind one host
MAC, so an unresolved destination goes to
`SLIRP_GATEWAY_MAC` (`52:55:0a:00:02:02`). Before sending, netd solicits
an unresolved next hop (RFC 4861 section 4.3): one Neighbor Solicitation
to its solicited-node group, which resolves the next hop's MAC and, by
its Source Link-Layer Address option, tells the next hop this host's
(RFC 4861 section 7.2.3). The user network needs that second half -- it
holds the reply in its NDP table until it learns the guest's MAC -- so
the echo follows the solicitation. The QEMU fixture's router is `fe80::2`
behind that MAC, advertising the `fec0::/64` link with the gateway at
`fec0::2` and the DNS server at `fec0::3`.

## IPv6 address configuration

netd turns IPv6 on (`NetSvc.set_ipv6`) and configures it with
`netstack/src/slaac.ritz` (RFC 4862). Link up forms the link-local
address from an RFC 7217 stable identifier, keyed by a GetRandom secret of
its own (stable for the boot, a live swap included: netd has no store to
keep one across boots), and probes it at once: DAD's Neighbor Solicitation from `::` to
its solicited-node group. A router solicitation follows within a random
second, up to three four seconds apart, from the link-local address once
its DAD has finished. Each autonomous /64 a router advertisement carries
forms one more address, probed the same way; a tentative address is
never a source and is not answered for, and a Neighbor Advertisement for
it, or another host's probe, disables it. The lifetimes deprecate and
expire addresses, and netd's park wakes for them. Each IPv6 send takes
its source by RFC 6724 among the usable addresses
(`Slaac.pick_source`); with none, the send fails.

The advertisement's RDNSS and DNSSL options (RFC 8106) are netd's IPv6
DNS lease, kept until their lifetimes end. The address record carries it
beside the DHCP lease: `address6` (the preferred global address) and
its `prefix6_len`, `link_local6` once its DAD has finished, `router6`
(the most preferred default router whose advertised lifetime has not
ended, published only beside the link-local address), `dns6_count`
servers of `dns6`, and the DNSSL names in `search` when DHCP named none.
`/sys/net/eth0/addr6` lists the usable addresses and `/sys/net/eth0/dns6`
the RDNSS servers, one per line in RFC 5952 form; `/sys/net/ndp` lists
the neighbour cache. `ip addr`, `ip route` and `ip neigh` print both
families in iproute2's shapes, and `ip -4` / `ip -6` keep one. Under QEMU
slirp the router is `fe80::2`, the advertisement's link-local source;
`fec0::2` is slirp's host address, not a router.

## ICMPv6 echo over the app exchange

`ping -6` uses the same one-in-flight `APP_PING` as IPv4, but the
exchange carries what the app built. The request payload is a whole ICMPv6
echo request (`nettools/src/ping_cli.ritz` `build_echo_request`); netd
stamps this host's IPv6 source, rebuilds the pseudo-header checksum
(`netstack/src/icmpv6.ritz` `icmpv6_message_frame_write`), and sends it to
the peer's neighbour-cache MAC, falling back to slirp's host MAC. The
identifier and sequence in that message are what the reply must echo.

`EV_PING_REPLY` carries the whole received IPv6 packet. The app parses the
fixed header for the pseudo-header addresses and applies
`match_reply`'s source/identifier/sequence/checksum rule through
`match_packet_reply`, so a stray, late or duplicate reply is dropped. An
inbound ICMPv6 echo request addressed to this host is answered with
`icmpv6_echo_respond` (the addresses swapped, the checksum over the
reply's pseudo-header). The deadline, the one terminal event and the
`Errno.Io` timeout are the IPv4 path's.

## Wall clock (SNTP)

netd is the wall-clock service (AGAST #5288). The pure client is
`netstack/src/sntp.ritz`: the 48-byte RFC 4330 packet, the RFC 5905
four-timestamp offset and delay, and the NTP 32-bit-seconds era resolved
against the local wall clock. The caller supplies the clock and entropy
through `Clock` and `Rng`, so the host tests drive it on a fake.

The first query goes out when DHCP writes a lease, and then every 64
seconds; an unanswered query is retried after 4 seconds. The server is the
first address option 42 names; without one, `set_ntp_fallback` decides:
`NtpFallback.Server(ip)` asks that server, `NtpFallback.Router` (netd's
choice) asks the lease's router (option 3: QEMU's slirp gateway, or a home
router on a bridged LAN), and `NtpFallback.LeaseOnly` asks no one. A reply
is used only from
that address, with mode 4, version 3 or 4, a leap indicator other than 3, a
non-zero stratum and transmit timestamp, and an originate timestamp equal to
the request's randomized transmit; a rejected packet leaves the request
outstanding. The transmit timestamp's low 16 fraction bits are random
(RFC 5905 section 9), so an off-path guess at the nonce is hard and the send
instant moves by under 16 us.

netd reads CLOCK_REALTIME only when a query is due, never while one is
outstanding: on its AP that read is a forwarded `gettime` syscall, and the
poll path must not need the BSP ("Polling on a dedicated core"). The reading
is kept as an anchor with the monotonic instant it was taken at, and a reply
is dated at anchor + (TSC now - anchor TSC). That is exact, because the
kernel's wall clock is its RTC base plus the same TSC, so the time between a
query and its reply costs no syscall. The nanosecond conversion in
`system/src/tsc.ritz` scales whole milliseconds and the remainder separately:
the tick count times 10^6 leaves a u64 after about 102 minutes at 3 GHz.

netd hands the resulting Unix instant to `clock_settime` (95), which needs
`CAP_TYPE_CLOCK`; the kernel grants that to netd alone. The wall clock is
stepped when it has never been set, or when the offset exceeds 128 ms.
Harland does not slew: the wall clock is the RTC base plus the TSC, whose
drift over one poll interval is far below the threshold, so a smaller
offset is left for a later sample. A step logs `[netd] wall clock set
<unix-seconds>`, which `tools/test_ntp_boot.sh` checks against its host
fixture's known time.

## TCP

The TCP milestone's design is [`TCP.md`](TCP.md): the sans-I/O core in
`netstack/src/tcp/` (segment codec, per-connection state machine driven by
`on_segment`, `on_timer` and `on_app`, connection table), the app ABI's new
kinds, the send and receive buffers, the timers, ISN and ephemeral-port
generation, and the `libnet` stream API. This section keeps the milestone's
status and the service's place in the stack; `TCP.md` decides the rest.

TCP is not part of the first cutover named in the overview. The kernel's TCP arm returns 0 today, and it keeps returning 0 until the work below is its own change.

Before a stream is exposed to an app, all of the following are in place. This draft does not pick a retransmission interval or a congestion number. Those are part of that milestone, not of this cutover.

- An active connect completes only when a SYN-ACK arrives. A timeout fails the connect.
- An invalid segment is dropped and leaves the connection up. A valid RST drops the connection and tells the app. Those are not the same event.
- Sequence numbers and acknowledgements are checked, as in RFC 9293.
- Receive flow control follows what the app has consumed. The window opens when the app takes bytes, not when the segment arrives.
- Retransmission and congestion control follow RFC 9293 and RFC 5681.
- Half-close and TIME-WAIT are done before a close is reported as finished.

The diagram is that later path. The first cutover does not run it.

Receive, once the milestone exists. A SYN to a listening port answers SYN-ACK and remembers the handshake. An ACK that finishes a handshake marks the connection established and tells the app. Data on an established connection is delivered on the app exchange, in order. A FIN is acknowledged and the app is told the peer closed. A valid RST drops the connection and tells the app. An invalid segment is dropped and the connection stays. A segment for an unknown connection is dropped. A bad checksum is dropped. Today none of these steps run.

Send, once the milestone exists. An app connect emits a SYN. App data is segmented to the minimum of the link MTU and the peer MSS, after the TCP, IPv4, and Ethernet headers, then handed to IPv4. An app close emits a FIN. The service acknowledges peer data. A full TX ring uses the pending-TX queue from the Ethernet section. It does not stall RX.

```mermaid
flowchart TB
  subgraph rx [Receive]
    rxIn[TCP segment] --> known{Connection}
    known -->|SYN to a listener| synack[Send SYN-ACK]
    known -->|ACK completes handshake| est[Established]
    known -->|data in order| appRx[App exchange]
    known -->|FIN| finack[Send ACK and tell the app]
    known -->|valid RST| reset[Drop the connection and tell the app]
    known -->|invalid segment, unknown, or bad checksum| drop[Drop the segment]
    est --> appRx
  end
  subgraph tx [Send]
    connect[App connect] --> syn[Send SYN]
    data[App data] --> seg[Segment to the link MTU and the peer MSS]
    close[App close] --> fin[Send FIN]
    syn --> ip[IPv4]
    seg --> ip
    fin --> ip
    synack --> ip
    finack --> ip
    ip --> txOut[TX frame ring]
  end
```

The kernel drops every TCP segment. The arrows above are the later milestone. The first cutover does not run them.

## Ring-3 app exchange

An app does not map the frame rings and does not hold a device grant. It attaches to the service. The attachment is two SPSC rings plus an arena, with the same publication rule as the frame rings: fill the slot, release-store the index, then the wake. The slot is `AppDesc`, not `FrameDesc` and not a Zeus HTTP slot. The bytes below are the layout a ring-3 caller encodes and decodes.

App to service, on the first cutover named in the overview: `net_bind`, `net_send_to`, `net_recv_from`, `net_ping`, and `net_close`. The TCP milestone adds `net_connect`, `net_read`, `net_write`, and `net_close` on a stream. Service to app: data, peer-closed, and error. A ping from an app is `net_ping`, an exchange request that the ICMP path answers with one event. It is not syscall 61. The address record is not carried as a field of these messages. The app reads the kernel snapshot with `NetAddr`. Connect and byte-stream events belong to the TCP milestone. The service reads an app request the way the frame consumer reads a descriptor: one private copy, then validation of that copy.

Ring 0 grants the pages as `CAP_TYPE_SHM` and delivers the wake. The service holds that capability for its link page, its address page, and the frame rings while the kernel holds the seat. Under D9 it also holds the NIC's `CAP_TYPE_MMIO` and `CAP_TYPE_IRQ`. An app holds `CAP_TYPE_SHM` only for its own exchange. On Harland the wake is the scheduler, and it names one endpoint. The app blocks when its event ring is empty, with the same recheck the frame-ring consumer uses. The service does not block on one empty request ring. Its park is the multi-source wait above. The service gets no port I/O. Its BAR windows and the NIC's DMA domain are D9's grants. An app gets neither.

The app writes the request payloads and the request `write_idx`. The service reads a request and validates that private copy, then stores the request `read_idx`. A reply-producing request (`APP_BIND`, `APP_PING`, `APP_CLOSE`, and the reserved stream kinds) is consumed at that read. The owed reply stays in private per-attachment state until it is posted. It does not sit at the head of the request ring, so an `APP_SEND_TO` behind it is consumed while the reply is still owed. The service writes the event payloads and the event `write_idx`. The app reads them, validates, and then stores the event `read_idx`. The page is peer-writable, because those two indexes share a page. Each side validates the other's index and does not write it. A generic exchange handle has no `CAP_RIGHT_PUBLISH` and cannot call `NetPublish` or take the frame seat. `NetAttach` is what returns the handle. `CapGrant` is not how the app learns it.

Validation matches the frame ring. The payload offset comes from the slot. A bad length, a mismatched offset, or an occupancy above the depth is rejected and not dispatched. Request ids and socket handles belong to that attachment. An id from another attachment is rejected.

An app that stops consuming events fills its own event ring with datagrams. The service posts an `EV_DATAGRAM` only while one slot stays free for a reply, so the ring holds at most `APP_DEPTH - 1` datagrams. A datagram that does not fit is dropped, and that attachment's drop count increments. The service does not park on a full event ring. NIC RX, DHCP, and every other app keep running. One stalled app is not a park of the service. Owed replies are kept per attachment, at most 32. An attachment whose owed replies fill that is not drained until its app frees event slots, and while any reply is owed the service lists `SPACE` on that exchange and parks at most 100 ms, because an app frees event slots without a notify. When the app exits with requests still pending, the kernel marks the attachment closed and wakes the service. It does not read the request slots. The service drains that attachment and discards the requests. A restart into a reused process slot does not inherit the old rings or the old handles. The kernel creates a new attachment or the attach fails. It does not resume the previous one. A live swap is not a restart: a whole `DeviceAssign` from a frozen netd moves the server end of every live attachment to the new netd in the same call, the rings and their indexes untouched, and lists each in the new address page's `HandedExchanges` with the app's pid and its capture right (NETD_LIVE_SWAP.md section 3). The app sees no `PEER_CLOSE`.

```mermaid
flowchart LR
  subgraph appSide [Ring 3 app]
    call[net_bind net_send_to net_recv_from net_ping net_close]
  end
  subgraph exch [App exchange]
    req[Request ring]
    ev[Event ring]
  end
  subgraph svcSide [Ring 2 service]
    sock[UDP port or TCP connection]
  end
  call --> req --> sock
  sock --> ev --> call
```

One pair of rings per attached app, and one live exchange per app process. A second bind of a live port fails inside the service with `Errno.Exist` (-17) and does not allocate a handle; TCP and UDP number their ports apart, so one of each may share a number. One exchange has at most `MAX_ENDPOINTS` (16) live endpoints. A bind past that cap returns `Errno.NFile` (-23) and allocates no handle. A closed endpoint does not count. Handle numbers start at 1 and are not reused. At most `APP_EXCHANGE_CAP` (64, driver_abi's wait ABI) exchanges are live system-wide, and netd's `APP_ATTACH_CAP` is that number, so the kernel refuses the next `NetAttach` with `Errno.NFile` (-23) before netd would have to. A wait lists up to `WAIT_SOURCE_CAP` (72) sources and posts up to `WAIT_NOTIFY_CAP` (72) notifies: the frame object and every exchange. Each exchange is `APP_EXCHANGE_SIZE` of RAM; with none to be had `NetAttach` is `Errno.NoMem`. `tools/test_net_capacity_boot.sh` boots 64 apps holding 256 connections and checks both refusals. `NetAttach` (228) creates the `ShmObject` and returns the app's exchange handle. `ShmMap` (227) maps it. `CapRevoke` (41) drops the caller's handle and unmaps only that caller. An exchange has two parties, so that last revoke also retires it, as the caller's exit would: the other party's wait reports `EVENT_PEER_CLOSE`, and netd drops the app's ports, listeners and connections. The object's pages stay allocated while the other mapping is live. The wake word is the `u32` from the frame-ring layout.

The region is `0x835000` bytes (2101 pages). Indexes are monotonic `u64`. The request ring is `APP_REQ_DEPTH = 2048` slots of `APP_REQ_SLOT = 2048` bytes, so a 4 MiB publish fits in one ring. The event ring is `APP_DEPTH = 128` slots of `APP_SLOT = 32768` bytes, one jumbo TCP payload, so one received segment is one event. The event slot is `seq & 127`. A datagram is still capped by the link MTU and `FRAME_MAX`. The app's private copy is `APP_COPY_MAX` (2048 bytes). A stream event longer than that is copied from the slot and is not queued beside the datagrams. Each arena is 4 MiB. The descriptor blocks hold 2048 entries; the event ring uses the first 128. The region is still the kernel's exchange object. Each side keeps a private copy of the index it owns.

| Offset | Size | Contents |
|---|---|---|
| `0x0000` | `0x100` | Request `SpscCtrl`. The app stores `write_idx`. The service stores `read_idx`. `wake` is at `0x80`. |
| `0x0100` | `0x100` | Event `SpscCtrl`. The service stores `write_idx`. The app stores `read_idx`. `wake` is at `0x180`. |
| `0x0200` | `0x4` | The service's park word: awake or parked. Only the service stores it. |
| `0x0204` | to `0x0400` | Unused. |
| `0x0400` | `0x100` | Send limits: `AppSendLimit[MAX_ENDPOINTS]`, one per stream of the app: `handle` (`u32`, 0 for a free entry), four zero bytes, and `limit` (`u64`), the bytes the app may have written to the stream in all. Only the service stores them, `limit` before `handle`. |
| `0x0500` | to `0x1000` | Unused. |
| `0x1000` | `0x1A000` | Request descriptors. The live ring is `AppDesc[2048]`, the whole block. |
| `0x1B000` | `0x1A000` | Event descriptors. The live ring is `AppDesc[128]` at the start of the block. |
| `0x35000` | `0x400000` | Request arena. |
| `0x435000` | `0x400000` | Event arena. The region ends at `0x835000`. |

`AppDesc` is 52 bytes, little-endian, the endianness of this kernel. A reader copies it once into private memory and validates that copy. The payload copy uses only that copy's `length` and `arena_off`.

| Offset | Type | Field |
|---|---|---|
| 0 | `u16` | `kind` |
| 2 | `u16` | `flags`. `APP_F_NONE = 0`. Any other value is `Bad`. |
| 4 | `u32` | `id`. The library chooses it, starting at 1. The service echoes it. `0` is not a request id. |
| 8 | `u32` | `handle`. `0` in a request that creates an endpoint. Otherwise the endpoint the service assigned. `0` is never a live endpoint. |
| 12 | `u16` | `port`. Host endian, little-endian on this kernel. Local port for bind, remote port for send, peer port for a datagram event. The service swaps it when it builds or checks UDP. `addr` stays wire order. |
| 14 | `i16` | `status`. `0` in a request. `0` or a negative `Errno` in an event. |
| 16 | `u8` | `family`. `APP_ADDR_*`: 0 none, 1 IPv4, 2 IPv6. |
| 17 | `[3]u8` | `_af`. Must be `0`. |
| 20 | `[16]u8` | `addr`. The family's wire address: the four IPv4 octets then twelve zero bytes, or all sixteen IPv6 bytes. Zero when the call has no address. |
| 36 | `u32` | `scope_id`. The IPv6 link-local interface index, else 0. |
| 40 | `u32` | `length`. Payload bytes, `0..=32768`. |
| 44 | `u32` | `arena_off`. Must equal `(seq & 127) * 32768`. |
| 48 | `u32` | `_pad`. Must be `0`. |

Request `kind` values, written by the app:

| Kind | Value | Call |
|---|---|---|
| `APP_BIND` | 1 | `net_bind` |
| `APP_SEND_TO` | 2 | `net_send_to` |
| `APP_PING` | 4 | `net_ping` |
| `APP_CLOSE` | 5 | `net_close` |
| `APP_CONNECT` | 6 | reserved for `net_connect` |
| `APP_WRITE` | 7 | reserved for `net_write` |

Event `kind` values, written by the service:

| Kind | Value | Call that decodes it |
|---|---|---|
| `EV_DATAGRAM` | 16 | `net_recv_from` |
| `EV_PING_REPLY` | 17 | `net_ping` |
| `EV_BOUND` | 18 | `net_bind` |
| `EV_CLOSED` | 19 | `net_close` |
| `EV_ERROR` | 20 | any of the calls above |
| `EV_STREAM` | 21 | reserved for `net_read` |

`APP_CONNECT`, `APP_WRITE`, and `EV_STREAM` are names for the TCP milestone. The first cutover does not encode them in the tools below. A request of kind 6 or 7 is answered with `EV_ERROR` and `Errno.NoSys` (-38). It does not open a stream, and this draft still does not pick a retransmission interval or a congestion number.

`net_bind(port)` publishes `APP_BIND` with `handle` 0, `length` 0, and `family` `APP_ADDR_NONE`. Port 0 asks the service to assign a port in `49152..=65535` that is not already bound. Any other port is the requested local port. Ports 67 and 68 belong to the DHCP client. `net_bind` of either returns `Errno.Exist` and allocates no handle. The library waits for the event whose `id` matches. While it waits, it copies every event off the ring. A datagram goes to that handle's queue, whose depth is 32. The arriving datagram is dropped when the queue is full, and the library counts that drop. The datagrams already queued stay. A reply stays until the call with its `id` takes it, and it is not dropped to make room for a datagram. One attachment has one outstanding reply, pings and connects apart. The library does not publish a second `APP_BIND` or `APP_CLOSE` while one of those calls is waiting, nor a second `APP_PING` while an echo is in flight. `EV_BOUND` carries `status` 0, the new `handle`, and the bound `port`. `EV_ERROR` carries no handle. A second bind of a live port is `Errno.Exist`.

`net_send_to(handle, bytes, address, port)` publishes `APP_SEND_TO` with that handle, the remote port, the remote address, and the bytes at `arena_off`. `length` above 2048 is rejected in the library and is not published. So is a length above `mtu - 28` for an IPv4 peer or `mtu - 48` for an IPv6 peer, where `mtu` is the `NetInfo` value and the overhead is a header with no options plus a UDP header. `NetInfo` returning `Errno.NoDev` rejects the send the same way. The service checks the private copy, copies `length` bytes from that offset, and wraps them in UDP, IPv4, and Ethernet. The call returns when the request is on the ring. It does not wait for an event, and the service does not post `EV_ERROR` for it. A send the service cannot finish increments `send_drops`. A full request ring waits for `SPACE`, the same way a full frame ring waits.

`net_recv_from(handle)` publishes nothing. It returns the next datagram from that handle's queue. The returned bytes are the payload, the address, and the port from that private copy. `EV_ERROR` for the handle, or `PEER_CLOSE` on the exchange, ends the wait.

`net_ping(address)` publishes one `APP_PING` with `handle` 0, port 0, and the echo bytes in the arena. It waits for one event with that `id`. `EV_PING_REPLY` returns those echoed bytes, the peer address and, over IPv4, the reply's TTL. The library keeps the echo in flight apart from the one outstanding reply above, so a bind, a close or a stream call goes ahead while a peer has yet to answer. It does the same for connects, up to `CONNECTS_MAX` of them, each matched to its answer by `id`; the answer to an abandoned connect is a handle the library closes itself. `EV_ERROR` returns the status. A quiet peer, after ARP has resolved, is `Errno.Io` once `PING_DEADLINE_MS` has elapsed. That is the one terminal event. There is no count and no interval.

`net_close(handle)` publishes `APP_CLOSE` with `length` 0 and waits for `EV_CLOSED` with that `id`. While it waits, an `EV_DATAGRAM` for that handle is discarded and is not queued. Datagrams for any other handle are still queued. When `EV_CLOSED` is taken, the library drops that handle's queue, the bytes in it, and its drop counter. The handle is not live. A later `net_recv_from` or `net_send_to` on it returns `Errno.BadF` (-9) and does not publish. The service consumes `APP_CLOSE` when it reads it, frees the port, discards a datagram it has not yet posted for that handle, and posts no later `EV_DATAGRAM` for it. `EV_CLOSED` is the one terminal event. The process may then `CapRevoke` the exchange. Process exit detaches even if this call did not run.

A `Bad` slot, a length above 2048, a non-zero `flags` or `_pad`, or an `arena_off` that is not the slot offset, is not dispatched. The consumer advances its private index past it. An occupancy above the ring depth closes that attachment and does not kill the caller.

## Address publication

The address record is the lease. Its fields are the IPv4 address, the gateway, the netmask, up to four DNS servers in the order option 6 listed them, the domain search list, a configured flag, and a generation. The search list is stored in uncompressed DNS wire form (each name's length-prefixed labels and zero terminator, concatenated), decoded from option 119 or, when that is absent, option 15. The service is the only writer of that page. `dhcp_on_ack` is the write that sets configured. A NAK, expiry, or link loss publishes a cleared record, configured 0, with the generation advanced. A record with no lease also says whether one is due soon: `unanswered` is 1 once the DHCP message now out has passed its first retransmit (4 s +-1 s), after a NAK until the next discover, and while the link is down. The service publishes again when it changes, so a reader that wants the network waits only while it is 0 (`lx/lib/netlink.ritz`). The service reads its own page when it chooses a next hop. Apps do not map the page.

Readers do not trust the shared page across a fault, because a faulting service cannot clear it. The publication is the same seqlock as `link_seq`, including `fence()`. Ritz `seq_cst` atomics do not order the plain bytes against the generation by themselves. Generation 0 is unpublished. The first stable value is 2.

1. `atomic_store(@generation, even + 1)`. The first store is 1. An odd value means a write is in progress.
2. `fence()`. Without it the plain writes can become visible under the previous even generation.
3. Write the address bytes.
4. `atomic_store(@generation, odd + 1)`. The first stable value is 2.
5. `NetPublish` (226) with this page's `CAP_TYPE_SHM` handle. That call is the only refresh, the same syscall the driver uses for the link record.

The kernel's sample inside `NetPublish` loads the generation, copies the bytes, calls `fence()`, and loads the generation again. An odd value returns `Errno.Again` and leaves the previous snapshot. A matching even value of at least 2 commits the copy. Without the fence the copy can sink below the second load and a torn copy validates. The same host test named in `RING1_DRIVER.md` covers this writer when it can force the plain accesses onto the wrong side of the atomics.

`NetAddr` (225) copies that snapshot to the caller. Until the kernel has made a `netd` the service this boot (a handoff or a `DeviceAssign`; the boot self-tests' stubs do not count), it returns `Errno.NoEnt`: nothing will answer unless a `netd` starts, which lx uses to keep a guest's sockets local without waiting for a lease. From then on it returns `Errno.NoDev` while the generation is unpublished and after the service's exit or fault path invalidates the snapshot. After a restart, it keeps returning `Errno.NoDev` until the new process publishes. After the fourth death it returns `Errno.NoDev` for the rest of the boot. It does not return a zeroed record, and it does not read the shared page. After invalidation readers see configured 0. They do not keep the old gateway.

`NetInfo` (224) copies the link snapshot: MAC, link up, MTU, and device type. The struct has no address fields. An app that wants the lease calls `NetAddr`. An app that wants the MAC calls `NetInfo`. The two reads are different paths, which is why the placement diagram draws both. The service does not map the link object.

While the kernel still occupies the frame seat, its host's `cfg` (`kernel/src/net/host.ritz`) is the in-kernel copy of this record. At handoff the kernel clears it. It does not copy it into the service's page, and it does not start writing `NetInfo`. The frame-seat section is that handoff.

```mermaid
flowchart TB
  ack[DHCP ACK] --> write[Service writes the address record]
  nak[DHCP NAK, expiry, or link loss] --> clear[Service clears the record]
  write --> page[Published page]
  clear --> page
  page --> snap[Kernel snapshot on NetPublish]
  snap --> reader[NetAddr 225 copies address gateway netmask every DNS server and the search list]
  page --> route[Service reads the gateway for the next hop]
  link[NetInfo 224 reads the link record] --> mac[MAC link MTU device type]
```

A fault invalidates `snap` without a write from the service. The shared page may still hold the old bytes. Readers that follow `snap` see configured 0.

## Frame seat

One RX consumer and one TX producer. Ready is a state of the service, not a configured address. The service reaches it after it has mapped the frame rings and installed its wait, and before it starts DHCP. It publishes that state with `NetPublish` on the address page: generation 2, `configured` still 0. The kernel still holds the seat when that call runs. Later publishes of the same page update the lease and do not hand the seat over again.

`NetPublish` of that ready generation commits the snapshot and returns. It does not send DHCPRELEASE and it does not switch the seat. DHCPRELEASE at handoff is one best-effort attempt that may fail, and the frame-seat switch runs after `NetPublish` returns so a failed release does not stall the snapshot call.

After the syscall has returned, and while the kernel still owns TX, the kernel tries once to send DHCPRELEASE. The frame goes to the station the lease's ACK came from: the attempt does not use ARP, and does not wait for a second chance at a free TX slot. If it cannot be sent, the old lease is left to expire. The kernel then stops calling `net_poll`, resets its host (`net_stack_release`), and registers the service as the only RX consumer and TX producer. That switch runs whether or not the release was sent. The kernel does not copy its lease into the service's address page. That page has one writer. The kernel's private RX `read_idx` and TX `write_idx` at the switch go into the service's boot record before its `NetPublish` returns, and the service resumes both rings there: the self-test has already moved them past 0. The service starts DHCP from idle and writes the page itself. The in-kernel self-test runs DHCP while the kernel still holds the seat, before this handoff.

On service exit or fault the kernel invalidates the address snapshot, marks each app attachment closed, and wakes that app's endpoint. It retires the frame object instead of resetting its indexes. A replacement service is a new object and is created without waiting for the driver. The kernel maps it into the new service before that process runs, and enqueues the driver's new handle as `ATTACH` on the driver's inbox. Both indexes start at 0. The driver publishes on the new object only after that wait returns the handle. The new service publishes only on the handle from its entry arguments. The driver detaches from the old object when it observes `PEER_CLOSE`. If it has not detached within `SHM_DETACH_TIMEOUT_MS`, the kernel unmaps it. A later load or store of that virtual address is a user fault and kills the driver. The fault is not restarted on the new object. The kernel does not read app request slots. A driver that still holds the old mapping may finish a copy it has already made into private memory. It must not publish on the retired object. Apps see `PEER_CLOSE` and a cleared lease. Bytes left in an app ring are abandoned with the attachment. The backing pages stay allocated until every mapping has detached or the timeout has unmapped it. Driver death is not this path. The service exits on `DRIVER_GONE`, and this cutover does not start another driver.

The replacement service is `/bin/netd` again, started by svcd (Placement). The kernel creates no replacement frame object. Until the next netd registers, `NetAddr` is `Errno.NoDev`.

In-flight device buffers stay the driver's. The frame rings are CPU memory. Resetting an index does not free a DMA page.

Under D9 the handoff is the frame object's last use. The kernel still writes its indexes into the record, and netd drains what the kernel left: it sends the TX slots and passes the RX slots to its stack. Then it revokes the object. The exit-or-fault path above then has no surviving driver to post `PEER_CLOSE` or `ATTACH` to, and no replacement frame object to create. It runs `driver_quiesce`, invalidates `NetAddr` and closes the attachments; the next netd is one process, its NIC reset first ("Drivers inside netd (D9)", Death and restart).

## Constraints carried from the ring-1 seam

The kernel is only the first consumer of the existing SPSC frame rings. The ring-2 service later takes that seat. `FrameDesc` does not change: length, flags, arena offset, depth 256, 2048-byte frames, virtio header stripped before publish and added by the driver on the way out.

`ARCHITECTURE.md` describes IPC as the kernel flipping page-table bits per call, with no data copy. This draft uses the same persistent SPSC rings as `RING1_DRIVER.md`. A message does not edit page tables and does not shoot down the TLB. PR 1 of that design records the departure. This draft does not edit `ARCHITECTURE.md`.

The virtio descriptor, avail, and used rings are the device DMA queue inside the ring-1 driver. They are not the service's dataplane. `ipc/channel.ritz` is a copied kernel queue. It is not the frame path and it is not the app exchange.

The service is not given port I/O. IOPL stays 0. There is no I/O bitmap. Queue registers and the BAR stay with the ring-1 driver, which under D9 is netd's NIC library.

## What this draft leaves in place

Per-device DMA domains, `munmap` of the driver windows, page-granular MMIO, the unpublished `link_seq`, and the self-test deadline are specified in `RING1_DRIVER.md`. They are prerequisites of the first virtio cutover. This draft does not retune that self-test. Whichever consumer owns the rings runs the DHCP window, and that wait already has a deadline.

svcd owns the restart policy for `netd` (Placement, "Service binary and respawn"); the kernel has none.

The kernel does not restart a dead ring-1 driver in this cutover. The frame-seat section covers that case. Under D9 the driver is restarted with netd, after the NIC reset, within netd's budget.

The 21 per-CPU and syscall-stack checks exercise the current kernel. The handoff is implemented (AGAST #4744: `kernel/src/net/ring1.ritz` `net_seat_handoff`), and so is the exit-or-fault path (AGAST #4745: `kernel/src/syscall/runtime/process.ritz` `sys_exit_impl`; under D9, #4875, `driver_quiesce`). The next netd takes the NIC with `DeviceAssign` (`syscall/runtime/device.ritz`). `tools/test_msix_boot.sh`'s shell boots check that takeover on each NIC kind, and `tools/test_netd_crash_boot.sh` crashes netd under traffic.

## Userspace interface

The calls below are what a ring-3 application uses. They are library calls on the app exchange, in `projects/harland/libnet/` on the `net_abi` records, and they encode and decode the `AppDesc` bytes in the ring-3 app exchange section. They are not new socket syscalls, and `net_ping` here is not syscall 61. The host example in `stack_example/` invokes these same names.

Datagram, the first cutover:

- `net_bind(port)` publishes `APP_BIND` and returns the handle from `EV_BOUND`. The handle is not the port.
- `net_recv_from(handle)` decodes the next `EV_DATAGRAM` for that handle and returns the payload, the peer address, and the peer port.
- `net_send_to(handle, bytes, address, port)` publishes `APP_SEND_TO` and returns when that request is on the ring. A length the link cannot carry is rejected before that publish.
- `net_ping(address)` publishes one `APP_PING` and returns the payload of the matching `EV_PING_REPLY`. No reply within `PING_DEADLINE_MS` returns `Errno.Io`.
- `net_close(handle)` publishes `APP_CLOSE`, discards that handle's queued datagrams, and returns after `EV_CLOSED`.

Stream, the TCP milestone, named now so the path is one stack:

- `net_connect(address, port)` returns a stream handle after the handshake.
- `net_read(handle)` returns the next stream bytes in order.
- `net_write(handle, bytes)` queues those bytes.
- `net_close(handle)` half-closes.

No HTTP or TLS is defined on top of these calls. DNS is the separate ring-3 service `resolvd` ([`DNS.md`](DNS.md)), which uses `net_send_to` and `net_recv_from`.

### Datagram receive

Under D9 the two paths below lose their frame-ring hop. The NIC library strips the virtio header, and `rx_burst` hands the stack the frame in the device buffer, with no `ShmNotify` and no second copy. On send, the stack builds the frame in a `TxFrame` and calls `tx_burst` and `kick`. The app side is unchanged. The text below is the two-process path as built.

A device RX buffer holds a virtio-net header and one Ethernet frame. The ring-1 driver strips the virtio header, checks the frame length, and writes the Ethernet bytes into the RX arena. It stores the RX `write_idx`, then `ShmNotify` with `DATA`. The ring-2 service's `ShmWait` returns that frame object among every hot source. The service checks the destination MAC, the ethertype, the IPv4 header and its checksum, the IPv4 total length, the UDP checksum when it is non-zero, and the UDP ports. Bytes past the IPv4 total length are padding and are not part of the UDP datagram. Header checks run on the private copy of the frame. When the destination port matches a `net_bind` and the event ring still has its reply slot free, the service copies the UDP payload into that app's event arena, stores the event `write_idx`, and `ShmNotify` with `DATA`. A datagram that would take the reply slot is dropped and counted. `net_recv_from` returns those payload bytes. The bytes the application reads are the bytes that followed the UDP header in the device buffer.

### Datagram send

`net_send_to` writes the application bytes into the request arena, stores the request `write_idx`, and `ShmNotify` with `DATA`. The service wraps those bytes in UDP, IPv4, and Ethernet, using the source MAC from `NetInfo`. It stores the TX `write_idx`, then `ShmNotify` with `DATA`. The driver wakes, checks the descriptor, and builds a device TX buffer: a virtio-net header followed by that Ethernet frame. The application bytes are inside that frame. If the TX ring was full, the bytes waited on the pending-TX queue until a `SPACE` notify, with no dependence on a new RX frame.

### Stream receive

The same driver path delivers the Ethernet frame. The service recognizes TCP, checks the sequence number against the established stream, and copies the in-order payload to the app event. `net_read` returns those bytes. An invalid segment is dropped and `net_read` is not woken with it. This path is the TCP milestone. The first cutover does not run it. The host example still traverses it, because the call names are part of this interface.

### Stream send

`net_write` writes the application bytes into the request arena and notifies the service. The service segments them to the minimum of the link MTU and the peer MSS, after the TCP, IPv4, and Ethernet headers, and publishes one or more TX slots. The driver adds the virtio-net header. The device frame carries the application bytes. `net_connect` is the earlier handshake on the same rings, and it is not part of the first cutover.

```mermaid
sequenceDiagram
  participant Dev as Device
  participant Drv as Ring 1 driver
  participant Svc as Ring 2 service
  participant App as Ring 3 app

  Dev->>Drv: RX buffer, virtio header plus Ethernet
  Drv->>Svc: RX ring DATA, Ethernet only
  Svc->>App: event DATA, UDP payload or TCP stream bytes
  App->>App: net_recv_from or net_read
  App->>Svc: net_send_to or net_write, request DATA
  Svc->>Drv: TX ring DATA, Ethernet
  Drv->>Dev: virtio header plus Ethernet, app bytes inside
```

## Ring-3 tools

The first cutover runs five ring-3 programs. They live in `projects/harland/nettools/` (`dig` in `projects/dns/harland/`) and link `libnet`. Each program calls `NetAttach` (228), `ShmMap` (227), and `NetAddr` (225), then the library calls above. `NetAttach` or `NetAddr` returning `Errno.NoDev` (-19) ends the program before it publishes a request. The programs do not add a socket syscall. `udp-send` and `udp-recv` stop at one datagram; `ping` probes until `-c N` or Ctrl-C; `dig` runs one lookup; and `udp-echo` runs until it is killed. HTTP and TLS stay above this cutover. DNS is also the separate ring-3 service `resolvd` ([`DNS.md`](DNS.md)), a client of `net_send_to` and `net_recv_from`; `dig` is the user-facing client of the same calls.

`udp-send` binds local port 0, so the service assigns a port in `49152..=65535`. It publishes one `APP_SEND_TO` for the address, port, and payload it was given, waits until that request is on the ring, then `net_close`.

`udp-recv` binds the local port it was given. It waits for one `EV_DATAGRAM` on that handle, prints the payload and the peer address and port from that descriptor, then `net_close`.

`ping [-6] [-c N] <address>` sends one `APP_PING` a second and prints each reply's payload length, peer, sequence and round-trip time (`N bytes from A: icmp_seq=S time=T ms`). An IPv6 literal (or `-6`) pings over ICMPv6, whose request message the tool builds and netd frames. A probe with no reply by its deadline prints `no reply for icmp_seq=S`. `-c N` stops after N probes and ends with the transmitted/received/loss line and the rtt min/avg/max line; with no `-c` it runs until Ctrl-C, which the console delivers to the foreground tool as status 130. Exit status is 0 if any reply arrived, 1 if none, and an attach failure exits its errno (NoDev is 19). Time is `CLOCK_MONOTONIC` (`ritzlib.timer`), not a count of poll rounds, and the tool parks in `ShmWait` between replies. Each probe is a separate `APP_PING`, and netd's fresh ICMP identifier per echo plus libnet's request id match a reply to its own probe, so a late reply to the previous probe is dropped rather than taken for the next one's.

`dig [@server] [-p port] [-x addr] [+short] [+timeout=N] [+tries=N] [+tcp] [+ignore] name [type] [class]` is the DNS lookup tool (AGAST #5123). Its command line, wire codec and report are `projects/dns`; the Harland tool supplies the transport. An `@server` token is used as given, else the DHCP lease's DNS servers from `NetAddr` (225) are tried in order, each with `+tries` attempts of `+timeout`. Every exchange binds port 0, sends one `APP_SEND_TO`, parks in `ShmWait` and drains `net_recv_from` until the monotonic deadline, accepting only a datagram whose source, ID and question match, then `net_close`s. Query IDs come from `GetRandom` (232). A truncated (TC) answer is asked again over TCP, as dig does: a libnet `TcpStream` to the same server carries the query as one length-prefixed frame (RFC 7766), with the same `+tries` and `+timeout`, and the report says `;; Truncated, retrying in TCP mode.` and `(TCP)`. `+tcp` starts on TCP; `+ignore` keeps the truncated answer, which prints `;; Truncated` and exits 9. Exit 0 is an answer, 9 no reply or a truncated one, 10 an internal error.

`udp-echo` binds the port it was given, or 7 with no argument, and sends every datagram it receives back to its sender's address and port. It runs until it is killed. It is the app end of the UDP round trip in Rollout: the kernel spawns it with no argument. While it waits for a datagram or a bind reply it parks in one `ShmWait` (229) on its exchange (`libnet/src/attach.ritz` `wait_data`), not a yield loop, and it prints nothing per datagram, so a round trip costs only the path's switches and syscalls.

A second bind of a port that is already live fails inside the service with `Errno.Exist` (-17). The program exits non-zero and holds no new handle.

### Reaching the guest from the host

Outbound works because the guest starts it: an echo to the gateway or an internet host is proxied by slirp, which answers as if the guest sat behind NAT. Inbound does not, and the difference is in QEMU, not netd. The guest's `10.0.2.15` is slirp's private address inside the QEMU process and no host interface is on `10.0.2.0/24`, so a host packet to it follows the host's own route and never enters QEMU. Inbound traffic needs an explicit forward, and slirp's `hostfwd` grammar is `[tcp|udp|unix]:...-...` only; `guestfwd` is TCP only. Measured on QEMU 10.2.1 / libslirp 4.9.1 (2026-12-01), `-netdev user,hostfwd=icmp:...` stops QEMU at startup with `Invalid host forwarding rule ... (Bad protocol name)`. There is no ICMP forward, so a host `ping` to the guest cannot work on a QEMU user network. That is the harness, not the guest: `NetSvc.on_icmp` answers an echo request with an echo reply (`system/src/netsvc.ritz`), and the wire in "Rollout" pings it.

The supported inbound paths are:

- **UDP or TCP `hostfwd`** to a guest service: a datagram or connection the host sends to `127.0.0.1:PORT` is re-originated in the guest as `10.0.2.15:PORT`. `shell_session.py --net` (`test_msix_boot.sh`'s vtd-shell boot) is the reachability check: the host sends through `hostfwd=udp`, slirp binds the host port, and the guest's `udp-recv` prints the datagram. TCP is in QEMU's grammar, but no guest service listens until netd's TCP milestone, so the check is UDP until then.
- **A Layer-2 peer** for ICMP and any other protocol: put the NIC on a QEMU hub with a `-netdev dgram` or `socket` peer (the Rollout wire: `tools/net_latency_wire.py` ARPs for `10.0.2.200` and sends echo requests), or a tap/bridge. These inject frames, so every protocol works, but the peer is host-local and they are not hostfwd rules.

A container adds a hop, not a protocol: publish the same `hostfwd` port from the container, and the container-to-guest hop is still slirp's `hostfwd`. An EC2/ENA boot is different: the guest holds a real VPC address and a peer pings it directly (`boot-logs/README.md`).

## Rollout

The performance gate in `RING1_DRIVER.md` Rollout measures this service against the in-kernel stack before it builds further. `projects/harland/tools/net_latency.sh` runs it (`make -C projects/harland net-latency`; the script's header lists the knobs). It is local only and is not a CI step. Each run records its own date, host, and accelerator.

### 2026-11-27: ICMP echo (AGAST #4768)

**Setup.** Host huburght: WSL2 with nested KVM (`-accel kvm`), 12 CPUs, load average about 18 from other rooms' gates during every run. The machine is q35 with the split irqchip, `-cpu Haswell-v1 -smp 4 -m 2G`, and a modern virtio-net (`rx_queue_size=1024`). The in-kernel boot has no IOMMU, so it is untranslated. The ring boot adds `intel-iommu` and `iommu_platform=on`, which a ring-1 driver needs. The NIC sits on a QEMU hub with slirp, which serves DHCP, and a `-netdev dgram` port. The other end of that port is `tools/net_latency_wire.py`. It answers ARP for 10.0.2.200 and sends 20 warm-up echoes, then 200 timed ones. It sends one echo at a time, 10 ms apart, with a 56-byte body, and times each echo on the host from send to reply. This needs no root and no tap. The ESP carries `\harland\net-selftest` and `\harland\net-responder`. The kernel opens a 10 s window on each owner (`kernel/src/net/latency.ritz`) and logs the window's process switches, page-table loads (CR3), and syscalls. Three owners answer:

- **in-kernel**: `virtio_net_init` and the kernel stack. 0 processes are in the path.
- **kernel-ring**: the CPL-3 `/bin/virtio-net`, with the kernel stack (pid 1) still in the frame seat. This is the self-test window, before the handoff.
- **netd**: the CPL-3 driver and `/bin/netd`, after the seat handoff. Pid 1 sleeps on its wait set for the window, so the window's switches are the echoes'.

**wire-floor** pings slirp's gateway over the same hub with no guest in the path. It is QEMU's and the host's share of every RTT.

**Results.** Three rounds on the final kernel, in µs. "Slow" counts the echoes over 10 ms out of 200.

| owner | min | median | p99 | slow | switches/echo | CR3 loads/echo | syscalls/echo |
|---|---|---|---|---|---|---|---|
| wire-floor | 150 / 109 / 143 | 310 / 267 / 255 | 2531 / 1537 / 2188 | 0 / 0 / 0 | – | – | – |
| in-kernel | 535 / 434 / 400 | 769 / 664 / 644 | 32509 / 14549 / 27110 | 3 / 3 / 3 | 0 | 0 | 0 |
| kernel-ring | 434 / 656 / 423 | 854 / 1688 / 888 | 22757 / 28675 / 22804 | 3 / 21 / 3 | 4.00 | 4.00 | 5.3 |
| netd | 681 / 792 / 746 | 1045 / 1548 / 1003 | 2120 / 11728 / 2026 | 0 / 4 / 0 | 4.03 | 4.03 | 7.4 |

Two more runs agree. At a 20 ms interval the medians are 694, 953, and 1021 µs. At 600 echoes they are 678, 647, and 1411 µs. Every echo got its reply in every run. Round 8's kernel-ring row and the 600-echo run's netd and floor rows were taken while the host was busier. Use the quiet rounds for the comparison.

**Reading.**

- **The gap.** Subtract the floor's median from each owner's median for the guest's share. In the quiet rounds that is about 400–460 µs in-kernel, 550–630 µs on kernel-ring, and 735–750 µs on netd. The CPL-3 driver plus netd adds about 300 µs to an echo, roughly 1.6–1.9× the in-kernel stack's share. The minimums show the same gap, 250–300 µs.
- **Where the gap comes from.** Every ring-path switch loads another page table: switches equal CR3 loads in every window. An echo costs 4 switches on both ring owners, from idle to the driver, to the seat, back to the driver, and back to idle. The seat is pid 1 or netd, and both have their own page table. So the driver alone adds 4 switches and about 100–200 µs (in-kernel to kernel-ring), or about 25–50 µs per switch with the driver's work included. The move from the kernel seat to netd adds no switches but about 150–200 µs and 2 syscalls per echo: netd's wait and notify, and its own processing. On this host, netd's path costs as much as the switches do.
- **The tail.** The in-kernel p99 is not comparable. Both kernel-stack windows stall for 15–45 ms at the same echoes every run: the 27th, 91st, 219th, and 475th of the boot. The gaps double (64, 128, 256). The stall follows the packet count, not the time: it lands on the same echoes at 10 ms and 20 ms intervals. No frame crosses the wire at those points (the wire traced every frame), and netd never stalls there. Something in the kernel stack's per-frame path stalls at doubling frame counts. The cause is not found. Leave out those 3 or 4 echoes and the kernel windows' p99 is about 1.5 ms, under netd's 2.0–2.1 ms in the quiet rounds.
- **The levers**, in order:
  1. **Merge the driver and netd into one process.** The kernel-ring numbers bound this: 2 of the 4 switches go, worth about 50–100 µs of the 300 µs gap here.
  2. **Cut netd's syscalls per echo, and batch per wake-up.** This is the other half of the gap. At one echo in flight there is nothing to batch, so it would help throughput more than this test's latency.
  3. **PCID.** It cannot be measured on this host, because the CPU QEMU exposes has no PCID. The mechanism landed under #4878 (tagged CR3, INVPCID invalidation, CPUID-gated with the plain-CR3 fallback; `SMP_USER.md` §3 "PCID"); a latency run on a PCID-capable host has not been made.
  4. **Polling on a dedicated core.**

**Decision.** Whether a gap of about 300 µs (1.6–1.9× the guest's share) under nested KVM matters is Aaron's call, flagged on #4768. Decided 2026-11-27 (M2.9b, #4872). Lever 1 is D9, network drivers inside netd ("Drivers inside netd (D9)", #4875). Batching is #4876. Polling on a dedicated core is #4877, after APs run user processes (#4874). PCID's mechanism landed (#4878); it is not yet measured. Each landed lever adds its own dated entry here.

**UDP round-trip**: the next entry.

### 2026-11-27: UDP round trip (AGAST #4768)

**Setup.** As in the ICMP entry, on the same host, with one more owner on the ring boot. Right after netd's window, pid 1 spawns `/bin/udp-echo` (nettools, port 7). It waits 500 ms for the bind, then opens a fourth window, **netd-udp**, on netd's address (`kernel/src/net/ring1.ritz` `net_latency_udp_window`), and reaps `udp-echo` when the window closes. The wire (`--udp 7`) sends a 56-byte datagram from 10.0.2.200:40000 with a real UDP checksum, which netd verifies. It times each datagram from send until the same bytes come back from port 7: 20 warm-up, then 200 timed, one at a time, 10 ms apart. The path is the CPL-3 driver, netd and an app, which is the whole ring path. `udp-echo` parks in `ShmWait` between datagrams and prints nothing, so the counts are the path's own. An idle run (`COUNT=0 WARMUP=0`) gives each window's baseline without traffic: 2 switches and 97 syscalls on netd, and 22 switches and 107 syscalls on netd-udp, from `udp-echo`'s 1 s park deadline. The per-round-trip counts below subtract it.

**Results.** Four rounds on the final kernel, in µs, with ICMP on the same boots for comparison. The host's load average was 8–21 from other rooms' builds throughout, about half to all of the ICMP entry's 18. "Slow" counts round trips over 10 ms out of 200. Every datagram and every echo came back in every round.

| owner | min | median | p99 | slow | switches/rt | CR3 loads/rt | syscalls/rt |
|---|---|---|---|---|---|---|---|
| wire-floor | 118 / 135 / 141 / 124 | 252 / 305 / 306 / 522 | 4678 / 4987 / 9818 / 10275 | 0 / 1 / 2 / 5 | – | – | – |
| in-kernel (ICMP) | 533 / 474 / 547 / 483 | 787 / 753 / 917 / 955 | 21530 / 19990 / 25512 / 15981 | 3 / 4 / 4 / 3 | 0 | 0 | 0 |
| netd (ICMP) | 929 / 669 / 784 / 994 | 1473 / 1478 / 1436 / 1477 | 7773 / 16442 / 5786 / 4780 | 0 / 4 / 0 / 1 | 4.02 | 4.02 | 6.9 |
| netd-udp | 1002 / 1107 / 1137 / 1091 | 1653 / 1626 / 1790 / 1874 | 4984 / 8095 / 9019 / 14633 | 0 / 2 / 1 / 6 | 7.00 | 7.00 | 11.9 |

The counts barely move between rounds: netd-udp logged 1557–1561 switches and 2717–2722 syscalls per window.

**Load, not a regression.** netd's ICMP median is about 1.45 ms here, against about 1.0 ms in the ICMP entry. In the same hour, an A/B build of that entry's commit (`d083d7962`) gave 1588 µs, so the rise is the host's load. Compare rows inside one boot, not across entries.

**Reading.**

- **The app hop.** On the same boot, a UDP round trip through `udp-echo` costs 150–400 µs more at the median than an ICMP echo that netd answers itself: +180, +148, +354 and +397 in the four rounds. It also costs 3 more switches and 5 more syscalls. Each of those switches is an address-space switch too: switches equal CR3 loads in every window. The app makes at least two of those 5 syscalls, its `ShmWait` and its `ShmNotify` after `net_send_to`. The rest were not traced to a process. The 7 switches are one more than a single pass through each process (idle, driver, netd, app, netd, driver, idle). Which extra wake that is was not traced.
- **The whole ring path.** After the wire floor is subtracted, the guest's share of a UDP round trip is about 1.3–1.5 ms on this loaded host, against 0.43–0.61 ms for an in-kernel ICMP echo on the same host in the same hour. The in-kernel stack has no UDP echo, so there is no in-kernel UDP row. ICMP is the like-for-like comparison of stacks (the ICMP entry). This row is what an app pays end to end on the ring path.
- **The levers** are the ICMP entry's. Merging the driver and netd still removes 2 switches per round trip. The app's switches stay as long as the app is a separate process, which is the point of the design.

**Decision.** Recorded in M2.9b (#4872). This entry only adds the UDP numbers it needed.

### 2026-11-27: the driver inside netd (D9, AGAST #4875)

**Setup.** The ICMP entry's, on the same host (huburght, WSL2, nested KVM, 12 CPUs), with `net_latency.sh` unchanged: q35 with the split irqchip, `-cpu Haswell-v1 -smp 4 -m 2G`, a modern virtio-net (`rx_queue_size=1024`), and `intel-iommu` with `iommu_platform=on` on the ring boot. The wire sends 20 warm-up echoes and 200 timed ones, one at a time, 10 ms apart, each with a 56-byte body, in 10 s windows. The UDP window is the UDP entry's: `/bin/udp-echo` on port 7. The host's load average was 2.5–5.6 from other rooms, lower than both earlier entries. The owners on the ring boot are now:

- **kernel-ring**: `/bin/netd` as the seat's driver, its NIC library producing for the kernel stack (pid 1) in the frame seat. This is the self-test window, before the handoff.
- **netd**: netd's stack on its own NIC library, one process, after the handoff. Pid 1 sleeps on its wait set.
- **netd-udp**: netd and `udp-echo`.

**Idle baseline.** An idle run (`COUNT=0 WARMUP=0`) logged 2 switches and 96 syscalls on netd's window, 2 and 100 on kernel-ring's, and 22 and 106 on netd-udp's. With every protocol timer far off, netd's `DrvIrqWait` returns at its 100 ms cap (`DEVICE_WAIT_MS`), so a quiet link costs about 10 wakes a second and no switches. The per-echo counts below subtract the baseline. A dense run, 920 echoes that fill the window so the backstop never fires, gives the same counts directly: 0.00 switches and 2.00 syscalls per echo on netd, 4.00 and 5.01 on kernel-ring, and 4.00 and 7.00 on netd-udp.

**Results.** Five rounds on the final kernel, in µs. "Slow" counts round trips over 10 ms out of 200. Every echo and every datagram came back in every round. The counts were the same in all five: netd logged 516–519 syscalls and 2 switches per window.

| owner | min | median | p99 | slow | switches/rt | CR3 loads/rt | syscalls/rt |
|---|---|---|---|---|---|---|---|
| wire-floor | 94 / 79 / 85 / 82 / 87 | 164 / 176 / 148 / 147 / 146 | 1341 / 875 / 1016 / 1165 / 978 | 0 / 0 / 0 / 0 / 0 | – | – | – |
| in-kernel | 301 / 330 / 373 / 295 / 282 | 431 / 459 / 808 / 429 / 428 | 13802 / 25591 / 24534 / 15250 / 14159 | 3 / 3 / 3 / 3 / 3 | 0 | 0 | 0 |
| kernel-ring | 313 / 386 / 365 / 323 / 422 | 526 / 556 / 554 / 496 / 703 | 14374 / 20715 / 19062 / 13806 / 21425 | 3 / 3 / 3 / 3 / 3 | 4.00 | 4.00 | 4.9 |
| netd | 314 / 440 / 407 / 360 / 420 | 545 / 668 / 600 / 551 / 749 | 926 / 1085 / 910 / 888 / 1340 | 0 / 0 / 0 / 0 / 0 | 0.00 | 0.00 | 1.9 |
| netd-udp | 439 / 534 / 931 / 446 / 460 | 675 / 829 / 1424 / 657 / 695 | 1036 / 1229 / 5544 / 967 / 1302 | 0 / 0 / 1 / 0 / 0 | 3.97 | 3.97 | 6.9 |

Round 3's in-kernel and netd-udp rows and round 5's ring rows were taken while the host was busier. Use rounds 1, 2 and 4 for the comparison.

**Reading.**

- **Switches.** An ICMP echo on netd costs no process switch and no CR3 load, against 4.03 of each before D9 (the ICMP entry). The estimate was 2, idle to netd and back. But idle is not a process: `sched_block` halts with `sti; hlt` in the context of the process that parked, so with one process in the path the wake-up lands where the park was. kernel-ring still pays 4 switches per echo, because the seat (pid 1) is a second process. A UDP round trip costs 3.97 switches, against 7.00: 3 fewer, the driver's, and the remaining ones are between netd and the app. Which wakes make up the 4 was not traced.
- **Syscalls.** netd makes 1.9 syscalls per echo, against 7.0 before (7.4 raw less the 97 of its idle window). The 1.9 is two `DrvIrqWait` returns, one on the RX interrupt and one on the TX completion. The `ShmNotify` to the driver and the second process's wait and notify are gone. On netd-udp it is 6.9, against 11.9.
- **The gap.** Subtract the floor's median for the guest's share. In the quiet rounds that is 267–283 µs in-kernel and 381–492 µs on netd, a gap of about 100–210 µs, against about 300 µs before. The minimums show it too: netd's are within 13–110 µs of the in-kernel stack's, against 250–300 µs before. The ICMP entry put the switches' share at 50–100 µs. This is more, because the second process's syscalls went with it.
- **The tail.** netd's p99 is 0.9–1.3 ms with no slow echo in any round, against 2.0–2.1 ms in the ICMP entry's quiet rounds. The kernel-stack windows still stall at the same echoes as in the ICMP entry, and netd still does not.
- **A long run slows every owner.** The dense run's medians climb from about the 300th echo on, on every guest owner: in-kernel from 716 µs to 7.4 ms, kernel-ring from 0.6 to 1.0 ms, netd from 1.2 to 3.5 ms. The floor stays flat at 184–253 µs. The ICMP entry's 600-echo run shows the same for netd. Because the in-kernel stack shows it too, it is not D9's. The cause is not found. The 220-echo windows above stay clear of it.
- **What is left.** The gap that remains is netd's own path: the stack in CPL 3 and two `DrvIrqWait` returns per echo. Batching (#4876) and polling on a dedicated core (#4877) are next. The app's switches on the UDP path stay as long as the app is a separate process, which is the design.

### 2026-11-28: e1000e against virtio-net (AGAST #4893)

**Setup.** `net_latency.sh` with its new `NIC` parameter, on skronk-5 (48 CPUs, KVM), three rounds per NIC, alternating, 2026-11-28T06:31Z to 06:37Z. The host was busy with other rooms: load average 53–57. Both NICs are on the same machine: q35 with the split irqchip, `-cpu Haswell-v1 -smp 4 -m 2G`, `intel-iommu` on the ring boot, the same hub, slirp and wire. `NIC=virtio` is the modern virtio-net (`rx_queue_size=1024`, `iommu_platform=on`). `NIC=e1000e` is QEMU's 82574L (`-device e1000e`), driven by netd's `E1000eNic` (#4892) on the kernel's e1000e grant (#4893): legacy descriptors, 32-entry rings, no interrupt coalescing (`ITR`, `RDTR`, `RADV` 0), MSI-X RXQ0, TXQ0 and Other on one vector. Harland has no in-kernel e1000e driver, so the e1000e pc boot measures the wire floor alone and there is no in-kernel row. The wire sends 20 warm-up and 200 timed echoes, 10 ms apart. The counts are raw per round trip, with each window's idle backstop wakes still in them.

**Results.** Three rounds, in µs. "Slow" counts round trips over 10 ms out of 200. Every echo and every datagram came back in every round.

| NIC | owner | min | median | p99 | slow | switches/rt | CR3 loads/rt | syscalls/rt |
|---|---|---|---|---|---|---|---|---|
| virtio-net | wire-floor | 38 / 28 / 36 | 196 / 165 / 102 | 2212 / 2294 / 2321 | 0 / 0 / 0 | – | – | – |
| virtio-net | in-kernel | 158 / 140 / 142 | 339 / 290 / 243 | 9864 / 13444 / 7128 | 2 / 3 / 1 | 0.00 | 0.00 | 0.00 |
| virtio-net | kernel-ring | 118 / 131 / 147 | 372 / 350 / 329 | 9558 / 5681 / 13684 | 1 / 1 / 3 | 5.05–5.17 | 4.01 | 5.33–5.35 |
| virtio-net | netd | 189 / 179 / 209 | 371 / 417 / 347 | 960 / 833 / 663 | 0 / 0 / 0 | 2.25–2.33 | 0.01 | 2.33–2.35 |
| virtio-net | netd-udp | 231 / 472 / 316 | 828 / 907 / 512 | 1145 / 1267 / 4873 | 0 / 0 / 0 | 5.30–5.34 | 4.07 | 7.35–7.38 |
| e1000e | wire-floor | 17 / 34 / 35 | 189 / 202 / 87 | 1701 / 2650 / 2037 | 0 / 0 / 0 | – | – | – |
| e1000e | kernel-ring | 239 / 216 / 246 | 616 / 541 / 506 | 6298 / 5684 / 17802 | 0 / 1 / 3 | 4.33–4.36 | 4.00 | 6.75–7.17 |
| e1000e | netd | 147 / 167 / 194 | 304 / 385 / 348 | 750 / 660 / 490 | 0 / 0 / 0 | 1.33 | 0.01 | 3.30–3.33 |
| e1000e | netd-udp | 329 / 296 / 315 | 841 / 703 / 640 | 1143 / 1016 / 827 | 0 / 0 / 0 | 4.43–4.59 | 4.07 | 9.05–9.25 |

**Reading.**

- **netd is as fast on either NIC.** netd's medians are 304–385 µs on the e1000e and 347–417 µs on virtio-net, and its p99s are 490–750 µs against 663–960 µs. On this loaded host the difference is inside the round-to-round spread. The e1000e's legacy descriptors and one MMIO doorbell per pass cost nothing visible against virtio's rings.
- **One more `DrvIrqWait` return per echo on the e1000e.** netd makes 3.3 syscalls per echo on the e1000e against 2.3 on virtio-net, and netd-udp 9.1–9.3 against 7.4. The e1000e raises one interrupt per cause, with no coalescing: RXQ0 for the echo request, TXQ0 for the reply's write-back (`IVAR` bit 31 asks for one on every write-back), and an Other on some passes. Each lands as its own wake. Interrupt moderation (`ITR`) is the lever, and it belongs to batching (#4876), as `E1000E.md` "No interrupt coalescing at first" says.
- **Fewer switches.** The netd window logs 1.33 switches per echo on the e1000e against 2.3 on virtio-net. Both are raw: with one process in the path an echo costs no switch (the D9 entry), so what is counted is the window's other wakes, and they differ by NIC. Which wakes these are was not traced.
- **kernel-ring is slower on the e1000e.** Its medians are 506–616 µs against 329–372 µs. On that path netd is the seat's driver and pid 1's stack runs the echo, so each frame crosses the frame ring both ways. Each extra e1000e interrupt there is a wake of netd and a switch back to the seat. This is the self-test window only, before the handoff, and no production path uses it.
- **The gate holds.** Every echo came back on every owner of both NICs, with no slow round trip on netd or netd-udp in any round.

### 2026-11-28: the drain loop and DrvNotifyWait (AGAST #4876)

**Setup.** `net_latency.sh` with `NIC=virtio`, on huburght (12 CPUs, WSL2, nested KVM), alternating each round between the merged netd before this change (the base, `d16c75bc7`, with only `parks=` and the burst mode applied) and the drain loop, both built before the first round, 2026-11-28T19:53Z to 20:07Z. The host was very busy with other rooms: load average 24–39 throughout, two to four times the ICMP entry's. Five burst rounds (`BURST=64`: 64 warm-up echoes, then 20 groups of 64 sent back to back, 20 ms apart, on netd only), then three single-echo rounds (20 warm-up and 200 timed, 10 ms apart, as before). The counts are raw, with each window's idle backstop wakes still in them. `parks/rt` is the window's wait parks per round trip, each a wake-up.

**Single echo.** Three rounds per build, in µs. "Slow" counts round trips over 10 ms out of 200. Every echo and every datagram came back in every round.

| build | owner | min | median | p99 | slow | switches/rt | syscalls/rt | parks/rt |
|---|---|---|---|---|---|---|---|---|
| base | wire-floor | 93 / 115 / 111 | 354 / 256 / 224 | 20301 / 19341 / 13434 | 13 / 5 / 5 | – | – | – |
| drain | wire-floor | 81 / 112 / 99 | 237 / 265 / 271 | 24175 / 13888 / 18156 | 13 / 4 / 4 | – | – | – |
| base | in-kernel | 474 / 421 / 404 | 1364 / 1458 / 1041 | 27138 / 36658 / 33031 | 7 / 6 / 7 | 0.00 | 0.00 | 0.00 |
| drain | in-kernel | 532 / 429 / 425 | 2645 / 1182 / 1192 | 45836 / 26906 / 36733 | 32 / 9 / 7 | 0.00 | 0.00 | 0.00 |
| base | kernel-ring | 527 / 615 / 681 | 2142 / 1281 / 1422 | 30685 / 23238 / 27228 | 19 / 7 / 4 | 5.26–5.30 | 5.31–5.32 | 3.25–3.28 |
| drain | kernel-ring | 589 / 396 / 544 | 1526 / 1508 / 1337 | 32845 / 40452 / 24811 | 10 / 12 / 6 | 5.24–5.30 | 3.30–3.33 | 3.25–3.30 |
| base | netd | 1061 / 795 / 840 | 3084 / 1675 / 1603 | 19356 / 10248 / 9778 | 19 / 4 / 2 | 2.22–2.28 | 2.31–2.35 | 2.22–2.27 |
| drain | netd | 820 / 773 / 1070 | 1846 / 2554 / 1914 | 13506 / 13033 / 12883 | 10 / 10 / 5 | 1.34–1.35 | 1.33–1.34 | 1.33–1.34 |
| base | netd-udp | 826 / 1171 / 1144 | 5258 / 2194 / 2202 | 22233 / 11431 / 9860 | 48 / 6 / 2 | 5.34–5.35 | 7.34–7.36 | 5.27–5.29 |
| drain | netd-udp | 880 / 1182 / 545 | 5262 / 2646 / 1985 | 28671 / 19664 / 13333 | 51 / 16 / 13 | 4.35–4.37 | 4.34–4.37 | 4.34–4.37 |

**Burst.** Five rounds per build, netd only. Echoes per second is over each group, from the first send to the last reply.

| build | received/sent | echoes/s | group median µs | wake-ups/echo | syscalls/echo |
|---|---|---|---|---|---|
| base | 659 / 1280 / 852 / 853 / 1126 of 1280 | 406 / 2994 / 345 / 309 / 490 | 68572 / 19690 / 158664 / 173275 / 105508 | 0.34–0.64 | 0.49–1.38 |
| drain | 1280 / 117 / 1280 / 656 / 819 of 1280 | 2174 / 236 / 779 / 699 / 434 | 22534 / 0 / 64039 / 31152 / 88289 | 0.28–0.64 | 0.34–0.72 |

**Reading.**

- **One syscall fewer per echo, as designed.** netd makes 1.33–1.34 syscalls per echo against 2.31–2.35: one `DrvNotifyWait` per pass instead of a `DrvIrqWait` return on the RX interrupt and another on the TX completion. TX interrupts are armed only while a send waits for a buffer, so a reply's completion no longer wakes netd. netd-udp drops 3, from 7.34–7.36 to 4.34–4.37, because netd's notify to the app and its wait are one call. kernel-ring drops 2, from 5.31–5.32 to 3.30–3.33, netd being the seat's driver there. Switches and wake-ups fall the same way: netd 2.22–2.28 to 1.33–1.35 of each, netd-udp 5.3 to 4.4.
- **In lossless burst rounds, syscalls per echo halve.** The base's one lossless round made 1.38 per echo, and the drain loop's two made 0.64 and 0.72. Wake-ups per echo are about the same in both builds, 0.60–0.64 in lossless rounds. The wire's 64 back-to-back frames do not arrive faster than netd handles them on this host, so a wake-up rarely finds more than one or two waiting. The drain is what keeps that from costing a wake-up per frame when they do.
- **Latency and throughput are inside the noise.** At this load the floor's p99 is 13–24 ms and every guest owner has slow round trips in both builds. netd's single-echo medians are 1.6–3.1 ms on the base and 1.8–2.6 ms with the drain loop, five times the D9 entry's quiet medians. The burst rounds lose echoes in four of five base rounds and three of five drain rounds, the in-kernel stack's single-echo rounds slow as much, and the echoes/s spread (236–2994) is the host's. A quiet-host rerun is what would show the time saved. These rounds show only that it is not worse.
- **What is left.** Interrupt moderation on the e1000e (`ITR`) is not set. The drain loop takes what one interrupt delivers, but each cause still raises its own. Polling on a dedicated core (#4877) is next.

### 2026-11-29: netd on a dedicated core (AGAST #4877)

**Setup.** `net_latency.sh` with `NIC=virtio`, on skronk (48 CPUs, an EC2 host running KVM, load average 8–15 from other rooms), 2026-11-29T03:05Z to 03:37Z. Three builds of the same tree, alternating each round, three rounds of each. `SMP=4` is netd pinned to cpu 3, polling for 75 µs before it parks (the default). `SMP=4 SPIN=1` adds `\harland\netd-spin`, so netd never parks. `SMP=1` is the merged netd on the BSP, which parks after every pass: #4876's loop, the baseline. 20 warm-up and 200 timed echoes, 10 ms apart. `netd-busy` is the window after the handoff in which the BSP spins with interrupts off (`SMP>1` only). Every echo came back in every row of every round. Medians and p99s in µs, three rounds. Counts per round trip, the same in all three rounds to two places unless shown.

| build | owner | median | p99 | switches/rt | cr3/rt | syscalls/rt | parks/rt |
|---|---|---|---|---|---|---|---|
| all | wire-floor | 208 / 235 / 92 (SMP=4) | 2568 / 2631 / 2655 | – | – | – | – |
| all | in-kernel | 217–453 | 672–10169 | 0.00 | 0.00 | 0.00 | 0.00 |
| SMP=1 | kernel-ring | 584 / 621 / 378 | 1170 / 1172 / 894 | 5.08–5.18 | 4.01 | 3.33–3.35 | 3.08–3.17 |
| SMP=4 | kernel-ring | 529 / 948 / 687 | 6071 / 5805 / 7281 | 4.68–4.79 | 0.00 | 3.32 | 2.67–2.79 |
| SMP=1 | netd | 387 / 402 / 392 | 730 / 668 / 655 | 1.33–1.35 | 0.01 | 1.32–1.34 | 1.32–1.34 |
| SMP=4 | netd | 633 / 693 / 457 | 1083 / 1064 / 868 | 1.32 | 0.00 | 1.31 | 1.31 |
| SMP=4 spin | netd | 465 / 575 / 314 | 839 / 900 / 687 | **0.00** | 0.00 | 0.45 | 0.00 |
| SMP=4 | netd-busy | 493 / 534 / 316 | 1018 / 884 / 749 | 1.00 | 0.00 | 1.00 | 1.00 |
| SMP=4 spin | netd-busy | 276 / 429 / 265 | 596 / 819 / 553 | **0.00** | 0.00 | 0.14 | 0.00 |
| SMP=1 | netd-udp | 753 / 818 / 550 | 1257 / 1226 / 1161 | 4.36 | 4.07 | 4.35–4.36 | 4.35–4.36 |
| SMP=4 | netd-udp | 944 / 1220 / 664 | 1675 / 1840 / 1511 | 3.53–4.14 | 0.01 | 6.35 | 3.53–4.14 |
| SMP=4 spin | netd-udp | 718 / 816 / 799 | 1241 / 1381 / 1344 | 2.03 | 0.01 | 4.49 | 2.02–2.03 |

**Reading.**

- **Spinning, an echo costs no switch and no syscall.** netd-spin makes 0.00 switches and 0.00 parks per round trip. Its 0.45 syscalls per echo are the poll's checks: one zero-deadline wait every 100 ms, about 100 in the 10 s window over 220 echoes (0.14 in the 3 s busy window). Its medians (314–575 µs) are at or below the merged netd's (387–402), and with the BSP busy (265–429) they are the lowest of any netd row.
- **The echo path does not need the BSP.** With the BSP spinning with interrupts off, every echo is answered in every build that has an AP. The boot test (`test_msix_boot.sh`) fails if one is lost. With the MSI-X left on the BSP, or with netd stranded on the BSP after its first forwarded syscall (the `sched_move` gap #4877 fixed), none is.
- **The adaptive default is not faster at 10 ms between echoes.** Each echo finds netd parked: the 75 µs window ended long before. So the default pays a wake-up of its own halted vCPU, at the same 1.31 parks per echo as the merged netd and a higher median (457–693 µs against 387–402). On this host waking a halted vCPU costs more than the BSP switching to netd. Polling pays off when frames come closer together than the window, as in a burst or a busy link. Spinning removes the wake-up entirely, at the price of a host core. That is why it stays opt-in.
- **The BSP loses its page-table switches.** kernel-ring and netd-udp go from 4.01–4.07 CR3 loads per round trip to 0.00–0.01: netd's address space is never loaded on the BSP, and pid 1 and udp-echo no longer alternate with it there.
- **netd-udp makes two more syscalls per echo when polling** (6.35 against 4.35). A poll pass posts the app's DATA/SPACE notify at once as a `ShmNotify`, rather than in the park's `DrvNotifyWait`: the app must not wait out the idle window. Those syscalls are `SYS_LOCAL` on netd's CPU. Switches fall anyway (2.03 per echo spinning, against 4.36), because netd's own switch pair is gone.

### 2026-11-30: every lever on a quiet KVM host (AGAST #5293)

**Setup.** The #4768 harness, with only its new `CPU` parameter, on skronk-2,
2026-11-30T11:17Z to 11:34Z. skronk-2 has 48 CPUs (Intel Xeon 6975P-C) and
runs QEMU 10.2.1 with `/dev/kvm` and the guest accelerator `kvm`. The host is
itself a KVM guest and `kvm_intel` has nested virtualization enabled
(`nested=Y`), so the guest here runs under nested KVM, like huburght's. The
original host (huburght, WSL2) is not reachable from the room, so the
in-kernel baseline was rerun on skronk-2 too; compare rows inside this entry,
not against the earlier hosts. The configuration is #4768's: q35 with the
split irqchip, `-cpu Haswell-v1 -m 2G`, a modern virtio-net
(`rx_queue_size=1024`), `intel-iommu` and `iommu_platform=on` on the ring
boot, the hub with slirp and the wire, and 20 warm-up and 200 timed echoes
10 ms apart, plus the UDP window on `/bin/udp-echo` port 7. The host's load
average was 5–16 from other rooms (mostly 9–15); the round values below are
listed in order so the spread shows it. Every echo and every datagram came
back in every round.

The runs are `make -C projects/harland net-latency`, or the script directly.
`SMP=1` is the merged netd on the BSP, parking after every pass: #4876's
loop, the baseline. `SMP=4` is netd pinned to cpu 3, polling for 75 µs before
it parks (the default). `SMP=4 SPIN=1` adds `\harland\netd-spin`, so netd
never parks. `BURST=64` is the batching figure: 64 warm-up echoes, then 20
groups of 64 back to back, on netd only. This CPU model exposes PCID and the
kernel logs `[vmm] PCID on` on every boot, so these are the first latency
rows with #4878's tagged TLB; `CPU='Haswell-v1,-pcid,-invpcid'` reruns the
same configuration on the plain-CR3 path (the kernel logs `[vmm] PCID off`).
#4878 landed on 2026-11-30 00:46Z, after the 2026-11-29 dedicated-core
entry, so that entry ran the plain-CR3 path. Rounds: three of `SMP=1`;
five of `SMP=4`, two then three interleaved against five `SMP=4` PCID-off
rounds; one of `SPIN=1`; two of `BURST=64`; and a second interleaved A/B of
three `SMP=1` PCID pairs.

**Results.** In µs. "Slow" counts round trips over 10 ms out of 200. The
counts are per round trip and stable to two places unless shown.

| build | owner | min | median | p99 | slow | switches/rt | cr3/rt | syscalls/rt | parks/rt |
|---|---|---|---|---|---|---|---|---|---|
| SMP=1 | wire-floor | 35 / 36 / 56 | 104 / 89 / 92 | 3162 / 2950 / 637 | 0 / 0 / 0 | – | – | – | – |
| SMP=1 | in-kernel | 161 / 115 / 183 | 393 / 362 / 346 | 904 / 1005 / 634 | 2 / 2 / 2 | 0.00 | 0.00 | 0.00 | 0.00 |
| SMP=1 | kernel-ring | 171 / 155 / 177 | 355 / 219 / 410 | 802 / 698 / 618 | 2 / 2 / 2 | 5.10–5.19 | 4.01 | 3.33–3.35 | 3.10–3.18 |
| SMP=1 | netd | 202 / 216 / 285 | 431 / 315 / 439 | 837 / 468 / 699 | 0 / 0 / 0 | 1.34–1.35 | 0.01 | 1.33–1.35 | 1.33–1.35 |
| SMP=1 | netd-udp | 235 / 261 / 306 | 656 / 353 / 452 | 1222 / 570 / 614 | 0 / 0 / 0 | 4.37–4.38 | 4.07 | 4.36–4.38 | 4.36–4.38 |
| SMP=4 | wire-floor | 37 / 35 / 20 / 39 / 50 | 68 / 79 / 69 / 62 / 90 | 2215 / 1782 / 766 / 401 / 2113 | 0 / 0 / 0 / 0 / 1 | – | – | – | – |
| SMP=4 | in-kernel | 140 / 174 / 145 / 170 / 188 | 311 / 266 / 221 / 246 / 334 | 12384 / 6141 / 18830 / 6626 / 10125 | 3 / 2 / 3 / 2 / 3 | 0.00 | 0.00 | 0.00 | 0.00 |
| SMP=4 | kernel-ring | 207 / 225 / 196 / 260 / 189 | 836 / 416 / 322 / 356 / 409 | 12395 / 16516 / 9837 / 8268 / 10850 | 3 / 3 / 2 / 2 / 3 | 4.59–5.15 | 0.00 | 3.32 | 2.59–3.14 |
| SMP=4 | netd-busy | 184 / 213 / 195 / 245 / 243 | 350 / 345 / 262 / 364 / 381 | 898 / 564 / 659 / 508 / 910 | 0 / 0 / 0 / 0 / 0 | 1.00 | 0.00 | 1.00 | 1.00 |
| SMP=4 | netd | 277 / 230 / 234 / 259 / 317 | 435 / 404 / 383 / 423 / 484 | 1008 / 787 / 765 / 624 / 793 | 0 / 1 / 1 / 0 / 0 | 1.32 | 0.00 | 1.32 | 1.32 |
| SMP=4 | netd-udp | 326 / 344 / 298 / 316 / 347 | 633 / 503 / 440 / 417 / 547 | 1392 / 870 / 1252 / 706 / 1899 | 0 / 0 / 0 / 0 / 0 | 3.35–3.52 | 0.01 | 6.35 | 3.35–3.51 |
| SMP=4 spin | wire-floor | 44 | 82 | 1394 | 0 | – | – | – | – |
| SMP=4 spin | in-kernel | 189 | 294 | 9411 | 2 | 0.00 | 0.00 | 0.00 | 0.00 |
| SMP=4 spin | kernel-ring | 217 | 435 | 14704 | 3 | 5.12 | 0.00 | 3.32 | 3.11 |
| SMP=4 spin | netd-busy | 164 | 364 | 3872 | 0 | 0.00 | 0.00 | 0.14 | 0.00 |
| SMP=4 spin | netd | 229 | 462 | 846 | 1 | 0.00 | 0.00 | 0.45 | 0.00 |
| SMP=4 spin | netd-udp | 221 | 408 | 644 | 0 | 2.03 | 0.01 | 4.49 | 2.02 |

**Burst.** Two rounds, `BURST=64`, netd only. Echoes per second is over each
group, from the first send to the last reply.

| received/sent | echoes/s | group median µs | wake-ups/echo | syscalls/echo | switches/echo |
|---|---|---|---|---|---|
| 1280 / 1280 | 6678 | 5280 | 0.27 | 0.30 | 0.27 |
| 1280 / 1280 | 7463 | 5176 | 0.10 | 0.20 | 0.10 |

**PCID.** The tagged path is enabled on every boot (`[vmm] PCID on`); three
interleaved on/off pairs at `SMP=1`, where the UDP window logs 4.07 CR3 loads
per round trip, are the isolating measurement. They ran while other rooms
loaded the host (load average 25–43), so their spread is the host's. Medians
in µs, with netd's p99 in brackets.

| pair | CR3 path | in-kernel | netd | netd-udp |
|---|---|---|---|---|
| 1 | PCID on | 407 | 509 (856) | 652 (1564) |
| 1 | PCID off | 378 | 511 (736) | 643 (848) |
| 2 | PCID on | 434 | 630 (4160) | 772 (3870) |
| 2 | PCID off | 438 | 490 (824) | 672 (1070) |
| 3 | PCID on | 372 | 382 (718) | 505 (1024) |
| 3 | PCID off | 288 | 404 (611) | 476 (653) |

The counts are identical on both paths: netd 1.32–1.35 switches and
1.33–1.35 syscalls per echo; netd-udp 4.36–4.39 switches and 4.35–4.38
syscalls. The medians move both ways (netd 382–630 µs on against 404–511
off; netd-udp 505–772 against 476–672), and relative to each round's own
in-kernel median the ratios overlap: netd 1.03–1.45 on against 1.12–1.40
off, netd-udp 1.36–1.78 against 1.53–1.70. The `SMP=4` A/B (three pairs,
0.01 CR3 loads per round trip in the window, so little for the tagged TLB to
keep) shows the same: no direction outside the spread.

**Reading.**

- **The merged netd is at the in-kernel stack's latency at this cadence.**
  On the single-CPU boots the in-kernel medians are 346–393 µs and the merged
  netd's 315–439 µs. Against each boot's own wire floor the guest's share is
  254–289 µs in-kernel and 226–347 µs on netd: +38, −47 and +93 µs by round,
  +28 µs on average. #4768's quiet rounds on huburght put the same comparison
  at about +300 µs (400–460 µs in-kernel against 735–750 µs on netd). The
  hosts differ, so this is not an A/B of the old and new code; it is the
  like-for-like reading on the host the room could reach, and on it the gap
  #4768 measured is not there.
- **What the counts say.** netd on `SMP=1` makes 1.33–1.35 switches and parks
  per echo, one wake per echo, and 0.01 CR3 loads: D9's driver switch pair is
  gone and the page-table load with it. (The D9 entry's 0.00 switches was a
  dense run where frames were already queued; at 10 ms apart netd parks and
  is woken once, and on the BSP that park is a switch.) kernel-ring still
  pays 5.1 switches and 4.0 CR3 loads; the UDP round trip through
  `udp-echo` pays 4.4 switches and 4.1 CR3 loads on `SMP=1`.
- **The dedicated core is the busy-link lever, not a single-echo win.** At
  10 ms apart every echo finds netd parked, so the 75 µs poll window never
  helps and the default pays the wake of a halted vCPU: median 383–484 µs,
  +314 to +394 µs of guest share, against 226–347 µs on the BSP. Spinning
  removes the wake (0.00 switches and parks, 0.45 syscalls per echo) and its
  median, 462 µs, is inside that spread. With the BSP spinning with
  interrupts off, netd answers at 262–381 µs: the echo path never needs the
  BSP. This is the 2026-11-29 result, on the same shape of host.
- **Batching holds.** Both 64-at-a-time rounds were lossless and made 6678
  and 7463 echoes/s, with 0.10–0.27 wakes and 0.20–0.30 syscalls per echo,
  against about 1.3 of each for one echo at a time. That is #4876's drain
  loop: a wake-up finds the frames the previous pass left, or the next batch
  already there.
- **PCID does not move the median at this cadence.** In the three interleaved
  `SMP=1` pairs, where the UDP window makes 4.07 CR3 loads per round trip,
  netd's medians are 382–630 µs on the tagged path against 404–511 µs off,
  and netd-udp's 505–772 against 476–672. The ratios to each round's own
  in-kernel baseline overlap and the counts are identical. The host was
  loaded (25–43), and the `SMP=4` A/B, where the window makes 0.01 CR3 loads
  per round trip, agrees. The mechanism is on and exercised on every boot;
  its TLB retention does not show at 10 ms between requests.
- **The tail is still the kernel stack's.** Every in-kernel round has two or
  three echoes over 10 ms. Its p99 is 6.1–18.8 ms in 11 of the 14 rounds and
  634–1005 µs in the three `SMP=1` rounds. netd has at most one echo over
  10 ms and a p99 of 468 µs–1.0 ms; netd-udp has none, with a p99 of
  570 µs–1.9 ms except one 4.7 ms round at a host-load spike. The huburght
  entries' 15–45 ms stalls are not reproduced at that size here, but the
  tail is still the kernel stack's and never netd's.

## Open questions

One netd for every NIC, linking each NIC's library, or one netd per device. D9 puts the driver inside netd but does not choose. `E1000E.md` "One netd, chosen at boot" (#4893) took the smallest answer for now: one `/bin/netd` links both `Nic` implementations, the kernel hands it one NIC a boot, and `DriverBoot.kind` picks the loop's instance. Whether a boot with two NICs gets two netds is still open. ENA is a `Queue` implementation too (`ENA.md`), not yet linked into netd: EC2 boots still run the in-kernel ENA `NetDevice`.

ARP lifetime, the pending-send cap, the ping deadline, DHCP retransmission, and the lease timers are decided above. TCP retransmission and congestion numbers are not open on this cutover. They belong to the TCP milestone, which is not part of it.

## References

- `projects/harland/docs/RING1_DRIVER.md` — frame rings, `NetInfo` 224, `NetAddr` 225, `NetPublish` 226, DMA domains, the kernel as the first consumer
- `projects/harland/docs/RING1_DRIVER_FEEDBACK.md` — the ring-1 review, absorbed into `RING1_DRIVER.md`
- `projects/harland/docs/RING2_NET_FEEDBACK.md` — the earlier ring-2 review, absorbed here. The feedback file stays the review record.
- `projects/harland/docs/RING1_RING2_REVIEW.md` — the earlier review of both drafts. The review file stays the review record.
- `projects/harland/docs/RING1_RING2_REREVIEW.md` — the re-review this text absorbs. The review file stays the review record.
- `projects/harland/docs/RING_DESIGN_ROUND_2.md` — the round-2 review this text absorbs. The review file stays the review record.
- `projects/harland/docs/RING_DESIGN_ROUND_3.md` — the round-3 review this text absorbs. The review file stays the review record.
- `projects/harland/docs/stack_example/` — host traversal of `net_recv_from`, `net_send_to`, `net_read`, and `net_write`. The same run checks the peer-latch notify, the inbox, every hot source, the IPv4 total length, the ARP reply rule, and a broadcast echo request.
- `projects/harland/system/src/netd.ritz` (`/bin/netd`) and `projects/harland/system/src/virtio_net.ritz` (`/bin/virtio-net`) — the programs the kernel spawns. Under D9 only `/bin/netd`, with the driver in `projects/harland/nic/`
- `projects/harland/docs/RING1_DRIVER.md` "Decision D9" and PR 8 — the options D9 weighed, and the fold
- `projects/harland/netstack/`, `projects/harland/net_abi/`, `projects/harland/libnet/` — the protocol leaf, the app-exchange records, and the ring-3 library
- `projects/harland/docs/TCP.md` — the TCP milestone: sans-I/O core, app ABI, buffers, timers, ISNs, ports and the `libnet` stream API
- `projects/harland/docs/ARCHITECTURE.md` — phase 5, the ring-2 stack; rings 1 and 2 as capability tiers at CPL 3
- `projects/harland/docs/NETWORK_DESIGN.md` — ring-2 section; syscall 40/41 and the IOPORT line are stale
- `projects/harland/kernel/src/net/stack.ritz` — `net_poll`, `net_send` and the log: the NIC edge of the kernel's host
- `projects/harland/kernel/src/net/host.ritz` — the kernel's IPv4 host (ARP, ICMP echo, DHCP) on the `netstack` codecs
