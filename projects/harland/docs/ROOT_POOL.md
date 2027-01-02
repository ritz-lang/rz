# The root pool: the system tree on a Goliath disk

The shipped system tree (every program, its runtime objects, its data,
the source layer and the test fixtures) is a Goliath 2 pool on a disk of
its own, built on the host and mounted read-only by the kernel at boot; an
update is a clone of it that the next boot runs from (section 3). The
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
| `/booted` | the **root pool**: the system this boot chose, whatever was confirmed since (section 3). In no listing | refused, EROFS |
| `/staged` | the **root pool**: a clone of the system, for the holder of its capability (section 3) | yes, until confirmed |
| `/sys` | the kernel, generated on read | refused |

One pool could hold a read-only system dataset next to the user's data, but
a host build cannot write into an encrypted per-machine pool. The route
table is the same either way, so on a single-disk laptop the root pool can
become a dataset of the storage pool without changing the layout.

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
- `/replaced`: in an updated system, the image's files that packages
  replaced, for an uninstall to put back
  ([`PACKAGES.md`](../../indium/docs/PACKAGES.md) section 5.4). No running
  system shows it at `/`.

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

The root pool can be replaced as a whole. A new image is a new pool with a
new id, and the boot configuration that names it switches to it: an A/B
pair of root disks.

It can also be updated in place, when the system is a named dataset of it.

### System datasets

`goliath2 pack --dataset NAME` packs the tree into a dataset beside the
pool's own root tree, and names it in the pool's **boot item**: the current
dataset, and with a fallback, whether the current one is on trial
([`GOLIATH2_FORMAT.md`](../../goliath/docs/GOLIATH2_FORMAT.md) section 6.4).
The kernel mounts the dataset the item names. A pool without an item runs
from its root tree and takes no updates.

An update is a clone. It shares every block it does not change, so it costs
what it changes:

1. **Clone** the running dataset under a new name. It takes a snapshot named
   `staged-<name>` and clones that.
2. **Open** the clone: a NAMESPACE capability rooted at `/staged`, where the
   ordinary file calls read and write it. Nothing else reaches `/staged`, a
   capability over the whole tree included: opening it fails with Perm.
3. **Confirm**: everything written so far is committed together with a boot
   item naming the clone, on trial, and the running dataset as its fallback.
   From here the clone is as read-only as the rest, and it is what `/bin`,
   `/lib`, `/share`, `/src` and `/test` name. Or **discard** it.

Only one clone is staged at a time. One that nobody confirmed is removed at
the next boot, as is one that was rolled back from.

**No dataset that runs is written.** The one the boot chose stays as it is
for that boot, and it is EROFS to everyone, the holder of the capability
included. The kernel writes to the root pool for these calls and for the boot
item, and for nothing else. On a disk attached read-only the system runs and
every call is RoFs.

### The live switch

A confirm changes which dataset a path in the system directories leads to, for
the whole machine at once: the next exec of `/bin/steven` is the new build.

- **What is open stays.** A file handle names its dataset, so a running
  program, an open file and an open directory stay on the one they came from.
  Both datasets are kept for the rest of the boot: the old one is the
  fallback.
- **A rollback of it** in the same boot switches back at once. One after the
  reboot changes the next boot alone: the kernel, `/etc` and the services that
  run are the newer system's, and older programs are not put under them.
- **`/etc` does not switch.** It is a copy made at the boot (D5), and changes
  with the next one.
- **Services do not switch.** `/booted` is the dataset the boot chose, by a path
  that no confirm moves. svcd starts a service's program from there
  (`svc/src/svc_program.ritz`), so that a service that crashes, a one-shot that
  is due or a `svc rollback` never runs a new build under the manifest of the
  old one. A service comes to a new build by a swap (SUPERVISOR.md 9.3), which
  runs svcd's own copy, or at the next boot.
- **Nobody writes `/booted`**, with a root pool or without one: a program put
  there would be started as a service. A service file system can't be mounted
  there either.

### The trial

A confirmed dataset gets one boot to show that it works. The state is in the
boot item, in the pool:

| Trial | Written | The next boot |
|---|---|---|
| due | by confirm | runs from the current dataset, and stores *running* before anything runs from it |
| running | by that boot | finds that the boot before never reported: goes back to the fallback for good |
| settled | by the report | runs from the current dataset; the fallback stays, for a rollback |

**What reports success:** the svcd that supervises `/etc/services`, once
every service it starts has been up for three seconds at once, or has ended
and is to stay so (`svc/src/svc_ready.ritz`). So these boots report nothing,
and a trial that runs one falls back at the boot after it: one in a mode
that starts no services (`run=`, the test suite), one where a service keeps
failing, and one that is switched off too soon.

The fallback also runs when the current dataset does not open, and when a
trial can't be recorded, since nothing would end that one. Each is logged:

```
[root] system dataset 2.1, on trial: the next boot falls back unless this one reports success
[root] system dataset 2.0, the fallback: 2.1 never reported a successful boot
[root] removed 1 clone(s) no boot runs from
```

While a trial runs, confirm is Busy: the running dataset is not yet known to
work, so it can't be a fallback. **Rollback** has the next boot run from the
fallback for good, whatever the trial's state.

### Who may

The calls are `DatasetClone` to `DatasetReady`
([`KERNEL_CONTRACT.md`](KERNEL_CONTRACT.md), `ritzlib.dataset`), and each
needs a `CAP_TYPE_DATASET` capability: WRITE to clone, open and discard, BOOT
to confirm, roll back and report. init holds it and seeds it into the
services' svcd alone, which grants it from a manifest
(`kind = "dataset"`, `rights = ["write", "boot"]`). It is never inherited.
Without it a call is Perm and nothing changes.

The `/staged` capability can be narrowed and passed on. Its object names the
one clone it was opened for, so it reaches nothing once that clone is
confirmed or discarded, and never the next clone.

### Limits

- A dataset that a later one was cloned from can't be removed while the later
  one is kept: it holds the blocks they share. A chain of confirmed updates
  keeps its ancestors.
- A symbolic link in the clone, or below `/booted`, with an absolute target
  leads into the live tree, not into the clone or the booted system.
- `/etc` is seeded from the booted dataset, so a change to it also takes
  effect at the next boot.
- A clone is made from the dataset the machine booted, so a second update in
  one boot would leave the first out: `updated` refuses it until the reboot.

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
  open (`K/fs/g2.ritz`), which dataset a boot runs from and the staged clone
  (`K/fs/system_sets.ritz`), the scan and the mount (`K/fs/root_pool.ritz`), the boot's plan and log lines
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
- Test: `tools/test_dataset_boot.sh` updates a packed dataset over six boots:
  confirm and the live switch, a service that stays on its old build, report,
  rollback, and a trial nobody reports.
  `test/test_system_sets.ritz` runs the same choices on a RAM disk, with the
  disk failing at every write.
