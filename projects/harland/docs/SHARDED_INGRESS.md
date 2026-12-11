# Sharded ingress: valet and zeus on a virtual function

How an HTTPS request gets from a NIC to a zeus worker and back on Harland,
spread across cores, without entering the kernel in the steady state. It builds
on tier 3 of [NETWORK_FASTPATH.md](NETWORK_FASTPATH.md): valet owns an SR-IOV
virtual function (VF), and netd is only the control plane. Status: design,
Indium Hardening epic (#6177).

The design in one sentence: **cores never share a receive buffer, the steady
state never enters the kernel, and the TCP receive window carries back pressure
all the way to the client.**

## 1. Today (main `543b7273c`, on Linux)

- valet terminates HTTP and hands each request to a zeus worker over a
  shared-memory ring. It copies the path and body into the worker's arena slot
  after parsing (`handle_zeus_proxy` in `valet/src/main.ritz`), then busy-polls the
  response ring.
- Each side signals the other with `futex_wake` on every request and response
  (`zeus/lib/futex.ritz:62`), even when nobody is waiting, so each message
  costs a syscall.
- When no worker has room, valet answers 503.
- valet attaches to zeus (`main.ritz:824`) before `valet_run` forks its `-w`
  workers (`main.ritz:854`). Every child inherits the same rings, which assume
  a single producer (bug, §8).

## 2. Splitting load across cores: the NIC does it

Don't share the incoming buffer at all. Give the VF several RX/TX queue pairs,
one per valet core, and let the NIC hash each packet's addresses and ports
(RSS) so every packet of a connection lands on the same queue.

- **Each valet core is a shard.** It owns one queue pair, its own `netstack`
  instance and its own TCP connections. A connection lives on one core for its
  whole life: no locks, no cache lines moving between cores.
- **Every shard listens on port 443.** The NIC's hash decides which shard
  accepts each new connection. This is `SO_REUSEPORT` done in hardware.
- **ARP isn't hashed, so it all lands on queue 0.** Shard 0 answers it and
  writes a small neighbour table the other shards only read.
- **Rejected:** a dispatcher core costs a whole core plus a cache transfer per
  packet. A shared multi-reader ring makes the cores fight over its cache lines.
- **Queue counts cap the shard count.** An igb VF has 2 queue pairs, so QEMU's
  emulated igb tests 2 shards. ENA gives up to 32 per interface on large
  instances. On some NICs only the physical function can program the hash
  table (RETA), which suits netd being the control plane.

A shard is a **process**, not a thread: Harland places processes on cores, and
a process per shard keeps a crash to one shard. All of valet's shards share the
VF's one IOMMU domain either way.

## 3. The data path of one shard

```
VF RX queue → DMA buffer → TCP → TLS decrypt ─► zeus arena slot ─► zeus
VF TX queue ← DMA buffer ← TCP ← TLS encrypt ◄─ zeus arena slot ◄─ zeus
```

- **The VF's rings and DMA buffer pool are mapped straight into the shard.**
  netd creates the VF, programs its MAC and limits, hands it over as a
  capability and steps out of the way.
- **While busy, a shard makes no syscalls and takes no interrupts.** It polls,
  keeps its MSI-X vector masked and handles up to 64 frames per pass.
- **When it runs dry it spins for a short budget** (like netd's `poll_us`),
  then unmasks its vector, which is aimed at its own core, and parks.
- **The wakeup rule: notify only a side that said it is parking.** The waiter
  sets a "parked" flag, then re-checks its ring, then parks. The sender
  publishes, then checks the flag, and only then makes the wake call. This
  applies to every ring here: NIC to shard, shard to zeus, zeus to shard.

### TLS terminates in valet, and decrypts straight into zeus's memory

valet has to decrypt. SNI is readable without decrypting, which is enough to
route by host, but routing by path needs the request itself. HTTP/2 also
carries requests for different routes on one connection, so whoever routes
must terminate TLS.

Decryption is already a copy: AES-GCM reads ciphertext and writes plaintext
somewhere. Point that output at the zeus arena slot.

- valet decrypts each TLS record into the request's arena slot, parses the
  headers there and hands zeus offsets. The bytes are touched once, by the
  decrypt, which removes today's copy after parsing.
- On the way back, encrypting from the arena into the TX DMA buffer is the
  only copy.
- TCP keeps the ciphertext until the client acknowledges it, because TLS
  records are resent byte for byte.

Later refinements:
- **`keyd`:** a small process that holds the private keys and does handshake
  signing (Cloudflare's "Keyless SSL"). A burst of handshakes can't stall a
  shard, and valet never holds a key. Harland's capabilities make this a
  natural service. Bulk record crypto stays in valet.
- **SNI pass-through:** route on SNI and pass the encrypted stream to a
  backend that terminates TLS itself. For non-HTTP backends; not the default.
- **NIC TLS offload** (ConnectX-6 Dx, E810) can join the `Queue` API later.
  Neither igb nor ENA has it.

### Plain HTTP is not forwarded verbatim

The payload arrives split across ~1500-byte frames, each with headers in front.
Handing zeus a chain of pointers into DMA buffers would let zeus hold RX
buffers, and while it does the NIC can't reuse them and drops packets. So the
shard copies headers once into a contiguous arena slot. Pointer chains are only
for large bodies, with a cap on how many RX buffers one request may hold.

## 4. A core shared between valet and zeus

Harland never moves a process to another core, so a shared "flex" core is
scheduled on purpose.

- **The flex core runs one valet shard and one zeus worker.** Each polls, then
  parks, so whichever has work runs. The kernel switches between them only when
  one goes idle. When both are busy, the timer tick time-slices them.
- **A small controller rebalances** (valet's supervisor, or netd). It reads
  counters both sides already keep in shared memory: the shard's RX ring fill
  and drops, and zeus's request ring depth.
  - When valet is the bottleneck, it gives the flex shard more RETA buckets.
  - When zeus is, it shrinks that share, and the flex zeus worker takes more
    requests.
  - It acts over seconds, with hysteresis, so it doesn't flap.
- **Moving buckets strands live connections:** their next packets land on a
  shard that doesn't own them. That shard forwards them to the owner over a
  single-producer ring between the two shards until the connection closes.

Example layout for 8 cores:

| Core | Runs |
|---|---|
| 0 | kernel BSP, netd (control plane), supervisor, ssh |
| 1-3 | valet shards on VF queues 0-2 |
| 4 | flex: valet shard 3 (variable RETA share) and zeus worker 3 |
| 5-6 | zeus workers |
| 7 | mausoleum |

## 5. Back pressure: credits, ending at the TCP window

Every hop has a fixed capacity, and running out pushes back on the hop before it.

1. **zeus → valet:** ring slots and arena space are credits. A shard picks a
   worker by least outstanding work (check two at random, take the emptier),
   not round-robin. Ring depths are already in shared memory, so this is free.
2. **valet → client:** with no credit, the shard stops reading that
   connection instead of answering 503. The TCP receive window closes and the
   client slows down. For request bodies, the advertised window is at most the
   free space in that request's arena slot, so what TCP lets in is exactly
   what zeus has room for.
3. **Shedding load:** answer 503 with `Retry-After` only when a request has
   waited longer than a target time (CoDel's idea), which bounds latency
   instead of letting queues grow.
4. **New connections:** cap each shard's accept queue, and use SYN cookies
   past it, so a SYN flood can't fill the RX ring.
5. **zeus → valet responses:** when the response ring is full, the zeus worker
   parks until the shard drains it.

## 6. What Harland is missing

| Need | Today | Card |
|---|---|---|
| VF with several queue pairs, RETA programming from the PF | one queue, no RSS | F3, new: VF multi-queue |
| MSI-X entry aimed at each queue's core | `nic_msix_aim` exists, aims everything at netd's core | new: per-queue MSI-X |
| Pin a process to a core from userspace | no API | F5 |
| `netstack` instance per shard, shared neighbour table | one instance in netd | new |
| zeus client on Harland over `ShmObject`, park-flag wakeups | Linux futexes only | new |
| Decrypt into the arena; window tied to arena space | parse, then copy | new |

## 7. Open questions

- **zeus shape:** per-core zeus shards each fed by one valet shard (cheapest:
  no cross-core traffic at all), or a shared worker pool (most flexible). The
  credit scheme in §5 works for both; the pool is the default until a
  benchmark says otherwise.

## 8. Bugs this design found on main

- **`valet -w N -z` likely shares one zeus connection across processes.** The
  attach precedes the fork (§1), so N producers write rings built for one.
  Not yet reproduced.
- **Every ring message makes a `futex_wake` syscall** (§1). The park-flag rule
  in §3 fixes it on Linux too.

## 9. Done when

- Two valet shards on QEMU's igb VF serve HTTPS to zeus with no syscalls in
  the steady state, checked by a syscall counter in the benchmark.
- Overloading zeus slows the client through the TCP window, with no 503 until
  the latency target is passed.
- The flex controller moves RETA buckets under a skewed load without dropping
  a connection.
