# Goliath 2: a copy-on-write Merkle filesystem

**Status:** accepted design. Its fourteen decisions were answered on
2026-12-03 (section 15); the byte layout is fixed in
[`GOLIATH2_FORMAT.md`](GOLIATH2_FORMAT.md), and only that format layer is
built. It does not depend on any other document in this directory. The roadmap currently parks feature work on Goliath
(`projects/ritz/docs/ROADMAP.md:127-132`); this document does not change
that, it says what to build when that changes.

**Scope:** the on-disk format, the algorithms, what applications are
promised, how it binds to Harland, how it is shaped in Ritz, and how it is
proven. Section 15 records the accepted answer to each decision the
design rests on, with its reason.

**Evidence:** statements about today's Goliath, Harland and the libraries
cite code. Numbers marked *measured* come from a hosted debug build of the
current tree on a RAM disk. Everything about Goliath 2 is a design target,
not a measurement. An independent adversarial review was run against the
first draft and its findings are folded in; section 12 lists what is still
open.

## 1. The design in one page

Goliath 2 is a copy-on-write B-tree filesystem in which every pointer
carries the hash of the block it points at. The whole volume hangs off one
root hash, and a commit is the atomic replacement of that root.

1. **The hash names a block; the address locates it.** A pointer is a
   hashed part (hash, lengths, codec) and an unhashed part (address, birth
   times). A read goes straight to the address and verifies. No hash-to-
   location index sits on the read or write path.
2. **One tree engine.** All metadata lives in one kind of copy-on-write
   B+tree. A dataset is one tree keyed by (object, kind, offset), so a
   file's inode, names, attributes and data pointers are neighbours.
3. **One commit mechanism.** Changes gather in a transaction group. A group
   commits by writing its new blocks, flushing, then writing one uberblock
   into a ring and flushing. This is today's two-slot flip
   (`block_store.ritz`), generalised from a whole image to a delta.
4. **An intent log makes `fsync` cheap.** A sync appends a short record of
   the operation to its dataset's log and flushes that. The tree catches up
   at the next group commit. Mount replays the log.
5. **Files are inodes with fixed-size records.** Up to 3 KiB lives in the
   inode. Larger files are records of 4 KiB to 1 MiB (128 KiB by default),
   each hashed, optionally compressed and encrypted.
6. **Free space is derived state, named by the tree.** Per-chunk bitmaps
   are a cache of what the trees reach. The tree records which version of
   each bitmap page it expects; anything else is rebuilt.
7. **Snapshots, clones and reflinks** come from birth times, deadlists and a
   small reference-count tree. A snapshot is one root pointer.
8. **Damage is local and healed where possible.** Metadata is stored twice
   by default. A bad block costs at most one record of one file. Scrub
   finds and repairs rot in the background.
9. **Authority is a capability.** A holder acts through a directory handle
   with rights. The volume has no ambient root and consults no user id.
10. **A pure core with I/O at the edge.** One library runs in host tests, in
    the kernel and in a filesystem service. Its only doors to the world are
    small traits, so a test can fail the disk at every write.

What it keeps from Goliath 1, and what it changes:

| Goliath 1 | Goliath 2 |
|---|---|
| Hash is the address; a store-wide table finds every blob | Hash is the name; the pointer holds the address |
| Whole store in RAM | Bounded caches; the volume lives on disk |
| A save writes every live byte | A commit writes what changed, plus a path to the root |
| Directory blobs hold child hashes; a write rewrites every ancestor | Inodes; a directory entry holds an inode number |
| One blob per file, at most 1 GiB | Records; files up to 2^63 bytes |
| Two slots, one generation back | A ring of 32, the last three states always intact |
| One corrupt bit refuses the whole image | One corrupt block fails one record, or is repaired |
| Flush before the header; hash checked on load | Kept, per block, on every read |
| One code path for host and kernel, RAM-disk tests | Kept, and extended to a simulated device with a write cache |

## 2. What it has to be good at

The workloads are the ones already in this tree, plus the ones the roadmap
names (`projects/ritz/docs/ROADMAP.md:134-139`: develop Ritz and Harland on
Harland, and LLM inference).

| Workload | Where it is today | What it needs | Answer here |
|---|---|---|---|
| Editor save | `buddhafinger/src/platform/save_contract.ritz` | Old or new, never a prefix; durable when it returns | Atomic replace (7.2), intent log (6.2) |
| Many small files | `deckard` loose objects, `z8` test corpus, ritz1 caches, source trees | Cheap create, stat and scan; no per-file block | Inline files, one keyed tree (5.7) |
| Database | `mausoleum/lib/wal.ritz` (append), `buffer_pool.ritz` (4 KiB pages). It never fsyncs today (`storage.ritz:193`) | Fast data sync, positional I/O, no torn pages | Intent log, small records, atomic multi-range write (7.2) |
| Build and package stores | `rz cache` (content-keyed, 4 GiB LRU), `rz lib install` (per-file sha256) | Identity by content, cheap copies, immutability | Content ids, sealed objects, reflink (6.9, 6.15) |
| Static serving | `valet/lib/static.ritz` (`sendfile`) | Cached reads, readahead | Page cache (6.13) |
| Large files | `deckard` packs (`map_read`), model weights | Sequential throughput, mapping | Large records, readahead, mmap in stage 5 |
| System image | initramfs TAR, about 31 MiB | Verified, read-only, replaceable as a unit | Sealed image, boot environments (8.5) |

Design targets:

- The cost of an operation follows the size of the change, never the size
  of the volume. Today a 64-byte file added to a 16,000-file store costs
  13,310 device writes (*measured*).
- `fsync` is one log write and one flush, shared by every caller waiting at
  that moment.
- Mount time is bounded by the last group and the intent logs, not by the
  volume. Today every blob is re-hashed at every boot.
- Memory is bounded by configuration. Today the store must fit in a 256 MiB
  kernel heap (`mm/heap.ritz:29`).
- No disk content can trap, hang or read out of bounds. Today a forged
  header aborts the loader at `block_store.ritz:89` (*measured*).
- Stack use per operation is a constant. Today `rewrite` uses 2,336 bytes
  per directory level in the kernel build, against a 64 KiB syscall stack.
- An idle volume writes nothing.

Limits:

| | Limit |
|---|---|
| Pool logical space | 2^63 blocks of 4 KiB |
| File size | 2^63 bytes |
| Inodes per dataset | 2^64, never reused |
| Entries per directory | Unbounded |
| Name | 255 bytes |
| Directory depth | Unbounded in the volume (the walk is a loop) |
| Tree height | 8, a format constant |
| Datasets and snapshots | 2^64 |

## 3. Principles

Each later choice is argued from one of these.

- **P1. The hash names, the address locates.** Integrity must not cost an
  index lookup, and identity must not depend on where a block sits.
- **P2. The tree is the truth.** Anything that can be recomputed from the
  trees (free space, usage counters, caches, indexes) is derived state:
  named or checked by the trees, and rebuilt when in doubt.
- **P3. One way to commit.** Every durable change reaches the disk through
  the same protocol, so there is one crash argument to get right and test.
- **P4. Cost follows the change.** Any step whose cost grows with the
  volume is a bug in the design, with three named exceptions that run in
  the background: scrub, bitmap rebuild and salvage.
- **P5. Failure is local.** A bad block may fail the record or node that
  needed it. It may not fail a mount, a sibling or another file.
- **P6. The disk is hostile input.** Every byte read from a device is
  validated once, at one boundary, before anything interprets it.
- **P7. Mechanism here, policy elsewhere.** The volume enforces what a
  capability allows. Who gets which capability is decided outside it.

What integrity means here, stated once: the hash tree detects any
corruption, and any tampering **relative to a trusted root**. An attacker
who can rewrite the whole device can build a consistent pool of their own.
A root is trusted when it is signed (8.5), authenticated by a dataset key
(6.16), or known from elsewhere.

## 4. Structure

```text
  applications
      |  ritzlib.fs: open, read_at, write_at, sync, replace, clone ...
  ----+--------------------------------------------------------------
  binding     stage A: kernel syscalls      stage B: service + rings
  ----+--------------------------------------------------------------
  namespace   capabilities, path walk, names, directories, links
  objects     inodes, records, attributes, sealed objects, content ids
  datasets    snapshots, clones, quotas, properties, change feed
  transactions  transaction groups, intent logs, reservations
  tree        one CoW B+tree engine, node cache
  blocks      pointers (Ref + Place), hash, codec, AEAD, allocator
  pool        chunks, profiles (single, dup, mirror), devices, labels
  ----+--------------------------------------------------------------
  traits      BlockDevice, Clock, Entropy     (the only way out)
```

Everything above the traits is one freestanding library. The binding is the
only part that knows whether it runs in the kernel, in a service or in a
test.

## 5. On-disk format

### 5.1 Conventions

- Integers are little-endian, except tree keys, which are big-endian so
  that byte order is key order.
- The block is 4 KiB. Every address and length in the format is in blocks
  unless it says bytes. Devices with 512-byte or 4 KiB sectors both work.
- Every structure has one decoder, which takes bytes and returns a typed
  value or a `FormatError`. No structure is read by casting a pointer.
  (`dir_entry.ritz:194` does that today.)
- Reserved fields are zero when written. A non-zero reserved field is an
  unknown feature and is refused, not ignored.
- Every length, count, offset and level taken from disk is compared with
  its container and with a named maximum before it is used. Arithmetic on
  them is checked (`ritzlib.int_ops`).
- A hash covers exactly the stored bytes its length field names. Padding
  to a block boundary is zero and is not hashed.

### 5.2 Labels and the uberblock

Each device carries four labels of 256 KiB: two after a 64 KiB gap at the
front, two at the end. A label holds a pool label block and a ring of 32
uberblocks of 4 KiB each.

The pool label block is written at format time and on device changes:
magic `GOLIATH2`, format version, feature masks (5.10), pool id (128 random
bits), device id, device size, chunk size, hash of the block.

The uberblock is the root of one committed state:

| Field | Meaning |
|---|---|
| magic, pool id | Identify the block as this pool's |
| txg | The transaction group this state is the result of |
| lineage | Random id, renewed whenever history is deliberately forked: a rollback to an older uberblock, or a forced mount without all devices |
| configuration generation | Counts changes to the device set |
| device set | The ids of the devices that took part in this commit |
| root | The pointer (5.4) to the root tree |
| bootstrap map | Device positions of the few chunks that hold the chunk tree |
| time, writer version | Informational |
| hash | Over the whole block |
| signature | Optional Ed25519 over the hash, for signed pools (8.5) |

Group N is written to slot N mod 32 of every label on every device in the
set.

**Choosing a state at mount:**

1. Read every label of every device. Take the valid uberblock with the
   highest txg.
2. A device whose newest uberblock has an older configuration generation,
   or that is missing from the newest device set, is **stale**. It is
   resilvered (6.12), never used as the source of truth, and never mounted
   on its own without an explicit override, which renews the lineage.
3. Two uberblocks with the same txg and different roots, or different
   lineages, are a diverged pool. Mount refuses and reports both.
4. Verify every tree node written in that last group (a walk pruned by
   birth, 6.14). This catches a lost write below the root, not only a bad
   root.
5. If the uberblock is valid but that check fails and no second copy
   repairs it, the pool mounts the previous state **read-only** and says
   so. Returning to read-write from the older state is an explicit
   rollback: it continues at the highest txg seen plus one, renews the
   lineage and overwrites the abandoned slots, so the abandoned state can
   never win a later mount.

A torn or half-written uberblock simply fails its hash and is ignored;
that is the ordinary crash case and involves no rollback.

### 5.3 Chunks: addresses, profiles, free space

Pointers hold *logical* addresses. The pool's logical space is cut into
chunks of a power-of-two size fixed at format time (256 MiB by default,
16 MiB on small devices). A small **chunk tree** maps each chunk to where
it really is:

| Chunk item | Meaning |
|---|---|
| use | `Meta`, `Data`, `Log` or `System` (the chunk tree itself) |
| profile | `Single`, `Dup` (two copies on one device) or `Mirror(n)` |
| stripes | One (device, physical block) per copy |
| bitmap pages | For each page of the chunk's bitmap: the txg that wrote it and its hash |
| free blocks, largest free run | The allocator's summary |
| shared | Whether any block in it has extra references (6.9) |
| state | `Active`, `Moving` or `Empty` |

This one level of indirection buys three things without touching a single
pointer:

- Redundancy is a property of the chunk. A pointer holds one address; the
  profile says how many copies exist.
- Moving a chunk to another device (replace, remove, rebalance) is: add a
  stripe, copy, drop the old stripe.
- Changing a profile from `Single` to `Mirror` is: add a stripe and fill
  it.

The table is small enough to hold in memory (a 4 TiB pool has 16,384
chunks).

**Use is a preference, not a wall.** `Meta` chunks are `Dup` by default and
allocate in node-sized units, so a node always finds room in one. When no
`Meta` space can be found or carved, a node may be written into a `Data`
chunk and is flagged for migration back. Space never runs out for one use
while it is free for another (6.11).

**Free space.** The first blocks of each chunk hold its free-space bitmap,
twice: slot A and slot B. A commit writes a changed page into the slot the
current chunk item does not name, then records that page's txg and hash in
the new chunk item. A loader accepts a page only if a slot matches the
chunk item **exactly**. Otherwise it rebuilds that chunk's bitmap from the
trees (P2).

So the bitmap is authenticated by the root hash like everything else, a
stale or rotted slot can never be mistaken for the current one, and a page
left behind by a commit that crashed is ignored. Bitmaps cost a few blocks
per chunk (about 0.01% of the device) and never need blocks allocated for
them, which removes the usual recursion of a copy-on-write allocator
allocating space to record its own allocations.

### 5.4 Pointers: Ref and Place

Every pointer in the format, to a tree node or to a data record, has two
parts.

**Ref**, 56 bytes, hashed as part of whatever holds it:

| Field | Width | Meaning |
|---|---:|---|
| hash | 32 | Hash of the stored bytes |
| stored length | 4 | Bytes on the device |
| logical length | 4 | Bytes after decryption and decompression |
| codec | 1 | `Raw`, `Lz4`, later others |
| hash algorithm | 1 | 1 = BLAKE2b-256, 2 = BLAKE3-256 (a new pool's) |
| flags | 2 | Encrypted, sealed |
| key index, counter | 4 + 8 | Zero unless encrypted (6.16) |

**Place**, 24 bytes, not hashed:

| Field | Width | Meaning |
|---|---:|---|
| address | 8 | Logical block. The top bit marks a gang (6.4) |
| born | 8 | The txg in which this tree gained this reference |
| written | 8 | The txg in which the block reached the device |

`born` and `written` are equal for an ordinary write. They differ when a
reference is created to a block that already exists: a reflink, a dedup
hit, a relocated block. Snapshots, deadlists and replication decide by
`born`. Resilver and scrub prune by `written`.

The Ref says what the block must be. The Place says where to look and
when. A wrong Place can make a read fail verification. It cannot make a
read return wrong bytes, because nothing is believed until its hash
matches the Ref.

Leaving the Place out of the hash has consequences that matter:

- A dataset's root hash depends on its content and its tree shape, not on
  where the blocks sit or how fragmented the pool is. A replica on another
  pool has the same root hash, so one signed hash authenticates a copy
  fetched from an untrusted mirror (6.14).
- A block can be relocated without changing any hash. The parent is
  rewritten by ordinary copy-on-write with the new address and the same
  `born`; nothing is patched in place. A snapshot's tree can be re-placed
  the same way and keeps its identity.
- If Places are lost, the blocks are not: a scan that hashes blocks can
  find them again by name (6.12).

A Place is integrity-checked, not authenticated: the node that holds it
carries a check over its Places (5.5) and, by default, a second copy. A
free trusts the address in a Place on that basis.

The hash is taken over the stored bytes (after compression and
encryption). So a block is authenticated before anything decodes it, and
scrub, repair and replication need no user key. Pool metadata is under the
machine key, so they need that one (6.16).

### 5.5 Tree nodes

A node is 16 KiB:

```text
  | header 32 B | body, LZ4-compressed items | pad | Places | trailer 32 B |
  |<------- covered by the parent's Ref ------>|     |<-- not hashed ------->|
```

- **Header:** magic, tree kind, level (0 for a leaf), item count, raw and
  stored body lengths, codec.
- **Body:** sorted items. An internal node's item is (key, Ref). A leaf's
  item is (key, value); values that point at data hold a Ref.
- **Places:** one Place per Ref in the body, in order.
- **Trailer:** the node's own address and a 128-bit hash over Places and
  trailer.

Body and Places are written in one device write, so a Place is always the
one written with its body; the trailer hash catches rot, and the parent's
Ref catches a stale or misdirected node.

The decoder refuses a node unless: the level is below 8; the count fits;
every item lies inside the body; no item exceeds a quarter of the node;
keys are strictly increasing; and the number of Places equals the number
of Refs. The reader refuses a child whose level is not exactly one below
its parent's, or whose first key is below the parent's separator. Together
with the hash these make a cycle or an unbounded descent impossible to
construct.

### 5.6 The trees

| Tree | Key | Value |
|---|---|---|
| Root tree | fixed ids | Pointers to the other trees; pool properties and feature flags |
| | dataset id | Dataset record: kind, root pointer, origin snapshot, creation txg, properties, usage, high-water marks, intent-log head |
| | (parent dataset, name hash) | Dataset id (the dataset namespace) |
| | (snapshot, birth bucket) | Deadlist segments (6.8) |
| | (txg, sequence) | Deferred frees (6.4) |
| | (dataset, inode, offset) | Damage records (6.12) |
| | key family id | Key table: key index to (generation, salt) (6.16) |
| | (dataset, member key id) | Member slot: the master key sealed to a member (6.16) |
| | scrub and move cursors | Progress of background work |
| Chunk tree | chunk id; (device, block) | Chunk items; device space |
| Dataset tree | (object, kind, offset) | Everything in one dataset (5.7) |
| Refcount tree | address | Extra references to a shared record (6.9) |
| Object index | content id | (dataset, inode) of a sealed object; a hint (6.15) |

### 5.7 Dataset tree keys

The key is (object: u64, kind: u8, offset: u64), 17 bytes.

| Kind | Key | Value |
|---|---|---|
| Inode | (ino, Inode, 0) | Type, mode, uid, gid, link count, size, bytes used, record size, flags, four timestamps, change stamp, parent (directories), inline bytes |
| Parent | (ino, Parent, hash of parent and name) | (parent ino, name): one item per link |
| Xattr | (ino, Xattr, name hash) | (name, value); a large value is a pointer |
| Dirent | (dir ino, Dirent, name hash) | (name, child ino, child type) |
| Extent | (ino, Extent, record index) | The pointer to that record. A missing key is a hole |
| Orphan | (0, Orphan, ino) | Unlinked while open, or being reaped (6.10) |
| Intent | (0, Intent, ino) | A truncate or clone in progress (6.10) |
| Usage | (0, Usage, id) | Per-project or per-user usage, when enabled |

Notes:

- The root directory is inode 1. Inode numbers come from a counter in the
  dataset record and are never reused. They are handed out in runs per
  directory, so a directory's children sit in few leaves.
- The name hash is SipHash-2-4 (`ritzlib.siphash`) keyed per dataset, so
  chosen names cannot force collisions. Items that share a hash take the
  next free offsets; the item says so. The hash is also the `readdir`
  cursor, which stays valid across concurrent changes.
- Timestamps are signed 64-bit nanoseconds: modified, changed, born,
  accessed.
- The **change stamp** is drawn from a dataset-wide counter on every
  change. It never repeats for the life of the dataset. Rollback restores
  content but keeps the counter's and the inode counter's high-water
  marks, so a stamp or an inode number seen before a rollback is never
  issued again.
- `Parent` items give the path of any inode, for damage reports and for
  hard links.

### 5.8 File data

- **Inline:** up to 3,072 bytes live in the inode item. Small source files,
  git objects and cache entries cost no data block and no pointer.
- **Records:** a larger file has a record size R, a power of two from
  4 KiB to 1 MiB, fixed when it first outgrows inline. Record i covers
  bytes [i·R, (i+1)·R). A record's logical length may be less than R; the
  rest of its range reads as zeros. A record longer than R is corrupt.
- **Holes:** a missing Extent key reads as zeros. A record that is all
  zeros is not stored.

R comes from a dataset property (128 KiB by default) or from the opener
(`RecordHint`). A database opens its files with R equal to its page size.

Why fixed records and not variable extents: the key is a record index, so
there are no overlapping extents and no partial references pinning dead
space. Reflink and dedup line up naturally. The cost is stated in section
12.

### 5.9 Intent logs

Each dataset has its own intent log: a chain of blocks allocated from
`Log` chunks. The dataset record holds the chain's head. A log block is a
header and a list of records:

| Header field | Meaning |
|---|---|
| magic, pool id, dataset id | Identify the block |
| sequence | One more than the previous block's |
| txg | The transaction group these records belong to |
| batch | The flush this block was part of (6.2) |
| previous hash | Hash of the previous block |
| next | Address reserved for the next block |
| payload length, hash | Over this block |

Records are complete descriptions of an operation's result:

- create, mkdir, symlink, link, unlink, rename, set attributes, set xattr;
- `WriteInline` (inode, offset, bytes);
- `WriteRecord` and `ShareRecord` (inode, record index, pointer to a
  record that is already on the device);
- `Truncate` (inode, new size);
- `GroupClosed` (txg), written when every record of that group is in the
  log.

A create record carries the inode number, timestamps and change stamp it
used, so replay reproduces the same state exactly. An encrypted dataset's
records are encrypted under its key (6.16); only the header is plain.

The chain of sequence numbers and previous hashes means a stale block can
never be mistaken for the next one. A log block is freed three groups
after the group it belongs to commits, the same window as any other free.

### 5.10 Versioning

Three feature masks in the pool label: **compatible** (an older reader may
ignore it), **read-only compatible** (an older reader may mount read-only)
and **incompatible** (an older reader must refuse). Compression codecs,
hash algorithms, encryption, new profiles and the persistent dedup index
are each a flag. An unknown codec or hash id in a Ref fails that block, not
the pool.

The format is specified once, for the end state. The stages in section 14
turn features on; they do not change the layout.

## 6. Algorithms

### 6.1 Transaction groups and commit

Every operation is applied in memory to the *open* group. A group closes
after 5 seconds if anything is dirty, when dirty data passes its limit, on
an explicit sync, or for a snapshot. While group N syncs, new operations
go to N+1.

```text
  syncing group N                               open group N+1 takes new work
    1  write data records not yet on disk    \
    2  write dirty tree nodes                 |  any order, any queue depth
    3  write changed bitmap pages             /
    4  FLUSH                                  <- everything N reaches is durable
    5  write uberblock N to slot N mod 32 of every label
    6  FLUSH                                  <- N is the committed state
    7  wake sync waiters; queue N's frees; apply the frees of N-3
```

Three invariants make this safe at every instant:

- **I1.** No block reachable from the last three committed roots is
  overwritten. Allocation takes only blocks free in all three, and a free
  is applied three groups after it was made (6.4).
- **I2.** An uberblock is written only after everything it reaches is
  behind a completed flush.
- **I3.** An uberblock is valid or ignored, and writing slot N mod 32 never
  touches one of the three most recent.

So the device always holds a complete, verifiable tree for its newest valid
uberblock. Cut the power anywhere and mount finds it.

Because a Place is not hashed, step 2 is two independent passes: give every
dirty block an address, then hash bottom-up and fill in Places. Hashing can
run on as many CPUs as there are.

### 6.2 Intent logs: `fsync` and replay

Every metadata operation appends its record to its dataset's in-memory log
buffer as it happens. That costs a few dozen bytes and no I/O. A group's
buffer is kept until that group's uberblock is durable.

A sync of a file does this:

1. Write the file's dirty records to their final addresses (the blocks the
   commit would have used).
2. Do the same for every other inode of the dataset that has a create,
   link, rename or truncate waiting in the buffer (rule 4 in 6.3).
3. Add `WriteRecord` or `WriteInline` records for them.
4. If an earlier group of this dataset is still syncing, write all that
   remains of its buffer first, then its `GroupClosed`.
5. Write the buffer up to this point as log blocks, and flush. That flush
   is one **batch**; the next batch is not issued until it completes.
6. Return. A sync also returns as soon as the group holding its changes
   commits, whichever comes first.

Callers that arrive while a flush is in progress share the next one (group
commit); one device flush serves every dataset waiting. Small synchronous
writes go inline and cost one write and one flush in total. On a device
with forced-unit-access writes, an inline-only batch needs no flush.

**Replay**, per dataset, when it is mounted (for an encrypted dataset,
when its key is loaded):

1. Read log blocks from the head while each one verifies and continues
   the chain. Skip records whose txg is not newer than the mounted state.
2. Mark every block that a `WriteRecord` or `ShareRecord` names as
   allocated. This happens at pool mount for every dataset, key or no key,
   before anything else allocates.
3. Apply the records of group M+1, where M is the mounted txg. Apply the
   records of group M+2 only if M+1's `GroupClosed` is present, and so on:
   a group's records are only meaningful on top of the whole of the group
   before it.
4. A record whose data block cannot be read: if a block of a later batch
   exists, the earlier batch was acknowledged, so the file range is marked
   `Damaged` and replay continues. In the final batch, replay stops at
   that record; nothing after it was ever acknowledged.
5. If replay cannot complete because of damage to the tree, that dataset
   mounts read-only and keeps its log. Other datasets are unaffected.

Replay starts from an exact committed state and applies each record once,
so records need not be idempotent.

### 6.3 The durability contract

What an application may rely on after a crash:

1. **Atomic operations.** Every namespace operation and every single write
   call happened completely or not at all.
2. **A consistent past.** The recovered dataset is the state at the last
   committed group, plus the logged operations after it, in order.
3. **`sync` means durable.** When a sync of a file returns, its bytes, its
   attributes and every name it has are on the media.
4. **No metadata before its data.** A log flush never makes a create,
   link, rename or truncate durable while the data that inode holds *at
   the time of the flush* is not. So "write a temporary file, rename it
   over the target" yields the old file or the complete new one, even when
   the application never synced the temporary file. This rule cannot close
   the gap *between* a truncate and the writes that follow it: a crash in
   that gap leaves a short file, on any filesystem. `replace` (7.2) is the
   operation that has no such gap.
5. **No stale bytes.** A file never shows bytes it did not contain. Size
   grows only together with the data that fills it.
6. **Unsynced work is bounded.** Without a sync, a change is durable within
   one group interval.
7. **Errors are reported once to everyone who must know.** If a write
   behind a file could not be made durable, the next sync on every open
   handle to that file reports it; none reports success first.

### 6.4 Allocation and free

- Each use (`Meta`, `Data`) has a few active chunks. An active chunk's
  bitmap is loaded into a free-run index (by address and by size). The
  chunk tree's summaries choose which chunks to activate without loading
  them. As a pool fills, the allocator moves from first-fit to best-fit.
- Allocation is delayed until writeback, so a file's dirty records are
  placed in one contiguous run where possible. Concurrent write streams
  get separate regions.
- **Every** free takes the deferred path, including a block written
  earlier in the same group (an intent-log record may still name it). A
  block freed in group N goes on N's deferred-free list in the root tree,
  returns to the bitmap when group N+3 commits, and is trimmed then. This
  is what keeps I1.
- A new chunk is carved from device space when a use runs low. A chunk
  with no live blocks returns its space.
- **Gangs.** When no free run is long enough for a block, it is stored as
  a short list of smaller runs behind one indirect block, and the top bit
  of the Place says so. The Ref still hashes the block's bytes, so
  fragmentation changes no hash, and it cannot produce a false `NoSpace`.

### 6.5 Tree operations

- Lookup, insert, delete and range scan are loops. Insert and delete split
  and merge on the way down, so one pass suffices and nothing walks back
  up. With 16 KiB nodes and a height limit of 8 the fixed-size path array
  is the only state.
- The first change to a clean node in a group makes a dirty in-memory
  copy. The old block is released (6.8).
- Nodes dirty in a syncing group are frozen. A change from the next group
  copies them again.
- A node of a committed or syncing group never changes. Scrub, send and a
  reader of a snapshot therefore need no coordination with the writer.
- Deleting a key range proceeds in bounded steps across groups (6.10).

### 6.6 Reading and verifying

1. Resolve the address through the chunk table (in memory).
2. Read the stored bytes.
3. Hash them and compare with the Ref. Only then decrypt and decompress.
4. Put the result in the cache.

When step 2 or 3 fails and the chunk has another copy, read it. A good copy
is returned to the caller and written back over the bad one. That in-place
repair is safe: the bytes are verified, and a torn repair simply fails
verification again next time.

When no copy is good:

- A data record fails that read with `Damaged`. Other records of the file,
  and all other files, are unaffected. A damage record names the dataset,
  inode and range.
- A tree node fails the operations that need it with `Corrupt`. A sibling
  subtree still works. Metadata is `Dup` by default, so this needs two
  failures.

### 6.7 Writing: the record pipeline

A write call copies bytes into dirty cache pages, reserves space (6.11) and
returns. At writeback (a commit, a sync or memory pressure), each dirty
record goes through:

1. **Assemble.** A partial overwrite is merged with the record's clean
   bytes. Many small writes to one record in one group cost one rewrite.
2. **Elide.** An all-zero record becomes a hole.
3. **Compress.** LZ4, kept only if it saves at least an eighth.
4. **Encrypt**, for an encrypted dataset.
5. **Hash** the stored bytes.
6. **Allocate and write.**

Steps 2 to 5 are pure functions of a buffer, so they run on worker CPUs
where the platform has them. Under memory pressure records are written
before the group closes; the tree links them at commit. If the machine
dies first, those blocks were never marked allocated and nothing leaks.

The bytes hashed must be the bytes written. A page under writeback is
copied or write-protected first.

**When a write fails.** The record is written again at a new address and
the failed range is quarantined. If the device is gone and no copy
remains, the pool suspends: it stops accepting changes, keeps serving what
it can read, and resumes or fails by policy. A commit never completes
around a failed write.

### 6.8 Snapshots and clones

A snapshot is the dataset's root pointer, recorded in a new dataset record
at a group boundary. It costs one tree item.

A reference is **dropped** when a tree stops pointing at a block. What
happens next is decided in two steps, always in this order:

1. **The snapshot rule, by `born`.** If the reference was born after the
   dataset's newest snapshot, it is *released* (step 2). Otherwise that
   snapshot still holds it, and the pointer goes on the dataset's
   **deadlist**.
2. **Release.** Consult the refcount tree (6.9). If the block has extra
   references, decrement and keep it. If not, free it (6.4).

Deleting snapshot S, which sits between an older P and a newer N (or the
live tree): entries on N's deadlist born after P are released. The rest
stay. S's own deadlist is merged into N's. This costs time proportional to
what it releases, and runs in bounded steps.

As built (GOLIATH2_FORMAT.md section 6.2) a deadlist is the snapshot's that
was newest when the reference was dropped, not the next one's. S's list then
holds exactly what S holds and nothing newer does: its entries born before P
move to P's list, the rest are released, and N's is not touched. A dataset
with a snapshot does not rotate its key, since a snapshot's blocks are never
sealed again.

A **clone** is a new dataset whose origin is a snapshot. References born
before its origin are deadlisted, never released, while the origin exists.
**Promote** swaps the roles of a clone and its origin's dataset, so a
long-lived clone does not pin its ancestor forever.

As built (GOLIATH2_FORMAT.md section 6.3) a clone's drop of a reference born
before its origin is not listed: the origin holds the block and is not
destroyed while it has a clone, so nothing would read the list. There is no
promote yet.

**Rollback** to S makes S's root the live root. The dataset's live
deadlist is discarded, because those blocks are live again. The old live
tree is then destroyed in the background: every reference in it born
after S is released. Both counters' high-water marks are kept (5.7).

### 6.9 Reflink and dedup

Copying a file, or a range, copies Extent items instead of data. Each
copied pointer keeps the block's `written` and takes `born` from the
current group. The **refcount tree** maps a record's address to its number
of *extra* references.

- Creating a shared reference adds one.
- The tree is consulted only at release, the second step of 6.8. A
  reference that a snapshot still holds never reaches it.
- The chunk item's `shared` bit lets a release skip the lookup for chunks
  that hold no shared record, which is nearly all of them.

Each reference that is released issues exactly one release, whichever
dataset or snapshot held it last, so the count is right across snapshots,
clones, rollback and datasets.

A large clone is not one giant operation. It builds the destination under
an unnamed inode a bounded number of records per group, behind an `Intent`
item, with the source range write-locked, and links the name at the end.
The source's dirty records are written first, and each step logs
`ShareRecord` entries that name the actual blocks, so a synced clone
replays to exactly the bytes it had.

Dedup is an implicit reflink, offered at three strengths:

1. **Opportunistic (default where enabled).** A bounded in-memory table of
   recently written hashes. A hit becomes a reflink only if the block is
   still allocated and not on a deferred-free list; an entry is purged
   when its block is released. A miss costs nothing. The table is lossy by
   design.
2. **At scrub.** Scrub reads every hash anyway, and can merge duplicates it
   finds.
3. **Persistent index (feature flag).** For backup-style datasets that want
   every duplicate found, and accept a lookup per write.

Records are never shared across encryption keys.

A hash-to-location index on *every* read and write, which is what "the
hash is the address" requires, is deliberately absent. Its keys are random,
so each lookup is a random read of an index that outgrows memory.

### 6.10 Deleting and truncating

- **Unlink** removes the Dirent and decrements the link count. At zero the
  inode becomes an Orphan. A reaper drops its records a bounded number per
  group, so removing a 1 TiB file never stalls a commit. An open file
  holds an in-memory reference; reaping waits for the last close. After a
  crash the orphans are found by key and reaped.
- **Truncate** sets the size, rewrites the one record that straddles the
  new end (so no old bytes can reappear if the file grows again), and
  drops the records beyond it in bounded steps behind an `Intent` item.
  Writes to that inode beyond the new end wait until the drop finishes,
  and a crash resumes it before the inode takes writes. A large truncate
  therefore takes time in proportion to what it removes.
- **Dataset destruction** uses the same reaper and is resumable.

### 6.11 Space, quotas and a full pool

- Before an operation changes anything it reserves its worst case: its
  data uncompressed, plus a bound on the nodes it can dirty, counted twice
  where metadata is duplicated. If that fails it returns `NoSpace` or
  `Quota` with nothing changed.
- The reservation is in pool blocks, and any free block can serve it:
  metadata falls back to `Data` chunks (5.3) and a block falls back to a
  gang (6.4). So a write that returned success cannot fail later for lack
  of space.
- **Counting the worst case** (`src/reserve.ritz`). An operation changes
  tree items three ways, and each leaves at most these nodes newly dirty:
  an *insert* (a new item, or a value grown) copies its path, splits every
  node of it and adds a root; a *rewrite* to a value no larger copies its
  path and splits nothing; a *remove* copies its path, and a merge replaces
  a path node by its sibling's copy, adding none. The root is copied once a
  group. A root that splits is replaced by one of two branches, which takes
  at most one branch an insert, so it cannot split again for
  `ROOT_SPLIT_GAP` inserts: an operation of n inserts grows the tree at
  most 1 + (n - 1) / `ROOT_SPLIT_GAP` levels, and every node above the
  levels it started with is one it made. Each dirty node takes
  `NODE_BLOCKS` blocks, or a gang of them and a header, in each metadata
  copy; a record its blocks and a header the same way. The bound is
  reached, within a small stated factor, on a tree whose path to the
  operation's first insert is full to the root (`test/test_reserve_worst.ritz`).
- **The ledger** (`Groups.reserve`, `src/txg.ritz`). What the open and
  quiesced groups owe their commits is counted, not estimated: their dirty
  nodes, each as a gang at worst, and each group's space-map blocks. The
  intent log's blocks for the records it buffered, and its head item's
  nodes, are promised beside them, and the seals of the `FREE_DELAY`
  groups after them are held back, since a seal's old table comes back only
  then. So are the blocks each open record takes when it is written out. An operation is granted when its worst case fits in the free blocks
  less all of that, and refused `NoSpace` with nothing changed otherwise.
  What it then allocates leaves the free blocks and what it dirties is
  owed, so a grant is never given back and a commit or a log flush only
  spends what was counted. Blocks a free made wait their three groups in
  the space map and are not free until then. Every count is in logical
  blocks: a Dup or Mirror chunk keeps a block's copies under one address.
  A volume reserves a whole call at once (a write's create, write, cut and
  mode), so a refusal never leaves half of it; the reaper reserves each
  step and leaves what it has no room for to a later group.
- The pool holds back a reserve (about 1/64 of its size) in three tiers.
  Ordinary writes stop at the first. Unlink and truncate may use the
  second. Snapshot and dataset destruction may use the third, and are
  built so that each step releases more than it consumes.
- **The tiers** (`src/tier.ritz`). `Tier.leaves` gives the headroom an
  operation of each tier must leave: `Write` 1/64 of the pool, at least 256
  blocks (1 MiB) and at most an eighth of a pool too small for that;
  `Reclaim` a quarter of what `Write` leaves; `Destroy` none. `Reclaim`
  serves unlink, rmdir, a truncate that does not grow the file, an empty
  write over a file, the reaper's steps, a scrub's cursor and damage
  records, and the dataset record entry a key load adds, without which a
  full keyed dataset could not be opened to be emptied. Everything else is
  `Write`. `NoSpace` carries the tier that refused.
- **An operation of the `Reclaim` tier waits before it is refused.** The
  nodes it replaces come back only `FREE_DELAY` groups later, so many
  unlinks in one group can use the tier up. The volume then commits, and
  tries again, until the operation fits or `FREE_DELAY` commits in a row
  reaped nothing. Each commit makes the changes before the operation
  durable, as any commit does.
- **A step of the reaper gains space.** It removes and shrinks items, so it
  splits no node: every node it writes replaces one it frees, and the
  records it drops are the gain. An item rewritten shorter merges its leaf
  as a remove does, so inline files cut to nothing give back their nodes.
- A full pool can therefore always be emptied. Deleting files that a
  snapshot still holds releases nothing and can exhaust the second tier;
  the error then says that a snapshot must go.
- Each dataset tracks bytes referenced, bytes unique to it, bytes held by
  its snapshots, and logical versus stored size. Quotas and reservations
  apply to those. Counters are derived state (P2): scrub recomputes them.

### 6.12 Scrub, resilver, damage and salvage

- **Scrub** walks every tree from the committed roots and checks the hash
  of every block's stored bytes. It needs the machine key and no user
  key (6.16). It is resumable,
  throttled, repairs from a second copy, and visits a block shared by
  several snapshots once. It also checks derived state against the trees:
  bitmaps against reachability, counters against content, object-index
  entries against their targets.
- **Resilver** brings a stale or replaced device up to date by copying
  only blocks whose `written` is newer than the device's last commit.
- **Damage** that cannot be repaired is recorded and reported by path. It
  never takes the pool offline.
- **Salvage** is the offline tool for a pool that will not mount: mount an
  earlier uberblock or a snapshot read-only; and, because a hash names
  its block, rebuild lost Places by scanning for blocks that match.
  An export takes each dataset at its last commit. A system dataset beside
  the root tree is exported below `datasets/NAME`. A user's home is a
  dataset under its own key (6.16): given that key it is exported below
  `home/NAME`, in place of the empty directory the system dataset keeps
  there and never through anything else; without it the home is named.
  An intent log is not replayed, since that would write. What an export
  leaves out (a locked home, a path no copy holds, a log that holds more
  than the last commit or is damaged) is named and makes its exit status 1.

### 6.13 Caches

- A **node cache** of verified nodes and a **page cache** of file data,
  each with a configured bound. Nothing enters either before it verifies.
- Eviction is S3-FIFO: a small queue, a main queue and a ghost queue of
  recently evicted keys. A hit increments a two-bit counter and moves
  nothing. It needs no per-hit list surgery, which keeps it simple and
  cheap on many CPUs. A sequential scan cannot flush the main queue.
- Dirty data is never evicted. It is written early instead (6.7), and the
  dirty limit is what bounds it.
- Readahead per open file: a sequential reader's window doubles up to
  2 MiB. A directory scan prefetches the leaves that hold its children.
- Writers are slowed smoothly as dirty data nears its limit, instead of
  stopping at the limit.

### 6.14 What changed since

Every Place carries `born`, and a parent is always at least as new as its
children. A walk that skips every subtree born at or before T visits
exactly the leaves that changed since T, in time proportional to the
changes. A changed leaf is reported as its key range and what the range
now contains; whatever the consumer knew in that range and no longer sees
was deleted.

One primitive serves five features:

- **Incremental replication.** Send the nodes and records born after T,
  including records that were only *shared* after T. The receiver
  verifies each block against its parent's Ref, up to the announced root
  hash, and chooses its own Places. The received dataset has the same
  root hash as the source.
- **Backup** of only what changed.
- **Change feed.** An indexer or sync client asks "what changed since my
  cursor" instead of scanning.
- **Mount verification** of the last group (5.2).
- **Content-id refresh** (6.15).

### 6.15 Content ids and sealed objects

The **content id** of a file is a hash tree over its plain bytes in
128 KiB segments, finished with the length. It depends only on the bytes,
not on record size, compression, encryption or pool. The hosted tool
computes the same id on any machine.

- A segment's hash is taken from the tree, without reading data, when the
  file has 128 KiB records and that record is stored raw and unencrypted:
  the Ref's hash is the segment hash. A hole is the constant hash of a
  zero segment.
- Any other segment is read and hashed.
- The result is cached beside the inode with the change stamp it is valid
  for. Stamps never repeat (5.7), so a cached id is never wrong.

**Sealing** a file makes it immutable for good, stores its segment hashes
and returns its id. The **object index** maps an id to a sealed file, so a
holder can open by id, and storing an object that already exists is a
reflink. An index entry is a hint (P2): it is used only after the target
is found to be sealed and to carry that id.

This is the part of "content-addressable" that an operating system needs:
a package store and build cache keyed by content, a system image named by
one hash, and executable pages that are verified against an id before
they are mapped.

### 6.16 Encryption

**One layer, one key per owner.** A Goliath 2 pool is the only encryption
layer on its devices: it never sits on a block-device crypt layer, so each
block is encrypted once, under the key of whoever owns it (Harland
`USERS.md`, part 2b, decisions U-D10 to U-D12).

| What | Key | Loaded |
|---|---|---|
| Pool metadata: the root, chunk, refcount and object trees, the dataset directory, allocation, the intent-log heads | machine key | at pool mount |
| The system dataset: `/bin`, `/usr`, `/etc`, services | machine key | at pool mount |
| A user's home and that user's `/tmp` and caches | the home dataset's master key | when the user logs in |
| A shared dataset | its own master key, one sealed copy per member | when any member logs in |

**Threat model.** Someone who can read the device learns no file content,
names or attributes of any dataset, and nothing of the dataset directory.
Someone who can write the device cannot make a key holder accept anything
but a state that key once authenticated. Returning the pool or a dataset
to an *older* authentic state is not detected without an anchor outside
the device (a signed or remembered root). A logged-out user's datasets
stay encrypted on a running machine: their keys are not in memory, so not
even a compromised kernel can read them. The kernel does hold every key
that is loaded (Harland `USERS.md`, "What keys don't cover").

**Cipher.** AEAD is ChaCha20-Poly1305, which `cryptosec` has. AES-GCM is
not offered: when the format was chosen, `cryptosec`'s software AES used
table lookups and was not constant-time. Key derivation is
HKDF-SHA256, a passphrase becomes a key through Argon2id, and sharing
uses X25519 sealed boxes. All of them are in `cryptosec`. The 16-byte tag
follows the ciphertext, counts in the Ref's stored length, and is covered
by the Ref's hash.

**Master keys and the key table.**

- Every encrypted dataset has a random 256-bit **master key**. The
  machine key is the master key of the pool's metadata and of the system
  dataset. Clones and snapshots of a dataset share its master key; this
  set of datasets is a **key family**.
- **No key is used by two writers or two mounts.** Each (mount, key
  family) that is about to write draws a random 128-bit salt, records it
  in the family's **key table** under the next key index, and derives its
  keys from the master key and that salt with HKDF-SHA256, one each for
  data, node bodies and log records. A Ref carries the key index and a
  counter, which is the nonce. One counter exists per key, in memory. A
  (key, nonce) pair therefore never repeats: not after a crash that
  discards a group, not between a dataset and its clone, and not when a
  pool image is copied and both copies are written, because each draws
  its own salt.
- A key-table entry is (key index, master key generation, salt). Salts
  are not secret. The machine key's table is read before anything can be
  decrypted, so it lives in its own plaintext block that the uberblock
  points at. A user family's table is an item in the root tree, under the
  machine key.

**How a master key is stored.** A master key never touches the device in
the clear. It is stored wrapped:

- **The machine key** is wrapped in **keyslots** in each pool label: a
  boot-passphrase slot (Argon2id), a TPM slot, and a recovery slot. Either
  of the first two is chosen at install and the other can be added later.
  The slot format and the unlock client are FDE's (Harland
  `FULL_DISK_ENCRYPTION.md`, E2 and E3), wrapping the machine key instead
  of a block-device key.
- **A home dataset's key** is wrapped by `authd`, under a key derived from
  the user's password and again under the recovery code. The pool stores
  no copy a user can open. A password change re-wraps it and re-encrypts
  no data.
- **A shared dataset's key** is stored once per member, sealed to the
  member's X25519 public key: a **member slot** in the root tree, keyed by
  (dataset, member key id). Adding a member needs only the public key, so
  it works while the member is logged out. At login the session opens its
  slot with the user's private key.
- **A drop box** has a **drop slot**: an X25519 key pair whose public half
  is in the dataset record and whose private half is wrapped by the
  master key. A writer holding only the public key draws a random data
  key, seals it to the drop key, and records the sealed key in a key-table
  entry in place of a salt. It cannot read the dataset's tree, so it
  writes into a staging tree of its own, rooted in the drop slot. The next
  mount with the master key opens each staged key and moves the staged
  files into the dataset. The writer can read back what it wrote while it
  still holds the data key, and nothing else.

**What is encrypted, and what is not.**

- **Encrypted:** file data, the bodies of every tree node (pool trees
  under the machine key, a dataset's tree under its key), intent-log
  records, and a drop box's private key.
- **Authenticated by the key:** all of those, and each dataset record
  itself (its root pointer, its flags, its key family and key-table
  position), which carries a MAC under its own key. A device writer cannot
  repoint an encrypted dataset at another tree or mark it unencrypted.
  The record is also inside the root tree, under the machine key.
- **Plaintext Refs.** An encrypted node keeps a plaintext copy of each Ref
  in its body after the ciphertext, covered by the parent's hash. Scrub
  and repair walk the tree through these copies without the key that
  encrypted the node.
- **Not hidden:** the pool labels with their keyslots, the uberblocks
  (pool id, txg, device set, time), the machine key's key table, node
  headers (tree kind, level, item count, lengths), Places, the stored and
  logical lengths, and the hashes of ciphertext. Lengths and tree shape
  reveal roughly how much data a dataset holds and how it changes.

**Loading, unloading and a locked dataset.**

- A dataset is **locked** while its key is not loaded. A locked dataset
  stays mounted where its namespace put it. Its mount point answers
  `stat` from the dataset record. Every open, lookup, read, readdir and
  write inside it fails with `Locked`, and so does every handle that was
  open when the key went away. Nothing in it is reported as missing or
  empty.
- A locked dataset's intent log is claimed at pool mount and replayed when
  the key arrives (6.2).
- **Unload** first commits the dataset's dirty data in a group, then
  drops every cached plaintext page and node of the dataset (6.13), then
  wipes the key and its derived keys. A session's logout ends its job
  before it unloads, so no process of the session can still be waiting
  on the dataset.

**Rotation.** Removing a member deletes that member's slot and rotates the
family's key:

1. A new master key, generation g + 1, is sealed to each remaining member.
   New writes use it at once; every new key-table entry names g + 1.
2. A background pass re-encrypts every block written under generation g,
   across the dataset, its snapshots and its clones. It rewrites a block
   by copy-on-write, as moving a block does (6.12), and keeps the block's
   `born`. Its progress is a cursor in the root tree, so it continues
   after a crash. A snapshot's root hash changes when its blocks are
   re-encrypted. A block that is shared by reflink is rewritten once.
3. When the pass ends, generation g's key-table entries are deleted and
   the old key is wiped from memory. A removed member may still hold the
   old key or copies of what it read. No system can take back what was
   already read.

**Scrub, check and repair.** These need the machine key, because pool
metadata is encrypted. They never need a user key: a user dataset's Refs
hash its ciphertext, and its nodes keep plaintext Refs, so its blocks are
verified, repaired and resilvered while it is locked. Replication sends
ciphertext. A replicated dataset brings its key-table entries and
member slots with it, and its key travels sealed, never in the clear.

## 7. What applications get

### 7.1 The ordinary interface

Open and open-at, positional read and write, append, truncate, sync and
data-only sync, rename (files and directories, with no-replace and
exchange), link, symlink, unlink, mkdir, rmdir, readdir with stable
cursors, stat with a real inode number and link count, nanosecond
timestamps, extended attributes, preallocation, hole punching, seek to
data or hole, and advisory byte-range locks. Writes are visible to every
reader of the file as soon as the call returns.

`ritzlib.fs` lacks several of these today on any target: positional I/O,
data-only sync, preallocation and change notification (section 11).

### 7.2 Beyond it

| Operation | What it does | Who wants it |
|---|---|---|
| `replace(dir, name, bytes)` | Builds an unnamed file, then swaps it in atomically, durably if asked | Editors. This is what Harland's "close commits" contract becomes |
| `write_atomic(file, ranges)` | Several ranges change together or not at all | Databases, which can drop their own torn-page protection |
| `clone(src, dst)`, `clone_range` | A copy that shares data until either side writes | Package managers, build trees, `cp` |
| `seal(file)`, `content_id(file)`, `open_by_id(id)` | Immutability and identity by content | Package store, build cache, verified execution |
| `changes_since(cursor)` | What changed, without a scan | Indexers, backup, sync |
| Snapshot, clone, promote, rollback, send, receive | Dataset operations | Updates, backup, containers |

### 7.3 Names, paths and time

- A name is 1 to 255 bytes with no `/` and no NUL. `.` and `..` are never
  stored. A dataset chooses a name policy at creation: `bytes` (exact),
  `utf8` (invalid UTF-8 refused) or `utf8-fold` (lookup ignores case and
  normalisation; the name is kept as written). A folding dataset records
  the Unicode table version it was created with and keeps using it.
- The path walk is a loop with constant state. `..` is the directory's
  recorded parent and stops at the capability's root. A symbolic link is
  followed at most 40 times and is resolved inside the capability's root.
- Reading a file does not write to the disk. Access time is kept in memory
  and saved with the next change to that inode.

### 7.4 Authority

A **directory capability** names a directory and a set of rights. Every
operation takes one. Lookup starts at its directory and cannot leave it.
Deriving a capability can only narrow it: a subdirectory, fewer rights.
An open file is a capability to that file.

Mode, owner and group are stored and reported. The volume does not use
them to decide anything (decision 7). A discretionary check, if the
platform wants one, sits in front of the volume, not in it.

## 8. Harland binding

### 8.1 What Harland provides today

- Storage drivers are in the kernel and synchronous, with one request in
  flight per device: virtio-blk bounces through a 64 KiB window (127
  sectors per request) and negotiates no flush or discard
  (`drivers/virtio/blk.ritz:123-134, 189-192`); NVMe uses one command at a
  time with no trim or forced-unit-access; AHCI follows every write with a
  cache flush (`docs/AHCI.md:189-207`). There is no partition table
  support.
- There is no page cache, demand paging or file-backed mapping. A user
  page fault ends the process (`arch/x86_64/exceptions.ritz:274-279`).
- Filesystem calls run on the boot CPU in a non-preemptible kernel
  (`docs/SMP_USER.md`).
- Capabilities exist, but the filesystem check is whether the process
  holds any namespace capability at all (`cap/table.ritz:413-423`).
- The stated plan is a filesystem service (`docs/KERNEL_CONTRACT.md:17-20`,
  `docs/VFS.md:119-135`), following `netd`: the driver is linked into the
  service, and applications reach it through shared rings
  (`docs/RING1_DRIVER.md:848-859`).

### 8.2 Stage A: a library in the kernel

The first binding is the shape `kfs.ritz` has now: the kernel owns a
`Volume`, hands it the block driver and a memory budget, and maps system
calls onto it. The core assumes no more than Harland has.

On one thread with synchronous I/O the design degenerates cleanly, and the
binding has to say how:

- Nothing interleaves, so a commit runs to completion. The dirty limit is
  sized so that the longest commit is short at the device's speed, and
  early writeback does most of the work in small steps beforehand.
- There is one caller at a time, so a sync shares its flush with nobody.
- All background work (the 5-second close, the reaper, scrub, resilver) is
  resumable and takes a budget. The core exposes one `step(budget)` entry;
  the kernel calls it from a periodic hook, which it must provide.

What changes for the kernel even at this stage: the per-fd write buffer
and the close-time merge (`wcommit.ritz`) go away, because the page cache
is where writes live; `Sync` and `O_SYNC` become log flushes; a commit
holds the CPU for the delta, not for the store.

### 8.3 Stage B: a filesystem service

`goliathd` owns the pool. The block driver is linked into it as a library,
as the NIC driver is linked into `netd`. Each client gets an exchange:
request and completion rings and a data arena. The kernel's part is to
route a path to the mount capability and to wake the two sides.

This matches Harland's own concurrency rule, that state is owned by one
CPU and changed through mailboxes (`docs/SMP_USER.md:49`). The pool is
owned by one thread; requests arrive on rings; the core takes no locks.
The service can sit on its own CPU, which takes filesystem work off the
boot CPU.

### 8.4 Stage C: memory objects

File mapping needs the kernel to own file pages as memory objects, fault
them in on demand, and ask the service to supply and clean them. Until the
kernel has demand paging there is no `mmap` of files. When it does, sealed
objects give verified executable mappings.

### 8.5 The system image and boot

The initramfs TAR can become a sealed, signed Goliath image: the loader
checks one signature over one uberblock, and every page the kernel later
reads from it is verified by the tree. On an installed machine the system
is a read-only dataset; an update is a new clone, and the previous one
remains bootable. `/tmp` stays in memory.

### 8.6 Where the scale comes from

1. Hashing, compression and encryption run on any CPU (6.7).
2. Readers on other CPUs walk the live tree optimistically: each cached
   node carries a sequence counter, and a reader that sees it change
   retries. This is the seqlock pattern `driver_abi/src/link.ritz` already
   uses. Background work reads committed nodes, which never change (6.5).
3. One writer per dataset, each owning its own allocation chunks and its
   own intent log.

The format needs none of these to be decided now.

## 9. The Ritz shape

### 9.1 Rules the code follows

- **Types, not integers.** An address, a transaction group, an inode
  number and a hash are four different types. An on-disk tag is an
  `enum E: u8` read through `E.from`, so an unknown byte is a `None` to be
  handled.
- **One decoder per structure**, from `[u8]` to `Result<T, FormatError>`.
  Nothing above a decoder sees an unchecked length.
- **No recursion over anything read from disk.** Loops are bounded by
  named constants. The path walk, tree descent, reaper, scrub and replay
  are all loops.
- **Checked arithmetic** on every value derived from disk.
- **A trait where there are two implementations.** `BlockDevice` (a
  driver, a simulated disk), `NodeSource` (the cache, a test's table),
  `Clock`, `Entropy`. Nothing else is abstract.
- **Handles, not pointers.** A cached node is a `NodeId` into an arena the
  cache owns (`ritzlib.arena`).
- **State is passed.** A `Volume` owns everything. No module-level
  variables.
- **`Result` and `Option` everywhere.** No status integers, no zero id
  meaning failure, no out-parameters. The current API is replaced, not
  wrapped.
- **Background work is a value.** Each long job is a struct with a
  `step(budget)` method, not a thread and not a callback.
- **The core is freestanding.** It imports ritzlib's core only. Hosted
  glue (a file as a device, the command-line tools) is separate.

### 9.2 Package layout

| Module | Job |
|---|---|
| `lib/format/` | Constants and one codec per on-disk structure |
| `lib/block/` | Ref, Place, hashing, codecs, AEAD, verified read and write |
| `lib/pool/` | Labels, uberblock ring, chunk table, profiles, allocator, bitmaps |
| `lib/tree/` | The B+tree engine and node cache |
| `lib/txn/` | Transaction groups, commit, intent logs, reservations |
| `lib/dataset/` | Dataset records, snapshots, deadlists, refcounts, quotas |
| `lib/object/` | Inodes, records, attributes, sealing, content ids |
| `lib/namespace/` | Capabilities, path walk, directories, links, rename |
| `lib/check/` | The invariant checker shared by tests, scrub and the tools |
| `lib/model/` | The executable specification used as a test oracle |
| `src/` | The `goliath` tool: format, check, dump, salvage, send, receive, id |

### 9.3 Sketches

These were compiled and run as a scratch test against the current compiler
(three tests, all passing), so they are Ritz as it is today.

Identifiers and pointers:

```ritz
pub const BLOCK_SIZE: i64 = 4096
pub const NODE_SIZE: i64 = 16384
pub const MAX_HEIGHT: i64 = 8

# A pool-logical block number: where a block is expected to be. A hint,
# never proof: only the hash in the Ref that led here is believed.
pub struct Laddr
    block: u64

# A transaction group: the unit in which the volume moves from one
# consistent state to the next.
pub struct Txg
    raw: u64

pub struct Ino
    raw: u64

pub struct Hash256
    bytes: [32]u8

# How a block's bytes were transformed before they reached the device.
pub enum Codec: u8
    Raw = 0
    Lz4 = 1

# What a parent asserts about a child block. Every field is covered by the
# parent's own hash, so the whole tree hangs off one root hash.
pub struct Ref
    hash: Hash256
    stored_len: u32
    logical_len: u32
    codec: Codec

# Where the child is, and when. Not hashed: a wrong Place can make a read
# fail verification, never make it return the wrong bytes. `born` is the
# group in which this tree gained the reference; `written` is the group in
# which the block reached the device. They differ for a shared record.
pub struct Place
    at: Laddr
    born: Txg
    written: Txg
```

The device, as a trait with two implementations:

```ritz
pub enum IoError
    Media(u64)            # the sector that could not be read or written
    Offline
    OutOfRange

pub enum Durability
    Cached                # may sit in the device's write cache until a flush
    Forced                # on the media before the call returns (FUA)

# A device of 512-byte sectors. The kernel's driver is one implementation;
# a test's RAM disk, which fails on purpose, is the other.
pub trait BlockDevice
    fn sectors(self: @Self) -> u64
    fn read(self: @&Self, lba: u64, into: [u8]) -> Result<(), IoError>
    fn write(self: @&Self, lba: u64, from: [u8], how: Durability) -> Result<(), IoError>
    fn flush(self: @&Self) -> Result<(), IoError>
```

A decoder, the only kind of code that touches raw disk bytes:

```ritz
# Why bytes from a device are not the structure they claim to be.
pub enum FormatError
    Short                 # fewer bytes than the structure needs
    BadMagic
    BadKind(u8)
    BadLevel(u8)
    BadLength(u32)

pub enum TreeKind: u8
    Root = 1
    Chunk = 2
    Dataset = 3
    Refcount = 4

pub struct NodeHeader
    kind: TreeKind
    level: u8
    count: u16
    body_len: u32

const NODE_MAGIC: u32 = 0x324E4C47
const NODE_HEADER_LEN: i64 = 32

# The header of the tree node in `block`. Every field is range-checked here,
# once; nothing above this function sees an unchecked length.
pub fn decode_node_header(block: [u8]) -> Result<NodeHeader, FormatError>
    if block.len < NODE_HEADER_LEN
        return Err(FormatError.Short)
    if endian_read_u32_le(block, 0) != NODE_MAGIC
        return Err(FormatError.BadMagic)
    let kind_byte: u8 = block[4]
    let kind: TreeKind = match TreeKind.from(kind_byte)
        Some(k) => k
        None => return Err(FormatError.BadKind(kind_byte))
    let level: u8 = block[5]
    if level as i64 >= MAX_HEIGHT
        return Err(FormatError.BadLevel(level))
    let count: u16 = endian_read_u16_le(block, 6)
    let body_len: u32 = endian_read_u32_le(block, 8)
    if body_len as i64 > block.len - NODE_HEADER_LEN
        return Err(FormatError.BadLength(body_len))
    Ok(NodeHeader { kind: kind, level: level, count: count, body_len: body_len })
```

A tree descent that cannot recurse and cannot be made to loop:

```ritz
# A cached, verified tree node: a handle into the cache that owns it.
pub struct NodeId
    index: i64

pub struct Key
    object: u64
    kind: u8
    offset: u64

# A parent's whole pointer to a child: what it must be, and where to look.
pub struct Edge
    want: Ref
    hint: Place

# Where verified nodes come from: the cache over a device, or a test's table.
pub trait NodeSource
    fn load(self: @&Self, edge: Edge) -> Result<NodeId, FsError>
    fn level(self: @Self, node: NodeId) -> u8
    fn child(self: @Self, node: NodeId, key: Key) -> Result<Edge, FsError>

# The leaf that covers `key`. A loop bounded by MAX_HEIGHT: the stack does
# not grow with the tree. A child whose level is not one below its parent's
# is refused, so a forged cycle ends in Corrupt and never in a hang.
pub fn find_leaf<S: NodeSource>(src: @&S, root: Edge, key: Key) -> Result<NodeId, FsError>
    var edge: Edge = root
    var expect: i64 = -1
    var steps: i64 = 0
    while steps < MAX_HEIGHT
        let node: NodeId = src.load(edge)?
        let level: i64 = src.level(node) as i64
        if expect >= 0 and level != expect
            return Err(FsError.Corrupt)
        if level == 0
            return Ok(node)
        edge = src.child(node, key)?
        expect = level - 1
        steps += 1
    Err(FsError.Corrupt)
```

Errors and authority:

```ritz
# Why a filesystem call failed.
pub enum FsError
    NotFound
    Exists
    NotDir
    IsDir
    NotEmpty
    NameTooLong
    Denied                # the capability lacks the right
    ReadOnly
    NoSpace
    Quota
    Damaged(Ino)          # this file failed verification and no good copy exists
    Corrupt               # volume structure failed verification
    Io(IoError)

# What a capability may allow. The first six are rights Harland's
# capabilities already name (`cap/types.ritz:38-55`); the binding maps them
# to the kernel's bit values. Sync and Snapshot would be new.
pub enum Right: u32
    Read = 1
    Write = 2
    Execute = 4
    Create = 8
    Delete = 16
    List = 32
    Sync = 64
    Snapshot = 128

pub struct Rights
    bits: u32

impl Rights
    pub fn allows(self: Rights, r: Right) -> bool
        (self.bits & (r as u32)) != 0

    # The rights both hold: a derived capability can only narrow.
    pub fn narrowed(self: Rights, to: Rights) -> Rights
        Rights { bits: self.bits & to.bits }

# A directory a holder may act in, and what it may do there.
pub struct DirCap
    root: Ino
    rights: Rights
```

Arithmetic on a value from disk:

```ritz
# The byte offset of `count` blocks at `at`, or None when the run leaves
# the device or the arithmetic leaves a u64.
pub fn block_range(at: Laddr, count: u64, device_blocks: u64) -> Option<u64>
    let end: u64 = checked_add(at.block, count)?
    if end > device_blocks
        return None
    checked_mul(at.block, BLOCK_SIZE as u64)
```

## 10. Proving it

A filesystem is trusted for what it has been shown not to do. The test
design is part of the proposal, and most of it exists before the engine.

- **An executable specification.** `lib/model` is a filesystem made of
  plain maps: obviously right, slow, in memory. It models datasets,
  snapshots, clones, rollback and reflinks, not only files. Random
  operation sequences run against both it and the real volume, and every
  observable result must agree.
- **A simulated device** with a write cache. Unflushed writes may be lost
  in any subset, reordered, or torn at a sector. Blocks may rot, land at
  the wrong address, or fail to read, once or for good. A flush may lie.
  A device may vanish and return stale. Everything is seeded, so a failure
  replays exactly.
- **Crash enumeration.** For a scenario, record the device trace. For every
  crash point and every loss the cache model allows, mount and check:
  1. it mounts;
  2. every tree verifies from the root;
  3. the state is one the durability contract allows (the model computes
     the allowed set);
  4. bitmaps equal reachability, and every refcount equals the number of
     references found; nothing leaked, nothing double-allocated;
  5. nothing a completed sync covered is missing.
  This extends `test_block_store.ritz`'s cut-at-every-sector test from one
  image to every commit and every log flush, including a sync that arrives
  while a group is syncing.
- **One invariant checker.** `lib/check` is used by the tests, by scrub and
  by the offline tool, so the definition of "consistent" exists once.
- **Fuzzing.** A target per decoder (`fuzz/node`, `fuzz/label`,
  `fuzz/log`) and one that mounts a mutated image and runs operations.
  The property: no trap, no out-of-bounds read, and termination within a
  step budget. Findings become `test/test_sec_*.ritz`.
- **Layout and compatibility.** A size and offset test for every on-disk
  structure, and a set of golden images that every later version must
  mount.
- **A stack bound.** With no recursion, the worst-case stack of each
  operation is a sum of frame sizes. A tool checks that sum against the
  kernel stack on every kernel build.
- **Benchmarks** under `bench/`, compared in CI: small-file create, stat
  and unlink; sync storms; random 4 KiB overwrite at two record sizes;
  sequential read and write; clone; snapshot create and delete; mount
  time against volume size; scrub rate; all of them again at 90% full.

## 11. What must exist first

| Where | What | Why |
|---|---|---|
| `cryptosec` | BLAKE3-256 and BLAKE2b-256 built freestanding, behind one API keyed by hash id | The block hash (decision 3). Done: `blake3.ritz` and `hash.ritz` (AGAST #5636) |
| `cryptosec` | A passphrase KDF (Argon2id) | Encryption. Done: `argon2.ritz` |
| `cryptosec` | An X25519 sealed box (ephemeral key, HKDF, ChaCha20-Poly1305) | Member and drop slots (6.16). Done: `sealed_box.ritz` |
| `squeeze` | LZ4, freestanding, with a hardened decoder and a fuzz target | Compression. Only deflate exists, and it is hosted |
| `ritzlib` | `endian`, `int_ops`, `bitset`, `arena`, `crc32`, `siphash`, `btree` usable from core | The core must stay freestanding; these are hosted modules today |
| `ritzlib` | A pinned, versioned Unicode folding table | `utf8-fold` lookups must never change under a dataset |
| `ritzlib.fs` | Positional read and write, data sync, atomic replace on Harland, clone, preallocate, change feed | The API in section 7 |
| Harland block layer | Several requests in flight; transfers beyond 64 KiB; a flush the filesystem controls (no flush per write); forced-unit-access and trim where the device has them; 4 KiB-sector drives; partition tables | Commit and log throughput; coexisting with a boot partition |
| Harland kernel | A periodic hook for background work | Stage A (8.2) |
| Harland kernel | Entropy that is present, or a refusal | Pool ids and key salts. `GetRandom` fails without RDSEED or RDRAND; formatting and encrypted writes must then fail too, never fall back |
| Harland capabilities | A capability that names an object (a directory) and is checked per call | Section 7.4. Milestone M2.5 |
| Harland memory | Larger, service-created shared objects (stage B); demand paging and memory objects (stage C) | The service data path; `mmap` |
| Layering | `cryptosec` and `squeeze` below the OS layer in the layering diagram | Decision 10: `goliath` imports them for hashing, AEAD and LZ4 |

Hashing on SIMD is not assumed. Harland saves no floating-point or SIMD
state across a context switch and builds user programs without AVX, so
the design is sized for scalar code.

## 12. Costs, risks and what is still open

Costs that are part of the design:

- **It is a large system.** This is several times the code of Goliath 1
  and of a log-structured design. The mitigations are one tree engine,
  derived allocation state and the staging in section 14, but the cost is
  real.
- **Sub-record writes rewrite the record.** A 4 KiB write into a 128 KiB
  record rewrites 128 KiB at the next commit. Batching within a group
  hides most of it, and database files should use a small record size,
  but a workload that does neither pays up to 32 times.
- **Copy-on-write fragments.** A file overwritten at random ends up
  scattered. That is nearly free on flash and expensive on spinning
  disks. There is no defragmenter here, and behaviour above 90% full is a
  benchmark to pass, not a property yet shown.
- **Metadata per record.** About 100 bytes per record: 0.08% of file size
  at 128 KiB, 0.01% at 1 MiB. A 1 TiB file at the default has 8 million
  Extent items, and cloning it copies them all, in steps.
- **Hashing costs CPU.** Every block is hashed on write and on first read.
  Scalar BLAKE3 is the budget until SIMD is available.
- **Two flushes per commit, one per sync.** A device that lies about
  flushes defeats any filesystem. Verifying the last group at mount and
  keeping three states limit the damage but cannot remove it.
- **Relocating shared data is slow.** Moving whole chunks is cheap.
  Moving individual blocks that snapshots share needs a walk of each tree
  that holds them, because there are no back-references.
- **Large truncates take time** in proportion to what they remove, and
  block writers to that file meanwhile.
- **One writer per dataset** bounds metadata throughput inside a dataset.
- **Bounded caches need tuning** until the kernel can manage file pages
  itself.

Not designed here, and needed before this is a server filesystem:

- Parity or erasure-coded profiles, and hot spares.
- A guard against two hosts mounting one pool.
- A discretionary, multi-user permission model; decision 7 keeps it out
  of the volume.
- Defragmentation and rebalancing policy.

The birth-time, deadlist and refcount rules of 6.8 and 6.9 are the
subtlest part of the design. They follow a scheme that is proven
elsewhere, but the first draft of this document had them in the wrong
order, and a review found it. They are the first thing the model and the
crash enumeration of section 10 must cover.

## 13. Alternatives considered

| Alternative | What it offers | Why not here |
|---|---|---|
| Hash as the address, with a store-wide index | Global dedup; blocks move freely | Every read and write pays a random index lookup; the index outgrows memory. Kept as an optional dedup index only |
| Log-structured allocation with a cleaner | No free-space bookkeeping; sequential writes | Cleaning cost climbs steeply as the volume fills, and moving blocks needs either that index or back-references. Worth revisiting for zoned devices |
| The namespace as the Merkle tree (Goliath 1) | A directory's hash covers its subtree | Every change rewrites every ancestor; hard links cannot exist without an inode layer |
| A radix tree of block pointers per object | Proven at scale | Two engines (object tree and directory tree); small files lose their locality |
| A global extent tree with back-references | Any block can be relocated or defragmented | Every allocation updates a second tree; the largest source of complexity in filesystems that have it |
| Update-in-place nodes with a metadata journal | Fewer metadata writes | A second commit mechanism and a much harder crash argument (P3) |
| Log-structured merge metadata | Simple immutable layers | Compaction stalls, read amplification, awkward snapshots |
| One pool-wide journal | One sequential stream | Any sync forces every dataset's pending work; a locked dataset pins the log; replay order couples datasets |
| Self-describing bitmap slots | No link from tree to bitmap | A rotted newest slot makes an older one look current, and allocated blocks look free |
| Variable extents with overlays | Fewer items for large files; no record rewrite | Partial references pin dead space; truncation and clone get intricate |
| Content-defined chunking | Finds duplicates in shifted data | Incompatible with random in-place writes and page-aligned mapping. Possible later for sealed objects |
| History-independent trees | The same content always gives the same root hash | Variable-size nodes; replication already preserves shape |
| In-place overwrite for database files | No fragmentation | Torn pages, or a second write of all data. Small records and atomic writes give databases more |
| BLAKE2b-256 only | Already in `cryptosec` and proven there | Chosen against (decision 3): a new pool hashes with BLAKE3, whose tree mode and SIMD path pay later. BLAKE2b keeps hash id 1 so existing and imported data stays readable |
| SHA-256 | Already kernel-proven | Software only (`sha256.ritz:168-171`), and markedly slower than BLAKE2b in scalar code |

## 14. Stages

Each stage ends with something usable. The format is final from stage 1.

0. **Specification and oracle.** The format document, every codec with its
   layout test and fuzz target, the model filesystem, the simulated
   device. No engine.
1. **Engine.** A `Mirror(2)` pool on two devices (decision 13), one
   dataset: the tree, transaction groups, the
   uberblock ring, chunk bitmaps, inline files and records, bounded
   caches. The hosted tools format, check and dump. Crash enumeration
   passes. It replaces Goliath 1 under `kfs` for `/var`, with an importer
   for existing images.
2. **Durability and robustness.** Intent logs, the reaper, reservations
   and the reserve tiers, duplicated metadata, scrub and the damage log,
   salvage. Landed. Two tests hold them together: the crash enumeration of
   `test/test_crash_paths_*.ritz` runs every one of these paths on a pool
   about full, on one device and on a Mirror(2), under each fault of
   section 10 (the package's tests take every eighth cut, and
   `tools/test_crash_soak.sh` runs the whole of it); and harland's `tools/test_g2_powercut_boot.sh` kills a
   machine writing to `/var` at random points and checks every file and the
   pool after each.
3. **Sharing.** Snapshots, clones, deadlists, reflink and the refcount
   tree, LZ4, content ids and sealed objects, the change feed, send and
   receive.
4. **Devices.** Pools of more devices, wider mirrors, resilver, chunk moves,
   trim, encryption.
5. **Platform.** The service and its rings, per-directory capabilities,
   then memory objects, `mmap`, verified execution, the system image and
   boot environments.

If scope has to shrink, cut in this order: the persistent dedup index,
encryption, pools beyond the first mirror, send and receive. None of them
changes the core of the format.

## 15. Accepted decisions

Answered on 2026-12-03 (AGAST #5625). Each answer is binding on the format
document and the code; decisions 3 and 13 differ from what this proposal
first recommended, and the sections above follow the answers.

1. **Addressing: the pointer holds the address and the hash verifies it.**
   Every other choice rests on this one. A hash-as-address design pays a
   random index lookup on every read and write, and its index outgrows
   memory (section 13).
2. **Allocation: free-space bitmaps with copy-on-write.** It goes with
   decision 1: a log with a cleaner needs blocks that move without
   touching their pointers. Every free waits three groups, so the last
   three committed states stay intact.
3. **Hash: BLAKE3-256, hash id 2, from the first pool.** BLAKE2b-256 keeps
   hash id 1, so existing and imported data stays readable; every Ref
   names its algorithm. This differs from the first recommendation
   (BLAKE2b now): adding BLAKE3 to `cryptosec` first (#5636) costs one
   prerequisite and spares every pool a later migration.
4. **Data always carries a cryptographic hash.** There is no cheaper mode,
   so any pool can be checked against a trusted root.
5. **Fixed records, a size per file.** No overlapping extents and no
   partial references pinning dead space; reflink and dedup line up
   exactly.
6. **A kernel library first (stage 1), the service later (stage 5).** The
   core and the format do not change between them.
7. **Capabilities only.** Mode and owner are stored and reported, never
   checked by the volume. A discretionary check, if the platform wants
   one, sits in front of it.
8. **Dedup is opportunistic and per dataset.** Where it is enabled; no
   index spans the pool.
9. **Names: `utf8-fold` for a desktop home, `bytes` for server
   datasets.** The policy is fixed when the dataset is made, and the
   folding table is pinned and versioned.
10. **Layering: Goliath imports `cryptosec` and `squeeze`.** The hash,
    AEAD and LZ4 stay where they are; the layering diagram is corrected to
    put those two libraries below the OS layer.
11. **The namespace holds files, directories, symbolic links and hard
    links only.** No named pipes, no sockets, no device nodes
    (`KERNEL_CONTRACT.md:124`).
12. **The six tunables are accepted:** group interval 5 s, three intact
    states, a ring of 32, 16 KiB nodes, a 128 KiB default record and a
    3 KiB inline limit. A measurement that moves one changes the format
    document and its layout test in the same commit.
13. **The first hardware target is `Mirror(2)` on two devices.** This
    differs from the first recommendation (one device): the first engine
    keeps two copies from the start, so a rotted block is repaired, not
    just reported.
14. **A damaged newest state mounts the previous state read-only** and
    waits for an explicit rollback, even on an unattended machine. A torn
    uberblock is not damage: it fails its hash and is ignored.
