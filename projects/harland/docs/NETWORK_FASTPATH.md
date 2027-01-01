# Zero-cost networking: queues, virtual functions and guest fast paths

Ritz's promise is that an abstraction costs nothing you would not have written by
hand. This doc applies that to Harland's network: **one protocol stack,
placed wherever the packets need it**, with the placement chosen when the program is deployed
and every layer dispatched statically. Status: design, Indium Hardening epic (#6177).

## 1. Today (main `684cdef2e`)

- netd is one ring-3 process with the NIC driver linked in (RING2_NET.md D8/D9). It
  runs Ethernet through TCP. Apps exchange payloads with it over per-app
  shared-memory rings (`NetAttach`).
- **The stack is already a Sans-IO library** (`harland/netstack`) and is
  compiled once per NIC type behind the `Queue` and `NicControl` traits. The pieces for placing it are there.
- There is one RX and one TX queue (virtio-net, e1000e, igb), with no RSS or
  multiqueue. AMD-Vi does interrupt remapping only, so an AMD machine falls back to the
  in-kernel stack.
- **SR-IOV control plane (F3):** on an 82576 (QEMU `-device igb`) netd drives the
  physical function from VMDq pool 7, and the kernel enables 2 VFs on its SR-IOV
  capability, each in a DMA domain of its own with an MSI-X vector of its own
  (`kernel/src/drivers/igb.ritz`, `sriov.ritz`; `DriverBoot.vf_count`). netd gives each VF
  its MAC, port VLAN, spoof checking and TX rate and enables it in the switch
  (`nic/src/igb.ritz` `vf_set`). `tools/test_netd_svcd_boot.sh` with
  `NIC=igb` is its boot test.
- **Tier 3 (F4):** a process holding VF with ASSIGN asks netd for a VF and
  runs the stack itself on it, with the VF's MAC and a DHCP address of its
  own (section 2, "How a VF is handed out").
- Measured: under KVM, Harland to Harland rperf moves about 3 GiB/s over a tap with vhost
  on bangerang. Under TCG, UDP echo through netd has a median of 315-439 µs (RING2_NET.md
  rollout). Section 6's results table has throughput and request/response latency for each
  pair, guests included.

## 2. The tiers

The same `netstack`, generic over where its frames come from:

```
NetSvc<N: Queue + NicControl, C: NetClock, W: AppWake>   monomorphized per placement; no vtables
  Queue:      rx_burst([RxFrame]) -> i64 / rx_release([RxFrame])
              tx_buffer() / tx_burst([TxFrame]) / kick()  frames borrow DMA memory
  NicControl: link, multicast filter                      off the packet path
```

The traits are in `nic/src/nic.ritz`, `NetClock` in `netstack/src/clock.ritz`,
and `NetSvc` and `AppWake` in `system/src/netsvc.ritz`.

| Tier | Who runs the stack | Data path | Syscalls per packet | Isolation |
|---|---|---|---|---|
| **1 Shared** (today) | netd | app ↔ netd rings ↔ NIC | 0 when busy; a notify when parked | netd mediates everything |
| **2 Queue** | the app | app ↔ its own hardware queue pair | 0 | **trusted apps only** (below) |
| **3 VF** | the app | app ↔ its own SR-IOV virtual function | 0 | hardware: own MAC, own IOMMU domain |

- **netd becomes the control plane** in tiers 2 and 3. It owns the physical
  function, creates queues and VFs, programs steering rules, sets each VF's MAC,
  VLAN, spoof check and rate limit, and hands them out as capabilities. It is never
  on their data path.
- **Why a queue is trusted-only:** a queue shares its device's PCI requester
  ID, so the IOMMU cannot fence one queue's DMA from another's. An app
  that owns a queue could point descriptors at its neighbours' buffers. Hardware with
  PASID (Intel Scalable IOV) fixes this, but we don't have any. So tier 2 is for
  first-party services, and anything untrusted gets a VF (IH-D5).
- **How a queue is handed out:** the service holds a QUEUE capability with
  ASSIGN, which svcd grants from its manifest (`kind = "queue"`,
  `rights = ["assign"]`). netd calls `QueueGrant` (0x80B, ritzlib.driver
  `queue_grant`) with the device's IRQ handle, its doorbell window's MMIO
  handle and the DMA runs of one queue pair. The kernel maps those runs in the
  service at netd's VAs, so ring addresses and IOVAs stay valid, and the
  doorbell window in its MMIO window. If netd exits, quiesces or hands the NIC
  over, or frees a shared run, the kernel unmaps the runs from the service and
  tells the service to exit before any frame is freed.
- **How a port is steered:** the service asks netd with `APP_QUEUE` (libnet
  `net_queue`) for a port. netd brings a virtio-net with `VIRTIO_NET_F_MQ` and
  `VIRTIO_NET_F_RSS` up with two queue pairs and keeps pair 1 back. Its RSS
  key (`nic/src/rss.ritz`) makes the Toeplitz hash read only the destination
  port, so each slot of the 128-slot indirection table is a class of ports,
  those equal modulo 128. A grant points the port's slot at pair 1, which
  steers its whole class: netd refuses a port whose class its own stack
  uses (`EEXIST`), and draws none of its later ephemeral ports from it. The
  EV_QUEUE reply carries the grant record (`nic.virtio` `lease_of`) the
  service lays the pair out from. The pair is granted once per netd.
- **The test:** `projects/rperf/tools/test_queue_boot.sh` boots svcd with
  netd, `rperf -s --rr udp --queue -p 5201` on pair 1, and a plain rperf
  server on 5202, on QEMU's virtio-net with `mq=on,rss=on` over a two-queue
  tap. A multiqueue tap needs `CAP_NET_ADMIN`, so the rig runs in a rootless
  runc container's user and network namespaces (runc is what AppArmor lets
  an unprivileged user make those with). The host's rperf measures each
  server in turn. The queue server must see no other port's frame and make
  no system call between its first reply and the stop
  (`/sys/proc/<pid>/syscalls`, less its own reads of it).
- **How a VF is handed out:** the kernel makes each VF a device of its
  own: an IRQ object on the VF's vector, bound to the VF's DMA domain, and
  its register window (VF BAR0; the MSI-X table in BAR3 stays the
  kernel's). A process holding VF with ASSIGN (manifest `kind = "vf"`)
  asks netd with `APP_VF` (libnet `net_vf`). netd calls `VfGrant` (0x80C,
  ritzlib.driver `vf_grant`) with the PF's IRQ handle and a VF index; the
  kernel grants the asker the VF's IRQ and register window, making it the
  VF's owner, and refuses a VF that has one (netd tries the next). netd
  then gives the VF its MAC, spoof checking and its switch enables again
  (`vf_set`; `system/src/vflease.ritz`), and replies EV_VF with the lease (`nic/src/igbvf.ritz`
  `VfLease.write_to`: VF index, MAC, the two handles). The process maps the
  registers, allocates its rings with DrvDmaAlloc on the VF's IRQ handle
  (so they land in the VF's domain), and drives the VF's queue pair with
  `IgbVfNic`. It links `system.netsvc`'s `NetSvc` over that queue and
  serves its own sockets in the same thread: an exchange in its own memory
  that a pass of the stack drains (`rperf/guest/vf.ritz`). netd is on the
  control path only. The VF driver never resets the VF: on the 82576 a VF
  reset clears the VF's switch enables, which only the PF sets, and there
  is no PF mailbox yet. The owner's exit quiesces the VF (its causes
  masked, `CTRL.RST`, its DMA out of the domain), and netd's exit tells
  every VF owner to exit; a whole handover of the PF moves the grants to
  the new netd.
- **The test:** `projects/rperf/tools/test_vf_boot.sh` boots svcd with
  netd on QEMU's `igb` and two `rperf -s --rr udp --vf -p 5201` servers.
  Each takes a VF and a DHCP lease of its own from slirp; the host adds a
  forward to each address on QEMU's monitor and measures each in turn.
  The servers' addresses differ from each other and from netd's, and each
  answers every request its client counted. No request reaches netd by
  either way there is. On the wire (QEMU's capture of the NIC, read by
  `tools/vf_wire.py`) every frame of a server's traffic carries its VF's
  MAC, so none was addressed to netd. And netd's
  `/sys/net/eth0/rx_otherhost` does not move while a server runs, so the
  switch gave it no copy of a VF's unicast. Both are counts that must be
  zero, so neither depends on how many requests a busy host gets through.
- **The load balancer** Aaron described is tier 3: a VF with its own MAC
  and IP, its own RX/TX queues and MSI-X vector, polled from an isolated core
  (F5). Ideally it makes no system calls at all in the steady state.
  [SHARDED_INGRESS.md](SHARDED_INGRESS.md) designs it for valet and zeus:
  RSS shards per core, TLS into the zeus arena, and back pressure.

### What "zero cost" means here, checked by tests
- No allocation per packet: fixed pools sized at start-up.
- No copy on RX: a frame is a borrowed view into the DMA buffer, and the app's
  parser reads it in place. TX builds frames in place.
- No dynamic dispatch on the packet path: `Queue` and `Clock` are generic
  parameters (and the app wake is `AppWake`), and `harland/tools/check_hot_path.py`
  checks that nothing netd's passes reach in its IR makes an indirect call
  (what a failed check calls as it ends netd aside).
- Batching everywhere: bursts of up to 64 frames, one doorbell per burst.

## 3. Guests: Linux programs and containers in lx

A socket in an lx guest can reach the network in three ways, from simplest to
fastest:

| Tier | Path | Cost |
|---|---|---|
| **1g Hypercall** (L6, #6055) | lxk turns each socket call into a native libnet call through a hypercall | one VM exit per call |
| **2g Mapped exchange** (F6) | the island's netd exchange rings are mapped into guest physical memory. lxk reads and writes them directly and makes a hypercall only to wake a parked netd | no exit while busy |
| **3g VF passthrough** (F7) | the VF's registers and its one DMA run are mapped into guest physical memory, and its MSI-X is injected into the VM. The guest runs `netstack` and the VF driver itself | no exit while busy and no netd; the container has its own MAC and IP |

- 1g is the simple baseline and the reference for correctness.
- 2g is the default for containers once it lands, because it keeps netd's policy and
  port publishing.
- 3g is for a container that needs line rate or its own address.

`/bin/lx` takes 2g by default: lxk asks the host to map the exchange
(`lib/netmap.ritz`) and stays on 1g if the host refuses. `LX_NET=1g` keeps it
on the hypercall path, and `LX_EXITS=1` prints the VM exits the guest made
and the tier its sockets took. `tools/test_lx_net2g_boot.sh` sends 256 MiB
from a guest over each tier, serves a host's TCP client and UDP
request/response client from the guest on each, checks that an idle guest
UDP receive times out at its `SO_RCVTIMEO`, and requires 2g to make at most
a quarter of 1g's exits.

`lx run --net vf IMAGE` takes 3g. The caller must hold the VF capability.
`/bin/lx` leases a VF from netd (`lib/vfhost.ritz`) and maps three spans into
the guest: the stack with its buffers, the VF's DMA run, and its registers,
uncached. The stack is netd's own (`system.netsvc` over `nic.igbvf`), built as
a second guest-kernel image, `/bin/lxvf.elf` (`projects/lx/vf`), because lxk's
image window has no room for it. lxk calls it under its kernel lock and talks
to it over the exchange tier 2g uses. `tools/test_lx_vf_boot.sh` runs an
Alpine container on a VF of QEMU's igb, connects to it from the host at the
container's own DHCP address, and measures the Linux rperf in it.

The VF's interrupt goes into the guest's boot vCPU (`VcpuIrq`, vector 0xF0):
it wakes the vCPU from `VmIdle` or takes it out of user mode. lxk polls while
there is traffic and arms the interrupt after a pass that finds nothing
(`lib/vfpace.ritz`), so a busy guest takes none. A guest with nothing at all
to run parks, and `/bin/lx` waits on the same interrupt for it.

What 3g does not do yet:

- The VF's domain holds only the guest's DMA run, at an address the kernel
  picks and lx passes in, not all of guest physical memory.
- Each connection has 64 KiB of send and of receive buffer, which bounds its
  window.
- An address that changes when the lease is renewed is not shown by `ip addr`,
  which keeps the first one.
- It has not run on a real SR-IOV NIC. An lx guest on this project's Intel
  hosts runs under TCG, so its row below is a correctness check, and "within
  10% of native" (section 8) is not measured.

**Nested virtualization** (Harland inside KVM, running lx): every VM exit from
the inner guest goes through the outer hypervisor too, so it costs far more than on
bare metal. Tiers 2g and 3g matter most there, because they avoid exits altogether.
The benchmark reports bare-metal and nested numbers separately.

## 4. Traffic between guests and apps on one machine

Traffic between islands, or between an island and a native app, on the same machine:
- **Through netd (default):** netd switches between exchanges by **handing a
  buffer over**, not copying it. The receiver's ring gets a descriptor to a buffer
  the sender no longer owns. The packet never touches the wire.
- **Through the NIC's own switch:** two VFs on one physical function
  can talk through the NIC's built-in bridge, so the CPU never touches the packet.

## 5. Hardware and test bed

- **CI (QEMU, TCG, hermetic):**
  - virtio-net multiqueue (`mq=on,rss=on` on a two-queue tap) tests tier 2.
  - QEMU's `igb` (82576) with SR-IOV tests tier 3. It has 7 VFs and an `igbvf` driver, and QEMU 10.2
    on our hosts has it.
  - These runs prove the code works, not how fast it is.
- **Performance, KVM (IH-D6):** **bangerang and huburght** have KVM, so they
  run B2/B3 and the guest rows, nested numbers reported separately. SR-IOV rows
  there use emulated igb and are marked correctness-only.
- **Performance, real SR-IOV (IH-D6):** no NIC purchase. Once the tiers work
  locally, the real numbers come from **AWS EC2**: its ENA adapter is SR-IOV,
  and on a `.metal` instance each attached ENI is its own ENA PCI function with
  its own MAC, IP and IOMMU domain, which is tier 3. That needs Harland booting
  on EC2 (B4), an ENA Queue driver (F9) and the AWS run (B5). Launching
  instances needs Aaron's go-ahead.
- **AMD:** VF isolation needs AMD-Vi DMA domains (F8). Today only interrupt
  remapping exists.

## 6. Benchmarks (B1-B3)

`rperf` grows latency modes (B1): UDP and TCP request/response with a p50,
p99 and p99.9 RTT histogram, 64-byte packets per second, and, on Harland,
cycles per packet. Results are JSON, kept in `projects/rperf/results/`.

The matrix, filled in as each tier lands:

| Pair | Tiers |
|---|---|
| Harland ↔ host Linux | 1, 2, 3 |
| Harland ↔ Harland (two guests, a bridge with vhost) | 1, 2, 3 |
| Harland native ↔ lx guest on the same machine | 1g, 2g, 3g |
| host Linux ↔ `iperf3` in lx (Alpine static) | 1g, 2g, 3g |
| host Linux ↔ the `iperf3` **Docker image** via `lx run` | 1g, 2g, 3g |
| bridge: two `lx0` ports through netd, and a port ↔ host Linux through NAT and `-p` | 1 |

Each F card's DONE includes its row in this table, so the cost of every layer is
measured, not assumed.

### Results

`projects/rperf/tools/matrix.py run` measures each row in every direction it
has: TCP bulk for five seconds, and TCP and UDP request/response with 64-byte
messages. It writes one JSON document per row to
`projects/rperf/results/<date>-<host>-<row>.json`, and `matrix.py fill`
writes the table below from them, the newest per row, host and kind of host.
A host that is itself a VM (an EC2 instance) is **nested**: its Harland guests
are one level deeper than on a **bare-metal** host, and their rows are kept
apart. Latency is the client's round trip in µs as p50 / p99 / p99.9, with
the exchanges per second after it. Release builds of the OS image and rperf.

- Harland ↔ host Linux runs over QEMU user networking (slirp), so the host's
  user-space TCP/IP is in the path; a tap with vhost needs root.
- Harland ↔ Harland joins two guests' dgram NICs through
  `projects/rperf/tools/l2_bridge.c`, a user-space switch, with 32 KiB
  frames (`host_mtu`).
- Native ↔ lx: netd does not yet switch between two exchanges on one host
  (section 4), so each end reaches the other through slirp at 10.0.2.2.
  lx is a guest of Harland's own: under KVM on a host with VMX, else on SVM
  under TCG, as the rows below were. That row is a correctness check, not a
  performance number. A failed cell gives the error the run printed.
- The tier 2 rows (`harland-linux-queue`, and `harland-linux-mq` beside it on
  netd) come from one boot of `tools/test_queue_boot.sh`: QEMU's tap backend
  with software RSS, UDP request/response only. Their host end is on the
  tap's link, not behind slirp. No CPU is isolated for the queue server
  yet (F5), so its busy poll can share a CPU with the server on netd, whose
  row then shows the scheduler's tick.
- The tier 3 rows (`harland-linux-vf`, `harland-linux-vf-2`) come from one
  boot of `tools/test_vf_boot.sh`: two servers, each on a VF of QEMU's
  emulated 82576, through slirp, UDP request/response only. Each server
  busy-polls its VF and no CPU is isolated for it yet (F5), so VF 0's run,
  with VF 1's server polling beside it, shows the scheduler in its tail;
  VF 1 runs after VF 0's server has stopped. Emulated igb is correctness
  only; real numbers wait for a real SR-IOV NIC (IH-D6).
- The tier 3g row (`harland-linux-vf-lx`) comes from one boot of harland's
  `tools/test_lx_vf_boot.sh`, under TCG as the native ↔ lx rows are: the
  Linux rperf serving in an Alpine container on its own VF, through slirp.
- skronk-2 is an EC2 c8i.12xlarge shared with other build jobs, so its tails
  (p99, p99.9) carry their noise.
- The internet rows (`internet-harland`, `internet-linux`) run from bangerang,
  on Wi-Fi behind home NAT, to skronk-3 (EC2, ca-central-1), about 90 ms
  away. Only the outbound direction is measured: nothing on the internet can
  connect in to bangerang. The Linux row is the baseline for the Harland
  row on the same path. Both TCP request/response tails run to seconds on
  a few transactions (9 and 14 in five seconds) on Linux and Harland alike,
  so they show the path, not the stack. Harland's TCP bulk (5.9 Mbit/s)
  against Linux's (36 Mbit/s) is the number to watch: on a 90 ms path it
  points at window size or loss recovery, not per-packet cost. Harland's
  bulk run was a rerun, ten minutes after the other two, because the first
  attempt timed out while the host's VPN client reconnected.
- The bc-skronk rows are two guests on one bridge made in a user namespace
  (`run --rootless --rounds 3`), each the median of three interleaved rounds
  on an EC2 host other build jobs kept at a load near 180. `bridge-linux-linux`
  is the baseline for `bridge-harland-linux`: bulk is 94% of it from Linux to
  Harland and 116% the other way. Harland ↔ Harland moves about six times
  as much, so the Linux guest sets the pace of those rows.
- `run` is also a ratchet: a bulk rate or a p50 more than 15% worse than the
  newest result committed for that row on that host fails the run.

<!-- rperf matrix: begin (generated by projects/rperf/tools/matrix.py fill) -->
| Pair | Tier | Direction | Host (virt) | Topology | TCP bulk Gbit/s | TCP RR µs p50 / p99 / p99.9 | UDP RR µs p50 / p99 / p99.9 |
|---|---|---|---|---|---|---|---|
| host Linux loopback (reference) | — | loopback | skronk-2 (nested, kvm) | 127.0.0.1 | 42.61 | 15 / 39 / 53 (57,695 pps) | 12 / 30 / 45 (77,799 pps) |
| Harland ↔ host Linux | 1 | host Linux → Harland | skronk-2 (nested, kvm) | QEMU user net (slirp), virtio-net + IOMMU | 0.51 | 251 / 1249 / 3624 (3,488 pps) | 210 / 295 / 427 (4,830 pps) |
| Harland ↔ host Linux | 1 | Harland → host Linux | skronk-2 (nested, kvm) | QEMU user net (slirp), virtio-net + IOMMU | 0.08 | 342 / 3131 / 4957 (2,125 pps) | 214 / 272 / 368 (4,584 pps) |
| Harland ↔ Harland | 1 | Harland ↔ Harland | skronk-2 (nested, kvm) | two guests, dgram NICs through tools/l2_bridge, virtio-net + IOMMU | 1.29 | 463 / 5766 / 9044 (794 pps) | 394 / 5148 / 7970 (1,237 pps) |
| Harland native ↔ lx guest | 1g | lx guest → Harland native | skronk (nested, tcg) | one guest: /bin/rperf and the Linux rperf under /bin/lx, through slirp (10.0.2.2) — correctness only | 0.05 | 2985 / 4762 / 6808 (309 pps) | 3320 / 4618 / 6027 (285 pps) |
| Harland native ↔ lx guest | 1g | Harland native → lx guest | skronk (nested, tcg) | one guest: /bin/rperf and the Linux rperf under /bin/lx, through slirp (10.0.2.2) — correctness only | 0.02 | 3278 / 4889 / 6086 (290 pps) | fail: timed out |
| Harland native ↔ lx guest | 1g | lx guest → Harland native | skronk-2 (nested, tcg) | one guest: /bin/rperf and the Linux rperf under /bin/lx, through slirp (10.0.2.2) — correctness only | fail: run failed: Bad address | 5016 / 9819 / 21904 (174 pps) | fail: No such device |
| Harland native ↔ lx guest | 1g | Harland native → lx guest | skronk-2 (nested, tcg) | one guest: /bin/rperf and the Linux rperf under /bin/lx, through slirp (10.0.2.2) — correctness only | 0.02 | 4689 / 7822 / 8844 (209 pps) | fail: No such device; timed out |
| Harland native ↔ lx guest | 2g | lx guest → Harland native | skronk (nested, tcg) | one guest: /bin/rperf and the Linux rperf under /bin/lx, through slirp (10.0.2.2) — correctness only | 0.02 | 2303 / 4499 / 5845 (389 pps) | 1501 / 2742 / 4889 (592 pps) |
| Harland native ↔ lx guest | 2g | Harland native → lx guest | skronk (nested, tcg) | one guest: /bin/rperf and the Linux rperf under /bin/lx, through slirp (10.0.2.2) — correctness only | 0.02 | 2088 / 3844 / 6126 (462 pps) | fail: timed out |
| Harland ↔ host Linux | 2 | host Linux → Harland | skronk (nested, kvm) | two-queue tap in a rootless netns, virtio-net mq + RSS + IOMMU: rperf on a queue pair of its own | — | — | 48 / 84 / 131 (19,175 pps) |
| Harland ↔ host Linux | 1 | host Linux → Harland | skronk (nested, kvm) | two-queue tap in a rootless netns, virtio-net mq + RSS + IOMMU: rperf on netd, beside a busy-polling tier 2 server on an unisolated CPU | — | — | 10022 / 10146 / 10311 (99 pps) |
| Harland ↔ host Linux | 3 | host Linux → Harland | skronk (nested, kvm) | QEMU user net (slirp), emulated igb (82576) SR-IOV + IOMMU: rperf with its own stack on VF 0, beside VF 1's busy-polling server on an unisolated CPU — correctness only | — | — | 115 / 10175 / 20354 (1,802 pps) |
| Harland ↔ host Linux | 3 | host Linux → Harland | skronk (nested, kvm) | QEMU user net (slirp), emulated igb (82576) SR-IOV + IOMMU: rperf with its own stack on VF 1, once VF 0's server has stopped — correctness only | — | — | 108 / 351 / 551 (8,472 pps) |
| host Linux ↔ lx guest | 3g | host Linux → lx guest | skronk-3 (nested, tcg) | QEMU user net (slirp), emulated igb (82576) SR-IOV + IOMMU: the Linux rperf in `lx run --net vf alpine`, the stack in its guest kernel — correctness only | 0.03 | 1183 / 2577 / 3486 (740 pps) | 834 / 2199 / 3004 (996 pps) |
| Harland ↔ host Linux (tap bridge) | 1 | host Linux → Harland | bangerang (bare-metal, kvm) | tap bridge with vhost, virtio-net + IOMMU, no slirp | 5.34 | 55 / 87 / 234 (17,913 pps) | 36 / 45 / 161 (26,520 pps) |
| Harland ↔ host Linux (tap bridge) | 1 | Harland → host Linux | bangerang (bare-metal, kvm) | tap bridge with vhost, virtio-net + IOMMU, no slirp | 5.50 | 56 / 121 / 314 (16,458 pps) | 32 / 49 / 164 (28,764 pps) |
| Harland ↔ Harland (tap bridge) | 1 | Harland ↔ Harland | bangerang (bare-metal, kvm) | two guests on one tap bridge with vhost, virtio-net + IOMMU, no slirp | 0.05 | 255 / 395 / 1079 (3,736 pps) | 232 / 329 / 828 (4,214 pps) |
| Harland ↔ Harland (tap bridge) | 1 | Harland ↔ Harland | bc-skronk (nested, kvm) | two guests on one tap bridge with vhost, virtio-net + IOMMU, no slirp | 6.87 | 158 / 698 / 21286 (4,604 pps) | 156 / 546 / 21536 (4,741 pps) |
| Linux guest ↔ host Linux | 1 | Linux guest → host Linux | bangerang (bare-metal, kvm) | Linux guest, same virtio-net flags, tap bridge with vhost, no slirp | 3.54 | 42 / 128 / 188 (22,595 pps) | 27 / 79 / 155 (33,884 pps) |
| Linux guest ↔ host Linux | 1 | host Linux → Linux guest | bangerang (bare-metal, kvm) | Linux guest, same virtio-net flags, tap bridge with vhost, no slirp | 3.58 | 41 / 105 / 169 (22,809 pps) | 26 / 72 / 135 (36,080 pps) |
| Harland ↔ Linux guest (tap bridge) | 1 | Linux guest → Harland | bc-skronk (nested, kvm) | two guests on one tap bridge with vhost, same virtio-net flags + IOMMU, no GSO cap | 1.03 | 196 / 624 / 2608 (4,390 pps) | 154 / 561 / 20090 (4,864 pps) |
| Harland ↔ Linux guest (tap bridge) | 1 | Harland → Linux guest | bc-skronk (nested, kvm) | two guests on one tap bridge with vhost, same virtio-net flags + IOMMU, no GSO cap | 1.27 | 187 / 557 / 4472 (4,468 pps) | 150 / 478 / 13732 (5,241 pps) |
| Linux guest ↔ Linux guest (tap bridge) | 1 | Linux guest ↔ Linux guest | bc-skronk (nested, kvm) | two guests on one tap bridge with vhost, same virtio-net flags + IOMMU, no GSO cap | 1.10 | 355 / 1083 / 9801 (2,430 pps) | 172 / 917 / 28262 (3,500 pps) |
| Harland guest ↔ remote Linux | 1 | Harland → remote Linux | bangerang (bare-metal, kvm) | Harland guest via tap NAT to the remote Linux (skronk-3) | 0.01 | 99885 / 4937544 / 4937544 (1 pps) | 99115 / 157292 / 157292 (9 pps) |
| Linux ↔ remote Linux | 1 | host Linux → remote Linux | bangerang (bare-metal, kvm) | host Linux to the remote Linux, the guest's path (skronk-3) | 0.04 | 99656 / 10619583 / 10619583 (1 pps) | 88782 / 99800 / 99800 (11 pps) |
| Harland ↔ host Linux (tap bridge) (before) | 1 | host Linux → Harland | bangerang (bare-metal, kvm) | tap bridge with vhost, virtio-net + IOMMU, no slirp | 0.90 | 146 / 216 / 358 (6,647 pps) | 178 / 280 / 821 (5,909 pps) |
| Harland ↔ host Linux (tap bridge) (before) | 1 | Harland → host Linux | bangerang (bare-metal, kvm) | tap bridge with vhost, virtio-net + IOMMU, no slirp | 1.08 | 146 / 186 / 327 (6,730 pps) | 128 / 227 / 468 (7,421 pps) |
<!-- rperf matrix: end -->

#### iperf3

`projects/rperf/tools/iperf3.py run` measures the two `iperf3` rows with stock
iperf3 on both ends: the host's own and, in the guest, Alpine's
static 3.17.1 under `/bin/lx` or the pinned `networkstatic/iperf3:3.22.1` image
under `lx run -p 5201:5201 -p 5201:5201/udp`. Each cell is what the receiving
end counted over five seconds, with one stream or with four (`-P 4`); the
direction against the client's is `-R`. UDP runs at iperf3's default 1 Mbit/s
a stream with 1400-byte datagrams (`-l 1400`): the host's end is a loopback
forward, whose MTU would give 32 KiB datagrams, and netd does not reassemble
IP fragments. lx ran under TCG for these rows, so they say that iperf3
works, not how fast it is. Tier 3g is not built yet (F7).

<!-- iperf3 matrix: begin (generated by projects/rperf/tools/iperf3.py fill) -->
| Pair | Tier | The guest is the | Direction | Host (virt) | TCP Mbit/s | TCP -P 4 Mbit/s | UDP Mbit/s | UDP -P 4 Mbit/s |
|---|---|---|---|---|---|---|---|---|
| host Linux ↔ `iperf3` in lx (Alpine static) | 1g | client | guest → host | skronk-3 (nested, tcg) — correctness only | 23.0 | 38.4 | 1.04 (0.0% lost) | 4.14 (0.0% lost) |
| host Linux ↔ `iperf3` in lx (Alpine static) | 1g | client | host → guest | skronk-3 (nested, tcg) — correctness only | 19.9 | 3.5 | 1.05 (0.0% lost) | 3.84 (5.8% lost) |
| host Linux ↔ `iperf3` in lx (Alpine static) | 1g | server | host → guest | skronk-3 (nested, tcg) — correctness only | 20.2 | 2.0 | 1.05 (0.0% lost) | 3.44 (0.0% lost) |
| host Linux ↔ `iperf3` in lx (Alpine static) | 1g | server | guest → host | skronk-3 (nested, tcg) — correctness only | 23.1 | 35.6 | 1.05 (0.0% lost) | 4.16 (0.0% lost) |
| host Linux ↔ `iperf3` in lx (Alpine static) | 2g | client | guest → host | skronk-3 (nested, tcg) — correctness only | 81.9 | 72.7 | 1.04 (0.0% lost) | 4.15 (0.0% lost) |
| host Linux ↔ `iperf3` in lx (Alpine static) | 2g | client | host → guest | skronk-3 (nested, tcg) — correctness only | 74.1 | 43.3 | 1.05 (0.0% lost) | 4.20 (0.0% lost) |
| host Linux ↔ `iperf3` in lx (Alpine static) | 2g | server | host → guest | skronk-3 (nested, tcg) — correctness only | 98.4 | 46.4 | 1.05 (0.0% lost) | 4.12 (0.1% lost) |
| host Linux ↔ `iperf3` in lx (Alpine static) | 2g | server | guest → host | skronk-3 (nested, tcg) — correctness only | 82.2 | 75.9 | 1.05 (0.0% lost) | 4.18 (0.0% lost) |
| host Linux ↔ the `iperf3` Docker image via `lx run` | 1g | client | guest → host | skronk-3 (nested, tcg) — correctness only | 56.2 | — | — | — |
| host Linux ↔ the `iperf3` Docker image via `lx run` | 1g | server | host → guest | skronk-3 (nested, tcg) — correctness only | 56.3 | 10.9 | 1.05 (0.0% lost) | 2.28 (12.9% lost) |
| host Linux ↔ the `iperf3` Docker image via `lx run` | 1g | server | guest → host | skronk-3 (nested, tcg) — correctness only | 58.3 | 67.5 | 1.05 (0.0% lost) | 4.20 (0.0% lost) |
| host Linux ↔ the `iperf3` Docker image via `lx run` | 2g | client | guest → host | skronk-3 (nested, tcg) — correctness only | 68.7 | — | — | — |
| host Linux ↔ the `iperf3` Docker image via `lx run` | 2g | server | host → guest | skronk-3 (nested, tcg) — correctness only | 104.1 | 73.9 | 0.88 (0.0% lost) | 4.18 (0.3% lost) |
| host Linux ↔ the `iperf3` Docker image via `lx run` | 2g | server | guest → host | skronk-3 (nested, tcg) — correctness only | 70.0 | 70.9 | 1.04 (0.0% lost) | 4.17 (0.0% lost) |
<!-- iperf3 matrix: end -->

## 7. Decisions

| # | Question | Decision (Aaron, 2026-12-10) |
|---|---|---|
| IH-D5 | Who may own a raw hardware queue (tier 2) | first-party services only; untrusted code gets a VF |
| IH-D6 | Benchmark host(s) and real SR-IOV | bangerang + huburght (KVM); AWS ENA on EC2 metal for real SR-IOV, after the tiers work |

## 8. Done when

- The benchmark table above is filled in for every tier that has landed.
- A tier-3 rperf server on an isolated core sustains line rate on a real NIC
  with zero system calls in its steady state, counted by the kernel.
- An `iperf3` container on a VF (3g) measures within 10% of the same
  `iperf3` run natively on Harland.
