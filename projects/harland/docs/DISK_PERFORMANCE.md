# Disk performance

Where a read or a write on Indium spends its time, layer by layer, and how
to measure it again.

## The layers

| Layer | What it is | Code |
|---|---|---|
| block driver | virtio-blk, NVMe or AHCI: one request at a time, polled | `kernel/src/drivers/virtio/blk.ritz` |
| crypt layer | an encrypted volume: every sector under ChaCha20 or AES-256-XTS | `kernel/src/fs/crypt_block.ritz`, [FULL_DISK_ENCRYPTION.md](FULL_DISK_ENCRYPTION.md) |
| Goliath pool | 128 KiB records, each under a BLAKE3 checksum, and an intent log | `projects/goliath/src/` |
| sealed dataset | a home: each record under ChaCha20-Poly1305 with the account's key | `projects/goliath/src/file_records.ritz` |

## Measuring

```sh
bash projects/rperf/tools/disk_layers.sh            # every layer, 256 MiB
BENCH=" " DISK_SIZE=4G bash projects/rperf/tools/disk_layers.sh   # 1 GiB
PROFILE=1 KEEP_WORK=/some/dir bash projects/rperf/tools/disk_layers.sh fde
```

The runner boots the gate's machine (KVM) once per layer on a fresh image
and runs `/bin/diskperf` (`projects/rperf/disk/`), which prints one line a
workload:

```text
diskperf: pool seq-write 1073741824 bytes 1024 ops 9.471 s 113.3 MB/s 108 ops/s
diskperf: pool seq-write device 0 reads 0 bytes 0.000 s 5059 writes 1086955520 bytes 1.667 s 257 flushes 0.008 s
```

The `device` line is the block driver's share of that workload: the
requests it was given, their bytes and the time it spent in them, from
`/sys/storage/io` ([SYS.md](SYS.md)). Bytes over seconds is the raw device's
MB/s. What is left of the workload's time is the layers above.

| Layer name | Boots |
|---|---|
| `pool`, `pool-nvme` | a Goliath pool on a plain disk, virtio-blk or NVMe |
| `fde`, `fde-nvme` | the same on an encrypted volume (ChaCha20: what `fde_format` writes) |
| `home` | a login; the account's sealed home on the plain disk, and a `rz build` there |
| `linux` | the Linux `diskperf` on the host, in the directory the images are in |

The Linux row is the host's kernel on a tmpfs, not a guest on the same
image: it shows the scale of the gap, not the device's limit.

The workloads: `seq-write` (1 MiB writes, then `fsync`), `seq-read`,
`rand-read` and `rand-write` (4 KiB at random offsets of that file),
`sync-write` (4 KiB and an `fsync`, each), `create` / `read-files` /
`remove` (many 7 KiB files). `diskperf --help` lists the options.

With `PROFILE=1` the transcript holds the kernel's samples; `rprof
out/ritz1/debug/harland.elf LOG --base 0` names where the time went
([PROFILING.md](PROFILING.md)).

### What encryption costs

`/sys/storage/crypt` ([SYS.md](SYS.md)) counts every pass through a cipher
since boot: calls, bytes, time and the slowest call, sealing and opening
apart. It has a line for the crypt layer (`disk chacha20` or `disk xts`,
`disk none` on a plain device), one for each key purpose of Goliath's
sealers (node, space, data, log, every pool's together), one for the
share of those the pool's own passes made (`scrub` and `mount`, every
purpose together, so a workload's opens can be told from the pool's), one
for the storage pool's record cache (`reopens` are the hits on a sealed record,
which is opened again at every read), and one for each loaded dataset's
file records, with how they are sealed: `plain`, `pool-key` (the machine
key), `own-key` (a home under its account's key) or `locked`. No key,
nonce or file byte is in it. On the machine:

```sh
diskperf --crypt         # since boot, one screen
diskperf --crypt 300     # over the next five minutes: run the workload beside it
```

The time is read off the TSC around each call and given in ns at the
calibrated rate. Each tally has one writer, the BSP, which owns the storage
device and the pool, so its counts are plain adds; a read from another CPU
is answered by the BSP.

`SKIP_BUILD=1` uses whatever `fde_format` is in `projects/cryptosec/build`:
rebuild cryptosec after changing it, or the volume it formats is not the
one the guest's code opens.

## Where the time goes

On the plain pool a 1 GiB sequential write spends 1.5-2.1 s in the block
driver and 1.4 s in the layers above it; a read, 1.6-1.9 s and 1.0 s. The
driver moves 400-800 MB/s (virtio-blk) or 360-530 MB/s (NVMe), as busy as
the host is. A request costs about 65 us (virtio) or 140 us (NVMe) however
little it carries, so a 4 KiB request alone is about 15,000 a second at a
queue depth of one; the cost of a large one is the copy.

Of the layers above, hashing is still about half: BLAKE3 takes four 1 KiB
chunks at a time in SSE registers, at 1.8 GB/s. ChaCha20 takes four blocks
at a time, at 1.2 GB/s. The kernel keeps no vector state, so each works in
sections with interrupts off (`KernelVectors`, in `cryptosec/lib/vector_section.ritz`),
4 KiB of data and under 4 us at most. A profile charges a section to
`enable_interrupts`, where the sample that waited for it arrives. The rest
is copying, and zeroing buffers before they are read into.

## Measured

The gate's machine (KVM, 4 CPUs, 2 GiB), images on a tmpfs, 1 GiB file,
2000 small files. Each cell is before → after the changes listed below.

| workload | pool | fde | pool-nvme | fde-nvme | home | linux (host) |
|---|---|---|---|---|---|---|
| seq-write (MB/s) | 34.1 → 113.3 | 21.0 → 67.0 | 26.2 → 106.4 | 14.5 → 62.6 | 18.5 → 55.0 | 3892 |
| seq-read (MB/s) | 74.3 → 116.2 | 34.4 → 68.1 | 74.4 → 120.3 | 31.8 → 64.1 | 28.3 → 54.8 | 5661 |
| rand-read (IOPS) | 634 → 947 | 261 → 483 | 509 → 1004 | 257 → 517 | 227 → 403 | 854,936 |
| rand-write (IOPS) | 262 → 417 | 94 → 245 | 217 → 427 | 103 → 254 | 118 → 190 | 865,778 |
| sync-write (ops/s) | 264 → 394 | 114 → 223 | 234 → 351 | 90 → 233 | 112 → 132 | 828,478 |
| create (files/s) | 483 → 1995 | 574 → 1800 | 432 → 1977 | 373 → 1871 | 483 → 1517 | 8389 |
| read-files (files/s) | 6897 → 7153 | 3719 → 5373 | 3914 → 6987 | 2070 → 5185 | 2739 → 4258 | 269,614 |
| `rz build` of a package (s) | | | | | 1.92 → 1.34 | |

The host ran other work during both runs; a figure moves by a tenth from
run to run, and `remove` (a quarter of a second of work) by more than that.

What changed between the two columns, largest first:

| Cost | Share before | Change |
|---|---|---|
| The intent log forgot committed records one at a time from the front of a vector: quadratic in the records waiting | 43% of a sequential write | one pass |
| BLAKE3's compression reached its state through an array and copied each block before hashing it | 25-80% of every workload | sixteen locals, whole blocks hashed where they lie |
| ChaCha20's quarter round reached its state through a pointer; the keystream was stored and XORed a byte at a call | 62% of an encrypted write | sixteen locals; the key laid out once a run |
| The crypt layer cut a write into 16 KiB device requests: 66,747 for 1 GiB | 4.2 s of the device's time | 256 KiB pieces: 5059 requests, 1.6 s |
| Goliath copied record bytes one at a time | 17% of a sequential write | span copies |
| Poly1305 copied each block to add its seventeenth byte | 13% of a sealed read | read in place |

### Values in registers

The same machine, a 1 GiB file, 500 small files, before → after rllvm kept
loop values in registers. Medians of three runs a side, the two sides
alternating. The device's seconds are the host's and vary from run to run,
so the last column is the one that compares the code.

| workload | target (MB/s) | MB/s | device alone (s) | all other layers (s) |
|---|---|---|---|---|
| pool seq-write | > 300, **missed** | 90.1 → 173.2 | 3.72 → 2.74 | 8.19 → 3.48 |
| pool seq-read | > 300, **missed** | 106.7 → 188.3 | 3.06 → 2.94 | 6.95 → 2.76 |
| fde seq-write | > 150, **missed** | 60.0 → 135.6 | 3.59 → 2.10 | 14.29 → 5.82 |
| fde seq-read | > 150, **missed** | 61.1 → 149.6 | 4.27 → 2.07 | 13.29 → 5.24 |

| workload (ops/s) | pool | fde |
|---|---|---|
| rand-read | 811 → 1458 | 465 → 1107 |
| rand-write | 366 → 741 | 219 → 473 |
| sync-write | 374 → 616 | 198 → 466 |
| create | 1733 → 2886 | 1517 → 2577 |
| read-files | 6882 → 8853 | 5563 → 9382 |
| remove | 5938 → 15812 | 5546 → 14426 |

| Cost | Change |
|---|---|
| rllvm stored every value to a stack slot and loaded it back | registers across loops, memory operands, addresses folded into the access |
| BLAKE3 and ChaCha20 read and wrote their words a byte at a time | whole words, the state fed forward from registers |
| `memcpy` and `memset` moved a byte or a word an iteration | words, and one `rep` for a run of 1 KiB or more |
| The crypt layer wiped the stack once a 4 KiB unit | once a transfer |
| A commit took its due frees one at a time out of a vector: quadratic in the frees waiting | one pass |

300 MB/s leaves 3.6 s for a GiB. The device alone takes 1.3-4 s of that and
scalar BLAKE3 about 1.4 s, so the pool does not get there on scalar code.

### Hashing and ciphers in vector registers

The same machine and method, before → after the change below: medians of
three runs a side, the two sides alternating. "Above the device" is the
workload's bytes over the seconds not spent in the block driver: what the
code would do on a disk that took no time.

| workload | target (MB/s) | MB/s | each run after | device alone (s) | all other layers (s) | above the device (MB/s) |
|---|---|---|---|---|---|---|
| pool seq-write | > 300, met | 213.6 → 330.2 | 330, 375, 307 | 1.78 → 1.84 | 3.25 → 1.41 | 330 → 762 |
| pool seq-read | > 300, met | 221.3 → 389.8 | 390, 384, 420 | 2.09 → 1.76 | 2.76 → 0.99 | 389 → 1085 |
| fde seq-write | > 150, met | 146.7 → 252.6 | 272, 237, 253 | 1.69 → 1.67 | 5.53 → 2.58 | 194 → 416 |
| fde seq-read | > 150, met | 153.8 → 263.5 | 293, 264, 239 | 1.98 → 2.02 | 5.00 → 2.08 | 215 → 516 |

| workload (ops/s) | pool | fde |
|---|---|---|
| rand-read | 1878 → 3030 | 1118 → 1953 |
| rand-write | 827 → 1450 | 491 → 1015 |
| sync-write | 701 → 1134 | 489 → 868 |
| create | 3098 → 3620 | 2639 → 3638 |
| read-files | 11413 → 12874 | 9142 → 12087 |
| remove | 17551 → 18382 | 14113 → 16367 |

| Cost | Change |
|---|---|
| BLAKE3 hashed a record a block at a time | four chunks at a time, in rllvm's %xmm registers |
| ChaCha20 made a sector's keystream a block at a time | four blocks at a time |
| Each 128 KiB record buffer was a large heap block: 33 pages mapped, then unmapped with a TLB shootdown | from the heap's arena, which is trimmed once 8 MiB is freed |
| A record's write buffer was zeroed, then filled | filled |

## What is left

- **A 4 KiB write rewrites its record.** A random write reads and checks
  128 KiB, changes 4 KiB, then hashes and writes 128 KiB: two hashes and
  262 KiB of device traffic for 4 KiB of change.
- **A sealed home's cipher is scalar.** Its records are hashed in vector
  registers, but `ChaCha20-Poly1305` still makes a block at a time.
- **A sealed record is opened whole on every read**, cached or not.
- **One request at a time.** The driver polls each request to completion;
  nothing is queued, so a second CPU cannot help a read.
