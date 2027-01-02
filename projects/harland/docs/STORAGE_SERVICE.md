# Storage as a swappable service

The storage stack (the block drivers, Goliath 2 and the disk encryption) moves
out of the kernel into one ring-2 service, `goliathd`, so that a Goliath fix or
a faster driver is swapped in on the running machine, as netd is. The same move
gives the system a real page cache, file `mmap`, and a path from an application
to its cached data that makes no system call.

Status: design (AGAST #7116). ST1 is built: a DEVICE capability names
devices by class or address, and a service can own a virtio disk the kernel
leaves alone (9.1 to 9.3, 9.6 say what is there and what is not). The rest
is not. Sections 3 to 9 are written as recommended; section 12 says which choices are decided by this
document and which are open `[decision]` cards. Section 13 is the build plan.

Aaron, 2026-12-24: "we can restart netd. I also want to be able to restart the
storage layer too. Let's say I fix a bug in goliath and want to hot-swap it
from the OS I'm building it on. Or a performance improvement. I need a way to
have the new driver process pick it up. Also wondering if we can ... keep the
driver device IO out of the kernel too, so we can read/write from mmap'd files
without going to the kernel. Not sure what that means with FDE." And: "It
needs to be fast and actually run properly."

Related: [SYSTEM.md](SYSTEM.md) (the system as built),
[NETD_LIVE_SWAP.md](NETD_LIVE_SWAP.md) (the swap this one copies),
[SUPERVISOR.md](SUPERVISOR.md) (svcd, manifests; its section 23, from #7106,
is the root-critical service class this service is the first member of),
[FULL_DISK_ENCRYPTION.md](FULL_DISK_ENCRYPTION.md),
[ROOT_POOL.md](ROOT_POOL.md), [PERSISTENT_TREE.md](PERSISTENT_TREE.md),
[SMP_USER.md](SMP_USER.md), and
[GOLIATH2_PROPOSAL.md](../../goliath/docs/GOLIATH2_PROPOSAL.md) sections 6.1
to 6.3 (groups, intent logs, the durability contract), 6.13 (caches), 6.16
(encryption) and 8.3 to 8.4 (the service, memory objects).

Paths: `K/` is `../kernel/src/`, `G/` is `../../goliath/src/`. Line numbers
are those of `3b9a07a27`, the commit this design was written against;
`K/fs/pool_thread.ritz` is newer than that (#7135) and is cited whole.

Every number in this document is marked: **[m]** measured, with where;
**[c]** read from the code; **[e]** an estimate, with what it is derived from.
An estimate is a target for a build card to measure, not a result.

## 1. Today, measured

### 1.1 The path

A `read` of a file in `/home` today [c]:

1. The caller's syscall is forwarded to the boot CPU if it runs on another
   (`K/syscall/runtime/entry.ritz:359-383`): every pool call runs on the BSP
   ([SMP_USER.md](SMP_USER.md) section 2, "fs, the pool").
2. It takes the pool's gate, a plain flag held for the whole operation, device
   waits included (`K/fs/persist.ritz:166-194`).
3. Goliath fetches the whole 128 KiB record that holds the bytes
   (`G/file_records.ritz:169-245`), verifies its hash, and copies the part
   asked for into the caller's buffer.
4. The block driver moves at most 64 KiB a request through a bounce window,
   one request in flight per device, and the caller parks until it completes
   (`K/drivers/virtio/blk.ritz:141-152, 404, 419-447`; NVMe and AHCI the same,
   `K/drivers/nvme/nvme.ritz:167-169, 256`, `K/drivers/ahci/fis.ritz:31-34`).

What the kernel keeps in memory for a pool is bounded and small: a record
cache of min(free RAM / 8, 16 MiB) per pool (`K/fs/persist.ritz:287-294`),
holding records as stored, so a record of an encrypted home is unsealed again
on every hit (`G/file_records.ritz:220-224`); tree nodes up to RAM / 64
(`K/fs/pool_glue.ritz:73-86`). There is no page cache and no file mapping:
`mmap` is anonymous only (`K/syscall/runtime/memory.ritz:232-236`), the only
fault the kernel resolves is demand-zero (`K/arch/x86_64/exceptions.ritz:243-255`),
and a program in a pool is read whole into the kernel heap and copied at every
spawn, its text shared with nobody (`K/fs/kfs.ritz:1457-1493`).

A fix to any of this is a new kernel and a reboot.

### 1.2 What #7100 measured

`diskperf` (#7100, `projects/rperf/tools/disk_layers.sh`), a run of its
branch at `e0eab3432`, 2026-12-24, after its fixes to Goliath and the
ciphers: KVM on skronk-2, a 2 GiB raw disk on virtio-blk, `--size 256M
--files 500 --sync-ops 64`. The device column is the time inside the block
driver (`/sys/storage/io`); the rest of each run is Goliath and, on `fde`,
the crypt layer. This design uses the proportions, not the absolute
values. [m]

| Workload | pool (plain) | of which device | fde (ChaCha20 under the pool) | of which device |
|---|---|---|---|---|
| sequential write, 256 MiB | 2.54 s, 106 MB/s | 0.35 s (14%) | 5.95 s, 45 MB/s | 0.87 s (15%) |
| sequential read, 256 MiB | 2.00 s, 134 MB/s | 0.38 s (19%) | 4.49 s, 60 MB/s | 0.40 s (9%) |
| random 4 KiB read, 4096 ops | 963 µs/op | 171 µs/op | 1886 µs/op | 189 µs/op |
| random 4 KiB write, 4096 ops | 2184 µs/op | 370 µs/op | 4372 µs/op | 634 µs/op |
| 4 KiB write + fsync, 64 ops | 2406 µs/op | 453 µs/op | 4859 µs/op | 641 µs/op |
| create 500 files (7 KiB each) | 542 µs/file | 14 µs/file | 710 µs/file | 48 µs/file |
| open, read, close 500 files | 110 µs/file | 22 µs/file | 168 µs/file | 30 µs/file |

Its profile of the plain pool's sequential runs put about 76% of the samples
in BLAKE3, and of the encrypted volume's about 60% in ChaCha20: the record
hash and the cipher, both scalar code.

#7100's final table (`587c99150`, DISK_PERFORMANCE.md; a 1 GiB file, 2000
small files, images on a tmpfs) agrees with this one: 113 MB/s written and
116 MB/s read on the plain pool, 67 and 68 on `fde`, 55 and 55 in a sealed
home; 947 random reads and 417 random writes a second; 394 synced writes a
second; the device itself moving 400 to 700 MB/s. What bounded the
hash then was the compiler: rllvm kept every value in a stack slot, and
BLAKE3 ran at about 130 MB/s. It now keeps them in registers and BLAKE3 runs
at about 730, against 820 under clang; DISK_PERFORMANCE.md has the disk's
rows since. **What bounds the hash now is that it is scalar code.** Every Harland program is compiled by the
same rllvm. So the hash is no faster in a process than in the kernel, and
nothing in this design assumes it is.

The same boot's log gives what a mount costs [m]: opening the storage pool
read 700 KiB and took 9 ms (`[g2] Opening pool and checking retained states`
to `Pool opened`), the root pool 1664 KiB and 16 ms.

### 1.3 What the probes measured

`storeprobe` (`projects/rperf/storeprobe`), on the same host as 1.2, in
three boots of the debug image: KVM, 4 CPUs, 2 GiB, plain pools on
virtio-blk. Each figure is the median of the three boots' medians, with
their range where it is wide; every row of every boot, the method and the
caveats are in [T7116_MEASURED.txt](T7116_MEASURED.txt). The host is itself
a KVM guest, so whatever leaves the guest here (a kick to another CPU, a
halt and its wake) costs more than on bare metal, by an amount that was not
measured. [m]

**These are the host's quiet figures.** The three boots ran with the host's
load near 25. Ten more, with it between 58 and 85, read 15 to 70% higher on
every row that stays on one CPU (a cached read 8.0 to 10.0 µs for 5.7; the
fault 1.1 µs for 1.0; the copy 0.5 to 0.6 µs for 0.42) and up to four times
higher on every row that crosses CPUs or wakes one (a forward 14 to 60 µs
for 13; a parked round trip after 100 µs of quiet 11 to 55 µs for 10; the
same-CPU round trip 6 µs in some boots and 9 in others). The polled round
trip did not move. The probe as it was for the three boots and as it is
committed read the same at the same load, so this is the host. Three more
boots on a later base, with the load near 10, read within 5% of the first
three on every file row but two, and moved the median of one row: the
round trip after 2 ms of quiet, below. What the design takes from the
table is the order of the costs, which held in all sixteen boots but for
that row in that one boot, and a gate that compares two paths runs them in
alternating boots (10.4).

| One call | From the boot CPU | From any other CPU |
|---|---|---|
| A call that stays on its CPU (`clock_gettime`) | 0.35 µs | 0.35 µs |
| A small call that must run on the boot CPU (`stat` of a `/sys` file) | 1.0 µs | 14.1 µs: forwarded |
| `seek` on a pool file | 0.50 µs | 13.0 µs: forwarded |
| `read` of 4 KiB, cached, from a pool file (`/var`) | 5.7 µs | 21.9 µs (18.9 to 23.7): forwarded |
| `read` of 4 KiB from the RAM tree (`/tmp`) | 3.6 µs | 3.9 µs: not forwarded |
| open, read 4 KiB, close, a pool file | 24.3 µs | 63.5 µs (62.2 to 71.9): three forwards |
| open, read 4 KiB, close, the RAM tree | 8.3 µs | 18.9 µs (18.8 to 26.4): the open is forwarded |

A forward adds about 13 µs to a call here.

| Memory | |
|---|---|
| A fault the kernel resolves itself (demand-zero), a page | 1.0 µs (0.91 to 1.17), on any CPU |
| A second touch of a page that is mapped | 0.010 µs |
| `munmap`, a page | 0.39 µs on the boot CPU, 0.42 µs on another |
| A copy of 4 KiB in user space | 0.42 µs: 10 GB/s |
| A copy of 128 KiB | 13.4 µs: 10 GB/s |

| A request and its reply over shared memory, between two processes | On two CPUs | On one CPU |
|---|---|---|
| Both sides poll | 0.27 µs (0.11 to 0.31) | |
| Both sides park (`ShmWait`, `ShmNotify`), back to back | 1.4 to 1.9 µs at the median, in two modes: about 1.4 µs when the other CPU has not gone idle, 5 to 13 µs when it has | 5.9 µs |
| Both park, 100 µs between requests | 10 µs (9.5 to 12.6) | 6.1 µs |
| Both park, 2 ms between requests | 35 µs (24 to 45) at the median, up to 190 µs at the 90th percentile: the CPU has halted, and this is the row the nested host inflates most. The median is not stable: of six more readings in the three later boots, five were 33 to 39 µs and one 129 µs, where the slow wakes were half or more | |

The same Ritz code as a Linux program on that host, where clang compiles
it (`./rz bench cryptosec`, at this design's base, before #7100's faster
BLAKE3 and ChaCha20) [m]: BLAKE3 of a 16 KiB record 292 MB/s; AES-256-XTS
550 MB/s; ChaCha20 364 MB/s; AES-256-GCM sealing a 16 KiB record 440 MB/s.
These say what the source can do, not what Harland does with it: the
kernel's BLAKE3 in 1.2 works out at about 176 MB/s (76% of a 2.0 s read of
256 MiB) [derived from m], and #7100 puts it at about 130. This document
uses 130 to 176 MB/s for a hash on Harland, in the kernel or in a process.
There is no ChaCha20-Poly1305 bench, so the cipher a sealed record
actually uses is **not measured**.

### 1.4 What the numbers say

1. **The device is not the bottleneck; the CPU work around it is.** Four
   fifths of a sequential run is hashing and ciphering on one CPU, the boot
   CPU, with every other file call in the machine queued behind it.
2. **Nothing is cached where a reader can reach it.** A random 4 KiB read
   costs a 128 KiB device read and a 128 KiB hash every time, about 1 ms,
   because a 256 MiB file does not fit a 16 MiB cache.
3. **A boundary crossing is small against any of it.** A request and its
   reply between two processes cost 0.3 to 10 µs (1.3); the operations in
   1.2 cost hundreds.
4. **The largest per-call cost today is not in the storage stack at all.**
   Every file call from every CPU but the boot CPU is forwarded, at about
   13 µs a call here: an open, a read and a close of a cached file cost
   24 µs on the boot CPU and 64 µs anywhere else.

So the design does not have to buy back the cost of leaving the kernel: for
three CPUs in four the kernel path is already the dearer one. It has to
spend the move on what the kernel cannot easily have: a cache the size of
free memory that applications map, a device queue deeper than one, and file
work that is not tied to the boot CPU.

## 2. The design in one page

```
 app (ring 3)                          goliathd (ring 2, its own CPU)
 ┌───────────────────────────┐         ┌──────────────────────────────────┐
 │ ritzlib.fs                │  rings  │ exchanges ─► Goliath 2 (one       │
 │   open/write/fsync ───────┼────────►│   thread owns every pool)        │
 │   read ──┐                │◄────────┼─ completions                     │
 │   mmap ──┤ no call at all │         │ crypto (AEAD per owner; the      │
 └──────────┼────────────────┘         │   crypt block layer until then)  │
            ▼                          │ driver library: virtio-blk,      │
   memory objects: one per file,       │   NVMe, AHCI, queue depth > 1    │
   plaintext pages, held by the  ◄─────┼─ supplies and cleans pages       │
   kernel, mapped into both            └───────────┬──────────────────────┘
            ▲                                      │ MMIO, IRQ, DMA arena
   kernel: faults, dirty pages,                    ▼ (ciphertext only, behind
   handover, the RAM tree                   the device       the IOMMU)
```

1. **One service, `goliathd`:** the block drivers as a library, Goliath 2 and
   the ciphers in one process that owns every storage controller and every
   pool (section 3).
2. **The kernel keeps what it needs to start that process and to survive
   it:** the RAM tree (`/boot`, `/run`, `/tmp`, `/etc`), `/sys`, the path
   routes, and four mechanisms it grows: storage devices as assignable
   devices, an exchange by service name, memory objects with a pager, and
   memory it keeps for a name across the processes that serve it (section 4).
3. **The page cache is a set of memory objects,** one per file. The service
   fills and cleans them; the kernel holds their frames and maps them into
   whoever the service grants. A read of cached data is a copy from a mapping,
   an `mmap` is the same mapping, and neither makes a call (section 5).
4. **A swap is a clean crash plus an adoption.** The old service makes
   everything durable and freezes; the new one opens the pool from the
   device, writing nothing until it is the server, and adopts the clients'
   exchanges, the open handles, the memory objects and the keys. Nothing of
   Goliath's in-memory state is carried (section 6).
5. **A crash costs what a power cut costs, and no more:** the unsynced tail
   of the open group. The pages, the keys and the clients' exchanges outlive
   the process (section 7).
6. **Plaintext exists in memory objects and in the service; ciphertext on
   the wire.** The device's DMA domain holds only what is written to the disk.
   The keys live in memory the kernel holds for the name and never reads
   (section 8).

## 3. The split

### 3.1 One service

**Recommended (ST-D1): one process holds the drivers, Goliath and the
ciphers,** as GOLIATH2_PROPOSAL 8.3 proposes and as netd holds its NIC driver
and its stack. A block-driver service under a filesystem service is rejected:

| | One service | Driver service + filesystem service |
|---|---|---|
| A record read | Goliath calls the driver library; the device writes into the service's own DMA arena | one more ring crossing per request (1.3), and the filesystem's buffers must be mapped into the driver's DMA domain or copied |
| A Goliath fix | one swap | one swap, and the device does not move |
| A driver fix | one swap | one swap of the smaller service |
| What must be right | one handover | two, and the order between them when both change |
| Who reads the labels at boot | the one process that owns every disk | the driver service must serve raw blocks to a second process before any pool exists |

The second column's one advantage, a Goliath swap that never touches the
device, is worth about 1 ms of a blackout budgeted at 20 (6.4), and costs
a crossing on every request for ever.

**One process for every pool.** The unit the kernel can assign is a PCI
function, and one function can hold several disks: an AHCI controller's
ports, an NVMe controller's namespaces. The root pool and the storage pool
on one controller cannot belong to two processes. So `goliathd` serves every
pool on every controller it is given, and it is given them all. The block
layer stays a library seam (`BlockDevice`, `G/block_store.ritz:94-106`), and
names are per pool in the route table (5.1), so a second instance for a second
controller is a manifest change later, not a protocol change.

A process has one thread (SYSTEM.md, "Processes"), so one `goliathd` runs
Goliath on one CPU: the proposal's own model, "the pool is owned by one
thread; requests arrive on rings; the core takes no locks". What makes that
enough is that the cached read path does not go through it at all (5.5).
Hashing and ciphering on more CPUs is helper processes in the service's job
sharing its arena (13, ST17), not threads.

### 3.2 What stays in the kernel

| Stays | Why |
|---|---|
| The RAM tree: `/boot`, `/run`, `/tmp`, `/etc`, the initramfs (`K/fs/kfs.ritz`, Goliath 1's namespace over a heap store) | the binaries that start and restart storage are read from it; it must not depend on what it starts |
| `/sys`, and the route from a path to what serves it (`K/fs/route.ritz`) | a pool path now routes to a service name |
| The fd table, pipes, ptys | an fd on a pool file names a handle the service holds (5.1) |
| PCI, the IOMMU, MSI-X, the interrupt table | the kernel still decides who owns a device and where it may write |
| USB mass storage for the crash file (`K/drivers/usb/msc.ritz`) | a panic cannot ask a service |

| Leaves the kernel | To |
|---|---|
| `K/drivers/virtio/blk.ritz`, `K/drivers/nvme/`, `K/drivers/ahci/`, `blk_stats` | the driver library in `goliathd` |
| `K/fs/g2.ritz`, `persist.ritz`, `pool_fd.ritz`, `pool_glue.ritz`, `root_pool.ritz`, `root_seed.ritz`, `storage_claim.ritz`, `storage_detect.ritz`, `layout.ritz` | `goliathd`'s binding |
| `K/fs/pool_thread.ritz`: `kpool`, the kernel thread that commits the open group and steps the scrub and the reseal once the boot CPU's tick finds one due | no thread: `goliathd`'s loop wakes at its own next deadline (5.5) |
| `K/fs/crypt_block.ritz`, `crypt_volume.ritz`, `block_key.ritz`, `key_end.ritz`; `BlockHeaderRead`, `BlockKeyInstall`, `BlockKeyWipe` | `goliathd`; the calls become requests (8.4) |
| `/sys/storage/*` | served by `goliathd` with `SysfsRegister`, as netd serves `/sys/net` |

The kernel's own storage stack is deleted once every boot mode runs on the
service (ST-D2, section 9.4, for machines without DMA translation). Until
then a boot word picks one or the other, never both on one disk. On a boot
that picks the service `kpool` starts and is never woken: the kernel has no
pool for work to be due on (`kfs_work_due`, `K/fs/kfs.ritz`) [c].

### 3.3 Boot

Today the kernel mounts the root pool itself and loads PID 1 from it
(`K/main.ritz:482-499`; ROOT_POOL.md D3). A kernel with no block driver
cannot. The boot payload, the initramfs the loader already reads into RAM,
grows from the rescue shell alone to the **boot set**:

| In `/boot` | Today | With the service |
|---|---|---|
| `/boot/bin/sh` | yes | yes |
| `/boot/bin/init`, `svcd`, `svc`, `goliathd` | on the root pool | here |
| `/boot/etc/services/goliathd.toml` | | here: a root-critical manifest comes from the image, and before storage runs the image is the boot payload |
| `/boot/etc/keys/root/` | in the system dataset (SUPERVISOR.md section 10) | a copy here: svcd checks `goliathd`'s signature before any pool is mounted |

Debug builds of init, svcd, `svc` and netd are 0.33, 0.53, 0.07 and 1.9 MiB
[m]; with a `goliathd` of netd's size the payload stays under 4 MiB, against
the 32 MiB the build refuses (ROOT_POOL.md section 4).

The order, on SUPERVISOR.md section 23.2's two phases:

1. The loader reads the kernel and the boot payload. The kernel makes the RAM
   tree, probes PCI, and puts every storage function it finds in a DMA domain
   of its own with bus mastering off (9.3). It mounts nothing.
2. PID 1 is `/boot/bin/init`. It starts `/boot/bin/svcd`, which copies the
   root-critical binaries to `/run/svcd/bin` and starts `goliathd` from there.
3. `goliathd` takes every storage device (9.2), serves `storage` and tells
   svcd `Ready`; then it reads the labels and mounts the pool `root=` names
   read-only. A plain storage pool mounts too; an encrypted one waits for
   its key (8.4). A call on a pool that is not up yet parks.
4. init seeds `/etc` from the root pool, the copy the kernel makes today
   (`K/fs/root_seed.ritz`): PID 1 may write the RAM tree's `/etc` until it
   seals it, once. It runs the unlock stage when the storage pool is locked,
   and tells svcd that storage has settled. svcd starts the boot set.

The kernel no longer starts the first netd (`K/net/ring1.ritz:430`): on a
root-pool image its binary is on a pool that is not mounted yet. svcd starts
it, as SUPERVISOR.md section 17.4 already intends.

An image that boots without `root=` (the release, EC2 and laptop disks) has
its whole system tree in RAM. Nothing changes for it but who serves `/var` and
`/home`.

### 3.4 Rescue

`/boot/bin/sh` on the console, as today, in three cases instead of one: no
disk holds the pool `root=` names (today's case); `goliathd` cannot start,
because its manifest or its signature is refused; `goliathd` is up and reports
the root pool unusable. A root-critical service is never `failed`
(SUPERVISOR.md 23.1): svcd keeps starting it every 8 s behind the shell, and
the shell has `svc status` to say why. The rescue set gains a `goliath2`
checker only if it fits; `goliathd --check DEVICE` covers the same ground.

### 3.5 Not taken

- **Lending a device queue to an application,** as `QueueGrant` lends a NIC
  queue (`K/syscall/runtime/queue.ritz:90`). An NVMe queue addresses every
  block of its namespace and carries ciphertext: an application holding one
  bypasses Goliath's capabilities, its hashes and its ciphers at once. The
  NIC case is safe because a packet is not somebody else's file. The fast
  path here is the mapped page, which needs no queue.
- **An instance per pool.** Refused by shared controllers (3.1).
- **The filesystem as a library in each application.** One writer per pool is
  what makes Goliath's commit simple; many processes sharing a device would
  need the locks the core does not have.

## 4. What the kernel must grow

| Mechanism | Today [c] | Needed | Section |
|---|---|---|---|
| A storage device a process can own | built for virtio-blk (ST1), NVMe and AHCI (ST12): DEVICE names devices, and the table of them is `K/drivers/device_table.ritz` | a freeze of several devices at once | 9 |
| An exchange with a named service | one kernel slot for netd (`K/syscall/runtime/net.ritz:99-110, 489-537`): one exchange a process, 64 in all, 8.2 MiB each, allocated whole | the registry of #7021 hands out exchanges, sized by the service, whose arena pages are allocated when touched | 5.2 |
| Memory objects with a pager | SHM objects: allocated whole, 16 MiB at most, 96 in all, mapped whole (`K/mm/shm.ritz:57-62, 151-196, 352-389`); no fault reaches another process | sparse objects of any size, mapped in part, whose missing pages are asked of the service that made them | 5.4 to 5.8 |
| Write tracking | a write fault on a present read-only page kills the process; accessed and dirty bits are unused (`K/mm/vmm.ritz:25-26`) | a clean page is mapped read-only; the first write marks it dirty | 5.7 |
| Kept memory | none: what a service knows dies with it, and the kernel holds the cipher key itself (`K/fs/block_key.ritz:68`) | memory the kernel holds for a service name and gives to whoever serves it next: the handover record, the service's ledger, and the keys, the last never read or dumped and wiped at every machine end | 6.2, 7, 8.3 |
| A name with a state | #7021: a name has a server and at most one standby | a name is serving, frozen or adopting, and everything the kernel holds for it moves in one call | 6.2, 9.2 |
| Kernel access to a user buffer inside a file mapping | a page that is not present or not writable is `Fault` (`K/mm/uptr.ritz:90-156`); a kernel-mode fault on it is a panic (`K/arch/x86_64/exceptions.ritz:328-332`) | resolved as the program's own fault would be | 4.2 |
| A wake that is not a tick late | built (ST7): a service class in `K/proc/table.ritz`, set by a manifest's `cpu = "service"` | a request to a service runs the service next | 4.1 |
| A deadline on a call to a service | built (ST6): `ServiceLimit`, a limit a process sets on each of its waits (`K/fs/link_rows.ritz`) | svcd and init never wait for storage without one | 6.6 |
| A fault a program can survive | any unresolved fault ends the process with status 128 + vector (`K/arch/x86_64/exceptions.ritz:350-356`) | one registered recovery point a failed pager fault returns to with an errno | 5.6 |

Everything else is already there and already generic: IRQ objects, DMA runs,
`DrvMmioMap`, `DrvDmaAlloc`, `drv_device_hand_over`, `dma_private_domain`,
`pci_dma_requesters`, the control page, the snapshot format, svcd's
signature check, rehearsal and swap.

### 4.1 Wake latency is part of the design

The scheduler switches on a 10 ms tick. An unmarked service woken on a CPU
that is running something else waits for that tick: the same effect
puts a 10 ms median on netd's row when a busy-polling process shares its CPU
(NETWORK_FASTPATH.md, the tier 1 row beside a tier 2 server: 10,022 µs p50
[m]). A file call that took 10 ms to start would undo this design. Three
rules, the first two the kernel's:

1. **A blocking request donates.** A process that parks on a service's
   exchange, on the service's own CPU, is switched to that service directly;
   the service's reply switches back. This is the rule for one CPU and for
   a shared one: 5.9 µs a round trip today without it [m, 1.3].
2. **A service's wake preempts.** Every process runs at CPL 3, so "service"
   is a mark the manifest sets (`cpu = "service"`), not a ring. The kick
   that wakes a marked process takes its CPU from an unmarked one at once,
   not at the next tick.
3. **A busy service polls.** After it answers a request the service polls
   its rings for a window (100 µs by default) before it parks, and a caller
   on another CPU polls for its reply for as long before it parks. Between
   two polling sides a round trip is 0.27 µs; between two parked ones it is
   1.4 to 10 µs here, and 35 µs or more once the CPU has halted [m, 1.3]. So a burst
   of file calls, which is what a build is, pays the wake once.
   `goliathd` wakes the clients that sleep on the round's answers first, and
   does not poll after a round that answered nothing, while a request waits
   for the disk, or for the 64 answering rounds after it answered a client on
   its own CPU, which its poll would keep off it (`goliathd/src/polling.ritz`).

Rule 2 is not the first of its kind. The desktop's work on the same
scheduler (#7037) gives it a batch class, a kick when an interactive
process wakes on a CPU that runs a batch one, and a mailbox drained before
the next process is picked. The service mark is one more class of that
scheme, not a second mechanism (SMP_USER.md section 4). Rule 3 is
`ritzlib.shm`'s `poll_before_park`, over the window `poll_window_us` gives:
none when both sides are on one CPU, where polling keeps the peer off it.

`tools/test_service_sched_boot.sh` measures the first two rules with
`storeprobe`'s service rows. Three boots on skronk-2, a KVM guest under a host
load of 10 to 19 [m]; each figure is the range of the boots' own:

| Row | Median | Beside it, in the same boots |
|---|---|---|
| a request 100 µs after the last, a busy loop on every CPU, the caller polling | 9.8 to 9.9 µs | bare, both sides parked: 9.6 to 9.7 µs |
| the same after 2 ms | 12.1 to 13.6 µs; 10th percentile 11.1 to 11.7 µs, 90th 14.4 to 24.7 µs | a forwarded call after the same quiet, under the same loops: 51 µs, 67 µs and 8.0 ms; 10th percentile 27 to 75 µs, 90th 7.7 to 8.0 ms |
| a round trip on one CPU | 5.7 to 5.8 µs | between two unmarked processes there: 6.1 to 6.2 µs |

The forwarded call has no mark, and its median is not stable: it takes tens of
microseconds or about 8 ms, which is what is left of a 10 ms tick after the
2 ms of quiet. Without the mark the first row is 9.9 ms.

`goliathd` is pinned away from the boot CPU and, where there are CPUs
enough, away from netd's: `place_pinned` reserves a CPU without making it
exclusive (SMP_USER.md section 5), and two polling services on one CPU
would each keep the other off it. With too few CPUs they share one and rule
1 carries them.

A call on the service's hot path or on the swap's blackout path is
`SYS_LOCAL` (SMP_USER.md section 2) wherever the kernel's ownership rules
allow it: a forwarded one costs about 13 µs more here [m, 1.3], and netd's swap
found twenty of them in one adoption (NETD_LIVE_SWAP.md, "What runs
today"). 4.2 says which of the new calls are local and which cannot be.

### 4.2 The kernel's rules for a memory object

The kernel today is built on ownership, not locks: each piece of state has
one CPU that writes it, another CPU asks by message, and **only the boot
CPU waits for another CPU's answer** (SMP_USER.md section 2, "No
deadlock"; section 3). A page cache that every CPU faults on and one
service fills has to be fitted to that, and the fit is the part of this
design most able to go wrong. These are its rules. ST8 builds them as a
host-tested model first, as the mailbox protocol was (`test_smp_proto.ritz`).

1. **One lock an object, a leaf.** It covers the object's pages (state,
   frame, reservation), its dirty list and its list of mappers. It is a
   leaf in SMP_USER.md's sense: held for one lookup or one change of state,
   with nothing else taken and nothing waited for inside it. The
   sequence-counter gate the namespace uses does not serve here: its reader
   forwards when it loses, and a page fault cannot forward.
2. **What any CPU does itself, under the lock:** map a page that is
   present; mark a clean page of a reserved record dirty at its first store
   (5.6); supply pages (the service's CPU); queue a fault for the pager and
   park the process.
3. **What takes a page away from a process is a round, and runs on the CPU
   that asks for it:** the service's for its `Clean`, `Evict` and `Revoke`,
   which carry a batch, and for the kernel's own reclaim of a mapped page
   the CPU that is short of frames. The round sets the new state under the
   lock, so that no fault maps the page back; asks the CPU each mapper is on
   to change its page tables and flush, by the owner-side message `Munmap`
   of a foreign space uses today, with a write-protect beside the unmap
   (SMP_USER.md section 3); waits for every answer; and only then lets a
   frame go or lets the call return.

   **One round at a time on an object.** The new state is set in the same
   hold of the lock as the object's round mark, which stays until the last
   answer is in. A round walks the object's list of mappings and lets the
   lock go at each one; two walks of one list would hide mappings from each
   other. One reclaim runs at a time on the machine, for a second would find
   memory empty just before the first one's frames are free. A CPU that
   waits for an answer, for another's mark or for another's reclaim holds no
   lock and answers other rounds' messages meanwhile, so every wait ends
   (SMP_SCALE.md 4.4). The one message it keeps for later, while it waits
   for an answer inside a system call, is one for a page that call has
   checked and not yet touched (rule 4).
4. **The kernel reaches a user buffer as the program would.** A system call
   whose buffer lies in a file mapping walks the page tables immediately
   before it copies, on the CPU the process is on, with no park between the
   walk and the copy. A page that is present is copied. A clean page that
   is to be written is made dirty first, as a store would make it (5.6). A
   page that is absent means the call has changed nothing yet: the kernel
   queues the fault, parks the process, and runs the call again from its
   start when the page is there. A call that parks for another reason (a
   read from an empty pipe) walks again when it resumes and takes nothing
   from the pipe that it cannot deliver. Rule 3's changes land only at a
   safe point of that CPU, never inside the walk and the copy, nor in a
   wait for another CPU between the two.

   The kernel does this in one place, not in each call
   (`K/mm/userlease.ritz`). The check of a buffer (`K/mm/uptr.ritz`) notes
   the pages of file mappings the call holds, and each time the process
   goes on after a park the pages it still holds are made ready again
   before the call sees anything. A page the pager refuses by then is
   replaced by a scratch frame, which the program never sees, and the call
   fails with the pager's errno; a call that has moved bytes already asks,
   stops, and returns how many. **A call holds no such page while it holds
   something another process needs:** getting one back waits for a pager.
   So a path is copied before it is looked up, and `read`, `write` and
   `getdents64` of a pool file go through a kernel buffer
   (`K/syscall/runtime/bounce.ritz`), whatever memory the caller's is in:
   the pool's code never touches a user page (`K/mm/user.ritz`).
5. **A virtual machine cannot be given a file mapping.** `vm_map_user`
   copies host frames into nested tables that rule 3 does not reach
   (`K/vm/svm.ritz:707-709`); it refuses a range backed by an object. A
   hypervisor reads the file into its own memory.
6. **The kernel's reclaim, when frames run short,** takes clean pages that
   no process maps, on whichever CPU is short, under the lock: no message
   is needed for a page nobody maps. A mapped clean page is reclaimed by
   rule 3, where a process could be switched away from: at a fault that
   found no frame, in an `mmap` that found none for a page table, and at
   the end of a system call when few are left, on any CPU but an isolated
   one. A dirty page never is.
7. **No heap on the fault path.** The kernel heap is the boot CPU's. An
   object's table and a process's mapping table are built from page frames
   out of the per-CPU caches, as demand-zero pages are, so rule 2 makes no
   forwarded call. Making and destroying an object are boot-CPU calls, and
   the service makes objects in batches.
8. **A fault waits as long as a pager may still come.** It fails only when
   a pager refuses it (5.6). A service that is restarting, or frozen, or
   being retried every 8 s, leaves its faults parked.
9. **A frame is counted before it is mapped, and uncounted after the flush.**
   A page's entry counts the page-table leaves that show it. The count goes
   up under the lock, before the leaf is written; it goes down once the
   leaf is cleared and that CPU's translation flushed. A frame is freed
   only at zero. A page still counted when every mapper has answered is
   kept, and logged: a leaked frame is better than one two owners write.
   A process has at most 4088 mappings, so all of them together cannot use
   up a page's count and have the next process refused.

`projects/harland/test/test_page_proto.ritz` is the model: it runs every
order of two processes', a pager's and a reclaiming CPU's steps against
rules 1 to 4 and 9, and
each rule's step has a mutation it finds. The kernel runs the same page
entry (`K/mm/page_entry.ritz`) the model does.

**Asking for a mapping.** The exchange of 5.2 does not exist yet (#7021).
Until it does, a pager marks a shared memory object as a page of grants
(`PagerGrants`), one for each client, and gives the client a handle that can
only read it. `ObjectMap` names that handle and an entry in it; a handle
that could write the page is refused, for its holder could grant itself
anything. `Mmap` of an exchange's fd is the same call with the fd looked up.

## 5. The data path

### 5.1 Three ways in

A pool path routes to a service name: `K/fs/route.ritz` gains a row kind,
"served by `storage`, mount N", beside its RAM, pool and `/sys` kinds.

| Way | Who uses it | Calls for an operation on cached data |
|---|---|---|
| **The kernel's proxy.** A file syscall on a pool path or fd becomes a request on the caller's exchange, written by the kernel, and the caller parks until the reply | every binary there is, unchanged; the kernel itself, for `Spawn` | one syscall |
| **The ring.** `ritzlib.fs` writes the same request itself | every program built with the new ritzlib; batches; anything that syncs | none while the service is awake; one notify when it is parked |
| **The mapping.** `ritzlib.fs` copies from, or the program maps, the file's memory object | `read`, `mmap`, `exec` | none |

A proxied call sleeps in the kernel until the service answers, and other
processes' calls run on its CPU meanwhile. So what it needs after the reply
is the caller's own (its exchange, its kernel stack), never a kernel global:
SMP_USER.md section 2's rule for a pool read that parks in the driver, which
every proxied call becomes.

**Recommended (ST-D5): the proxy stays for good.** It is what lets the pool
move to the service before any application changes (13, the first slice), it
is what `Spawn` needs anyway, and a binary built last year keeps working. The
ring and the mapping are faster ways to the same handles, adopted by ritzlib
one operation at a time.

**The ring, as built** (`ritzlib/harland/own_ring.ritz`, `store_files.ritz`).
After a process's eighth file call ritzlib asks for its exchange with
`StoreRing`, and from then on makes `stat`, `read`, `write`, `fsync`, a whole
file's read and write, and a directory's listing by requests of its own.
`open`, `close` and `seek` are still system calls, for the fd is the kernel's.
A process that makes a few calls never maps the ring, and one that limits its
waits (`service_limit`) stops using it, since a limit is the kernel's to keep.
ritzlib makes the system call whenever only the kernel can answer: a path with
a link on it or outside the mount, an fd that is not lent, an exchange that is
over. An error the service gives to a write or an fsync is passed on, never
tried again.

- **Two writers, one end.** The kernel still writes the same rings for the
  calls that remain. They take turns, for a process has one thread: each reads
  the shared indexes again before it writes, drops an answer nobody took, and
  starts only with nothing outstanding (`StoreClient.rejoin`). A guest would
  be a second thread, so `VmMap` refuses a range with the exchange in it, and
  the kernel gives up on a ring that changes while it waits for it. The
  process can't take the ring from under the kernel either: it is in the
  driver windows, where `Munmap` and a `MAP_FIXED` `Mmap` are Inval.
- **Waiting is `StoreRingWait`, not `ShmWait`.** The process holds no handle on
  its exchange, so it cannot pass it on, and a sleeper wakes for a service's
  exit as a proxied call does.
- **A poll only helps across CPUs.** A client whose home is the service's CPU
  says so in its park word, and the service then does not poll for anyone for
  the next 64 rounds it answers in (`goliathd/src/polling.ritz`).

The fd table stays in the kernel. An fd on a pool file holds the service's
handle id; `Spawn` copies it to a child and tells the service, and a process's
exit closes its handles when the kernel retires its exchange. The kernel lends
the handle behind an fd to the process, in a table of 128 on page 0 of the
exchange (`LentFile`), so ritzlib asks for none.

The file offset stays with the fd too, in the kernel's file entry that
inheritors share, and every request carries its offset: the service keeps
none. While the entry has one user the position is in the lent table, where a
system call and a request of the process's own move the same one. The process
can write anything there, which only misplaces its own reads: the kernel
bounds it before it adds to it. When a parent and a child share the entry,
ritzlib reads through the proxy, which for
cached data is one local call and asks nobody (5.5).

### 5.2 The exchange

One exchange per process, made by the kernel at the process's first pool
call or `ServiceConnect("storage")` (#7021), as `NetAttach` makes netd's:

- a **submission ring** and a **completion ring**, single-producer,
  single-consumer, with the park word netd's rings have: the application calls
  `ShmNotify` only when the service's word says it is parked, and the other
  way round (`net_abi/src/app.ritz`);
- a **data arena** for paths, directory pages and the bytes of a `write`, at
  most 1 MiB, the size of the pieces `kfs_pool_write` already cuts a write
  into (`K/fs/kfs.ritz:1431`). Its pages are allocated when touched;
- an **authority page**, written by the kernel and read-only to both sides:
  the caller's NAMESPACE capabilities (subtree and rights; a login has
  sixteen), every right it holds anywhere in the tree, and its grant word.
  The service checks every request against it, by the rule and with the errno
  (`Perm`) the kernel gives the same call, since a client that writes its own
  ring has passed no other check: a path, as resolved, needs one capability
  that reaches it with every right of the call; a call on an open handle
  needs its right somewhere in the tree, at the call as well as at the open,
  so an fd given to a process that could not open the file still works;
  `Sync` needs WRITE, and `Close` nothing. `pool.ritz` `may_ask` is the rule
  and `test/test_rights.ritz` the table. The page is rewritten under a
  sequence counter whenever the caller's table gains or loses a NAMESPACE
  capability, by its own call or another process's (a grant, the revoke of
  what it holds a copy of, the granter's exit), so a revoked right is gone at
  the next request, not the next connect. Before the kernel maps the ring
  into its process it sets `STORE_GRANT_OWN_RING` in the grant word. `Share`
  names another process by pid, which is then the client's word and not the
  kernel's, so the service refuses it there, by a read of the page made after
  it took the request;
- a **grant page**, written by the service and read-only to the client:
  for each open handle, the memory object behind it (5.4) and the rights of
  the open. The kernel reads it at an `Mmap` and at a proxied `read`. It
  does a capability's work without the insert into another process's
  table, which is a boot-CPU operation (SMP_USER.md section 2) and would
  put a forward in every `open`.

The service never trusts a number a client wrote: a handle id indexes the
service's own table for that exchange, authority comes only from the
kernel's page, and every length and offset in a request is checked against
the arena before it is used. **It reads each thing once.** A pass copies a
request's fields and its path into the service's own memory and works from
the copy; the bytes of a `write` are copied once, at apply. The client can
change its request under the service and gets, at worst, the answer to a
different request.

**A request's slot and its arena bytes are the service's until its
completion is posted.** The client may not reuse either before then. That
is what lets a request be run again from the ring (5.3). A client that
breaks the rule corrupts its own request and nothing else.

**One client cannot hold up another.** The service takes a bounded batch
from each exchange in turn. It stops consuming an exchange whose completion
ring is full, so a client that never drains its completions stalls itself.

### 5.3 An operation is restartable until it applies

Every request is handled in two parts:

- **Gather** changes nothing. It is a read-only pass over what the
  operation will touch (the path's nodes, the inode, the record a partial
  write lands in). Where it misses the cache it queues the device read and
  yields, and the service takes the next request; it runs again when the
  read lands.
- **Apply** is the operation itself, checked in full and run to its end
  without yielding: it changes the open group in memory and posts the
  completion. It relies on nothing gather concluded, only on finding in the
  cache what gather fetched. If something was evicted in between it waits
  for the device in place, which is correct and only slower.

An operation in gather can be dropped and started again from its request,
by this service or by its successor. One that has applied has its
completion in the ring. An `fsync` waits for the device and changes nothing
a caller can see, so it too can be run again: by then it may find nothing
left to do.

This one rule is what a freeze (6.2), a crash (7) and a dataset unload (8.4)
all lean on: at any instant a request is not consumed, consumed and
restartable, or answered. There is no fourth state to carry.

Goliath's library is synchronous today: an operation that needs the device
waits for it (`BlockDevice`, `G/block_store.ritz:94-106`), under the pool's
gate, and so nothing overlaps. The first `goliathd` is the same, one
operation at a time, and loses nothing against the kernel by it. The gather
pass is what lets requests overlap on one thread without rewriting Goliath's
operations as state machines, and it is its own step in the plan (13, ST3).
A commit is the long case: until Goliath's sync of a quiesced group runs
beside the open group, as its three group states are designed to
(GOLIATH2_PROPOSAL 6.1), calls the service must answer wait behind a commit
as they wait behind the gate today. Cached reads do not (5.5).

### 5.4 The page cache is the memory objects

A **memory object** is a sparse array of 4 KiB pages that the kernel holds
and a **pager**, the service that made it, fills. `goliathd` gives one to
each file worth it: a file that is mapped, read a second time, or read past
64 KiB. A small file read whole and once is answered through the arena from
the service's own record cache and has no object; a file's bytes are cached
in one place or the other, never both. An object is tagged with the pool,
the dataset and the inode.

The object's header page, which the service writes and every mapper reads,
holds the file's size and the **change number** of the last operation
applied to its bytes, its size or its existence, under a sequence counter.
A change number is the service's own count, kept for each dataset, of the
operations it has applied; section 7 is what it is for. The service makes
the counter odd before it changes a page or the size for an operation, and
even again, with the new number, when the operation has applied. An odd
counter is how a reader knows to look again and how a restarted service
knows the object was caught mid-change.

| A page is | Meaning | Who changes it |
|---|---|---|
| absent | no frame | the pager supplies it; the kernel may drop a clean one |
| clean | equal to what the pool durably holds | |
| dirty | newer than the pool | the kernel, at the first store through a mapping to a record with space reserved (5.6); the pager, before it changes the page for a `write` |
| cleaning | being written; a store meanwhile makes it dirty again | the pager, around a writeback (5.7) |

What the kernel guarantees (4.2 is how):

- **Nothing is visible before it is supplied.** The service writes verified
  plaintext into pages of its own memory and then supplies them: the frames
  move to the object, and the service has fresh, zeroed pages in their
  place. Until then no other mapping has it. A record that fails its hash or its tag is never
  supplied.
- **A mapping never exceeds its grant.** The grant page (5.2) gives the
  object the rights of the open: a file opened to read maps read-only,
  whatever the mapper asks.
  A process with any handle that can write the page maps nothing by it, but
  the service: it could grant itself more. The service answers for who else
  can write the page (its supervisor, who keeps it for the next service, and
  no client): a client that could would grant to a second process.
- **The frames are the object's, not the service's.** They live while the
  object does, and the object lives while the name `storage` or any mapper
  holds it. That is what lets pages outlive a swap and a crash.
- **A pager never waits for itself.** It fills a page before it is the
  object's, so it needs no mapping of an absent one. A fault of the
  service's own on an absent page of its own object is a bug, and ends the
  service as any fault would (7) instead of parking it for ever.

An operation that changes a file from underneath (a rollback, a dataset's
unload) revokes its object.

`read`, `write` and `mmap` of a file with an object see the same pages, so
a write is visible to every reader when the call returns
(GOLIATH2_PROPOSAL 7.1), and nothing is held twice. The kernel's record
cache and `open_records` go; the node cache and the small-file records are
the service's own memory.

The unit of supply is the record: Goliath verifies 128 KiB at a time, so a
fault on one page supplies all 32, and a sequential reader's window doubles
to 2 MiB (GOLIATH2_PROPOSAL 6.13).

### 5.5 read, write, fsync

**`read` copies from the mapping.** ritzlib maps the file's object when a
read is worth it (a second read, or one over 64 KiB) and copies from it. The
file's size comes from the object's header page, read under its sequence
counter. Cached data costs one copy and no call; a missing page costs one
fault, which the pager answers (5.6). A read that small files make once goes
on the ring instead: `ReadFile(path)` opens, reads up to the arena's size
and closes in one request, which is what `fs.read_to_end` and a compiler
reading a source file want.

The kernel's proxy makes the same copy for a binary that makes the call: the
grant page names the object behind the fd, and a `read` whose pages are
present is copied by the kernel on the caller's CPU without a word to the
service. An old binary gets the cache too.

A read racing a truncate sees one order or the other. A page past the
file's new end is dropped from the object; a copy that reaches for it faults,
the pager refuses a page past the end, and the reader (ritzlib at its
recovery point, or the proxy) reads the size again and returns what is
there.

**`write` goes on the ring.** The durability contract promises that a single
write call happens completely or not at all across a crash
(GOLIATH2_PROPOSAL 6.3, rule 1). Only the service can apply a write to the
pages and to the open group in one step, so `write` carries its bytes in the
arena and the service copies them in at apply. Two copies, one request.

**`fsync` goes on the ring** and is Goliath's: an intent-log write and one
flush, shared by everyone waiting (GOLIATH2_PROPOSAL 6.2). The service's loop
sleeps on its exchanges, its interrupt and its next deadline in one wait, so
the 5 s group close fires on time with no thread of its own. In the kernel
today it is `kpool`'s: the boot CPU's 10 ms tick wakes that thread once a
commit, a scrub step or a reseal step is due (`K/fs/pool_thread.ritz`).

**`sync(2)` is a `Sync` on every served mount**, a request with no fields
that goliathd answers as it answers `Fsync`, without a handle. The kernel
saves its own disk, then asks each service on the caller's exchange with it,
the next after one fails, and returns the first failure; `NoDev` only when
there is neither a disk nor a served mount. Any caller may ask, because a
sync changes and shows nothing, and the kernel lets only a process that may
write its namespace call `sync(2)`. A service is never asked by itself: its
own `sync(2)` passes over its mount, and any other call it makes on its own
mount is refused with `Busy`, where it would otherwise wait on itself
(`K/fs/served_form.ritz`, `K/fs/store_link.ritz`).

### 5.6 mmap and faults

`Mmap` takes an fd, an offset and a length. The kernel finds the object and
the rights in the grant page, records the range in a per-process mapping
table (the page tables cannot name an object and an offset in every missing
leaf) and maps nothing yet.

| Fault | Who resolves it | Cost |
|---|---|---|
| read, page present in the object | the kernel, on the faulting CPU; it maps the page and up to 15 present neighbours | one fault (1.3); measured, 0.41 µs a page read in turn, 1.45 µs for a fault that maps all 16, 1.26 µs for one whose neighbours are absent, beside 1.14 µs for a demand-zero fault |
| store, page clean, **its record reserved** | the kernel, on the faulting CPU: marks it dirty, maps it writable | one fault: 1.05 µs measured |
| store, page clean, record not reserved | the service: it reserves the worst case of rewriting that record, as every Goliath operation reserves before it changes anything (GOLIATH2_PROPOSAL 6.11), marks the record reserved, or refuses with `NoSpace` | one fault and a round trip, once a record a writeback |
| page absent | the kernel parks the process and queues (object, page, read or store) for the pager; the service reads, verifies, deciphers, supplies; the kernel maps and wakes | one fault, two wakes, and the read |

A reservation is what keeps a promise the pool makes everywhere else: a
change that was accepted cannot fail later for lack of space. Without it a
process could dirty a mapped gigabyte on a full pool, and the writeback
would either fail with nowhere to put the pages or spend the reserve that
keeps `unlink` working. A writeback uses a record's reservation up. The
service may reserve again at once for a record that is being stored to
steadily; otherwise the next store asks.

**When the pager refuses** (the record is damaged, the dataset is locked,
the pool is full, the page is past the end of the file) the fault fails.
Harland has no signals, so:

- a process that registered a **recovery point** resumes there with the
  errno. ritzlib's copy loops arm it, so a `read` through a mapping returns
  `EIO` or `Locked` like any read;
- a process that touched its own `mmap` with none armed is ended, with a
  status of its own and a `[fault]` line that names the file. That is
  SIGBUS's meaning with `Kill`'s mechanics.

A fault never fails because the service is away. It waits (4.2, rule 8).

A private mapping (`MAP_PRIVATE`: a program's data pages) copies a page at
its first write. The kernel has the copy already (`vmm_own_page`,
`K/mm/vmm.ritz:1041-1063`); it gains the fault that calls it.

### 5.7 Dirty pages and writeback

**Dirty pages are found by the fault, not by scanning.** A clean page is
mapped read-only everywhere. The first store faults, the kernel marks the
page dirty, appends it to the object's dirty list and maps it writable; later
stores to it cost nothing. The alternative, the CPU's dirty bit, saves that
one fault per page and loses three things the design needs: the list (finding
dirty pages would cost a walk of every mapping of every object), the
reservation (5.6), and the hook. The fault is the only place a process
writing through a mapping can be slowed as dirty data nears its limit
(GOLIATH2_PROPOSAL 6.13), and the dirty limit is what bounds a commit.

**Writeback copies before it hashes.** A checksumming filesystem must never
hash a page and then write a different one: the block would fail its own
hash for ever ("the bytes hashed must be the bytes written",
GOLIATH2_PROPOSAL 6.7). The service does not hold the page still; it does
not need to:

1. `Clean(object, pages)`: the kernel marks the pages cleaning and maps them
   read-only again in every mapper. It runs on the service's CPU (4.2,
   rule 3), one call for all the pages of a round. **It returns when every mapper's CPU
   has answered,** its stale translations flushed. Before that the service
   has read nothing; a store that slipped through an old translation would
   otherwise be in the page and in no round's copy.
2. The service transforms each record from the pages into its DMA arena:
   seals it under the owner's key, or compresses it, or copies it.
3. It hashes **the arena's bytes**, which no other process can reach, and
   writes them. The Ref's hash covers what is stored (GOLIATH2_PROPOSAL 5.4,
   6.16). On a volume under the crypt block layer the record is built and
   hashed in the service's own memory and enciphered into the arena (8.1).
4. When the group that makes the record reachable is durable,
   `CleanDone(object, pages)`: a page still cleaning becomes clean; one
   stored to since step 1 stays dirty and goes round again.

A store that lands during step 2 faults, makes its page dirty again, and
may be in this round's copy in part; it is whole in the next. One that lands
later is in the next. Either way the device holds bytes that match their
hash. A store through a mapping has no atomicity, as everywhere.

**A `write` call does, and keeps it against the service's own writeback.**
While a commit stalls every apply, as it does today and in the first
`goliathd` (5.3), nothing can change a page between a group's close and its
copy. Once applies run beside a commit that stops being true: a `write`
could land in pages a closed group has yet to copy, and half of it would
commit with that group. The rule that goes in with the overlap: **a page a
closed group still has to write is that group's until it is copied.** An
apply that would change one first has its record copied out for the group,
or waits for that record alone.

The price is measured where it can be (10.1): the fault on a page's first
store costs at most 1 µs; write-protecting a record's pages costs 12 µs in
a mapper, a message to its CPU, and the wait for that CPU's next safe
point, which is as long as the kernel's longest uninterrupted path and is
not measured; against 0.75 to 1.0 ms to hash the record. A page nobody
has mapped writable needs no message at all, which is every page of a file
that is only written with `write`.

### 5.8 Eviction and memory pressure

The service evicts with S3-FIFO under a byte budget (GOLIATH2_PROPOSAL 6.13),
by `Evict(object, pages)`, one call for a batch (4.2, rule 3): the
kernel unmaps them everywhere, and frees the frames when every mapper's CPU
has answered, not before. Dirty and cleaning pages are never evicted. The
budget is a manifest key, by default a quarter of RAM, and the service
counts against it itself: the kernel's jobs have no limits to charge
(SYSTEM.md, "Processes").

When the kernel runs short it does not wait for the service: it drops
**clean** pages itself, because a clean page can be read again, those that
nobody maps first and from any CPU (4.2, rule 6). That is
`pmm_set_reclaim`'s second user (`K/mm/pmm.ritz:410-422`), and it is why a
frozen or dead pager cannot wedge an allocation while the cache holds
anything clean.

### 5.9 exec

`Spawn` of a program in a pool asks the service for the file's memory object
and maps it: text read-only and shared by every process running it, data
private. Today that program is read whole and copied at each spawn, shared
with nobody (1.1); the sharing `K/loader/shared.ritz` gives RAM-tree programs
reaches pool programs for free. The loader waits on the pager for the pages
it must read itself (the headers, the pages it relocates); a spawn already
runs where it can block (SMP_USER.md section 2). Verified execution
(GOLIATH2_PROPOSAL 6.15) is the same mapping of a sealed file.

### 5.10 Inside the service

- **Queue depth above one.** The driver library submits without waiting and
  reaps completions in the service's loop: it polls while requests are in
  flight and parks on the interrupt when none are. virtio-blk's queue, one
  NVMe queue pair (one thread wants no more) and AHCI's 32 NCQ slots replace
  one request per device. All three are built (`projects/harland/blockdrv`):
  one generic driver (`src/disk.ritz`) keeps the slots, the checks and the
  waiting over a queue of each kind, and a request is one arena slot of up
  to 136 KiB. The depth is the smaller of the arena's slots (60 by default)
  and what the device's queue holds: a third of a virtio queue's
  descriptors, one less than an NVMe queue's entries (128 at most), the
  command slots an HBA and its drive share. It polls for a bounded time
  before it parks. A SATA drive gives up its whole queue when one command
  fails, so the driver resets the port and does each of the others again by
  itself: only the request that fails is told it failed.
- **One DMA arena,** of `DrvDmaAlloc` runs (4 MiB each,
  `driver_abi/src/dma.ritz:7`), 8 MiB by default: 60 records in flight. It
  is the only memory in the device's domain (8.2).
- **Every byte is fetched from the arena once.** The device can write the
  arena at any time, so a record that was hashed there and then copied
  could be changed in between by a device that misbehaves. A plain record
  is copied into frames nobody can see yet and hashed there before they
  are supplied. A sealed or compressed record is copied to the service's
  own memory, then hashed and opened from that copy. A crypt-layer volume
  deciphers out of the arena, and that pass is its copy. The copy is 13 µs
  a record [m, 1.3] against 0.75 ms and more of hash (1.3). Today's read copies
  twice after a bounce window half a record long (1.1).
- **No interrupts-off cipher.** In the kernel each XTS sector runs with
  interrupts disabled, because the kernel keeps no vector state of its own,
  and it is built without AVX (`K/fs/crypt_block.ritz:27-29`;
  `K/arch/x86_64/simd.ritz:1-19`). A process's vector state is saved for
  it, the wide registers included where the CPU has them, so the service's
  ciphers run with interrupts on and vector code is open to them
  (cryptosec's `chacha20_avx2.ritz` has not been measured on Harland).
  That is all the move buys the ciphers. BLAKE3 has only scalar code, and
  scalar code is rllvm's wherever it runs (1.2): the hash gets faster when
  rllvm does (#7141) or when more CPUs hash (ST17), not by leaving the
  kernel.

**The driver against the kernel's.** The lowest and highest of three runs
each, virtio-blk, sequential, one QEMU guest under KVM with its disk image
on the host's tmpfs [m]:

| Driver | Pass | MB/s | µs a request |
|---|---|---|---|
| kernel, `/sys/storage/io` | read, 128 KiB | 439 to 605 | 217 to 298 |
| kernel, `/sys/storage/io` | write, 216 KB on average | 521 to 599 | 360 to 414 |
| `blkprobe`, depth 1 | read, 128 KiB | 1212 to 1625 | 54 to 73 |
| `blkprobe`, depth 1 | write, 128 KiB | 1314 to 1427 | 74 to 80 |
| `blkprobe`, depth 8 | read, 128 KiB | 2920 to 3440 | 278 to 325 |
| `blkprobe`, depth 8 | write, 128 KiB | 4015 to 4479 | 216 to 240 |

The two are not one boot: the kernel's lines are of a pool's disk under
`diskperf`, `blkprobe`'s of a raw disk of the same kind behind the IOMMU,
and the host was busy with other work. The kernel's write requests differ in
size, so only the reads compare like with like. Again:
`WORK_DIR=<tmpfs dir> BENCH="--size 256M --files 1 --sync-ops 1"
projects/rperf/tools/disk_layers.sh pool`, and `WORK_DIR=<tmpfs dir>
projects/harland/tools/test_blockdrv_boot.sh`.

QEMU's NVMe and AHCI models in the same guest, the lowest and highest of
eight runs each, the image on the host's tmpfs, the host at a load of 200 on
192 CPUs [m]:

| Disk | Pass | MB/s, depth 1 | MB/s, depth 8 |
|---|---|---|---|
| NVMe | read, 128 KiB | 1201 to 2062 | 2556 to 4302 |
| NVMe | write, 128 KiB | 1108 to 1813 | 2117 to 3097 |
| NVMe | read, 4 KiB scattered | 37 to 102 | 125 to 171 |
| AHCI | read, 128 KiB | 427 to 1707 | 1963 to 2556 |
| AHCI | write, 128 KiB | 330 to 1121 | 1619 to 2247 |
| AHCI | read, 4 KiB scattered | 39 to 52 | 83 to 97 |

Every doorbell of these two, and every look at an AHCI port, leaves the
virtual machine, which a real controller's does not. Again: the same script
with `DISK=nvme` or `DISK=ahci`.

## 6. The swap

### 6.1 A clean crash plus an adoption

netd serializes its whole state into its successor, because a TCP connection
exists nowhere else. A filesystem's state exists somewhere else by design:
on the device. Goliath can already replace a volume with a fresh one opened
from the device and keep what the old one held open: that is what the
kernel does after a commit fails (`K/fs/persist.ritz:406-428`, `reopen`;
`G/volume.ritz:1477-1530`, `Volume.carried` and `adopt`). The swap is that
operation across two processes, with one difference that 6.2 turns on:
today's reopen writes as it goes, and a successor must not.

**Decided: the swap happens at a durable boundary and carries no Goliath
state.** The old service makes everything it has applied durable, by the
cheapest path Goliath has; the new one opens the pool from the device. The
alternative, serializing the open group, the dirty tree and the node cache,
is rejected:

- the commonest reason to swap is a bug in the code that built those
  structures, and carrying them carries it;
- their layout is the least stable thing in Goliath, where the on-disk
  format is versioned and is what both builds must agree on anyway;
- the new build's open and its log replay are exercised on every swap, on a
  pool that is known good, instead of only after a power cut;
- it is not needed for speed: the cost it would save is one device flush
  and a few node reads (6.4).

What the new service does not rebuild from the device, it adopts from the
kernel, which held it all along: the exchanges, the memory objects, the
kept memory and the devices.

The same argument has an edge. The clean pages in the memory objects were
decoded by the old build, and the swap keeps them: that is what lets a
build's cached reads go on through it. A swap that fixes how records are
read or opened must not keep them, so `svc swap storage --drop-cache`
evicts every clean page as the new service takes over. Keeping is the
default because a wrong decode that passed its hash and its tag is rare
and a cold cache is not free.

### 6.2 The steps

The kernel knows three states of the name `storage`, and every step is a
move between them that one process makes with one call. That is what lets
a swap survive the death of anyone in it, svcd included (6.7).

```
serving(A) --ServiceFreeze, by A--> frozen(A) --ServiceAdopt, by B--> adopting(B) --ServiceActivate, by B--> serving(B)
                 ^                      |                                |
                 +----ServiceThaw, by A-+                       B dies: adopting(nobody),
                                                                everything kept for the next adopter
```

`svc swap storage --binary PATH`, on svcd's `live_swap`
(`svc/src/svcd.ritz:778-839`) and SUPERVISOR.md section 23.4:

0. **Verify, copy, rehearse, check.** svcd has PATH read through the
   running service into `/run/svcd/bin` (6.6 says how it does so without
   waiting on it), checks its signature, and requires a passed rehearsal of
   those bytes (6.8); `--skip-rehearsal` is refused for a root-critical
   service. The candidate checks the handover record's schema against its
   own (`--check-schema`), as netd's does.
1. **Start beside.** svcd starts B from its RAM copy with `--adopt`, as the
   name's standby (#7021 allows one). B allocates and touches everything it
   will need, says `Ready`, and polls `ServiceAdopt`, which succeeds only
   on a frozen name: netd's `DeviceAssign` in `FrozenOnly` mode, for the
   whole name.
2. **Prepare** (the machine keeps running). A commits its open group, as
   any commit: calls that need the service wait behind it (5.3). That
   commit records, for each key A has loaded, the salt its successor will
   write under (8.5). A stops its background work (scrub, the reaper,
   readahead, resealing). Then it enters **swap mode: it lets no more
   unsynced change build up than it can sync in a quarter of the freeze
   deadline at the rate it has measured,** and parks the writers past that.
   It answers `Prepared` with that rate and its recent flush latency.
   Without this bound the next step is as long as the dirty limit, 64 MiB
   (`G/txg.ritz:99`), at the device's speed.
3. **Freeze** (the blackout starts). svcd sends `Freeze` with a deadline. A:
   - answers `Late` at once, having stalled nobody, if what it would have
     to sync cannot be done by the deadline;
   - stops consuming requests;
   - drops every operation still in gather (5.3) and lists its request as
     owed;
   - waits for the writes it has in flight;
   - syncs: every dataset's pending log records and one flush for all of
     them, or a commit where a pending change is one the log cannot carry.
     Every change that was applied is now on the device, acknowledged or
     not;
   - writes the handover record (6.3) into the name's kept memory, which
     the kernel holds. It is not in svcd's buffer, as netd's is;
   - calls `ServiceFreeze`: the name is frozen, and with it every device of
     the name. It answers `Frozen`.
4. **Hand over.** B's `ServiceAdopt` goes through, in one kernel call:
   every storage device with its DMA runs and interrupt, the server end of
   every exchange, the pager's role in every memory object, the kept
   memory (the record, the ledger of section 7, the keys), the
   `/sys/storage` mount and the name move from A to B. If any part cannot
   move, nothing does. The name is `adopting(B)`.
5. **Adopt.** B adopts each device's queues where they stand, with no reset
   (9.2), and opens each pool **in adopting mode, which writes nothing**:
   at the committed state the record names, after checking that the device
   agrees; with the handles, the open snapshots and the mapped files held
   before anything else; with the log replayed in memory only. A replayed
   write copies nothing into a memory object: the object's pages already
   hold it, or something an application stored since, and are marked dirty.
   B derives each loaded key's working keys under the salt A recorded, and
   checks in the ledger that A left nothing applied and not durable.
   **B's block layer refuses a write until the name is activated,** so
   "B has written nothing" is enforced and not hoped: a write before then
   is a bug that ends B, and the device is as A left it.
6. **Activate** (the blackout ends). B calls `ServiceActivate`. The name is
   `serving(B)` and the kernel destroys the handover record. B runs the owed
   requests and serves, and tells svcd, which ends A.
7. **Watch,** 30 s (SUPERVISOR.md 7.1, step 7).

Adopting mode is an open of its own (`G/handover.ritz`, `G/adopt.ritz`;
GOLIATH2_FORMAT.md section 13), because a mount or a key load is not it [c]:

| A mount or a key load | Why a successor cannot do it |
|---|---|
| replay commits what it replayed | a write before `Activate` makes the record untrue for a second adopter |
| `settle` and the reaper run at mount and at every commit; holds are in memory only, so a mount reaps every orphan | an unlinked file that a client holds open or mapped would be reaped before the hold arrives |
| `scan` seeks every inode of a dataset to find the next inode number and the newest time | seconds on a real pool; the record carries both |
| the mount walks the trees of the held states, for the blocks whose frees were still deferred and the key-table entries that blocks name | as long again; the record carries both, and B checks each free against the space map |
| the mount brings a device that missed a write up to date | a write; B goes on without the device, and the next mount repairs it |
| loading a key draws a salt and commits it | a write, and one more key-table entry (8.5) |
| the binding sweeps the shadows of truncating opens at mount and restarts their numbering (`K/fs/kfs.ritz:472`; `K/fs/persist.ritz:1098, 1128`) | a shadow belongs to an open that is being carried |
| open snapshots are not carried | a handle inside a snapshot would fail, and calls park, they do not fail |

### 6.3 What Freeze carries

| State | Where it is at Freeze | How B gets it |
|---|---|---|
| Every change that was applied: the open group, dirty records, the transaction in progress | on the device, in committed groups and the flushed intent logs | opens the pool, replays the logs in memory |
| Operations not yet applied | their requests, still in the rings or listed as owed | runs them again |
| In-flight device commands | none: A waited for them | |
| The node cache, the allocator's memory, readahead state, eviction queues, the small-file cache | dropped | reads what it needs; 6.4 |
| File pages, clean and dirty | memory objects, held by the kernel | the pager's role moves; pages stay mapped in every application throughout |
| Which pages are dirty | each object's dirty list, in the kernel. A page still marked cleaning becomes dirty at the handover | reads it; writes them in its own first groups |
| Open handles: per exchange, the handle id, dataset, inode, rights and flags; a truncating open's shadow file and the shadow numbering (`K/fs/pool_fd.ritz:41-67`); open snapshots | **the handover record** | holds them in the adopting open, before anything can reap |
| Mapped files | the kernel's list of objects that have mappers | held the same way |
| Ring indices, owed requests | the handover record | |
| Each device's queue state (virtio: the ring indices; NVMe: queue heads and tails; AHCI: the port alone) | the handover record, as netd's `VirtioFrozen` (`system/src/nic_snapshot.ritz`) | adopts the queues at their addresses |
| The state it must find: per pool, the group number, the uberblock's slot and hash; per dataset, the log's end and its blocks, the next inode number and the newest time; the deferred frees, the key-table entries in use, the devices that missed a write | the handover record, as a hint B verifies where the device can tell | refuses to adopt if the device disagrees |
| Master keys | kept memory, secret (8.3) | moves with the name; B derives its working keys under the salt A recorded for it in Prepare |
| What is applied and what is durable, a dataset | the ledger, in kept memory (7) | checks that they are equal |
| Datasets held, and which were unlocked | the handover record (names and ids only) | |

The handover record is tagged records in ritzlib's snapshot format
(`ritzlib/snapshot.ritz`), with netd's compatibility rule: a reader skips
what it does not know and refuses what it is told is required. It holds no
file data, no key and no Goliath structure, and for ten thousand open
handles it is about 400 KiB [e: 40 bytes a handle].

### 6.4 The blackout budget

The blackout runs from `Freeze` to `ServiceActivate`. On KVM with
virtio-blk, and **every row but the first two is an estimate**:

| Step | Cost | From |
|---|---|---|
| A lets its in-flight writes finish | ≤ 0.2 ms [e] | one 128 KiB request is 183 µs [m, 1.2: 2048 reads in 0.375 s] |
| A's sync of a small tail | 2.4 ms, 0.45 of it the device [m, 1.2: a 4 KiB write and its fsync] | the fsync Goliath has today |
| A's sync of what swap mode let build up | at most a quarter of the deadline, by construction: 5 ms of 20 | step 2's bound; at today's 106 MB/s [m] that is about 500 KiB |
| A write-protects what the sync must write, where it is mapped writable | 0.03 ms a record a mapper [m, 10.1], and the wait for that mapper's CPU (5.7) | nothing for a file nobody maps writable |
| A writes the handover record | 0.1 to 0.5 ms [e] | netd writes its state in 0.1 ms [m] |
| The handover | 0.8 ms for an 8 MiB arena [e]; under 0.2 ms for the exchanges and objects [e] | netd's `DeviceAssign` moves 4,100 DMA pages in 1.6 ms [m]: 0.39 µs a page. Objects and exchanges change owner without a page moving |
| B opens the pools in adopting mode | 4.4 ms of CPU and 37 block reads with a million files, 1.5 ms and 33 reads with a thousand [m: a debug build on a device in memory, so a real one's read latency comes on top] | the rings, the space map and a path a dataset. A mount of the same million files takes 11.9 s and 213,002 reads [m] |
| B replays the tail | under 1 ms [e] | it is what swap mode bounded |
| B holds handles, derives keys, re-arms | 2 ms [e] | netd's adoption after the device moved is 2 ms [m] |

**Budget: 20 ms under KVM, the budget netd's swap has, judged the same
way** (`tools/blackout_judge.py`: each swap whose CPUs ran at speed, its
blackout less CPU 0's steal inside it, under it). The rows sum to
8 to 14 ms [e]. ST5 measures each row; until it does this is a target with
its terms named, not a result. On a real NVMe drive with a volatile write
cache the flush is the drive's own, typically 1 to 10 ms [e]; `Prepared`
reports it, and svcd sets the deadline from the device and not from a
constant.

Outside the blackout, and not free:

- **Prepare** is a commit, and until Goliath syncs a closed group beside
  the open one, calls that need the service wait behind it: up to the dirty
  limit at the device's speed, 0.6 s for 64 MiB at today's rate [c, m].
  Cached reads and mapped pages do not wait.
- **Swap mode** parks writers that would outrun the bound, from `Prepared`
  until the swap ends one way or the other: normally a few milliseconds.
- **The cold node cache** after `Activate` costs the first operations on
  each directory a few node reads, about 0.2 ms each on this disk [e].

### 6.5 What callers see

Parked calls, never errors:

- **A request in a ring** is answered late by the length of the blackout.
- **A mapped page that is present** is read and stored to throughout: the
  swap does not touch an application's page tables. A build's reads of files
  it has cached do not notice a swap at all. A store made during the
  blackout is in the page, marked dirty by the kernel, and is the new
  service's to write.
- **A fault on an absent page** parks until B supplies it.
- **A new connect, an `exec`, a kernel-proxied call** park on the exchange
  like any request.
- **A writer** that outruns swap mode parks from `Prepared`.
- **An fsync** that A answered is durable; one A had not answered is run
  again by B. None is answered twice or lost: a request is answered only
  when its change is applied, and applied changes are what the sync made
  durable (5.3).

### 6.6 Nothing on the path may need the pool

From `Freeze` until `Activate`, or from a crash until the next `Ready`,
nothing that brings storage back may wait for storage (SUPERVISOR.md 23.3):

- **The binaries are in RAM before anything stops:** the new one and the old
  one in `/run/svcd/bin`, svcd, init and `svc` in `/boot/bin`. The RAM
  tree's programs run from frames the kernel owns (`K/loader/shared.ritz`),
  never from a memory object, so no page of the swap's own code can fault to
  the pager it is replacing. A root-critical manifest whose `exec` is on a
  pool is refused.
- **svcd and init never wait for storage without a deadline.** svcd has one
  thread and no signals: parked for good in a read of a pool file, or in a
  `Spawn` of a pool program, it could not restart the service it is waiting
  for. So the kernel takes a deadline for a process's calls to a service
  (4), svcd and init set one, and a call that outlives it returns
  `TimedOut` with its request withdrawn. svcd's loop then does what it
  would have done: checks the service, restarts it, tries again. Both set
  5 s (`ServiceLimit`). The limit holds for each request, and for each wait
  for a server or for room in its inbox. A request the service has already
  taken can't be withdrawn: its answer is collected by the caller's next
  call, which closes a handle it brings. A service whose program svcd could
  not read in time is tried again every 8 s, which counts as no crash of it.
- **A call parked on a server that dies is answered by the kernel,** with
  `Restarted`, at the exit (7). Nobody waits for the next server to be told
  that the last one is gone.
- **B reads no file.** Its configuration is its manifest, its arguments and
  the handover record.
- **The service starts nothing from a pool.** A helper it spawns (13, ST17)
  is its own binary, from the RAM tree: a `Spawn` of a pool program asks
  the service for the file, and the service is the one waiting.
- **The kernel's part allocates without the pager** (5.8).
- **Nothing between `Freeze` and `Activate` needs svcd.** A freezes, B
  adopts and B activates by their own calls (6.2). svcd's log goes to
  `/run`; `svc` itself may park, having already sent its request.

A swap whose three RAM copies (new binary, old binary, record) do not fit
beside what is there is refused before it starts.

### 6.7 When it fails

SUPERVISOR.md 23.4's ladder, with the terms it leaves to this document. The
middle column is the kernel's state of the name, which is what a new svcd
reads to learn where a swap stood:

| Fails | The name | What happens | What callers see |
|---|---|---|---|
| Before `Frozen`: the signature, the rehearsal, the schema, B's start, a `Late` freeze ten times | serving(A) | B is ended. A never stopped; a `Late` stalled nobody (6.2, step 3) | nothing |
| A froze and nobody adopts: B is dead, or svcd died before it started one | frozen(A) | A's own deadline fires and it calls `ServiceThaw`. The kernel lets through the thaw or an adoption, never both | the blackout so far |
| B fails before `ServiceActivate`: it crashes, refuses the record, or finds the device does not match it | adopting(B), then adopting(nobody) | the kernel keeps the record, the devices and everything else for the name. svcd starts **the old binary from RAM as the adopter**; it adopts exactly as B would have | a longer blackout: a device reset and a second adoption |
| After `ServiceActivate` | serving(B) | **the record is gone**, destroyed by the call that let B write. A failure of B is a crash (7), restarted from the old binary | what a crash shows |

"Still true of the device" therefore has a test and not a judgement: the
record exists exactly as long as it is true. B cannot write before it
activates (6.2, step 5), and activating is what destroys the record.

The second adopter does not trust that as far as the keys go. It never
writes under the salt recorded for B: it adopts, activates, and then draws
its own salt and commits it before it seals anything, as a mount does. If B
did write under its salt in spite of the rule, no (key, nonce) pair is used
twice.

**Rolling back** a swap that worked is a swap to the old binary, checked
and rehearsed the same way. Goliath's format rule makes it possible: a new
build keeps writing a format the old one reads until the update is
confirmed (SUPERVISOR.md 9.1).

### 6.8 Rehearsal

`svc rehearse storage --binary PATH` runs the candidate in a sandbox job
with no device:

1. **A scratch pool.** It formats a pool in a file the live service serves,
   runs Goliath's own self-test and a canned workload on it (create, write,
   sync, rename, read back, a cut and a replay), and is checked byte for
   byte.
2. **The live pool, read-only.** The live service pins its newest committed
   state and serves the candidate raw block reads of it for the rehearsal's
   30 s. The candidate opens the real pool, walks it and verifies it: the
   new code proves it can read this disk before it is given it.
3. **The live record.** It reads a copy of a handover record the live
   service writes without freezing, and reports what it would adopt.

### 6.9 From a swap to the next boot

A swap changes the running service, not the boot payload: the next boot
starts the `goliathd` the image shipped. Making a swapped build the booted
one is an image update (SUPERVISOR.md 9.3, ROOT_POOL.md section 3), and until
then `svc status storage` says the running build is not the image's. For the
loop this design is for (edit Goliath, build, sign with the dev root,
rehearse, swap, measure) that is the right default: a bad build is gone at
the next reboot.

## 7. Crashes

`goliathd` exits or faults. svcd starts it again from its RAM copy at once,
then every 8 s; it is never `failed` (SUPERVISOR.md 23.1). The new service
has no handover record. It recovers the pools as after a power cut, and
judges what the kernel kept for the name.

**Recommended (ST-D3): a crash is a power cut for what was not durable, and
nothing else.**

| | After a crash |
|---|---|
| The pool | the last committed group plus the flushed logs: Goliath's ordinary recovery. Unsynced changes of at most one group interval are gone (GOLIATH2_PROPOSAL 6.3, rule 6) |
| The devices | reset by the exit, taken as by any new owner (9.2) |
| The keys | still in kept memory; the new service reads them and loads each under a salt it draws and commits, as a mount does. No passphrase and no login is asked for again (8.5) |
| Calls parked when it died | answered `Restarted` by the kernel, at the exit: the call may have applied or not. The kernel raises each exchange's generation as it does so |
| Calls made while there is no service | parked until the new one is ready. They were never seen by the old one, so there is nothing to doubt about them |
| Handles from before | a handle of an older generation fails once with `Restarted`, then is closed. **They are not carried silently:** a program that was told a write succeeded must hear that it may not have |
| A memory object that is current: its header's counter is even and its change number is not above what the ledger says was durable | **adopted.** Its mappings stand; a program's text does not vanish under it. Its dirty pages stay dirty and the new service writes them: in a current object a dirty page is either a store through a mapping that the pool had not taken, or equal to what the pool holds |
| A memory object caught mid-change (an odd counter), or with a change applied and not durable | **revoked:** unmapped everywhere, dirty pages and all. A later touch fails as in 5.6 |

**The ledger** is what makes "current" a fact and not a guess. Goliath has
no number that orders the changes of a dataset: an inode's change stamp
today is the number of the open group (`G/volume.ritz:2251-2252`), the same
for everything changed in five seconds. So the service keeps its own. It
counts the operations it applies to each dataset; an object's header carries the
count of the last one that touched the file (5.4); and after each commit
and each flush of a log the service writes into the ledger, a page of kept
memory, the count up to which that dataset is durable. What survives a
crash is a prefix of what one thread applied in order, so one number a
dataset divides the changes that survived from those that did not. The
ledger says what each count stands on: the committed group, and the
position in the dataset's log. It is written twice over with a check, as an
uberblock is. A ledger that fails its check revokes every object, and a
recovery that reaches less than the ledger names (an older group, because
the newest was damaged; a log that stops early) revokes that dataset's.

The order of recovery matters, and it is this:

1. **Judge, before touching a device.** The new service reads the ledger
   and the kernel's list of objects, revokes the ones that are not current,
   and holds the inode of every one that is, blind: a hold on an inode that
   turns out not to exist is dropped later.
2. **Recover the pools with those holds in place.** Today's mount reaps
   every unlinked file, because nothing that held one survives it. Here
   something does: a program whose binary was replaced while it ran still
   maps the old one. The holds have to be there before the first commit of the recovery, and replay itself commits
   (6.2): `volume_open_holding` (`G/volume.ritz`).
3. **Replay copies nothing into a current object.** Its pages hold what the
   log holds, or a store made since; a replayed write marks them dirty and
   leaves them. Into anything else replay writes as it does today. When
   replay ends, the service checks that it reached what the ledger names.
4. **Load the keys,** each under a fresh salt.
5. **Serve; then drop every clean page** of the adopted objects, and let
   them come back verified as they are touched. The new service trusts no
   page a crashed one could have written. It does this after it is ready
   and not before, so that if it dies in its turn the pages programs are
   running on are still there.

What a crash still takes from a running program: its open handles, once;
and any file it mapped whose latest changes were not durable, a mapping
with stores the pool had taken among them. That is what a power cut would
have taken, less the process itself. Today the same bug is a kernel panic.

Callers reconnect by name and reopen, as every client of a restarted service
does (SUPERVISOR.md 7.2, 16.3).

**What recovery costs is not budgeted.** Its terms: the device's reset and
bring-up (9.2); the pool's open, which today seeks every inode (6.2);
replay; the judging, one header read an object and no device read, about
20 ms for a hundred thousand objects [e]; and then a cache whose clean
pages all have to be read again, at about a millisecond a record (1.2).
Programs are parked for the first four and slow for the last.

**A service that keeps dying** leaves the machine parked, not dead. A
fault waits for a pager as long as one may come (4.2, rule 8), so nothing
is ended by the gap between retries. `Ready` means the service is in its
loop and answers; a pool that is still recovering parks its own callers
inside the service, so a long recovery is not mistaken for a hang, and the
manifest's `health_ms` covers only the time to reach the loop. The console
has the rescue shell and `svc status` throughout (3.4).

**A device that cannot be quieted** after its owner died is given to
nobody (9.2), and a machine whose root disk is that device cannot go on.
svcd says so on the console and asks the kernel to restart the machine:
the outcome the same fault has today, a panic, reached with the reason
logged.

**As built (ST6),** without the kept memory and the name's states, which are
ST5's:

- An exchange's generation is the process it is with, whose pid is never
  used again. The exchanges of a server that exited end with it; the name
  keeps its mount, vacant, and each client gets a new exchange at its first
  call on the next server. Nothing the old server could still write is ever
  read again.
- A name's mount waits for a server as long as it takes: a call parks
  (`BLOCK_MOUNT`) until the next `ServiceMount`. sync(2) passes a vacant
  mount over, since what the last server had not made durable went with it.
- `Ready` is said once the name, the mount and `/sys/storage/goliathd` are
  served, before the pool opens. While it opens, the service looks up after
  each transfer (`goliathd/src/attended.ritz`): it answers svcd's pings and
  the `/sys` reads, whose `state` is `recovering`, then `open`.
- `goliathd` exits with `EXIT_DEVICE_UNFIT` when the kernel refuses it a disk
  whose reset did not read back. svcd then logs it and restarts the machine,
  for a root-critical service only.
- `tools/test_storage_crash_boot.sh` kills it five times under load.

The alternative that loses less is on the card. The records of changes
that are applied and not yet durable are already built in memory, in the
intent log's own format, for the next sync. Kept in memory the kernel holds
instead of the service's heap, with the handle table beside them, a
restarted service could replay them over the recovered pool and carry on:
a crash would be a pause, as a swap is. It is not recommended first,
because it replays state built by the code that just crashed, it needs its
own way out of a crash loop, and it is a second recovery path to get right.
Nothing here closes it off.

**svcd or init crashing** stops nothing: `goliathd` keeps serving, and the
new svcd adopts it (SUPERVISOR.md 3.2). A swap in flight when svcd dies
finishes or unwinds without it, because no step between `Freeze` and
`Activate` is svcd's (6.2, 6.7). The new svcd reads the name's state from
the kernel and does what the ladder says for it.

## 8. Encryption

### 8.1 Where the cipher runs

In `goliathd`, with Goliath, as FULL_DISK_ENCRYPTION.md already says it must
("when the storage stack moves to a ring-2 service, the same construction
moves with it and the key never enters the kernel"). Both of today's layers
move unchanged in what they compute:

- **Per owner** (GOLIATH2_PROPOSAL 6.16; homes are sealed this way today,
  `G/pool_key.ritz:477-489`): each record sealed once with
  ChaCha20-Poly1305 under its dataset's key. This is the format's
  encryption and the only one a new pool has.
- **The crypt block layer** (`crypt_block.ritz`): a `BlockDevice` wrapper
  inside the service, for volumes formatted with it, until per-owner
  encryption covers the machine key's part of a pool
  (FULL_DISK_ENCRYPTION.md, decision 7). It deciphers out of the DMA arena
  into the service's own memory and enciphers into it, never in place: the
  arena holds only what the disk holds.

### 8.2 What is plaintext where

| Place | Holds | Who can read it |
|---|---|---|
| The device, and the DMA arena, the only memory in the device's domain | what is stored: ciphertext for a sealed record and for every block of a crypt-layer volume; an unsealed record of a plain pool is plaintext there as it is on the disk | the device. A device that misbehaves, or an attack through it, reaches nothing the disk does not already hold, and no key |
| A memory object's pages | plaintext, only after the record verified and was unsealed (5.4) | the service, and exactly the processes it granted the object to |
| The service's own memory | nodes, the open group, working keys | the service |
| Kept memory, the secret part | master keys | the service |
| The kernel | none of the above in its own data. It holds frames | |
| A handover record, svcd, `/run` | no key and no file byte | |

**A mapping never shows ciphertext, or anything a device slipped in,**
because the page that is mapped is never the page the device wrote: the
device writes the arena, and what reaches an object was fetched from it
once and verified where the device cannot write (5.10).

**A mapping never shows another owner's pages,** because an object is one
file's, a grant of it is written only by an open the service checked
against the kernel's authority page (5.2), and its rights are the open's.
Two files that share a record on the disk (a reflink) have separate objects
and separate frames.

**Unloading a dataset** (a logout, a lock) is Goliath's rule (6.16): commit
its dirty data, drop every cached plaintext page and node, wipe the key. With
mappings, "drop" is `Revoke(object)`: the kernel unmaps the object from every
process and zeroes its frames as it frees them. A process outside the
session that still had such a file mapped fails on its next touch with
`Locked`. Memory objects of a keyed dataset are flagged so their frames are
always zeroed on free.

### 8.3 Where the keys live

**Recommended (ST-D4): master keys live in kept memory that is marked
secret.** Kept memory is memory the kernel holds for a service name and
gives to whoever serves the name next (4). The secret part of it the
kernel also:

- never reads, logs, or includes in a crash report or export;
- zeroes on free, and at every machine end (power-off, reboot, panic), which
  is what `K/fs/key_end.ritz` does for the kernel's own key store today;
- maps only into the process that serves the name.

It holds only what cannot be derived: the machine key (or, on a crypt-layer
volume, that layer's cipher key) and the master key of each loaded dataset,
each with its dataset id and a check value. Working keys, key schedules and
nonce counters are the service's own memory, in pages flagged to be wiped at
a machine end too.

"The key never enters the kernel" is kept in the sense that matters: no
kernel code path takes a key as an argument, copies one, or can print one.
The kernel holds the frames, as it holds every frame.

The alternatives are on the card: keys in the service's memory alone (a
crash of the service then locks every dataset, and a desktop session loses
its home until each user logs in again), or a separate key-holder service
(the same survival, one more process to trust and to swap).

### 8.4 Unlock, login, logout

The unlock client and authd keep their roles and their code
(`prism/src/fde_unlock.ritz`, `authd`); the three syscalls become requests on
their exchange with `storage`, gated by a `key` right in their grant word
instead of a BLOCK capability:

| Today | Becomes |
|---|---|
| `BlockHeaderRead` | `KeyslotRead`: the header region or the label's keyslots, never a payload block |
| `BlockKeyInstall(key)` | `KeyInstall`: the key is written into the exchange's arena, which only the two processes map; the service moves it to kept memory, mounts, and both wipe the arena page. The kernel copies nothing |
| `BlockKeyWipe`, and the home key calls (`K/syscall/runtime/job.ritz:355-379`) | `KeyWipe`, `DatasetLoad`, `DatasetUnload` |

`/sys/storage/state` keeps its values. The exchange of a process that
holds the `key` right is zeroed as its pages are freed.

### 8.5 Keys across a swap and a crash

**Across a swap** the kept memory moves with the name (6.2, step 4). No key
is in the handover record, in svcd's memory or in `/run`. B reads the
master keys and derives working keys under **a salt of its own**, which A
drew for it and recorded in the key table in Prepare's commit
(GOLIATH2_PROPOSAL 6.16: "no key is used by two writers or two mounts").
The salt is in the key table, and durable, before B exists: B writes
nothing to load a key (6.2, step 5), and a log block B seals can always be
read back by whoever mounts next. B never inherits a nonce counter. A salt
is recorded for one swap and used by its first adopter only; a second
adopter draws its own (6.7). So no (key, nonce) pair repeats. B reads A's
log with A's keys, derived from the same master key and A's salt in the key
table, as a mount after a crash does.

**Across a crash** the kept memory is still there, and the restarted
service reads it and loads each key as a mount does, under a salt it draws
and commits. A key it finds damaged fails its check value and that dataset
is locked, not guessed at.

**The key table is small, and a writer costs an entry.** A dataset's table
holds 64 entries and is shortened, past 32, by resealing what old entries
still reach, 64 MiB a pass (`G/dataset_key.ritz`, `G/key_usage.ritz`). A machine that mounts once a boot never notices.
A developer who swaps thirty times in an afternoon would, and a service in
a crash loop would fill a table in minutes and lock a home for writing.
Three rules:

- an entry that no stored block was sealed under is dropped at the next
  commit: the salt of an abandoned swap, and the salt of a restart that
  died before it wrote;
- shortening is the service's background work (`Volume.shorten_keys`), run
  while it serves and stopped for a swap, not a step inside loading a key;
- Prepare refuses a swap while any loaded key's table cannot take one more
  entry, and says which.

A pool under a machine key has one more table, of 170 entries. Only a mount
finds out which of those are in use, so each swap takes one until the next
mount: Prepare refuses the 170th swap or so of one boot, and names this
table.

**Who may inherit.** Whoever svcd starts as `storage` gets the keys. svcd
starts only a binary whose signature chain it checked (SUPERVISOR.md
section 10), and only svcd holds the right to make a process the name's
standby. That is the trust the swap of authd, which holds every account's
wrapped key, already places in svcd.

### 8.6 Hardware encryption is ruled out

**OPAL and other self-encrypting drives:** not used, and never given a key
of ours.

- The key lives in drive firmware that cannot be audited, and such firmware
  has shipped with the data key not bound to the password at all.
- One key covers a range of blocks. It cannot keep a logged-out user's files
  locked on a running machine, which is the reason Goliath 2 encrypts per
  owner.
- It gives no integrity. Goliath's AEAD and hashes do.
- QEMU's NVMe, AHCI and virtio-blk models do not implement it, so it cannot
  be in the gate.

**NVMe inline encryption with a key per I/O** (TCG Key Per I/O) answers the
second point and none of the others: the keys are still handed to the
device, the cipher is XTS with no authentication, almost no drive a laptop
has implements it, and no test machine does.

An owner may enable a drive's own encryption underneath as a second layer.
The design neither needs it nor sees it. The hardware this design does use
is the CPU's: AES-NI and its vector registers, in a process, where their
state is saved for it (5.10).

### 8.7 What changes in the threat model

- **Better:** a storage device, and anything that can drive it, is confined
  by the IOMMU to what the disk already holds; today the storage devices sit
  in the identity domain with all of RAM (`K/drivers/iommu/vtd.ritz:928-977`). A parser bug
  in Goliath or a driver is a process's bug, not the kernel's.
- **The same:** a running, unlocked machine; cold boot; a replaced boot
  image (FULL_DISK_ENCRYPTION.md, "Threat model"). The boot payload now
  holds `goliathd`, on the same unencrypted ESP the kernel is on and as
  open to replacement as the kernel is.
- **New:** plaintext file pages are in more page tables than before. Each
  is there by a grant the service wrote, and `Revoke` is the one place
  that must be right; it gets the security review (13, ST8).

## 9. Capabilities and IOMMU

### 9.1 DEVICE names a device

- **The kernel keeps a table of assignable devices**
  (`K/drivers/device_table.ritz`), filled at boot: the PCI function, its
  class (`net`, `block`), its requester ids (`pci_dma_requesters`), its DMA
  domain, its IRQ object, its owner and its frozen flag. The ring NIC, the
  disk left for a service and each SR-IOV VF are its rows; a VF has no
  class, since only its physical function's owner gives it (`VfGrant`).
- **A DEVICE capability's object id is a scope**
  (`ritzlib.harland.device.DeviceScope`): every device, a class, or one PCI
  function. init's bootstrap capability covers every device; svcd narrows it
  with `DeviceNarrow` (`0x80D`) to what a manifest names (9.6).
  `DeviceAssign(handle, scope, mode)` and `DeviceFreeze(handle, scope)` pick
  the one device in both scopes: none is `NoDev`, one the handle does not
  cover `Perm`, several `Inval`.
- **The kernel leaves a disk alone when it is told to.** The boot word
  `service-disk=BB:DD.F` names a virtio disk, an NVMe controller or an AHCI
  HBA by PCI address, on segment 0: the
  kernel's own storage stack counts and drives the other disks as if it were
  absent, and its bus mastering is off until a service's grant. A word that
  names anything else is logged, and the kernel keeps every disk. One
  controller, until goliathd owns them all; an HBA goes with every disk on
  it. A virtio disk that does not offer `VIRTIO_F_ACCESS_PLATFORM` goes to nobody: its DMA
  goes past the IOMMU, whatever domain it is in.
- **An owner that let go reaches nothing.** When a device is handed over, or
  its owner drops the IRQ, the kernel takes the device's register pages out of
  the old owner's page table. The handles it still holds map no window,
  allocate no DMA and wake it for no interrupt.
- **Reset and quiet are per device.** `DeviceReset`
  (`K/drivers/device_reset.ritz`) is the kernel's own check that a dead
  owner's device is silent before anyone else gets it:

| Device | Reset the kernel performs and reads back |
|---|---|
| virtio-blk | the status register to 0, as virtio-net (`DeviceReset.Virtio(status VA)` serves both) |
| NVMe | `CC.EN` to 0, wait for `CSTS.RDY` to clear within the controller's own timeout (`CAP.TO`) |
| AHCI | `GHC.HR`, wait for it to clear |

The kernel keeps no driver: it knows three reset sequences and which
registers a process may not map. `DrvMmioMap` already refuses the MSI-X
table and, for a requester it cannot isolate, the registers that hold queue
addresses (`drv_mmio_map`, `K/syscall/runtime/driver.ritz`): an NVMe
controller's ASQ and ACQ, through which its I/O queues are created, and each
AHCI port's command list and received-FIS base are among them
(`K/drivers/disk_regs.ritz`). The owner gets one window: an NVMe
controller's BAR0 below its MSI-X table, an HBA's ABAR
(`K/drivers/disk_service.ritz`).

### 9.2 Assign, freeze, hand over

- **A new owner** (boot, a crash): the device is reset, the reset read
  back, no DMA run quarantined; else it is not assigned (the sticky `fit`
  rule, `K/drivers/device_table.ritz`). A storage device a boot cannot quiet is
  reported, and that boot has no pool on it; when it is the root disk the
  machine restarts (7).
- **A frozen owner** (a swap): `ServiceFreeze` freezes every device of the
  name at once, and `ServiceAdopt` moves them together with everything else
  the kernel holds for the name (6.2, step 4), or moves nothing. This
  extends the registry's `ServiceHandover` (#7021), which moves a name and
  leaves the channels that exist with the old server: right for a service
  whose requests are short, wrong for one whose clients hold files open. A
  frozen name moves **with** every exchange, device, memory object and
  kept page. netd's existing path (`K/net/ring1.ritz:672-712`) becomes one
  caller of it.
- **Adopting without a reset** is each driver's to offer, as only
  virtio-net offers it today (NETD_LIVE_SWAP.md, "What runs today"). A's
  queues are empty at Freeze, so a driver that cannot adopt loses nothing
  by a reset: the swap still works, and the blackout grows by the device's
  bring-up. All three disks adopt: `freeze` gives a record of the queue, the
  arena and the write count, and `drive_take_over` (`blockdrv`'s
  `src/drive.ritz`) checks it against the device's own registers and rings,
  adopts, and resets the device when they disagree. Either way the new
  driver writes nothing to the disk until `activate`.

  What the disk's part of a swap costs, from the owner's `freeze` to the
  new owner's first sector read, without the record's way between them
  (`DISK=<kind> projects/harland/tools/test_blk_assign_boot.sh`, a debug
  build under KVM with a 4 MiB arena; the lowest, the median and the highest
  of nine runs, the disk's image on the host's tmpfs, the host at a load of
  200 on 192 CPUs) [m]:

  | Disk | Adopted | Reset instead |
  |---|---|---|
  | virtio-blk | 0.60, 0.72, 0.91 ms | 5.8, 6.4, 10.0 ms |
  | NVMe | 0.57, 0.67, 0.78 ms | 9.3, 9.7, 11.7 ms |
  | AHCI | 0.63, 0.75, 5.0 ms | 6.0, 6.8, 10.7 ms |

  With the image on the host's own busy disk, five runs each, the medians
  were 0.76 to 0.86 ms adopted and 21 to 87 ms reset, and the worst 151 and
  356 ms: what the disk behind the model is doing counts too.

  On hardware the reset is the device's own: a real NVMe controller may take
  up to its `CAP.TO`, seconds on some, and a SATA drive's link and signature
  tens to hundreds of ms [e].

### 9.3 DMA domains

Every assignable device has a private domain before it masters the bus, the
disk left for a service as the NIC (`device_private_domain`,
`K/drivers/nic.ritz`), and its requesters are held out of the identity
domain from the moment translation comes on (`held_requesters`,
`K/drivers/iommu/ir.ritz`). A disk the kernel drives itself stays in the
identity domain: its driver runs before the IOMMU does and programs physical
addresses. Each gets a domain of its own when it becomes a service's, which
is every one of them at ST14. The limits are 32 domains a unit (fewer where
the unit has fewer) and 64 DMA runs a device, so no owner uses up another's.

Only the DMA arena is mapped in a storage domain. A memory object's frames
never are: a device must not be able to write a page an application is
reading, and one copy from the arena is the price (10.1).

### 9.4 Without DMA translation

Not built: such a boot gives the disk `service-disk=` names to nobody, and
says so.

EC2 has no IOMMU a guest can use, a legacy BIOS boot has none, and a machine
may have it switched off. There the kernel gives the NIC to netd with trusted
DMA (`RING1_DRIVER.md` "Trusted DMA"). Storage cannot keep a kernel fallback
either: the release and EC2 images must have a disk.

**Recommended (ST-D2): without translation, `goliathd` still owns the
device, with DMA it is trusted to aim.** The trusted mode is built for netd
(`RING1_DRIVER.md` "Trusted DMA", `K/drivers/dma_trust.ritz`): a device
recorded `DmaMode.Trusted` gives its IRQ's owner each run's physical
address, and nothing then stops the process from writing another address
into a queue. The disk takes it by being probed and recorded that way. That is exactly the trust
today's in-kernel driver has; the service is no weaker than what it
replaces, and it keeps the swap, the cache and the mapping. The boot log and
`/sys/storage/isolation` say `trusted` or `isolated`, and a device is given
this way only to the process that serves `storage` as a root-critical
service: a binary svcd verified and holds in RAM, from the boot payload or
from a swap. That is the same check that gives it the keys.

The alternatives: keep the kernel's storage stack as the fallback, which
keeps every line this design removes, in the kernel, for the machines least
able to be debugged; or refuse to boot.

### 9.5 Interrupts

One IRQ object and one vector per device, owned by the service and aimed at
its CPU, as `ring1_aim` does for netd (`K/net/ring1.ritz:471-504`). The
service waits on its interrupts, its exchanges, its fault ring and its next
deadline in one wait set.

### 9.6 The manifest

SUPERVISOR.md 4.3 stands: no manifest holds IRQ, MMIO, a DMA window or
BLOCK. A manifest names devices; the kernel derives the rest at
`DeviceAssign`.

```toml
name = "goliathd"
exec = "/boot/bin/goliathd"
root_critical = true            # SUPERVISOR.md 23.1
control = true
serves = ["storage"]            # #7021
cpu = "service"                 # pinned off the boot CPU; 4.1
cache = "25%"                   # the page-cache budget; 5.8
health_ms = 5000                # to reach its loop, not to mount; 7
freeze_ms = 20                  # 6.4

[[cap]]
kind = "device"
class = "block"                 # every storage function
rights = ["assign"]

[[cap]]
kind = "pager"                  # may create memory objects

[[cap]]
kind = "kept"                   # memory the kernel keeps for the name
secret = true                   # part of it is never read or dumped; 8.3

[[cap]]
kind = "sysfs"
prefix = "/sys/storage"
```

| New key | Type | Default | Meaning |
|---|---|---|---|
| `[[cap]] kind = "device"`, `class` | `"net"`, `"block"` | `"net"`, so netd's manifest stands | which devices the DEVICE capability covers |
| `[[cap]] kind = "device"`, `address` | a PCI address | none | one function instead of a class |
| `[[cap]] kind = "pager"` | | | PAGER: create memory objects, be asked for their pages |
| `[[cap]] kind = "kept"`, `secret` | boolean | false | hold the kept memory of the names it serves; with `secret`, a part the kernel never reads (8.3) |
| `cpu` | `"any"`, `"service"` | `"any"` | `"service"`: pinned off the boot CPU, and its wake preempts a process without the mark (4.1) |
| `cache` | a size or a percentage of RAM | none | the service's memory-object budget |
| `freeze_ms` | integer | 5 | the freeze deadline's floor; storage sets 20 and adds the measured flush (6.4) |

`pager`, `kept` and `cpu = "service"` are refused outside the image's own
manifests, as `root_critical` is.

### 9.7 BLOCK goes

CAP_TYPE_BLOCK today gates the three key calls and nothing else
(`K/cap/types.ritz:38-43`). They become requests (8.4), init stops holding
the capability, and the type is retired with the kernel's crypt layer.

## 10. Cost

### 10.1 Per call

What the boundary costs, from the probes of 1.3. The work an operation
needs inside Goliath is the same code on either side and is not counted
twice: today's figures include it.

| Operation, data cached | Today, boot CPU [m] | Today, any other CPU [m] | With the service |
|---|---|---|---|
| `read` of 4 KiB | 5.7 µs | 21.9 µs | **Mapping:** the copy, 0.42 µs [m], and a bounds check. The first touch of each 16 pages adds one fault, 1.0 µs [m: the demand-zero fault, which does more work than mapping a present page]. **Proxy** (a binary that makes the call): the kernel makes the same copy from the same object, 0.35 + 0.42 µs [m, summed], and asks nobody |
| The boundary alone, for a call the service must answer (`open`, `stat`, `write`, `fsync`, `close`) | 0.35 µs: the call | 13 µs: the forward | **Ring:** 0.27 µs while the service polls; 1.4 to 1.9 µs back to back when both sides park; 10 µs after 100 µs idle; 35 µs or more here after 2 ms idle [m]. **Proxy:** the same and the 0.35 µs call [m, summed] |
| open, read 4 KiB, close | 24.3 µs | 63.5 µs | **Proxy:** at most today's 24.3 µs of work and three round trips: 26 µs while the service polls, 30 µs back to back [e, from m]. **`ReadFile`:** one request and one round trip [e] |
| `write` of 4 KiB into a cached page | not probed | not probed | two copies, 0.84 µs [m, doubled], and one round trip |
| A fault on a file page that is absent | | | the fault, 1.0 µs [m]; one parked round trip, 1.4 to 10 µs [m]; and the record: 183 µs of device and 0.75 to 1.0 ms of hash at 176 to 130 MB/s [m, 1.2 and 1.3]. The record is what a cold read costs today (963 µs, 1.2); the other 31 pages then cost nothing |
| Write-protecting a record's 32 pages in one mapper for a writeback (5.7) | | | 12 µs [m: 32 `munmap` pages]; the call is forwarded, once a round whatever the number of pages, and reaches a mapper on another CPU by one message, each of the forward's kind, 13 µs here [m]; and the wait for that CPU's next safe point, not measured. Against 0.75 to 1.0 ms to hash the record |
| The first store to a clean mapped page (5.6) | | | one fault, at most 1.0 µs [m: demand-zero does more]; and for the first page of a record since its last writeback, a round trip to the service for the reservation, 1.4 to 10 µs [m] |
| Making a file's memory object | | | a boot-CPU call, 13 µs more here from the service's CPU [m: the forward], shared by a batch of objects (4.2, rule 7) |

Read as four statements:

1. **From the boot CPU the split costs 0.3 to 2 µs a call while the service
   is busy.** Against operations of 24 µs and up, that is 1 to 8% of a
   burst and is what the 10% gate allows (10.4).
2. **A call that finds the service asleep is dearer than today's from the
   boot CPU, and no gate hides it.** The first call after 100 µs of quiet
   pays about 10 µs here. After 2 ms, with the CPU halted, it paid about
   35 µs at the median in eleven of the twelve readings the six quiet boots
   took and 129 µs in the twelfth, and 160 to 200 µs at the 90th percentile
   in ten of them: six times the 5.7 µs a cached read takes there today at
   the usual median, thirty times at that percentile. This is one call per
   quiet spell, it does not touch cached reads (statement 4), and the same
   halted-CPU wake is in every forwarded call from the other CPUs today
   when the boot CPU sleeps. How much of it is the nested host is not
   known. ST7's gate measures this call alone.
3. **From every other CPU the split is cheaper than the kernel path it
   replaces,** before the cache does anything: a 13 µs forward becomes a
   round trip of 0.3 to 10 µs. This holds only if the proxy's own call is
   `SYS_LOCAL`, which is a requirement on ST3, not an observation.
4. **A cached read stops being a call:** 0.42 µs against 5.7 and 21.9 µs.

The ring and the proxy as built, from `storeprobe` on a file of `/var` in a
KVM guest, medians of 20,000 calls of one client [m]:

| Call the service answers | Ring, client on another CPU | Proxy, the same | Ring, client on the service's CPU | Proxy, the same |
|---|---|---|---|---|
| `fsync` of a clean file | 3.9 µs | 21.0 µs | 14.8 µs | 18.0 µs |
| `stat` | 6.0 µs | 25.9 µs | 16.6 µs | 21.2 µs |
| seek and read 4 KiB | 6.9 µs | 12.1 µs | 17.4 µs | 18.1 µs |
| open, read 4 KiB, close | 27.3 µs | 32.0 µs | 49.7 µs | 50.7 µs |

The `fsync` of a clean file does no work in the pool, so its 3.9 µs is the
boundary and the service's own round. About 3.0 µs of it is that round, and
2.6 of those are `decode`, which clears two 1 KiB path buffers for every
request, with a path or without.

What is not measured: the cost of a fault that maps a present object
page; anything on bare metal; ChaCha20-Poly1305.

### 10.2 Throughput

| | Today [m, 1.2] | With the service | Why |
|---|---|---|---|
| Sequential read, cold | 134 MB/s, 81% of it CPU on the boot CPU | the same hash and device cost per byte [e]: bound by one CPU's hash, 130 to 176 MB/s (1.3) | the device share drops with a queue deeper than one and no bounce split, and the hash moves off the boot CPU, but it is the same code at the same speed (1.2). What raises it is outside this design (rllvm, #7141: three to four times, by #7100's estimate) or late in it (helpers that hash in parallel, ST17) |
| Sequential read, cached | the same 134 MB/s if the file is over 16 MiB | a copy: 10 GB/s [m, 1.3] | the cache is the size of free memory, not 16 MiB |
| Random 4 KiB read, cached | 5.7 µs on the boot CPU, 21.9 µs elsewhere, if the file fits 16 MiB; 963 µs if it does not | 0.42 µs [m, 1.3] | no call, no hash |
| Random 4 KiB read, cold | 963 µs | about the same for the first touch of a record [e], nothing for the other 31 pages | the record is verified once and kept |
| fsync | 2.4 ms, 0.45 of it device | Goliath's own cost, unchanged by this design | #7100's to reduce; the service adds one ring round trip (10.1) |
| `Spawn` of a pool program | reads and copies the whole file | maps its object; text shared | 5.9 |

### 10.3 Memory

| | Cost |
|---|---|
| An exchange | its rings, 24 KiB, an authority page and a grant page, plus the arena pages a process has touched [e] |
| A memory object | 8 bytes a page of file cached, a header page, plus the object's record [e]. The header page is why a small file read once gets no object (5.4) |
| A process's mapping | its page tables for what it touched, and its mapping table |
| Kept memory | the ledger, two pages; the keys, one; the handover record while a swap runs, 400 KiB for ten thousand handles [e] |
| The boot payload | under 4 MiB more in RAM (3.3) |
| `/run` during a swap | two binaries: about 4 MiB [e] |
| The DMA arena | 8 MiB |

### 10.4 What the build must show

Each is a gate on the card that builds it (13), measured with `diskperf` and
the probes of 1.3 on the same disk and host as the baseline it is compared
with, the two paths in alternating boots: the host's load alone moves these
figures by 15% to a factor of four (1.3), so a figure taken on another day
is not a baseline.

| Gate | Card |
|---|---|
| Through the proxy, every `diskperf` row and `storeprobe`'s open, read, close within 10% of the in-kernel path from the boot CPU, and better than it from any other | ST3 |
| A swap under `diskperf` and a build: no error, byte-exact files, blackout median under 20 ms, every row of 6.4 reported | ST5 |
| `storeprobe`'s cached 4 KiB read through the mapping under 1 µs (5.7 µs in the kernel today); its fault on a present page no dearer than the demand-zero fault | ST8, ST9 |
| A request to a parked service with a busy loop on every CPU: a median no more than twice the same boot's bare parked round trip after 100 µs of quiet (10 µs on a quiet host, so under 20 µs there), where the tick would make it 10 ms. The same request after 2 ms of quiet, reported with its 10th and 90th percentiles (its median is not stable, 1.3) beside today's forwarded call after the same quiet | ST7 |
| The device is byte for byte what A left until `ServiceActivate`; an adoption on a pool of a million inodes inside the budget | ST4, ST5 |
| A sealed pool: the same rows within 10% of the in-kernel sealed path, both measured then (ChaCha20-Poly1305 has no bench today, 1.3); no plaintext in the DMA arena (a test reads it) | ST10 |
| A crash under load: the pool verifies, no acknowledged-and-synced byte is lost, unchanged files stay mapped, a replaced running binary keeps its text | ST6 |

## 11. Risks, and what this does not do

- **The kernel's rules for a memory object (4.2) are the largest risk.**
  They are the biggest change to `K/mm` since demand paging, and they sit
  on a concurrency model that has so far had one kind of cross-CPU work to
  do. A mistake there is a lost store or a freed frame, not a failed test.
  That is why ST8 starts with a host-tested model of the protocol, why it
  is built against a toy pager before `goliathd` depends on it, and why the
  service ships and swaps (slice 1) before any of it.
- **Taking pages back waits for the mappers.** `Clean`, `Evict` and
  `Revoke` ask the CPU of each mapper in turn, and each answers at its next
  safe point. That is off the read path and batched, but a file many
  processes map costs a writeback round a message for each of them.
- **Goliath has to change, not only move.** The adopting open, one flush
  for a sync, the key-table rules (ST4), and later a commit that runs
  beside applies (5.3) are work in the library that this design depends
  on and did not find already there.
- **One thread, and the same hash.** A single `goliathd` is one CPU of
  Goliath. It is one CPU today too, and the boot CPU at that; the cached
  path now avoids it; but cold reads and every write are bound by one
  core's hash rate until ST17, and that rate is the code generator's, 130
  to 176 MB/s (1.2). This design moves the hash; #7141 is what makes it
  faster.
- **A wild write in the service can reach a cached page, or the ledger,**
  before it faults. A crash drops every clean page (7) and a damaged ledger
  revokes everything, so neither outlives the service that made it. That
  does not help against a service that corrupts a page and keeps running,
  or one that corrupts a dirty page. Goliath's hashes still protect
  everything on the device.
- **Killing a process on a refused mapped read** is the only choice a
  system without signals has. The recovery point covers ritzlib's own
  copies; a program that maps a file and walks it takes the risk every
  `mmap` user takes.
- **A machine with a dead storage service is parked, not dead** (7). That
  is better than a panic only if someone can see why: the rescue shell and
  `svc status` on the console are part of the design, not an extra.
- **The measurements are from one nested virtual machine.** Every cost
  that involves waking a CPU is inflated by an unknown amount (1.3), and
  none has been taken on bare metal or on NVMe.
- **Not designed here:** mirrors, resilver and trim (G4, #5623);
  per-directory capabilities beyond today's NAMESPACE subtrees and verified
  execution (G5, #5624); file mappings inside a virtual machine (4.2, rule
  5); swap to disk; huge pages; a pool shared between machines.

## 12. Decisions

Decided by this document, because the measurements or the existing design
leave one answer:

| | Decided | Section |
|---|---|---|
| The swap's boundary | a durable boundary; no Goliath state is carried; the successor opens the pool from the device and writes nothing until it is the server | 6.1, 6.2 |
| Who moves a swap along | the two services, by kernel calls on the name's state; svcd starts and judges, and nothing in the blackout waits for it | 6.2, 6.7 |
| What Freeze carries | handles, ring indices, owed requests, device queue state, the committed state as a hint; in memory the kernel keeps for the name | 6.3 |
| The page cache | kernel-held memory objects, one per file worth one, shared by `read`, `write` and `mmap` | 5.4 |
| Who may take a page from a process | any CPU, in a round of its own; one round at a time on an object | 4.2 |
| Dirty tracking | the write fault, not the dirty bit; a store needs its record's space reserved first | 5.6, 5.7 |
| Writeback | transform into the arena, then hash the arena | 5.7 |
| Reading | every byte fetched from the arena once, verified in memory the device cannot reach | 5.10 |
| `write` | on the ring, applied by the service; never a store into a mapping | 5.5 |
| Device DMA | the arena only; never a memory object's frames | 9.3 |
| What survived a crash | judged from the service's own ledger, not from a Goliath stamp | 7 |
| A fault with no pager | waits; it does not fail | 4.2 |
| Hardware encryption | ruled out | 8.6 |
| Successor keys | a fresh salt per service instance, durable before the instance writes; no nonce counter is inherited | 8.5 |

Open, each written above as recommended:

| # | Question | Recommended | Card |
|---|---|---|---|
| ST-D1 | One service or a driver service under a filesystem service; one process or one per pool | one service, one process | #7144 |
| ST-D2 | Machines without DMA translation | the service owns the device with trusted DMA; the kernel's stack is deleted | #7145 |
| ST-D3 | What a crash of the service does to its clients | a power cut for what was not durable: handles fail once; unchanged files stay mapped; nothing unsynced is replayed from memory | #7146 |
| ST-D4 | Where master keys live | in memory the kernel keeps for the name and never reads: it survives a crash and moves at a swap | #7147 |
| ST-D5 | Whether the kernel's proxy path is kept | kept for good | #7148 |

## 13. Build plan

The order puts the service, the swap and the measurements first, on a pool
nobody boots from, and the kernel's largest change (memory objects) beside
them, not before them. Each slice ends in something that runs.

**Slice 1: a pool on a disk of its own, served and swapped.** `goliathd`
owns one virtio-blk disk, serves an unsealed pool on it through the kernel's
proxy, and is swapped and killed under load in boot tests. Beside it,
Goliath gains the open a successor needs. The kernel's own
stack still serves every other disk. This is useful alone: the loop this
design is for (fix Goliath, build, sign, rehearse, swap, measure) works on
any pool that has a disk to itself, and it yields the first measured cost of
the split (10.4) before anything depends on it.

**Slice 2: the page cache.** Memory objects in the kernel, as a model of
4.2's rules first and then built and tested against a toy pager, all while
slice 1 is built; then `goliathd`'s files become objects, `read` copies
from the mapping, `mmap` and shared program text exist.

**Slice 3: encryption.** The keys in kept memory, the ciphers in the
service, the key requests; the unlock client and authd move to them.

**Slice 4: the machine's own pools.** The root-critical class in svcd, the
NVMe and AHCI drivers, the mode for machines without DMA translation, the
boot set; then the kernel's storage stack is deleted.

**Slice 5: more speed.** ritzlib's file calls on the ring with no system
call; a commit that runs beside applies; hashing and ciphering on more
than one CPU.

| Card | Slice | What | Depends on |
|---|---|---|---|
| ST1 #7149 (built) | 1 | kernel: assignable devices by class; DEVICE names a device; a private DMA domain for each disk a service owns; `service-disk=`; the virtio-blk reset; manifest `class` and `address` (9.1 to 9.3, 9.6) | |
| ST2 #7150 (built) | 1 | `blockdrv`: the block driver library in user space, virtio-blk first, queue depth above one, freeze and adopt (5.10, 9.2) | ST1 |
| ST3 #7151 | 1 | `goliathd` v0: Goliath 2 in a process; the exchange; the kernel's proxy; a pool on a disk of its own; then requests that overlap (5.1 to 5.3) | ST1, ST2, #7021 |
| ST4 #7152 | 1 | Goliath: the adopting open that writes nothing, holds taken before any reap, one flush for a sync, the successor's salt and the key-table rules (6.2, 7, 8.5) | |
| ST5 #7153 | 1 | the swap: the name's states and kept memory in the kernel, the handover record, Prepare to Activate, swap mode, rehearsal, the failure ladder (6) | ST3, ST4, #7021, #7106 |
| ST6 #7154 (built) | 1 | a crash and a restart: parked calls answered at the exit, handles fail once, the device reset and taken again, deadlines for svcd and init (6.6, 7). What the kernel keeps for a name is ST5's | ST3, ST4 |
| ST7 #7155 | 1 | kernel: a request to a service runs the service next; `cpu = "service"` (4.1) | #7037 |
| ST8 #7156 | 2 | kernel: memory objects with a pager, by the rules of 4.2: a model first, then mappings, write tracking, reservations, the recovery point, revoke (4.2, 5.4 to 5.8) | |
| ST9 #7157 | 2 | the page cache: files as memory objects; `read` by mapping; `mmap`; `Spawn` from the object; the ledger; objects across a swap and a crash (5.4 to 5.9, 7) | ST5, ST6, ST8 |
| ST10 #7158 | 3 | encryption in the service: secret kept memory, sealed datasets, the key requests, the unlock client and authd (8) | ST5, ST6, ST9 |
| ST11 #7159 (built) | 4 | svcd: the root-critical class (SUPERVISOR.md 23; 6.6), and of 6.7 only what needs no state of the name: a build that fails in its watch window goes back to the old binary in RAM, tried every 8 s. The rest of 6.7 is ST5 | #7106, #7109 |
| ST12 #7160 (built) | 4 | `blockdrv`: NVMe and AHCI, their resets, adoption or the reset fallback (9.1, 9.2) | ST2 |
| ST13 #7161 | 4 | machines without DMA translation: trusted DMA (9.4) | ST1, ST-D2 |
| ST14 #7162 | 4 | boot from the service: the boot set, the root pool, `/etc`, rescue, every boot mode (3.3, 3.4) | ST9, ST10, ST11, ST12, ST13 |
| ST15 #7163 | 4 | the kernel's storage stack and CAP_TYPE_BLOCK are deleted (3.2, 9.7) | ST14 |
| ST16 #7164 | 5 | `ritzlib.fs` on the ring: file calls with no system call (5.1, 5.2) | ST3 |
| ST17 #7165 | 5 | a commit beside applies, and hash and cipher helpers on other CPUs (3.1, 5.3, 5.7) | ST9, ST10 |

ST4 and ST8 depend on nothing and start at once; ST7 waits only for the
scheduler work already in hand (#7037, 4.1). The decisions
gate only what they change: ST-D1 gates ST3; ST-D2, ST13; ST-D3, ST6;
ST-D4, ST10; ST-D5, ST16's scope. A card is built as its decision is
recommended unless the decision is made otherwise first.

The milestone is #7143. It takes the first items of Goliath 2's platform
milestone (G5, #5624: "the service and its rings ... memory objects,
mmap"); per-directory capabilities, verified execution, the system image
and boot environments stay there.

## Appendix: the probes

Every figure marked [m] with "1.3" comes from `storeprobe`
(`projects/rperf/storeprobe`, `/bin/storeprobe` in the image), and
[T7116_MEASURED.txt](T7116_MEASURED.txt) holds every row of the three boots,
the machine, the host and what qualifies each number. To take them again,
boot the image with a storage disk and run `storeprobe` at the prompt: it
runs every row in about 20 s and prints one line a row. Note the host's
load beside the figures; 1.3 says how much it matters. The figures of 1.2
are #7100's, from `diskperf` under its `disk_layers.sh`.

The `fault-object` rows (5.6) need a pager's capability, which init gives
this program alone: boot with `run=/bin/storeprobe`. Those of 5.6 are the
medians of four 4-CPU KVM boots of the kernel that introduced them, on a
loaded host, the demand-zero row from the same boots.

What `storeprobe` cannot say, because the thing does not exist yet, is on
the cards as their gates (10.4): the proxy, the ring, a swap's blackout. Each gate is the same probe, or
`diskperf`, run on both paths on one machine.
