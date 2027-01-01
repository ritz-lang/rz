# Goliath as a general-purpose filesystem

Status: superseded proposal. The format decisions accepted on 2026-12-03
(AGAST #5625, `GOLIATH2_PROPOSAL.md` §15) chose the copy-on-write Merkle
B+tree: address plus hash, free-space bitmaps rather than a log and
cleaner, BLAKE3-256, fixed records. This document's log-structured design
is not the accepted format. It is kept for the shared safety argument
(section "Safety"), the analysis of the current store, and as the
alternative considered in `GOLIATH2_PROPOSAL.md` §13.

This document does not change the store. It is the design for the store
Harland should run for desktop documents and for server trees of many small
files, on one volume format.

The sources of current behavior are the code, not the older notes.
`projects/goliath/docs/DESIGN.md` still describes an extent bitmap, a blob
index, compression, and capabilities that were never built.
`projects/harland/docs/GOLIATH_INTEGRATION.md` is behind the kernel binding.
`projects/harland/docs/design/NAMESPACE_AND_STORAGE.md` says itself that it
was not built. Where those notes and the code disagree, the code wins.

## What Harland runs today

(Superseded for `/var` and `/home`: the kernel now serves them from the
pool's `Volume`, read on demand, as `harland/docs/PERSISTENT_TREE.md`
describes. What follows is the binding this proposal analysed.)

Goliath is the kernel filesystem. `kfs.ritz` keeps two in-memory stores:
`g_kfs_store` / `g_kfs_ns` for the runtime tree, and `g_kfs_pstore` /
`g_kfs_pns` for `/var` and `/home` (`kfs.ritz:171`, `:178`). The initramfs
is borrowed in place (`memory_store_put_borrowed` in `blob_store.ritz`).
Only the `/var` and `/home` subtrees are written to the storage device, as
two top-level directories of one Goliath 2 pool (`fs/g2.ritz`,
`fs/layout.ritz`, `fs/route.ritz`).

A file blob is the SHA-256 of its bytes, except in the runtime tree, which no
image carries: its files are drafts (`namespace_write_draft`), so a write
hashes nothing. A directory blob is a draft too, named by a counter until
`namespace_seal` names it by content (`blob_store.ritz`).
A blob lives in `MemoryBlobStore` while
anything holds it. Reclamation is by reference count, not mark and sweep: a
blob's count is the entries in live directory blobs that name it, plus one
for a namespace root and one for each open fd's `namespace_hold`, and the
last `release` frees it and drops its children's (`namespace.ritz`). A
change edits a directory only this tree holds where it lies. A directory
something else holds is copied, and the copy is linked upward to the first
directory only this tree holds, or to a new root, so what only the replaced
path reached is freed at once (`commit`, `namespace.ritz:635`); a sweep
would walk the whole tree and keep the dead copies
until it ran. A hard link is one blob under two entries (file identity), and
a fork holds the root it copied, so neither breaks the count. Deleting,
replacing or truncating a file hands its bytes, and the directory copies
above it, back to the store's Allocator (`test/test_reclaim.ritz`). In the
kernel that is kalloc/kfree: a block of 128 KiB or more (a file blob, a write
buffer, a large directory) is pages of its own that kfree gives back to the
PMM, and a smaller one merges with its free neighbours
(`harland/kernel/src/mm/heap.ritz`). Frees run inside the kfs publish gate
(`live_begin`), so an AP reader never walks a freed blob. Appends do not copy
the file each time: an fd's writes go to a buffer that doubles as it grows
and is committed once, at close or fsync (`harland/kernel/src/fs/wcommit.ritz`,
`WriteBuffer.grown_cap`). `BLOB_MAX_SIZE` is 1 GiB (`blob_store.ritz:41`).
That is the runtime tree (`/`, `/tmp`). `/var` and `/home` are the pool
(`fs/g2.ritz`) and nothing else: no RAM namespace holds them, a change goes
to the pool's open group and intent log, an `fsync` writes the log, and a
save commits the group (`fs/persist.ritz`). RAM is a cache of the pool's
tree nodes, held under a budget of 1/64 of RAM, and of the file records
read, under one of at most 16 MiB (`record_cache.ritz`;
`harland/docs/PERSISTENT_TREE.md`). The Goliath 1 format
(`block_store.ritz`, `image.ritz`), images of the live blobs behind two slot
headers whose load rejects the whole image on one mismatch
(`image.ritz:191`), is read only to convert an old disk, once
(`fs/storage_claim.ritz`).

Directories are one flat blob of at most `MAX_DIR_ENTRIES` (65536) records
(`namespace.ritz:66`, `:400`). Each record is `DiskDirEntry`, 320 bytes,
mostly a 256-byte name (`dir_entry.ritz`). A write descends in a loop and
keeps the ancestors it relinks in a heap vector (`commit`,
`namespace.ritz:635`). Nothing in the format caps depth, and the syscall
stack is 64 KiB (`syscall_entry.s`, `SYSCALL_STACK_SIZE`), so no walk spends
a stack frame per level: reclamation and load thread the directories still to
do through the store (`MemoryBlobStore.set_aside`), the searches and rewrites
of a linked file's names and the seal keep their path in allocator memory
(`TreeWalk`), and the mtime scan reads the store's slots. An entry carries
how many names its file has, so a stat walks nothing.

Identity is the content hash. `namespace_resolve` (`namespace.ritz:691`)
returns a zero `BlobId` for a bad path, a missing component, and a walk
through a file. `memory_store_put` (`blob_store.ritz:389`) returns that same
zero id for out of memory and for a blob past the size cap.
`namespace_read` (`namespace.ritz:722`) returns an empty `Span` for a missing
path and for an empty file. The public surface is mostly pointers and
`ErrorCode`, including `Ok`. `namespace_stat`, `namespace_link`,
`namespace_copy_entry`, `namespace_move_dir` and `namespace_readlink`
return `Result<_, ErrorCode>`.

Harland's write path makes those bytes visible only to the fd that wrote
them. `write` appends to a per-fd buffer. `sys_fs_read` (`syscall.ritz:879`)
reads that buffer over `data_ptr`, the blob from open time (`:518`,
`read_window` in `wcommit.ritz`). Another fd on the same file reads the
blob it opened. `wcommit.ritz` merges the buffer into a new whole file at
close. A plain close of a `/var` or `/home` file publishes into the RAM
namespace, makes the same change to the pool, and sets `pending`
(`persist_commit`, `persist.ritz:450`). A later save, a power-off flush
(`persist_flush_pending`), an `fsync`, or an `O_SYNC` close makes it
durable. `O_SYNC` forks, writes the fork and the pool, syncs the pool's
log, and adopts (`persist_commit_durable`, `persist.ritz:685`); the group
commit is still owed. That generation protocol is real. A save writes the
changes since the last commit, not every live blob.

Rename is not a generation. `rename_entry` (`persist.ritz:521`) gives the
file's blob the new name, then deletes the old name
(`namespace_copy_entry`, then `namespace_delete`). Nothing is copied or
hashed again. A directory moves with `namespace_move_dir`. If the delete
cannot allocate a new directory blob, the caller gets an error and both
names are in the tree.

The save gate is one bool, `SaveGate.held` (`persist.ritz:93`). The comment
at `persist.ritz:83` says only the BSP runs processes. That sentence is
behind the kernel. `SMP_USER.md` is implemented (#4879, #4880, #4881): a user
process may be homed on an application processor. The kernel is not
preemptible. Most filesystem syscalls are not on the `SYS_LOCAL` allowlist
(`syscall/runtime/entry.ritz:302`), so `syscall_handler` (`:343`) moves
the caller onto the BSP with `sched_forward` (`proc/sched.ritz:326`)
before the handler runs. The exceptions run on the caller's CPU
(`syscall/callsite.ritz:15`): `read` and `fstat` of an open file, a `write`
that fits the fd's buffer, and `stat`, `lstat` and `readlink`, which
forward themselves when the publication gate (`fs/publish.ritz`) is closed.
None of them enters the save gate. The bool needs no atomic because every
call that does still runs on the BSP. `MAX_PROCS` is 128
(`proc/table.ritz:85`). Mode bits are stored and returned by `stat`.
Open checks the caller's namespace capability (`cap_ns_allows`,
`cap/namespace.ritz:144`), and read and write check `O_RDONLY` /
`O_WRONLY` on the fd, not the mode. A symlink is an entry whose blob holds
its target (`namespace_symlink`), and `link` gives a file a second name
(`namespace_link`). The kernel binds them as `kfs_symlink` and `kfs_link`.

This is a sound system image for a small `/var` and `/home`. It is not a
desktop or server filesystem. The rest of this document replaces the storage
engine and the namespace representation. It keeps the ideas that are already
right.

## What stays

- Content-addressed payloads. A chunk's name is the SHA-256 of its bytes.
  Dedup and detection of corruption both come from that.
- Fork, save, adopt as the generation protocol. A durable commit builds a
  candidate root, flushes it, then publishes. A failure before publish
  leaves the live root alone. `namespace_fork` / `namespace_adopt` /
  `namespace_drop` are the shape. The saved object becomes a commit record,
  not a full image.
- Open-file holds. An open fd keeps the inode and its current content
  reachable until the last close, including across unlink.
- The initramfs borrowed in place. Boot bytes stay in the loader's image.
  The durable log never frees them and never writes them back. The first
  durable write of such a file copies the touched chunks into the log.
- Flush before the header. `block_store.ritz` already writes the image,
  flushes, writes the generation header, and flushes again, because a
  write-back disk can durable the header first. The new superblock flip
  uses that order unchanged.
- One code path for the host tests and the kernel: `Allocator` plus
  `BlockDevice`, a RAM disk in tests, virtio-blk or AHCI in the kernel.
- The `/var` and `/home` split. The runtime tree and the durable volume
  stay separate stores. Goliath does not grow a mount table. The kernel
  routes paths to a volume, as `kfs_ns_for` does now.

## The three layers

Today one `MemoryBlobStore` is the cache, the directory tree, the inode
table, and the volume. Those are different jobs.

1. **Volume.** Durable bytes live on the block device, in an append-only
   log of objects. A published generation is a commit record that names the
   roots of two trees: the inode table and the chunk index. The volume can
   be larger than RAM because a caller never needs an object it has not
   asked for.
2. **Cache.** The kernel keeps a bounded set of verified object frames.
   Missing a frame reads that object from its recorded address, checks it,
   and may evict another frame. The bound is the working set, not the
   volume.
3. **Namespace.** A file has a stable inode id. Directory entries point at
   inode ids. The inode points at content: inline bytes, or a small list of
   chunk ids, or a chunk tree. The hash names the chunk. It does not name
   the file. Two names can share an inode (a hard link). Two inodes can
   share a chunk (dedup) and still diverge on the next write.

A process observes the cache. Durability is a later publish of a
generation. A write is visible to a later read of that inode as soon as it
is in the cache. It survives power loss only after `fsync` or `O_SYNC`
publishes a generation that reaches it.

## On-disk addressing

Little-endian. Unknown fields are zero on write and rejected on read when
the version does not define them. Every multi-byte integer is encoded and
decoded with an explicit byte loop, the way `image_put_le` / `image_get_le`
already work. A native `*u32` load of a directory count is not part of the
format.

### Superblock

Two sectors, 0 and 1, the same pair `block_store.ritz` uses. Each is 512
bytes.

| Offset | Width | Field |
|---:|---:|---|
| 0 | 8 | Magic `GOLIATH2` |
| 8 | 4 | Version, u32 = 2 |
| 12 | 4 | Sector size, u32 = 512 |
| 16 | 8 | Generation, u64, 0 means the slot is empty |
| 24 | 8 | LBA of the commit record |
| 32 | 8 | Byte length of the commit record |
| 40 | 8 | Volume size in sectors |
| 48 | 4 | Chunk size, u32 = 65536 |
| 52 | 4 | Segment size, u32 = 1048576 |
| 56 | 448 | Zero |
| 504 | 8 | FNV-1a 64 of bytes 0..504, the same checksum width and placement as today's `GOLIATHB` header |

Mount reads both slots. A slot whose magic is absent is empty. A slot whose
magic matches and whose checksum, version, or bounds fail is torn. The live
slot is the valid one with the higher generation. Two torn slots, or a
commit record that does not match its own checksum, fail the mount. One
torn slot keeps the other generation. That is today's `header_current` rule
(`block_store.ritz:218`).

The superblock does not contain file bytes, a free-space bitmap, or a root
directory blob. It names one commit record.

### Log

The log starts at sector 2. Space is divided into 1 MiB segments. Objects
are appended at a tail. A published commit records that tail. Bytes past
the published tail are not part of the volume. Recovery ignores them.

An object is:

| Offset | Width | Field |
|---:|---:|---|
| 0 | 4 | Magic `GOBJ` |
| 4 | 1 | Kind |
| 5 | 1 | Flags, 0 |
| 6 | 2 | Header length, 48 |
| 8 | 8 | Payload length |
| 16 | 32 | Content id, SHA-256 of the payload |
| 48 | payload length | Payload |
| pad | 0..7 | Zero pad so the next object is 8-byte aligned |

Kinds: `Commit`, `Inode`, `DirNode`, `Chunk`, `ChunkTree`, `ChunkIndex`,
`InodeTable`, `SegMap`. A `ChunkTree` node is 128 content ids. A kind the
reader does not know condemns that object. It does not condemn the volume.

The content id is computed over the payload only. The reader hashes the
payload, compares it to the header, and only then interprets the payload.
A mismatch condemns that content id.

### Commit record

The commit record is a `Commit` object. Its payload is the generation.

| Field | Meaning |
|---|---|
| generation | The superblock generation that will name this record |
| prev_generation | The generation this one succeeds |
| inode_table | Content id, LBA, and byte length of the inode-table root |
| chunk_index | Content id, LBA, and byte length of the chunk-index root |
| segmap | Content id, LBA, and byte length of the segment-liveness map |
| log_tail | First sector not part of this generation |

Publishing, in order:

1. Append every new object this generation reaches (chunks, inodes,
   directory nodes, index nodes, the segment map).
2. Flush the device. Acknowledged writes are on the media. This is the
   same reason `block_store_save` flushes before the header.
3. Append the commit record. Its `log_tail` is the sector after the record.
4. Flush.
5. Write the inactive superblock slot: generation, commit LBA, length,
   checksum.
6. Flush.
7. The in-memory published roots become this generation.

A crash before step 5 leaves the previous superblock. The new tail is
ignored. A crash during step 5 fails the checksum and the other slot is
still the previous generation. A caller sees `Ok` from `fsync` only after
step 6.

### Where an object lives

The content id is not a physical address. Mount reads the commit record at
the superblock's LBA and does not scan the log. From there, two B-trees
name what the generation contains, and one of them is how every other LBA
is found.

- **Chunk index.** This is the location map for every object except the
  commit record and except the index's own nodes. Key: content id. Value:
  `{lba, len, refs}`. A `Chunk`, an `Inode`, a `DirNode`, a `ChunkTree`
  node, an inode-table node, and the `SegMap` each have one entry. `refs`
  counts durable pointers at that id: a direct slot in a file inode, a
  child id in a `ChunkTree` or a `DirNode`, an inode-table value, and a
  root named by the commit record. A `ChunkTree` leaf's child id is one of
  those refs, so the cleaner keeps an indirect file's data chunk while the
  tree names it. Dedup of a data chunk is a lookup in this tree before the
  chunk is appended. A hit increments `refs` and stores no second copy.
  The index is read from the root LBA in the commit record. Each internal
  node stores the child's content id, LBA, and length, so descending it
  does not look the index up inside itself. A 4 KiB node holds 85 children.
  Index nodes are not keys in the index. A move of an index node updates
  the parent pointer and nothing else.
- **Inode table.** Key: `InodeId` (a `u64`, allocated from a counter stored
  in the table root, never zero). Value: the content id of the current
  `Inode` object. The bytes of that object are found by one lookup in the
  chunk index. `nlink` lives in the inode payload because it is durable.
  The open count does not. It is a memory-side ref on the inode, held by
  the kernel fd table, and it is not hashed into the inode. Hashing it
  would publish a new inode on every open and every close, and a crash
  would revive a count for fds that no longer exist. The next-id counter
  lives in the table root, so a commit that allocates an id COWs that root.

A directory node and a chunk-tree node store content ids, not LBAs. The
read resolves each id through the chunk index. Moving an object therefore
changes one index entry and the index path above it. It does not rewrite
the inode or the directory that names the id.

Both trees are copy-on-write. A commit that touches one leaf writes that
leaf and its ancestors, and the commit record names the new roots, each
with its LBA. The previous roots stay reachable from the previous
superblock until a later commit overwrites that slot. The cleaner treats
an object named by either valid slot as live, so recovery to the previous
generation still has its bytes. Lookup cost is the height of the tree,
not the number of live files.

Physical placement of a new object is the log tail. There is no "hole the
size of the tree" test. The space test is: the bytes this commit appends,
plus the reserved segments, fit in free segments. A commit of one dirty
range appends that range and the metadata that points at it.

### Segment map and the cleaner

The segment map is a bitmap, one bit per segment, stored as a `SegMap`
object. A bit is set when the segment contains a byte named by either valid
superblock, or when it is the segment the tail is writing into.
A commit that appends inside the current tail segment does not rewrite
the map. The map is COW'd only when the tail enters a new segment or the
cleaner clears one. A 1 TiB volume is a million bits, 128 KiB, one object.

Free space is the clear bits. Two segments are reserved and are never
handed to a user commit. They are the cleaner's room to move live objects.

When a commit's delta does not fit in the unreserved free segments, the
committer runs the cleaner once before returning `OutOfSpace`:

1. Score each non-reserved occupied segment by how many of its bytes belong
   to objects whose chunk-index `refs` are above zero, plus the commit
   records named by either valid superblock. The score is kept in memory
   as segments are freed and is rebuilt by a scan of the chunk index after
   an unclean mount. Index nodes, which are not keys, count as live while
   a parent pointer from a live index root reaches them.
2. Pick the lowest-scoring occupied segment that is not the tail segment.
3. Copy each still-live object in it to the tail. Update the in-memory
   indexes (those updates join the commit that needed the space, or a
   cleaner commit of their own if the user commit has not started
   appending).
4. Clear the source segment's bit.
5. Repeat until the delta fits or every occupied segment is at least half
   live. In that second case the volume is actually full and the user
   commit returns `OutOfSpace` with the published generation unchanged.

The cleaner does not rewrite objects that already live in a segment it is
not evacuating. A one-byte write of an existing file appends that chunk
or a new inline inode, the inode-table path, the chunk-index path, and
one commit record. It does not append a directory node.

### Inode payload

`InodeId.raw` 0 is never issued. Id 1 is the root directory. The id is
stable for the life of the inode, including across content changes. A
deleted id is not reused in this version. Reuse needs a generation stamped
into the id, and nothing in desktop or server use of a single volume
requires wrapping a `u64` counter.

The inode payload is at most 8192 bytes. A longer payload is `Corrupt`
and is not cached. The payload is canonical, so its content id is a pure
function of these fields:

| Field | Meaning |
|---|---|
| kind | `File`, `Dir`, or `Symlink` |
| nlink | Directory entries that name this id |
| size | Logical byte length (`File`), or UTF-8 length of the target (`Symlink`), or 0 (`Dir`) |
| mtime | Caller-supplied counter, the same contract as today's `namespace_write_at` |
| mode | Permission bits stored for `stat`. Not an authority. See Capabilities. |
| parent | For `Dir`, the parent inode id. For the root, 1. For other kinds, 0. |
| body | One of the bodies below |

File body, chosen by size so a small file is one object:

- **Inline.** `size <= 512`. The bytes sit in the inode payload. A server
  tree of small files commits each file as one inode object plus the
  directory nodes that name it. There is no data-chunk entry. The new
  inode and those directory nodes each get a location entry, which is
  how their content ids are read back.
- **Direct.** `size <= 8 * 65536` (512 KiB). Up to eight content ids of
  64 KiB chunks. The last chunk may be short. A desktop document in this
  range commits the dirty chunks and one new inode.
- **Indirect.** Larger than 512 KiB. The inode holds one content id of a
  chunk tree. A chunk-tree node is an object whose payload is 128 content
  ids (4 KiB). The leaf level names data chunks. One leaf addresses
  `128 * 64 KiB` = 8 MiB. Each level above multiplies by 128, so the
  heights are 8 MiB, 1 GiB, 128 GiB, and 16 TiB. Height is the smallest of
  those that covers `size`, and never more than 4. A file past 16 TiB
  returns `OutOfSpace` rather than growing a fifth level. A write of one
  64 KiB range COWs the path from that leaf to the chunk-tree root and
  writes a new inode. It does not write the other leaves.

Directory body:

- **Inline.** The entries fit in 4 KiB. An entry is a u16 name length, the
  name bytes, and an `InodeId`. No padding to 256 bytes. Order is sorted by
  name, compared as raw bytes.
- **Tree.** When the inline body would exceed 4 KiB, the inode holds the
  content id of a directory B-tree. Each `DirNode` is 4 KiB. Internal nodes
  hold sorted separator names and child content ids. Leaves hold the
  entries. A leaf splits at 4 KiB into two leaves and inserts the separator
  into the parent, which may split, up to the root. There is no entry-count
  cap. A directory of a hundred thousand files is a few levels of 4 KiB
  nodes, loaded one node at a time.

Symlink body: the target path, at most `PATH_MAX` (4096) bytes, stored in
the inode. The target is a string the walk resolves. It is not a second
inode id, so a symlink cannot pin an inode the directory tree does not
also name.

### What a single commit writes

Define a user commit as `fsync` of one inode, or the publish of one
transaction (create, rename, link, unlink, or a writeback of one inode).

The write set is:

- Each dirty data chunk of that inode that is not already in the chunk
  index. Unchanged chunks are not read and not written.
- The chunk-tree nodes from each replaced leaf up to the chunk-tree root,
  and only those.
- The new inode object.
- Directory nodes only when an entry is inserted, removed, or renamed.
  That write copies the leaf the name sorts into and the `DirNode`s above
  it, up to that directory's own root, then writes a new inode object for
  that directory. A parent directory is not rewritten. Its entry still
  names the same `InodeId`, and the child's new content id lives in the
  inode table. Cross-directory rename does this for both directories and
  stops. Their common ancestor is not in the write set.
- A data write updates `mtime`, and `size` when the write extends the
  file, on that file's inode. It does not rewrite any directory node.
  The inode-table leaf changes because the inode's content id changed.
- The inode-table nodes from that leaf to the table root.
- The chunk-index nodes for each new or recounted object, from the leaf
  to the index root. A recounted data chunk is one whose `refs` changed.
  A move by the cleaner is one whose `lba` changed.
- The segment-map object, if the set of live segments changed.
- One commit record, and one superblock sector.

A volume with a million untouched files contributes nothing to that write.
The cost tracks the dirty range, the height of the chunk tree, the height
of the one directory whose entries changed, and the height of the two
indexes. It does not track the live byte count, and it does not track how
deep the path sits under the root.

`O_SYNC` close and `fsync` are this commit for the inode. A plain `write`
does not run it. Writeback of dirty cache (below) runs it for the dirty
inodes when the dirty bound is crossed, on a timer the kernel owns (a
small number of seconds, not per keystroke), and on the power-off path
that today calls `persist_flush_pending`.

## Cache

The cache is a fixed table of frames, allocated at mount from the volume's
`Allocator`. Two pools, so a sequential read cannot evict the directories
a concurrent lookup needs:

| Pool | Default | Floor | Holds |
|---|---:|---:|---|
| Data | 32 MiB | 1 MiB | `Chunk` payloads of file data |
| Meta | 4 MiB | 256 KiB | Inodes, directory nodes, index nodes, the segment map |

The kernel may pass smaller or larger bounds at mount. The floors are what
a test and a small machine can count on. The defaults are a desktop and a
small server working set, not a claim about the volume size.

Eviction is second chance, separately in each pool. A frame has a used bit
and a pin count. On a hit, set the bit. To evict, scan from a clock hand.
A frame with a pin count above zero is skipped. A frame with the used bit
set has the bit cleared and is skipped. The first frame with a clear bit
and a zero pin count is evicted. A dirty frame is spilled before its frame
is reused (next section), not written into a published generation by the
evictor itself.

A frame is pinned only for the duration of a copy into or out of a user
buffer, and while a transaction holds it as the node it is about to COW.
An open fd does not pin the file's chunks. The open hold is a refcount on
the inode id in the volume, so the content stays reachable on disk and can
be faulted back in. That is what keeps the cache bounded with many open
files.

Read of a cache miss:

1. Resolve the content id to an LBA in the chunk index. A commit-record
   root and a chunk-index node are the exception: their LBA is already in
   the parent the walk just read.
2. Read `payload_len` bytes at the recorded LBA. Reject a length past the
   kind's maximum before allocating a frame. The maxima are: `Chunk`
   65536, `DirNode` and `ChunkTree` and a chunk-index node 4096, `Inode`
   8192, `Commit` 256. A `SegMap` is accepted only when `payload_len` is
   exactly the bitmap size the superblock's volume size implies, and that
   size fits in the meta pool. Mount returns `OutOfSpace` when the bitmap
   does not fit. A 1 TiB volume's map is 128 KiB, which fits the default
   pool and the 256 KiB floor.
3. Hash the payload. On mismatch, condemn the content id (below) and
   return `Corrupt` for this read. Do not insert the frame.
4. Insert the frame, set the used bit, copy out the requested range.

A hit copies out and does not hash again.

### Dirty data larger than the cache

A write copies into a data frame, creating it from the clean chunk on a
partial overwrite, or zero-filled for a hole. The inode's in-memory size
and mtime change immediately.

When dirty data frames exceed half the data pool, the committer spills the
coldest dirty frames to the log **without** publishing a generation:

- Append the chunk. Record `{content id, lba, len}` on the in-memory inode.
- The frame may be reused. The bytes are past the published `log_tail`.
- A crash drops them, because recovery trusts only the published tail.
- `fsync` publishes an inode that points at those LBAs and moves
  `log_tail` past them.

The memory cost of a spilled file is one record per dirty chunk, not the
bytes. A commit that cannot allocate that record returns `OutOfSpace` and
leaves the published generation unchanged. A 1 GiB write against a 32 MiB
cache is therefore legal. It is a sequence of spills plus one publish. It
is not a 1 GiB allocation, and it is not a rewrite of the rest of the
volume.

Clean unmount and the power-off flush publish every inode that has spilled
or dirty frames, then flip one generation. They do not write clean,
already-published chunks again.

## Namespace behavior

### Path walk

The walk is one function and one stack frame. It keeps an array of 64
inode ids, the component it is on, and a symlink counter. `MAX_DEPTH` is
64. `MAX_SYMLINKS` is 40. `PATH_MAX` stays 4096. `NAME_MAX` stays 255.

```ritz
const MAX_DEPTH: i32 = 64
const MAX_SYMLINKS: i32 = 40

pub fn lookup(vol: @Volume, root: InodeId, path: StrView) -> Result<InodeId, FsError>
```

The array is the only memory of the walk. A directory component loads at
most one leaf node at a time. Nothing recurses.

Rules:

- The walk starts at `root`, the inode the caller's capability names. It
  does not start at a global `/` inside goliath.
- `.` is the current inode. It is not a stored entry.
- `..` is the directory's `parent` field. At the capability root, `..` is
  that same inode. A stored entry named `.` or `..` is a corrupt directory
  node, not a way out.
- A repeated inode id in the 64-deep array is a cycle. The directory node
  that closed the cycle is condemned. The walk returns `Corrupt`.
- Depth 65 returns `PathTooLong` for a caller-supplied path. A chain found
  only by following parent links on disk returns `Corrupt` and condemns the
  node that exceeded the bound.
- A symlink replaces the current component with the target string and
  increments the symlink counter. Past 40, the walk returns `Loop`. The
  target is resolved from the capability root when it is absolute, and from
  the symlink's parent when it is relative. The string is not concatenated
  onto a buffer that can escape the cap. The walk continues with the same
  64-deep array.

Names are raw bytes. Comparison is `memcmp` order. The validator rejects an
empty name, a name longer than 255, a name containing `/` or a zero byte,
and the names `.` and `..`. That is `path_validate_component`, applied to
every entry loaded from disk and to every entry a caller tries to create.
A rejection of an on-disk entry condemns that directory node.

### Directories grow

Create inserts one entry into the leaf that the name sorts into. If the
leaf fits, that leaf and the `DirNode`s above it, inside this directory,
are the COW set. If it does not
fit, the leaf splits in half by entry count, the median name is inserted
into the parent, and the parent splits the same way if it is full. The
inode's directory-root content id changes, and the inode table records the
new inode object. No constant stops a directory at 4096 entries.

Readdir of an open directory fd walks the leaf chain of the content id the
fd held at open, the same snapshot Harland's `getdents` already promises
(`dirent.ritz`: the fd lists the directory as it was at open). The cursor
is the last name returned, not a numeric index, so a later split of a
different generation does not affect this fd. A new open sees the published
tree. POSIX already allows a concurrent readdir to skip or repeat. This
snapshot is the stronger behavior Harland has now, kept on purpose.

### Read your writes

Visibility is a property of the inode in the cache, not of an fd buffer.

`write` on any fd of inode `I` copies the range into `I`'s dirty frames
(or spill records) and updates `I`'s in-memory size. `read` on any fd of
`I`, including the writer, copies from a dirty frame if that range is
dirty, otherwise from a clean frame, otherwise from disk. `sys_fs_read`
stops reading `data_ptr` and the fd's own buffer. `wcommit.ritz`'s
close-time merge goes away. Close does not define when bytes become
visible. Close drops the fd's open count and, for `O_SYNC`, runs the
commit in the previous section.

A hole (a write past the old end, or a seek that leaves a gap) reads as
zeros until a write fills it. The zero range is not stored. A dirty frame
covers only chunks the writer touched. A read of a hole between dirty
chunks returns zeros without allocating a chunk. This replaces today's
merge, which stores the zero gap in the new blob (`wcommit.ritz:33`).

Visibility is not durability. A crash before publish loses dirty and
spilled bytes. Callers that need the bytes after power loss call `fsync`
or open with `O_SYNC`. That matches a desktop editor (autosave can return
when the cache has the bytes; the explicit save calls `fsync`) and a
server (a database `fsync`s the inode it cares about and no other).

### Atomic rename

`rename(from, to)` is one transaction inside one capability. Both paths
are resolved from that cap's root. A rename whose ends are on two volumes
is not a goliath transaction. The kernel copies across the route, the way
a POSIX `EXDEV` rename is a copy, and each volume commits on its own.
Inside one volume the transaction does not write the destination and then
delete the source.

1. Lookup `from` and the parent of `to` under the caller's cap. If either
   lookup fails, return that error. No dirty nodes.
2. If `to` exists and is a non-empty directory, return `NotEmpty`. If `to`
   exists and is a directory and `from` is not a directory, return
   `NotADirectory`. If `from` is a directory and `to` exists and is not a
   directory, return `NotAFile`. Same rules as POSIX for the cases Harland
   already has, plus directories, which today's `rename_entry` rejects
   outright.
3. If `from` and `to` are the same inode id, return `Ok` and publish
   nothing.
4. Build the new directory nodes in the transaction: remove `from`'s
   entry, insert `to`'s entry pointing at the same inode id. If a
   non-directory `to` existed, drop one `nlink` on the victim. The last
   name drops the victim's chunk refs in this same commit. An open fd
   still reads the victim: its memory inode pins those chunk LBAs, and
   the cleaner treats a pin as live. The pin is not durable. A crash
   ends the process, the pin disappears, and the chunks are ordinary
   garbage. The last close of a still-mounted system drops the pin with
   no further directory update.
5. A directory rename updates the moved inode's `parent`. It is refused
   with `InvalidPath` when `to` is inside `from` (the walk from `to` up
   parents hits `from` within `MAX_DEPTH`).
6. Allocating any of those objects may fail. On failure the transaction
   drops its new objects (they were past the published tail, or they are
   abandoned in the cache and never published). The live generation is
   untouched. The caller sees `OutOfSpace` or `Io`. It does not see both
   names.
7. Publish one commit. Both directory trees and the `nlink` change become
   visible together, because they are one inode-table root.

Cross-directory rename COWs each changed directory from the edited leaf to
that directory's own root. The common ancestor is not written, because its
entries still name the same inode ids. Same-directory rename COWs one leaf.

### Links and identity

Hard links are in this version. A general-purpose tree is used by mail
spools, package installers, and build systems that call `link`.

- `link(from, to)` inserts a directory entry at `to` whose inode id is
  `from`'s inode id, and increments `nlink`, in one transaction of the
  same shape as rename. `to`'s parent must be a directory the caller can
  create in. Linking a directory is `PermissionDenied`. The root is not
  linkable.
- `unlink` removes one entry and decrements `nlink`. The last name drops
  the inode's chunk refs in that commit. The memory inode keeps the LBAs
  it already resolved and a pin the cleaner honors, so a later read still
  copies those bytes even though the index refcount is zero. The pin is
  not written into the inode payload. After a crash there is no pin and
  the chunks are collected. The last close on a live system only drops
  the pin.
- `st_ino` is `InodeId.raw`. It does not change when the bytes change.
  `st_nlink` is `nlink`.
- Dedup is not a link. Two inodes that happen to share every chunk still
  have two ids and two `nlink` counts. A write to one COWs the chunk, the
  chunk-tree path, and that inode. The other inode keeps the old content
  ids. Sharing a chunk and sharing a name are different refs in different
  maps.

`stat` on a path and `fstat` on an fd both report this inode. The
synthetic "index plus one" inode that `dirent.ritz` writes into `d_ino`
becomes the real id, so a directory read and a stat agree.

### Symlinks

A symlink is an inode of kind `Symlink` whose body is the target string.
`lstat` reports the link. `stat` and `open` walk it, under `MAX_SYMLINKS`.
Creating a symlink is one inline inode plus one directory insert. There is
no separate target blob. Today an `ENTRY_SYMLINK` entry names a blob that
holds the target (`dir_entry_symlink`, `namespace_symlink`).

### Desktop documents and many small files

Both sit on this layout. Neither gets a second format.

A desktop document of a few megabytes is direct or one-level indirect
chunks. An editor save writes the dirty chunks, one inode, the inode-table
path, and, if the file was created or renamed, that directory's nodes
from the edited leaf to its own root. Other
documents are not in the write set. Autosave without `fsync` returns after
the cache copy. The save the user considers durable is `fsync` of that
inode. Interactive latency is the flush of the delta, which is the size of
the document, not the size of `/var`.

A server tree of many small files uses inline inodes. Creating and
`fsync`ing a 200-byte file writes the inode (a few hundred bytes), the
directory leaf and the `DirNode`s above it in that one directory (a few
kilobytes), the inode-table path for the new file and for that directory,
and the commit record. A directory of a hundred thousand such files is a
B-tree of 4 KiB nodes. Creating one more file rewrites one leaf and the
nodes above it inside that directory. It does not rewrite the directory
from byte zero, and it does not rewrite the directories above it. A
workload that creates a thousand files and `fsync`s each one does a
thousand small commits. A workload that creates a thousand files and
`fsync`s the directory once is specified as one transaction that publishes
all of those inode-table and directory updates in one commit record. The
kernel's plain close matches the second pattern for durability (the timer
or the power-off flush batches them) and the first pattern for `O_SYNC`.

## Safety

### Untrusted disk

Every object is untrusted until its header length, kind, and hash have
been checked. The check happens at the boundary, once, in the function
that turns a sector range into a payload `Span`. Callers above that
function see a `Result` and a typed value. They do not see a pointer into
the disk buffer.

Before a payload is parsed:

- `payload_len` fits in the kind's maximum and fits in the bytes actually
  read. A short read is `Io` if the device failed and `Corrupt` if the
  device returned a short object whose header claimed more.
- The SHA-256 of those bytes equals the header id.
- The kind is one of the known kinds. Anything else condemns the id.
- Interior lengths, name lengths, and child counts are checked against the
  payload length before a slice is formed. A slice is `Span`, formed only
  after the check. No unchecked `get` of a disk-supplied index.
- A directory entry name passes `path_validate_component`.
- A content id named by a parsed object is not followed during parse. The
  parse returns the id. The next load checks that object on its own. A
  bad child does not make the parent unreadable. `readdir` can still
  return the child's name. `open` of the child returns `Corrupt`.

The inode table root and the commit record are the exception. If they do
not verify, that generation does not mount. The other superblock is tried.
If both fail, the volume does not mount. That is a dead superblock, not a
dead file.

### Per-object failure

`image_load` returns one `CorruptBlob` for the whole image
(`image.ritz:191`). The new store does not. A condemned content id is
recorded in a small in-memory set on the volume (bounded by the meta
cache; past that, the oldest condemnation is forgotten and the next read
checks the disk again).

- A read that needs a condemned chunk returns `Corrupt` for that read.
  Other ranges of the same file that name other chunks still succeed.
  Other files are not affected.
- A directory node that fails validation is condemned. Lookups that need
  that node return `Corrupt`. A sibling leaf that verified still lists.
- The mount stays up. Scrub, later, walks the inode table and reports
  condemned ids. Scrub is not required to mount or to serve the files that
  verified. This version has no second copy to repair from. The previous
  generation is the previous superblock, which a repair tool can mount by
  generation number. The running volume does not silently roll back a
  whole generation because one chunk failed.

### Depth

`MAX_DEPTH` is 64, enforced by the array length in `lookup` and by the
parent-chain walk used to reject a rename into a descendant. No kernel
stack grows with the tree, because the walk does not call itself.
64 entries of `InodeId` is 512 bytes in that one frame.

### Capabilities

Harland's rule is the one in the freestanding notes and in the kernel's
capability table: a component can do only what the handles it was given
allow. Mechanism lives in the volume. Policy lives in whoever hands out
handles. Goliath does not consult a uid, and it does not treat mode bits
as permission to act.

```ritz
pub struct Rights
    read: bool
    write: bool
    create: bool
    unlink: bool
    sync: bool

pub struct FsCap
    root: InodeId
    rights: Rights
```

`FsCap` is move-only at the kernel boundary, duplicated only by an
explicit grant, the same rule as every other capability. The volume
functions take the cap apart into `root` and `rights` so the store does
not keep a process table.

- Lookup and every mutation start at `cap.root` and stop at its `..`.
- `read` requires `rights.read`. `write` requires `rights.write`. Create,
  mkdir, and symlink require `rights.create`. Unlink and rmdir require
  `rights.unlink`. `rename` and `link` require `unlink` on the source
  directory's cap and `create` on the destination directory's cap. `fsync`
  requires `rights.sync`. A missing right is `PermissionDenied` and writes
  nothing.
- Init holds a cap whose root is inode 1 and whose rights are all true,
  and it hands children narrower caps. A process with no `FsCap` cannot
  name a path. There is no ambient root.
- The kernel's route from a user path to a volume is policy: `/var` is a
  cap on the durable volume, the initramfs is a cap on the borrowed
  volume with `write`, `create`, `unlink`, and `sync` false. Goliath does
  not special-case the string `/var`.
- `mode` is stored and returned by `stat` so programs that print it keep
  working. It is not consulted by lookup, read, write, or unlink. A mode
  of `0777` does not grant a process a right its cap lacks. A mode of
  `0000` does not deny a process a right its cap has. Discretionary Unix
  permissions can sit in front of this later, in the kernel, as a check
  on the cap the process already holds. They do not belong in the volume.

### Public types

The store's API is `Result` and `Option`. `FsError` has no success
variant. Functions that find nothing return `Err(FsError.NotFound)` or
`None` where absence is not a failure (`readdir` past the last entry).
No function returns a zero `InodeId` or a zero content id to mean an
error. Inode 0 is not a value the allocator returns, and callers do not
test for it.

```ritz
pub enum FsError
    NotFound
    AlreadyExists
    InvalidPath
    PathTooLong
    NotADirectory
    NotAFile
    NotEmpty
    PermissionDenied
    Loop
    Corrupt
    Io
    OutOfSpace
    Busy

pub struct InodeId
    raw: u64

pub enum Kind
    File
    Dir
    Symlink

# Bytes of `ino` at `off`, into `dst`. Ok is the count copied.
# A hole in the range contributes zeros. A condemned chunk is Corrupt.
pub fn read(vol: @Volume, cap: FsCap, ino: InodeId, off: u64, dst: Span<u8>) -> Result<i64, FsError>

# Copy `src` into `ino` at `off`. Visible to a later read of `ino` before
# this call returns. Not durable until sync.
pub fn write(vol: @&Volume, cap: FsCap, ino: InodeId, off: u64, src: Span<u8>) -> Result<i64, FsError>

# Publish a generation that reaches `ino`'s dirty and spilled bytes.
pub fn sync(vol: @&Volume, cap: FsCap, ino: InodeId) -> Result<(), FsError>

pub fn rename(vol: @&Volume, cap: FsCap, from: StrView, to: StrView) -> Result<(), FsError>

pub fn link(vol: @&Volume, cap: FsCap, from: StrView, to: StrView) -> Result<(), FsError>

pub fn unlink(vol: @&Volume, cap: FsCap, path: StrView) -> Result<(), FsError>
```

Path arguments are `StrView`. Byte arguments are `Span<u8>`. The volume is
`@Volume` for a read and `@&Volume` for a mutation. Content ids and inode
payloads are parsed inside the volume. Callers do not pass `*u8` and a
length. The syscall layer in the kernel still translates `FsError` into
the errno it already returns. That translation is the edge. The store does
not grow a new `ErrorCode.Ok`.

`read`, `write`, and `sync` take an `InodeId` the kernel got from
`lookup` under that same cap, or from an fd created that way. The fd
table is what stops a process from naming an arbitrary id. The volume
does not walk the path again on each read, which is what lets an
unlinked-but-open file keep its bytes. A cap with `read` set is not a
right to every inode in the volume.

`Corrupt` does not carry the content id in the enum the syscall sees. The
volume logs the condemned id on the kernel log. Putting a 32-byte id in
every error forces every match arm to bind it, and the caller cannot do
anything with it except report it. The in-memory condemn set is the record.

## Concurrency

The filesystem assumes one committer per volume. It does not treat today's
scheduler as a server scheduler.

What the kernel is, in the code this design binds to:

- Not preemptible. On a CPU, a syscall runs until it returns or parks.
  Nothing else on that CPU enters the volume in between.
- User processes may be homed on an application processor. That has
  landed (`SMP_USER.md`, #4879, #4880, and #4881). `sched_forward`
  (`proc/sched.ritz:326`) carries a process to the BSP and
  `sched_return_home` carries it back. User code runs on the home CPU.
- Most filesystem syscalls are not in `syscall_mark_locals`
  (`syscall/runtime/entry.ritz:302`). `syscall_handler` (`:343`) forwards
  every syscall that `call_runs_local` (`syscall/callsite.ritz:15`) does
  not keep. It keeps `read` and `fstat` of an open file, a `write` that
  fits the fd's buffer, and `stat`, `lstat` and `readlink`, which forward
  themselves when the publication gate (`fs/publish.ritz`) is closed.
  Those copy from the fd's open-time blob and buffer, or walk a
  published tree, and none of them enters the save gate. An open, close,
  `fsync`, or a write that must allocate from an AP-homed process runs
  on the BSP, on the caller's own kernel stack, and only then returns
  home. The comment at `persist.ritz:83` that says only the BSP runs
  processes is behind this. The part that still holds is why
  `SaveGate.held` (`persist.ritz:93`) is a plain bool: the only CPU that
  enters the save gate is the BSP, so the check and the park do not race
  another filesystem syscall.
- At most `MAX_PROCS` (128) processes. An AP can run user code and a
  local syscall, a filesystem read among them, at the same time as a
  filesystem syscall on the BSP. It cannot run a second call that enters
  the save gate. That call is forwarded too, and the BSP is still inside
  the first one.

What the volume does with that:

- Reads of the cache do not take the committer. They copy from frames. A
  frame's pin count is raised for the copy. Today's local read copies
  only its fd's open-time blob and buffer. A read of shared cache frames
  is forwarded until the frame table has a lock, so it runs on the BSP,
  and its home CPU does not matter. It does not run while the committer is on
  the CPU inside a syscall that has not parked. `SaveGate.park` sleeps
  the caller that found the gate held (`persist.ritz:19`, `gate_enter`
  at `:98`). It does not yield the holder. The holder yields only when
  the storage driver parks it. AHCI does: a command issued with
  interrupts on waits in `irq_wait_vector`, which parks the process when
  it can (`drivers/ahci/ahci.ritz:16`). NVMe does, on the BSP: the wait
  parks the process with `proc_block` of `BLOCK_IRQ` and `sched_block`
  (`drivers/nvme/nvme.ritz:32`). virtio-blk does too: a request issued
  with interrupts on parks its process on the device's vector, or yields
  the CPU between polls without one, and a second caller waits for
  `blk_lock`, because the device's DMA window belongs to one request
  (`drivers/virtio/blk.ritz:15`). A cache-hit read during a flush runs
  only in the window the driver's park opens: the driver has parked the
  holder, the BSP picks another process, that read copies frames,
  including dirty ones, and it does not start a second commit.
  The handler is already on the BSP before it touches a frame.
- The committer is the only caller that appends to the log, flips the
  superblock, or installs a new published root. The critical section that
  installs dirty frames into an inode is the syscall that performs the
  write. The long part, flushing the delta, holds the committer. The
  driver's park is what lets a cache-hit read run during that flush. A
  read that misses
  and needs the device takes the device behind the same committer, so a
  read miss during a flush waits. That is acceptable at 128 processes. It
  is not a claim of parallel I/O.
- A server workload on this kernel is 128 processes, some of them homed on
  application processors, one committer, and cache hits that do not wait
  for a full-volume image. A database that `fsync`s one file waits for
  that file's delta. The other 127 processes are not serialized behind a
  rewrite of every live blob. Their filesystem calls that enter the save
  gate are serialized on the BSP, and misses and commits share one
  device. That is the honest ceiling while those calls are forwarded.
- What has to exist before a filesystem syscall that commits or touches
  the cache runs on an application processor: take those syscalls off
  the forward path, and put a real
  lock around the published-root install, the frame table, and the save
  gate. `SaveGate.held` as a plain bool does not survive that. Putting an
  atomic on the bool and leaving the rest of the volume unsynchronized
  does not either. The on-disk generation protocol does not change.
  Until an AP executes such a syscall, the volume's rule is one
  committer and the implementation keeps the gate.

Desktop use does not need a commit on a second CPU. It needs
a document save that writes the document. The committer rule gives it
that on the kernel Harland has.

## Migration

Version 2 is a different layout. The runtime does not dual-write a v1
image and a v2 log.

A volume whose sector 0 is `GOLIATHB` is imported once: load it with the
existing `block_store_load` into a memory store, then write each file into
a fresh v2 volume with the new commit path, and flip the v2 superblock
only after that import commits. A failure leaves the v1 headers as the
ones a v1 reader would use, because the importer writes the v2 log only
after copying the v1 image aside, or writes v2 onto a new device. In-place
conversion is a later tool. The first implementation imports by writing a
new volume image in a host test and, on the kernel, refuses a v1 disk
until that tool has been run, the same way `storage_claim.ritz` already
refuses a foreign disk. A blank disk (the claim's zero header area) is
formatted v2 directly.

Borrowed initramfs objects never enter the v2 log. They remain
`Loc.Borrowed` on the runtime volume.

## Key decisions

1. **The hash names a chunk, not a file.** Stable `InodeId` is what
   `stat`, hard links, and "write this name, the other name stays" need.
   Content addressing stays for dedup and for detecting a bad sector.
   Using the hash as the only identity is why today's store cannot tell a
   link from a coincidence and why the zero hash is an error sentinel.

2. **A generation is a commit record, not an image.** Fork / save / adopt
   stays. The published object is a few roots and a log tail. That is the
   difference between a durable `fsync` and a rewrite of `/var`.

3. **The log is the allocator.** Appending at a tail, with a segment
   cleaner and a two-segment reserve, removes the "free hole the size of
   the tree" failure in `block_store_save`. A bitmap of segments is enough
   free-space metadata. An extent allocator inside a live segment is not
   worth a second allocation theory.

4. **Inline small files, direct chunks, then a tree.** One layout covers a
   document and a tree of tiny files. A special database mode, or a
   special desktop mode, would be a second filesystem.

5. **The cache is the visibility domain.** Read-your-writes is "the inode
   has dirty frames," not "close merged a private buffer." Durability is a
   separate publish. Eviction spills to the unpublished tail instead of
   pinning a file into RAM.

6. **One bad object condemns that object.** Mount depends on the superblock
   and the commit record. Everything else fails the call that needed it.

7. **The walk is iterative and capped at 64.** A stack that grows with the
   tree has no bound but the tree's depth, and the 64 KiB syscall stack and
   the 512 KiB boot stack (`boot.s:14`) are fixed. An explicit array is.

8. **Capabilities are the authority. Mode bits are metadata.** The volume
   does not invent a uid model Harland does not have. A cap names a root
   inode and a set of rights, and `..` cannot leave it.

9. **Hard links are in. Directory links are not.** Files need `link`.
   Directory hard links make the parent chain and the cycle check a
   research problem. Symlinks cover the directory case a desktop actually
   uses.

10. **One committer per volume while committing syscalls run on the BSP.**
    Processes may already be homed on an application processor. Their
    filesystem calls that can enter the save gate are forwarded, which is
    why `SaveGate.held` is still a bool. A real lock is required before
    such a syscall runs on an application processor. An atomic on the bool
    is not that lock.

## Later work

Not required for the layout above, and not designed here:

- `mmap`. The data frames are the pages a mapping would install. The cache
  bound and the pin rule need a second pass before a mapping can pin an
  unbounded range.
- Encryption and compression. Encryption changes dedup: equal plaintext
  must not share a chunk across keys. Compression changes the chunk
  length field, which is already in the index.
- Quotas. `InodeId` allocation and a byte counter per cap root are the
  place to put them. They are policy on top of the committer.
- A distributed or network blob store.
- POSIX certification, discretionary `uid` / `gid` checks, xattrs, and a
  repair binary that mounts the previous generation read-only and copies
  out files whose current generation is condemned.
- In-place v1 to v2 conversion on a live Harland disk.

## PR plan

Each step keeps the host RAM-disk tests as the gate. The kernel binding
changes only in the last two, after the volume stands on its own.

1. **Types and codecs.** `FsError`, `InodeId`, `Rights`, `FsCap`, the
   superblock, the object header, and the commit record. Encode and decode
   tests, including a torn checksum and a short payload. No device yet.
   Depends on nothing.

2. **Log and segment map.** Append an object, flush, write a commit, flip
   a superblock, recover the previous generation after a crash injected
   between each step. RAM `BlockDevice`, the one `block_store.ritz` tests
   already use. Depends on 1.

3. **Chunk index and inode table.** COW B-trees, refcounts, dedup lookup.
   A test writes the same 64 KiB twice and checks one physical copy and
   `refs == 2`. Depends on 2.

4. **Inode bodies.** Inline, direct, and one-level indirect. Read and
   write a hole. A file larger than the data cache spills and still reads
   back inside the same mount, and is gone after a crash injected before
   publish. Depends on 3.

5. **Cache bounds.** Pin, second chance, separate pools. A test that reads
   more than the data pool does not grow the allocator past the bound and
   does not evict a meta frame that was used more recently than the data.
   Depends on 4.

6. **Directories.** Inline, then split, then a two-level tree. More than
   4096 entries. Lookup, create, readdir snapshot. Depends on 4 and 5.

7. **Iterative walk.** `MAX_DEPTH`, `..` at the cap root, symlink loop
   cap, corrupt `.` entry condemned, sibling leaf still readable. Depends
   on 6.

8. **Transactions.** `rename`, `link`, `unlink`, including the failure
   path that allocates until the device returns an error and asserts the
   old names still resolve and the new name does not. Depends on 7.

9. **Publish.** `sync` write set: a volume with an untouched second file
   does not include that file's bytes in the flushed range. Record the
   LBAs written. Depends on 8.

10. **Per-object condemn.** Flip one chunk's byte on the RAM disk under a
    published generation. Mount still succeeds. Read of that range returns
    `Corrupt`. Read of another file returns its bytes. Depends on 9.

11. **Kernel binding.** `kfs` routes to a runtime volume and a durable
    volume. `sys_fs_read` / `sys_fs_write` use `read` / `write` on the
    inode. Close no longer merges a private buffer. `O_SYNC` calls `sync`.
    The save gate remains the committer. Depends on 9. The condemn test
    stays on the RAM disk. This PR does not need 10 to be correct, but it
    should land after 10 so the kernel imports the finished error.

12. **v1 import tool.** Host-side conversion from a `GOLIATHB` image to a
    v2 volume, checked by reading the v2 volume back. `storage_claim`
    keeps refusing a v1 disk on the kernel until this has been run out of
    band. Depends on 9.

## Sources

Current behavior, cited above:

- `projects/goliath/src/namespace.ritz`
- `projects/goliath/src/blob_store.ritz`
- `projects/goliath/src/block_store.ritz`
- `projects/goliath/src/image.ritz`
- `projects/goliath/src/dir_entry.ritz`
- `projects/goliath/src/file_store.ritz`
- `projects/harland/kernel/src/fs/kfs.ritz`
- `projects/harland/kernel/src/fs/persist.ritz`
- `projects/harland/kernel/src/fs/syscall.ritz`
- `projects/harland/kernel/src/fs/wcommit.ritz`
- `projects/harland/kernel/src/fs/storage_claim.ritz`
- `projects/harland/kernel/src/fs/dirent.ritz`
- `projects/harland/kernel/boot.s`
- `projects/harland/kernel/syscall_entry.s`
- `projects/harland/kernel/src/proc/table.ritz`
- `projects/harland/kernel/src/proc/sched.ritz`
- `projects/harland/kernel/src/syscall/runtime/entry.ritz`
- `projects/harland/kernel/src/drivers/virtio/blk.ritz`
- `projects/harland/kernel/src/drivers/ahci/ahci.ritz`
- `projects/harland/kernel/src/drivers/nvme/nvme.ritz`
- `projects/harland/docs/SMP_USER.md`

Not used as a description of what the kernel does now:

- `projects/goliath/docs/DESIGN.md`
- `projects/harland/docs/GOLIATH_INTEGRATION.md`
- `projects/harland/docs/design/NAMESPACE_AND_STORAGE.md`
