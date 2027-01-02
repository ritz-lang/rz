# The persistent tree on disk, the image read-only, RAM mounts capped

Status: accepted design, built in stages (the last section). It changes
[`SYSTEM.md` §3](SYSTEM.md#3-filesystems) and replaces the "loaded whole
into RAM" binding that [`GOLIATH_INTEGRATION.md`](GOLIATH_INTEGRATION.md)
and [`SMP_USER.md` §2](SMP_USER.md) describe. It is Stage A of
[`GOLIATH2_PROPOSAL.md` §8.2](../../goliath/docs/GOLIATH2_PROPOSAL.md): the
kernel owns a `Volume`, gives it a memory budget, and maps system calls onto
it.

## The problem

Building and cloning on Indium are bounded by guest RAM, not by the disk:

- **/var and /home are loaded whole.** `kfs_mount` reads the pool's whole
  tree into a goliath `Namespace` in RAM (`g_kfs_pns`), every file's bytes
  as one blob, and mirrors each change to the pool. A 120 MiB pack in /home
  costs 120 MiB of kernel heap for as long as it exists.
- **A write costs its size in heap until close.** A written fd buffers its
  bytes (`FsFile.wbuf`, doubling), and its close merges them with the old
  file into a whole-file buffer, hashes that into a new blob and writes the
  whole file to the pool (`Volume.write`). A 3 GB write needs 3 GB of RAM
  several times over; a blob may not pass 1 GiB at all.
- **The pool's own tree is unbounded.** goliath's `Tree` keeps every node it
  loads (`tree.ritz`, "A loaded node stays until it is retired"), so even
  served from the pool, reading a large tree would fill RAM with nodes.
- **The image is writable RAM.** A write to `/bin` or `/lib` succeeds and
  lives in RAM until reboot; nothing caps `/tmp`, so one runaway program
  takes the heap the whole system needs.

## The design

### 1. The pool is the only copy of /var and /home

The persistent tree is served from the `Volume` on the storage device. There
is no RAM namespace of it: `g_kfs_pstore` and `g_kfs_pns` go, and so do
the mirror, the "diverged" state and its rebuild from the namespace
(`replace_from_namespace`): with one copy there is nothing to diverge from.
A change the pool refuses is the caller's error (ENOSPC, EIO, EROFS) and
changes nothing else.

| Call | Today | On the pool |
|---|---|---|
| open | hold the file's blob | `Volume.open_file`: a `FileHandle` (an inode the reaper keeps while it is open) |
| read | copy from the held blob | `Volume.read_at` into the user's buffer, in pieces |
| write | append to `wbuf` | `Volume.write_at` into the open group, in pieces (the shadow for a truncating open) |
| ftruncate | whole-file rewrite | `Volume.truncate` |
| close | merge, rewrite the file, save later | the shadow moved over the path; `Volume.close_file`, save later |
| fsync, O_SYNC close | durable commit of the whole file | `Volume.sync`: one intent-log flush. An fsync lends the save gate to lookups while the device takes the log write and flushes (`fs/save_gate.ritz`); an O_SYNC close flushes holding it |
| fstat | the stat taken at open | `Volume.stat_handle` |
| stat, lstat, readlink, link resolution | the namespace | `Volume.stat`, `read_link`, `first_link` |
| getdents, readdir, chdir | the held directory blob | `Volume.entries_page` from a name hash; getdents resumes at the fd's position, a place in hash order (`fs/pool_list.ritz`), so entries made or removed meanwhile move no other |
| exec | the blob's bytes | the file read into a kernel buffer of its size, freed after the load |
| mkdir, unlink, rmdir, rename, link, symlink, chmod, utimens | namespace, then mirror | the `Volume` call alone |
| statfs | blob bytes | the pool's space map |

A truncating open keeps the save contract the runtime tree gives
(`buddhafinger` `platform/save_contract.ritz`: a save is the old file or the
new one, never a prefix, and a failed O_SYNC save leaves the old one
everywhere). Its writes go to a shadow file, `/.kfs-shadow/<n>` at the
pool's root (outside `/var` and `/home`, so no path reaches it), streamed to
the device like any other write; the last close moves the shadow over the
path, one rename in one group, and an O_SYNC close syncs the shadow before
the move and the move after it. A close that commits nothing (an exit
before the first write) removes the shadow, and the mount empties
`/.kfs-shadow`, so a crash leaves nothing behind. A file with more than one
name is not replaced but rewritten through its inode at close, so every
name sees the new bytes, as now. Any other writable open (`O_RDWR`,
`O_APPEND` without `O_TRUNC`) writes the file in place, visible as soon as
`write` returns, as POSIX says. Only the persistent tree changes: the
runtime tree keeps its blobs and close-time commits.

### 2. RAM is a bounded cache

Four things hold RAM for the persistent tree, each bounded:

- **Tree nodes**, by a node budget on the pool's `Groups`
  (`Groups.set_node_budget`). Between operations the tree keeps at most
  that many loaded nodes; past it, `Tree.shed` drops clean subtrees no
  lookup reached since its last pass (CLOCK, a reference bit per node, set
  by a lookup that passes through it) back to their on-disk `Edge`, and
  the next lookup reads them again. Dirty nodes, the root and the open
  group's paths are never dropped, and nothing is shed while a quiesced
  group's frozen tree shares the nodes, nor during the lookup of one name
  in a path (`Groups.hold_nodes`), which would otherwise drop and read
  again what its next get needs. The kernel's budget is 1/64 of RAM
  in 16 KiB nodes (32 MiB on a 2 GB guest), at least 256 nodes.
- **File data**: the `Groups` keeps the records it read and checked, as
  stored, keyed by their hash (`goliath/src/record_cache.ritz`, an S3-FIFO
  `NodeCache`), under a budget of bytes (`Groups.set_record_budget`): what
  counts is what the records cost in memory, so hundreds of small files fit
  where 32 full records do. The kernel's budget is an eighth of the memory
  free now, at most 16 MiB a pool (`Persist.record_budget`), asked before
  each call on the volume, so the cache gives memory back as it runs short.
  `read_at` copies the part of a kept plain record it wants straight into
  the caller's buffer, with no device read, no hash and no buffer of its
  own; a record not kept is read into a buffer of its own stored blocks,
  which the cache then keeps. A sealed one is opened at every read. `lock`
  drops them all. It keeps small reads of a large file, an exec's page-ins
  among them, from reading and hashing the whole record at each, and a build
  from reading its sources again for each compiler it runs. Readahead
  (`GOLIATH2_PROPOSAL.md` §6.13) would change no interface here.
- **What APs answer from**: a copy of each small file open for reading only
  (at most 4 MiB for all of them), and a table of about 1 MiB of what paths
  name (`SMP_USER.md` §2, "Pool files" and "Pool paths"). Locking a home
  zeroes them.
- **Dirty data** is bounded by the open group. A write puts its records on
  the device at once (copy on write to fresh blocks) and leaves only their
  tree items dirty; the intent log buffers each logged write's bytes until
  the next sync or commit. The group closes when it is 5 s old, when its
  dirty items pass `DIRTY_LIMIT`, or when the log buffers more than
  `LOG_LIMIT` bytes (`Volume.close_due`), and a large `write` is applied in
  pieces of at most `WRITE_PIECE` bytes with that check between them. So a
  3 GB write never holds more than about `LOG_LIMIT` plus one piece of its
  bytes in RAM.

### 3. The shipped image is read-only

The runtime tree stays the initramfs borrowed in place, but its system
directories are read-only: a create, write-open, unlink, rename, mkdir,
link, symlink, chmod or utimens at or below `/bin`, `/lib`, `/share`, `/src`
or `/etc` fails with EROFS (`fs/route.ritz` `route_is_image`). The list is
one table. `/etc` is changed by overrides (§9). What a program needs to
change goes under `/var` or `/home` (kept) or `/tmp` (not kept).

The writable work tree is the user's home: `deckard clone ... /home/<user>/rz`
and builds there, on the pool. A package there still imports the libraries
of `/src/rz` by name: a build writes only in the package it builds. The boot
tests that build on the guest pack the monorepo into their storage disk at
`/home/harland/rz` (`tools/work_tree.sh`). An overlay on `/src` (a writable upper layer
on the pool over the shipped lower) was considered and not chosen: it needs
whiteouts, copy-up of large files on first write and a merged readdir, all
new kernel code, to save a clone the user can make in one command; and a
build's outputs in an overlay would still be on the pool, so it saves no
disk either.

### 4. /tmp and /run have caps

`/tmp` and `/run` are RAM, both made by the kernel at boot. `/tmp` is
anyone's scratch space (mode 01777). `/run` (0755) is what the running
system keeps until reboot: svcd's log and binary copies, and the
overrides in `/run/etc`.

Each one's files' bytes are counted on their own (`RamMounts` in
`fs/ram_cap.ritz`): a commit or a write that would take them past the cap
fails ENOSPC, and an unlink, a truncate or a rename out gives the
bytes back. Each cap is 1/8 of RAM (256 MiB on a 2 GB guest), at least
16 MiB; statfs on either reports its cap as the size.

### 5. CPUs: the AP read gate and off-BSP reads

`SMP_USER.md` §2 lets an AP serve Stat, Lstat and Readlink by walking the
live trees beside the BSP's changes (epochs keep what they walk from being
freed), and Read
and Fstat on an fd by reading its held blob. Both relied on the persistent tree
being resident. With the pool as the only copy:

- A Stat, Lstat or Readlink whose path routes to `/var` or `/home`, and a
  Read or Fstat of a persistent fd, reach the pool on the BSP alone, which
  owns it, the block driver and the tree arena (a lookup may load and shed
  nodes, which is a write). The runtime tree's walks stay on the AP
  (`SMP_USER.md` §2, "Reading the runtime tree").
- An AP answers from what the BSP kept for it: the copy a read-only fd on a
  small file holds, and the table of what paths name (`SMP_USER.md` §2,
  "Pool files" and "Pool paths"). Everything else is forwarded.
- An AP reading the node and record caches themselves, under a seqlock per
  cached node (`GOLIATH2_PROPOSAL.md` §8.6, 2), is not built. Nothing here
  forecloses it: the caches have one owner, the BSP, and only it writes
  them.

### 6. Encryption, conversion, layout

An encrypted volume mounts at `BlockKeyInstall` exactly as now; the only
difference is that nothing is loaded. A Goliath 1 image is converted once
at mount through a temporary namespace that is freed after the import. The
older-pool layout step (`fs/layout.ritz`) moves the old root's entries
under `/var` or `/home` with `Volume.move_to`.

### 7. Scrub and damage

The kernel scrubs the storage pool in the background
([`fs/scrub_pace.ritz`](../kernel/src/fs/scrub_pace.ritz), Persist's
`scrub_later`). The pool's kernel thread, which commits the open group
([`fs/pool_thread.ritz`](../kernel/src/fs/pool_thread.ritz)), also takes a
scrub step when one is due, on an idle machine too: 32 blocks visited, on the deep stack, under the save gate. A step is followed by its
share of the pass, so a pass is spread over a day (`scrub-pass=SECONDS`
says otherwise), by at least a second, and by at least nine times what it
took. The first waits five minutes after the mount. The scrub's cursor is
in the pool's tree and goes out with the next commit, so a pass survives
reboots.

- A bad copy is rewritten from a good one, and a tree node with no good copy
  from the mounted tree when it is in memory. The end of each pass is logged
  and counted in `/sys/storage/scrub_*` ([`SYS.md`](SYS.md)).
- A record with no good copy is damage: a read of it, or a write into part
  of it, is `EIO` and never bytes. The refusal is logged by path, once while
  the same range is asked for again and again, and `/sys/storage/damage`
  lists every damaged record until its file is replaced, truncated or
  removed, or the record is written whole. A file of a home (section 8) is
  named by its home and inode, never its path: the log and the list are
  every program's to read, and the log outlives the home's key.
- A tree node with no good copy, on disk or in memory, is lost: no commit
  can note that in the tree it is missing from. The scrub logs the files
  whose inodes or records it held, up to 64 by path, and the rest, or those
  whose names it held too, as a range of inodes. `/sys/storage/damage` lists
  them from memory until a pass finds the node whole or replaced
  (`fs/lost_files.ritz`); after a boot the next pass finds them again.
- The scrub reads and repairs a home without its key, open or locked. An
  open home's record with no good copy is noted as damage when the scrub
  meets it. A locked home's is counted lost and listed as
  `/home/<user> (locked)`; the first read of it with the key notes it.
- A pool whose newest state is damaged mounts at the state before it,
  read-only, and one whose intent log lost a synced change at its last
  commit, read-only too: the boot logs `[!!] Persistent storage (read-only: ...)`,
  `/sys/storage/state` reads `read-only`, and every change is `EROFS`. It is
  not scrubbed, as a repair is a write, and its layout and boot count are
  left alone. `goliath2 rollback` on the host makes it writable again.

[`tools/test_scrub_boot.sh`](../tools/test_scrub_boot.sh) damages a disk
between boots and under the running guest, and checks the repairs, the damage
list and the read-only mount, all outside a home. The mount reads every node,
so to have one that is not in memory it boots a guest of 256 MiB, which keeps
256 nodes, on a larger tree.

### 8. A home is a dataset

`/home/<user>` becomes a dataset of the pool under the user's key
(GOLIATH2_FORMAT.md section 6.1, USERS.md part 2b) when the kernel is first
handed that key: `HomeKeyLoad`, which a login calls, runs
`Persist.unlock_home` (`kernel/src/fs/persist.ritz`, `fs/homes.ritz`). The
rest of the pool, `/var` among it, is the system dataset.

- **Routing.** Each call on a path is sent to the dataset the path is in,
  each call on a handle to the one it was opened in. The dataset's tree
  holds the home at its own path (`/home/<user>/...`), with its own shadow
  directory beside it, out of every path's reach. An empty directory of the
  system dataset is the mount point, so `/home` lists every home. A rename
  or link across a home's edge is `EXDEV`; removing or renaming the home
  itself is `EBUSY`. One commit, and one sync, covers every open home.
- **Locked.** When the last session holding the key ends, the home's changes
  are committed and its key, keys derived from it and cached plaintext are
  wiped. Everything in it is then `EACCES`, through paths and through handles
  still open; its name still stats. If that commit fails the key goes all
  the same, and what was not synced is lost: the pool is opened again
  without it. A key load that fails leaves the home locked in the same way,
  and the pool in use; before one the pool is saved. After a boot every home starts
  locked.
- **Moving in.** A home that was a plain directory is grafted into its new
  dataset before the login goes on (Goliath's `Volume.graft`): its files'
  items move from the system dataset's tree into the dataset's in one
  commit, and no file's bytes are written again, so the move costs about
  what the home's metadata does, not its size. A cut leaves the home whole,
  either all plain or all moved, and the kernel log says how many files
  moved and how long that took. What an older kernel's copy left in the
  dataset when a cut stopped it is finished: the plain entries replace
  their copies, and a file only the dataset has stays.
  If the pool has no room for the move, or it fails, the dataset is taken
  back and the home stays the plain directory it was: the login works, and
  the kernel log says `kept as a plain directory`.
- **Sealed again.** The moved files keep the machine key's seal until a
  background pass, a step of a few records at a time from the kernel's
  tick, each followed by a rest nine times its length, seals them under the
  home's key; the pass resumes from its cursor after a reboot. Until it
  ends, a reader of the disk with the machine key can read those files; the
  blocks they held before are freed, not erased, and keep their bytes until
  something is written over them.
- **Reading a locked home.** A program that needs a file of a home before
  its login, as sshd needs `~/.ssh/authorized_keys`, cannot read it once
  that home is a dataset.

### 9. /etc: read-only defaults, layered overrides

`/etc` holds the image's defaults and nothing writes it. A configuration
file is changed by a file at the same path in another layer, and the first
layer that has it wins:

| Order | Layer | Kept | For |
|---|---|---|---|
| 1 | `/run/etc/<path>` | until reboot (RAM) | a temporary change, or one an earlier step of the boot computes |
| 2 | `/var/etc/<path>` | yes (the storage pool) | the machine's own configuration |
| 3 | `/etc/<path>` | in the image | the default |

Removing an override brings the next layer's file back. The lookup is a
library's, not the kernel's: programs name the `/etc` path and read it
through `ritzlib.config` (`config_read`, `config_open`, `config_find`,
`config_names`), so there is no overlay mount, no whiteout and no copy-up.
What that costs: a program that opens an `/etc` path directly sees only the
default; an override replaces a whole file, never merges into it; and a
default can be replaced but not hidden (a service manifest is turned off
by an override that says so, not by deleting it).

An override that exists but cannot be read is an error
(`ConfigFileError.Unreadable`), never a silent return to the default. A
path no layer has is `NotFound`. A directory's listing (`config_names`) is
the union of the three layers'.

A login session's view has `/run/etc` and `/var/etc` read-only beside
`/etc` (`authd/lib/view.ritz`), so its programs read the same configuration
as the system and cannot change it.

**The readers.** Through `ritzlib.config`:

| Reader | Paths below `/etc` |
|---|---|
| `dns` (`lookup_host`, `default_server`, resolvd, `confine`) | `resolv.conf`, `hosts`, `resolve.toml` and the hosts file it names |
| `svcd` | `services/*.toml`, `logins/*.toml` |
| `indium` init (`ssh_seed`) | `sshd/authorized_keys/*` |
| `prism` (wm, session, broker, `prism-open`) | `prism/apps.conf`, `packages/installed.toml`, `prism/apps/*.conf` |
| `ssh` client | `ssh/ssh_config` and what it includes |
| `cryptosec` (`CaStore.load_system`: `grab`, `deckard`, `lx pull`, ...) | the CA bundles, `ssl/certs/ca-certificates.crt` first |
| `lx` | `lx/mirror` |
| `deckard` | `gitconfig`, `hostname` |
| `coreutils` (`uname`, `stat`), `rzsh`, `rperf` | `hostname`; `passwd` and `group` on Linux |
| `ritzlib.tz` | `localtime` |

netd reads nothing from `/etc`: its configuration is its manifest's
arguments. login reads nothing either; it asks authd.

Not through it, on purpose:

| Reader | Path | Why |
|---|---|---|
| authd, sshd | `/etc/authd/accounts` | state, not configuration (below) |
| svcd (`svc_trust.ritz`) | `/etc/keys/root`, `/etc/keys/dev` | the roots a service's signature is checked against: an override layer would let whoever writes it add a signer |
| init (`boot_files.ritz`) | `/etc/os-release` | names the image that booted |
| the boot suite and init's self-tests | `/etc/suites`, `/etc/motd` | test the image itself |

**Accounts** are state and are saved in `/var/lib/authd/accounts`. The
image ships its first accounts in `/etc/authd/accounts`; authd and sshd read
those until the first save (an account added, a password changed) writes
the whole store, defaults included, to `/var/lib/authd`
(`authd/lib/store.ritz` `StoreDirs`). From then on the image's file is not
read, so an account a later image adds does not appear on a machine that has
a store. A saved store that cannot be read stops authd: falling back would
bring back a password someone changed. No session reaches either directory:
`/var/lib` is outside its view, and `session_view` makes `/etc/authd` a
mount of its own, which the view's `/etc` does not reach.

`tools/test_login_boot.sh` is the acceptance: `/etc` refuses writes, both
overrides win in order and fall back, and after a reboot the account added
at run time logs in, the `/var/etc` override stands and the `/run/etc` one
is gone.

### 10. Trees

A directory of `/var` or of a home can be a dataset of its own, a **tree**
(`fs/trees.ritz`, `fs/tree_sets.ritz`, `Persist.tree_step`; `TreeMake` to
`TreeRemove`, `ritzlib.subtree`). It is sealed by one snapshot, cloned from
that at no cost in data, and removed whole. lx keeps an image's layers and a
container's rootfs in trees (OCI.md §4).

- **The name is the record.** A tree's dataset is named by its directory's
  path, `/` and `%` written `%2F` and `%25`, which no home's name starts with.
  The pool's list of datasets, read once per mount, says which directories
  are trees. So a tree keeps its place: a rename of it, or of a directory
  above it, is `EBUSY`. A tree holds no other tree.
- **Paths.** A path in a tree goes to its dataset, which holds it from its own
  root. A rename or a link across the edge is `EXDEV`, as at a home's.
- **The key is the parent's.** A tree of a home is keyed with the home's key,
  loaded when a path in it is first used and dropped with the home's; a tree of
  `/var` has none, as `/var` has none. A clone is made only within one home
  (`EXDEV`), so nothing of a home is readable under another's key.
- **Removal** is `EBUSY` while a clone is there or a file is open. The
  directory stays, empty, and the blocks only the tree held are free some
  commits later.
- **Shadows.** A truncating open's shadow must be in the file's own dataset, so
  each tree has a `/.kfs-shadow`, which no listing shows and no path reaches.
- A power cut in any step leaves the directory empty or the tree whole
  (`test_homes`, on a RAM disk; `tools/test_lx_oci_boot.sh`, on a kernel).

## Decided

- **The shipped `/src` is read-only** (#6768, yes): the boot tests and `rz
  test` on the guest build in `/home/<user>/rz`, a clone or a copy staged on
  the test's disk.
- **`/etc` is read-only** (#6767, yes): the account store is
  `/var/lib/authd`, the image ships the defaults, and overrides go in
  `/run/etc` and `/var/etc` (§9).

## Stages

All four are built:

1. goliath: `Tree.shed` and the node budget (`test_volume_budget`: a tree
   four times the budget read end to end, never more resident), the handle
   calls (`write_at`, `truncate`, `stat_handle`, `hold`, `set_mode_handle`,
   `open_dir`, `entries_page`, `open_handles` / `adopt_handles` for a
   reopen), and the log limit in `close_due` (`test_volume_handle`).
2. kernel: the image read-only and the RAM mounts' caps
   (`test_route_image`, `test_ram_cap`).
3. kernel: the persistent tree served from the `Volume`
   (`fs/persist.ritz`, `fs/pool_fd.ritz`, `test_persist`), the RAM
   namespace and the mirror removed, AP calls on persistent paths
   forwarded.
4. `/etc` read-only with layered overrides (`ritzlib.config`,
   `test_config`), the accounts in `/var/lib/authd` (`test_store`,
   `test_view`).

`tools/test_pool_scale_boot.sh` is the acceptance: on a 2 GiB guest it
writes more than the guest's RAM under `/home` and reads every byte back,
then checks `/bin` and `/tmp`. A Goliath 2 pool holds less than its
device (labels, the metadata's second copy), so the files are as large
as the pool allows, not a fixed 3 GB.

## What is not here yet

- Readahead (§2): a sequential read waits for the device at each record it
  has not read before.
