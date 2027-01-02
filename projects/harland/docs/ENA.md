# AWS ENA on harland: a `Queue` for the Elastic Network Adapter

| | |
|---|---|
| Ticket | AGAST #6243 (F9, under the fast-path epic #6181; decision IH-D6 in `NETWORK_FASTPATH.md`) |
| Status | The driver and its host tests landed (`nic/src/ena.ritz`, the device's records in `ena_admin.ritz` and `ena_io.ritz`, `nic/test/test_ena.ritz`), and netd runs it ("Owner" below). QEMU has no ENA: only an EC2 boot runs it on the device |
| Depends on | F1, the `Queue` and `NicControl` traits in `projects/harland/nic/src/nic.ritz` |
| Hardware | ENA (1d0f:ec20 and kin) on any Nitro instance; a `.metal` instance for tier 3 |

## Why

On a `.metal` instance every ENI attached is its own ENA PCI function with
its own MAC, IP and IOMMU domain. Give one function to one app and that app
owns a NIC: tier 3 of `NETWORK_FASTPATH.md`, with no shared netd on the
path. The same driver serves the netd tiers on EC2 in place of the
kernel's in-kernel `NetDevice` (`kernel/src/drivers/ena/`).

## Shape

`EnaNic<R: Regs, M: Mem64>` is a library like the virtio-net and e1000e
NICs: it makes no syscalls. Its owner maps BAR0 (the registers) and, on a
function that has it, BAR2 (the low-latency queue's device memory), allocates
the nine DMA runs `EnaRun` names (zeroed, as `DrvDmaAlloc` gives them), and
calls `up` with the windows, their lengths and the MSI-X entry the queue pair
interrupts on (`ena_io_vector`: the boot record's RX entry). The register
and LLQ windows are traits (`nic/src/mmio.ritz`), so the same driver runs
over `MmioRegs` on the device and over a model in the host tests.

`up` follows Linux's `ena_com`:

1. Read `VERSION` and `CONTROLLER_VERSION` (all ones: no device; below
   0.0.1: refused).
2. Reset: `READY` must be set; `DEV_CTL.DEV_RESET`, wait for
   `RESET_IN_PROGRESS`, clear `DEV_CTL`, wait for it to fall and `READY`
   to rise. Each wait is the `CAPS` reset timeout.
3. Lay the admin queue, its completion queue and the async event queue
   (AENQ) over their runs; mask the admin interrupt (the admin queue is
   polled, one command at a time, a phase bit per lap).
4. `GET_FEATURE` device attributes (the MAC, the largest MTU, the feature
   bits); `GET`/`SET_FEATURE` LLQ where there is one; `GET`/`SET_FEATURE`
   AENQ config
   (link change, fatal error, keep-alive); `SET_FEATURE` MTU 1500 when the
   device has the feature.
5. `CREATE_CQ` and `CREATE_SQ` for TX (placement DEV: the LLQ; HOST without
   one) and for RX
   (placement HOST), both CQs on the one MSI-X entry, then post every RX
   buffer the ring's share allows.

Every doorbell and LLQ offset a reply names is checked against its window
before use, and every DMA run against the device's address width.

### TX: the low-latency queue

Each frame is one 128-byte line written into BAR2 64 bits at a time: its
descriptor, the second descriptor slot zero (two slots ahead of the header
is Linux's default layout and the one asked for first), then the frame's
first 96 bytes inline. The rest, if any, the device reads by DMA from the
frame's TX buffer. The doorbell rings at `kick`, or mid-burst when the
device caps the bytes between doorbells (`LIMIT_TX_BURST`).

### TX without an LLQ: the host ring

A t3's ENA has neither BAR2 nor the LLQ feature. As Linux does
(`ena_set_queues_placement_policy`), `up` then creates the TX queue with
placement HOST over the `TxSq` run, and it does the same when a device has
only one of the two. An LLQ offered in no layout the driver knows is still
refused (`EnaUpError.LlqLayout`).

Each frame is one 16-byte descriptor naming its whole TX buffer. The header
length stays 0, which leaves the device to find the headers in the buffer.
The doorbell is written after the frame and the descriptor are visible. The
driver never reads the ring back. At most `ENA_RING_USABLE` frames are out, so no descriptor the
device may still read is overwritten.

The device reads this ring by DMA, so it is a run like the others: an IOVA in
the NIC's domain when isolated, a physical address when trusted, and checked
against the device's address width either way. An LLQ device gets the run too
and is never told its address.

### RX

A host-memory ring of 16-byte descriptors, each naming a 2 KiB buffer by
IOVA and by `req_id`; the completion names the buffer back by `req_id`, with
the frame's length and offset. A completion naming a buffer the device does
not hold is counted (`bad_completions`) and skipped; a frame split over
buffers is dropped and its buffer reposted. The checksum is trusted only for
TCP and UDP the device says it checked.

### Events and interrupts

`rx_burst` drains the AENQ first: a link-change event sets the link,
everything else is counted. The device masks a CQ's interrupt each time it
fires; `irq_arm` writes the unmask register of the RX CQ, and of the TX CQ
for `IrqOn.RxAndTx`.

Each drain (events, RX and TX completions) reads at most one lap of its ring
a call, bad entries included, so a device that completes as fast as netd
reads can't keep it in one call.

Not done: offloads, RSS and more than one queue pair, interrupt moderation,
the readless register-read mode, and a reset on a keep-alive timeout.

## Owner

netd owns the ENA as it owns a virtio-net (`RING1_DRIVER.md` sections 8-9).
`net_ring1_prepare` probes it last, after a virtio-net, an e1000e and an igb
(`kernel/src/drivers/ena/ring1.ritz` `ena_ring1_probe`): bus master off, its
reset read back, then its private DMA domain where a unit translates, or,
without translation (every EC2 instance), bus master on for a trusted owner
(`RING1_DRIVER.md` "Trusted DMA"). MSI-X entries 0-2 go to one vector on the
BSP; the queue pair interrupts on entry 1, the boot record's RX entry.

netd gets one or two windows (`driver_abi.boot`): `ENA_WINDOW_REGS`, BAR0 from its
first byte up to the first page of its MSI-X table or PBA, which the kernel
keeps (`window_below_msix`, `kernel/src/drivers/virtio/window.ritz`), and `ENA_WINDOW_LLQ`, BAR2
whole, on a function that has BAR2 (`drivers/ena/llq_bar.ritz`; the log says
`no BAR2` otherwise). `DrvMmioMap` maps both uncached: the LLQ is not write-combined yet,
which costs TX speed, not correctness. netd matches `NIC_KIND_ENA` once
(`system/src/nicboot.ritz`), allocates the nine runs and runs its loop on
`EnaNic`. It never frees a run while it holds the device: a trusted run goes
only after the reset at its exit.

The kernel's own driver (`kernel/src/drivers/ena/device.ritz`) runs only when
the probe did not find the function for netd: on an untranslated
`crash-export` boot, whose panic path sends the crash ring. One owner a boot.
When netd dies, quiesce resets the ENA (`ena_reset`) and, if the reset does
not read back, quarantines its runs and turns a trusted ENA's bus mastering
off.

## Tests

`nic/test/test_ena.ritz` runs the driver over a model of the device:
`DEV_CTL` writes run the reset handshake, the AQ doorbell runs each admin
command against the model's answers, BAR2 is a host array, and the tests
play the device's side of TX (read the lines up to the doorbell and
complete them), RX (fill the next posted buffer) and the AENQ. Every
bring-up error is reached, each admin step held silent, refused and
answered with the wrong id, and both rings run past three phase laps. The
same model without BAR2 and the LLQ feature runs the host TX ring. In four
more tests a second process completes an RX, TX, AENQ or admin entry while
the driver polls it.

`test/test_window_below_msix.ritz` holds the register window's bound,
`test/test_ena_llq_bar.ritz` what BAR2 may be,
`system/test/test_nicboot.ritz` the record netd accepts, and
`ritz0/tests/test_harland_ena_ring1.py` the probe's order and the one-owner
rule. No QEMU boot reaches the device.

On EC2: `ssh indium@<ip> uname -a` over netd's ENA (R6's launch check), then
DHCP and `rperf`, then two apps on two ENIs reachable at once.
