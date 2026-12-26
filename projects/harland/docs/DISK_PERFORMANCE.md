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

`SKIP_BUILD=1` uses whatever `fde_format` is in `projects/cryptosec/build`:
rebuild cryptosec after changing it, or the volume it formats is not the
one the guest's code opens.

## Where the time goes

On the plain pool a 1 GiB sequential write spends about 2.7 s in the block
driver and 3.5 s in the layers above it. The driver moves 400-700 MB/s
(virtio-blk) or 360-530 MB/s (NVMe). A request costs about 65 us (virtio)
or 140 us (NVMe) however little it carries, so a 4 KiB request alone is
about 15,000 a second at a queue depth of one; the cost of a large one is
the copy.

Most of the rest is checksums and ciphers. `blake3_rounds` is 40% of a
sequential write on the plain pool and 48% of a read; `memcpy` is 14% and
7%, `memset` 4% and 6%. rllvm keeps the state of both ciphers in registers
where the sixteen words fit: its BLAKE3 rounds run at about 730 MB/s and its
ChaCha20 at 660, where clang's scalar code does 820 and 740.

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

## What is left

- **Scalar hashing.** Goliath's checksums hash one 64-byte block at a time.
  BLAKE3's tree lets four 1 KiB chunks go side by side in SSE registers,
  which nothing in cryptosec does yet; the kernel may touch those registers
  only with interrupts off, and its build refuses AVX.
- **A 4 KiB write rewrites its record.** A random write reads and checks
  128 KiB, changes 4 KiB, then hashes and writes 128 KiB: two hashes and
  262 KiB of device traffic for 4 KiB of change.
- **A sealed record is opened whole on every read**, cached or not.
- **One request at a time.** The driver polls each request to completion;
  nothing is queued, so a second CPU cannot help a read.
