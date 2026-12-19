# The root pool: the system tree on a Goliath disk

The shipped system tree (every program, its runtime objects, its data,
the source layer and the test fixtures) is a Goliath 2 pool on a disk of
its own, built on the host and mounted read-only by the kernel at boot. The
ESP keeps only the loader, the kernel, the boot configuration and a small
initramfs. This document records the decisions (AGAST #6805, agreed with
Aaron 2026-12-19) and how the pieces fit.

## 1. Why

The system tree outgrew the initramfs. At 480-510 MB it no longer fit
QEMU's `fat:` drive (FAT16, 516 MB), and as a RAM tree it cost its whole
size in memory for the life of the boot. On a pool it costs a bounded node
cache (`Groups.set_node_budget`), and its files are read from disk on
demand, exactly as `/var` and `/home` already are (`PERSISTENT_TREE.md`).

## 2. Decisions

**D1. Two pools, one namespace.** `/` is put together by the kfs route
table (`K/fs/route.ritz`) from several sources:

| Paths | Served by | Writes |
|---|---|---|
| `/bin` `/lib` `/share` `/src` `/test` | the **root pool**: host-built, the same on every machine | refused, EROFS |
| `/var` `/home` | the **storage pool**: per machine, optionally full-disk encrypted | yes, saved |
| `/etc` | RAM, seeded at boot from the root pool's `/etc` | yes, gone at reboot (see D5) |
| `/boot` | RAM, from the initramfs | refused |
| `/tmp`, everything else | RAM | yes, gone at reboot |
| `/sys` | the kernel, generated on read | refused |

A single pool holding a read-only system dataset next to the user's data
would need Goliath datasets (G3, #5622: today a pool has one directory
tree), and a host build cannot write into an encrypted per-machine pool.
The route table is the same either way, so when datasets land (a
single-disk laptop) the root pool can become a dataset of the storage
pool without changing the layout.

**D2. Finding the root disk: by pool id.** The boot configuration carries
`root=<32 hex digits>`: the root pool's id. `goliath2 pack --pool-id` sets
it, and the build derives it from the hash of the system tree, so the same
tree gets the same id and the same image bytes. At boot the kernel reads
the label of every block device (at most four) and mounts the one whose
pool id matches. PCI order does not matter.

The storage disk is still "block device 1", but counted over the disks
that are not the root pool. Every existing boot script keeps its order, and
the storage claim never sees the root pool.

**D3. The boot payload: `/boot/etc` and `/boot/bin`.** The initramfs on
the ESP holds boot configuration (`/boot/etc`, nothing machine-specific:
that belongs on the encrypted pool) and a small rescue set (`/boot/bin`: a
shell and a few tools). The kernel mounts the root pool itself, before
PID 1. There is no mount syscall, no mount table and no root switch, and
none is needed: kfs routes and goliath already live in the kernel, which
mounts the storage pool the same way, and exec already reads a program
from a pool. If `root=` names a pool no disk holds, the kernel logs the id
it wanted and runs `/boot/bin/sh` as PID 1 instead of halting.

Without `root=`, nothing changes: the system tree comes from the
initramfs, as before this document.

**D4. The layout, from first principles.** There is no FHS split: no
`/usr`, no `/sbin`, and no `/bin`+`/lib` kept small for a small boot disk.

- `/bin`: every program.
- `/lib`: runtime objects (`ritz_start.o`, linker scripts).
- `/share`: data (fonts, zoneinfo, wallpapers, the ritzlib sources).
- `/src`: the source layer.
- `/test`: test fixtures, in the test image's root pool only.

`/usr/share` moves into `/share`, and `/usr/lib/os-release` into `/etc`.

**D5. `/etc`.** `/etc` holds the image's defaults, shipped on the root
pool, and the kernel copies it into the RAM tree when it mounts the root
pool. It therefore behaves as it did before: writable, and gone at reboot.
The persistent design is #6790: a read-only `/etc` of image defaults with
a layered lookup (`/run/etc`, then `/var/etc`, then `/etc`) and authd's
accounts under `/var/lib/authd`. This document's `/etc` is the bottom
layer of that design.

## 3. Updates

The root pool is replaced as a whole. A new image is a new pool with a new
id, and the boot configuration that names it switches to it: an A/B pair
of root disks today, and clones of the system dataset once datasets land
(#5622, signed updates #6761).

## 4. Where the pieces are

- Host tool: `goliath2 pack IMAGE --size N --pool-id HEX SOURCE...`
  (`projects/goliath/src/pool_pack.ritz`).
- Kernel: the `root=` word (`K/boot_options.ritz`), the label read and the
  read-only open (`K/fs/g2.ritz`), the scan and the mount
  (`K/fs/root_pool.ritz`), the boot's plan and log lines
  (`K/fs/root_boot.ritz`), the `/etc` copy with its caps on depth and size
  (`K/fs/root_seed.ritz`), which disk is which (`K/fs/root_disk.ritz`), the
  routes (`K/fs/route.ritz`), and the pool calls that serve both pools
  (`K/fs/kfs.ritz`).
- Test: `tools/test_root_pool_boot.sh` packs the image's tree into a root
  pool and boots it with an initramfs holding only `/boot/bin/sh`:
  `tier1/src/root_pool_check.ritz` reads every `/bin` program off the pool
  and checks the read-only routes and the `/etc` seed. A second boot with
  no root disk checks the rescue shell.
