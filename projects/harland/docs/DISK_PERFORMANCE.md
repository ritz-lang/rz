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

The block driver is the small part. Of a 1 GiB sequential write on the
plain pool it takes 1.7 s of 9.5 s, and it moves 400-700 MB/s (virtio-blk)
or 360-530 MB/s (NVMe). A request costs about 65 us (virtio) or 140 us
(NVMe) however little it carries, so a 4 KiB request alone is about 15,000
a second at a queue depth of one; the cost of a large one is the copy.

The rest is checksums and ciphers. The kernel is compiled by rllvm, which
keeps every value in a stack slot, so its BLAKE3 runs at about 130 MB/s
where the same source under clang does 600. On the plain pool about three
quarters of a sequential read or write is `blake3_rounds`; on a sealed home
`chacha20_mix` and `blake3_rounds` take a quarter each and
`poly_process_block` an eighth.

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

## What is left

- **The compiler.** The checksum and cipher loops above are now bounded by
  rllvm's code: about 75 instructions for one BLAKE3 G step where 14 would
  do. A register allocator in rllvm, or a way for Goliath and the crypt
  layer to use cryptosec's SIMD code inside the kernel, is worth 3-4x on
  every row of the table.
- **A 4 KiB write rewrites its record.** A random write reads and checks
  128 KiB, changes 4 KiB, then hashes and writes 128 KiB: two hashes and
  262 KiB of device traffic for 4 KiB of change.
- **A sealed record is opened whole on every read**, cached or not.
- **One request at a time.** The driver polls each request to completion;
  nothing is queued, so a second CPU cannot help a read.
