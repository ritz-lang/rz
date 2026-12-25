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
| `/etc` | RAM, seeded at boot from the root pool's `/etc` | refused, EROFS (see D5) |
| `/boot` | RAM, from the initramfs | refused |
| `/tmp`, `/run`, everything else | RAM | yes, gone at reboot |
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

Without `root=`, the system tree comes from the initramfs. The release and
EC2 disks (#6461) and the laptop stick (#6956) still boot that way; the
developer image, below, boots the root pool.

**D4. The layout, from first principles.** There is no FHS split: no
`/usr`, no `/sbin`, and no `/bin`+`/lib` kept small for a small boot disk.

- `/bin`: every program.
- `/lib`: runtime objects (`ritz_start.o`, linker scripts).
- `/share`: data (fonts, zoneinfo, wallpapers, the ritzlib sources).
- `/src`: the source layer.
- `/test`: test fixtures, in the test image's root pool only.

What was `/usr/share` is in `/share`, in every image, and the release is in
`/etc/os-release` alone. The kernel routes no `/usr` and a login's view has
none.

**A starter file for a home.** The storage pool holds `/home`, so an image
cannot ship a file there. It ships an account's at `/etc/skel/<account>/`,
laid out as in the home. Once the storage volume is mounted, and unlocked if
it is encrypted, init copies each file the home lacks and syncs
([`../../indium/src/home_seed.ritz`](../../indium/src/home_seed.ritz)).
`/etc/skel` stays in the read-only `/etc`, and no login's view reaches it
([`../../authd/lib/view.ritz`](../../authd/lib/view.ritz)). A
file the home has is the user's and is never replaced, so a new image does
not update it. A home under its user's key is locked when init runs and is
passed over: it has what it was given before its first login. Today only Steven's account is shipped this way, and only in
an image built with `STEVEN_PACK_ACCOUNT=1`.

**D5. `/etc`.** `/etc` holds the image's defaults, shipped on the root
pool, and the kernel copies it into the RAM tree when it mounts the root
pool. It is read-only: a file is overridden in `/var/etc` or `/run/etc`,
and authd's accounts are saved in `/var/lib/authd`
([`PERSISTENT_TREE.md`](PERSISTENT_TREE.md) §9). This document's `/etc` is
the bottom layer of that lookup.

## 3. Updates

The root pool is replaced as a whole. A new image is a new pool with a new
id, and the boot configuration that names it switches to it: an A/B pair
of root disks today. The pool format can also hold the system as a dataset
beside the root tree (`goliath2 pack --dataset NAME`): an update clones it,
writes the new files in the clone, and changes the pool's boot item, which
names the dataset to boot and the one to fall back to
(`projects/goliath/docs/GOLIATH2_FORMAT.md`, sections 6.3 and 6.4). The
kernel does not read the boot item yet, so such a pool boots its empty root
tree (#6012, signed updates #6761).

## 4. The developer image

`make shell`, `make prism`, `make indium-desktop` and the encrypted-volume
machine boot a volume of two disks:

- `build/boot/<mode>.img`, the ESP: the loader, the kernel, the command line
  and an initramfs holding only `/boot/bin/sh` (the build refuses one of
  32 MiB or more; today it is under 1 MiB);
- `build/boot/<mode>.goliath`, a link to `build/system.goliath`, the one root
  pool every mode boots, attached read-only.

`projects/indium/tools/root_pool.py` packs the pool from the image's tar and
puts `root=<id>` in each command line. `system.goliath.key` holds the sha256
of the tar and of `goliath2`; while both match, the pool is not packed again.
Boot scripts make the same volumes with
`projects/indium/tools/root_volume.sh`.

On `make shell`'s 2 GiB machine this leaves 488,889 pages free at the prompt,
against 367,017 when the same 545 MB tree was an initramfs: 476 MiB more.

## 5. Where the pieces are

- Host tool: `goliath2 pack IMAGE --size N --pool-id HEX [--dataset NAME] SOURCE...`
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
  and checks the read-only routes and the `/etc` seed. A second boot runs
  `tier1/src/spawn_race_test.ritz`: spawns that overlap in a pool read keep
  their own arguments and environment. A third, with no root disk, checks
  the rescue shell. A step of the gate.
