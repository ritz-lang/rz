# AWS ENA on harland: a `Queue` for the Elastic Network Adapter

| | |
|---|---|
| Ticket | AGAST #6243 (F9, under the fast-path epic #6181; decision IH-D6 in `NETWORK_FASTPATH.md`) |
| Status | The driver and its host tests landed (`nic/src/ena.ritz`, the device's records in `ena_admin.ritz` and `ena_io.ritz`, `nic/test/test_ena.ritz`). The EC2 run waits for harland booting on EC2 (B4) |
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
NICs: it makes no syscalls. Its owner maps BAR0 (the registers) and BAR2
(the low-latency queue's device memory, write-combined), allocates the eight
DMA runs `run_bytes` names (zeroed, as `DrvDmaAlloc` gives them), and calls
`up` with the windows' lengths and the MSI-X entry the queue pair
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
   bits); `GET`/`SET_FEATURE` LLQ; `GET`/`SET_FEATURE` AENQ config
   (link change, fatal error, keep-alive); `SET_FEATURE` MTU 1500 when the
   device has the feature.
5. `CREATE_CQ` and `CREATE_SQ` for TX (placement DEV: the LLQ) and for RX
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

Not done: offloads, RSS and more than one queue pair, interrupt moderation,
the readless register-read mode, and a reset on a keep-alive timeout.

## Tests

`nic/test/test_ena.ritz` runs the driver over a model of the device:
`DEV_CTL` writes run the reset handshake, the AQ doorbell runs each admin
command against the model's answers, BAR2 is a host array, and the tests
play the device's side of TX (read the lines up to the doorbell and
complete them), RX (fill the next posted buffer) and the AENQ. Every
bring-up error is reached, each admin step held silent, refused and
answered with the wrong id, and both rings run past three phase laps.

On EC2, after B4: DHCP and `rperf` over an ENA function, then two apps on
two ENIs reachable at once.
