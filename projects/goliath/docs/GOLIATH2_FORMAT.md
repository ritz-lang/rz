# The Goliath 2 on-disk format

Normative format for the Goliath 2 filesystem: the byte layout of every
structure, the validation each decoder performs, the commit and mount
rules, and the tests that hold them. Section numbers cite the design
proposal, [`GOLIATH2_PROPOSAL.md`](GOLIATH2_PROPOSAL.md).

**Status: accepted.** The layout is fixed and the fourteen design
decisions are answered (proposal section 15, accepted 2026-12-03); section
11 below lists each answer and where this document applies it. The
decoders in `src/` implement what this document says. A change to an
answer changes the decoder, its layout test and this page in the same
commit, and section 15 of the proposal wins over this page.

Encryption is not yet part of this revision. Section 12 lists what it
adds to the format, whether G1's layout leaves room for each addition, and
the card that owns it. The Ref fields it uses are laid out here and are zero
in a pool without encryption.

## 1. Conventions

- Integers are little-endian, except tree keys, which are big-endian so
  that byte order is key order.
- The block is 4 KiB (`BLOCK_SIZE = 4096`), a device sector is 512 bytes.
  Every address and length is in blocks unless it says bytes.
- Every structure has one decoder: bytes in, a typed value or a
  `FormatError` out. No structure is read by casting a pointer over a
  buffer.
- A reserved field is zero when written. A non-zero reserved field is an
  unknown feature and is refused (`FormatError.Reserved`).
- Every length, count, offset and level taken from disk is compared with
  its container and with a named maximum before use.
- A hash covers exactly the stored bytes its own length field names.
  Padding to a block boundary is zero and is not hashed, except where a
  hash is defined over the whole block (the uberblock).

The shared vocabulary is in `src/format.ritz`:

| Constant | Value | Meaning |
|---|---:|---|
| `SECTOR_SIZE` | 512 | device sector |
| `BLOCK_SIZE` | 4096 | addressable block |
| `NODE_SIZE` | 16384 | tree node |
| `MAX_HEIGHT` | 8 | levels in a tree |
| `HASH_LEN` | 32 | a 256-bit digest: BLAKE3-256, or BLAKE2b-256 for older data |
| `LABEL_SIZE` | 262144 | one pool label (256 KiB) |
| `LABEL_GAP` | 65536 | gap before the first label |
| `UBERBLOCK_SLOTS` | 32 | ring slots per label |

`FormatError` names every refusal: `Short`, `BadMagic`, `BadKind`,
`BadLevel`, `BadCodec`, `BadHashAlg`, `BadFlag`, `BadCount`, `BadLength`,
`BadVersion`, `BadFeature`, `BadSize`, `BadKey`, `Reserved`, `Overflow`.

## 2. Labels and the uberblock

Each device carries four labels of 256 KiB: two after a 64 KiB gap at the
front, two at the end. A label begins with a pool label block and holds a
ring of 32 uberblocks of 4 KiB each. The first label is at byte 65,536 and
its ring at 69,632; the second label follows the first. The end labels are
placed from the device size rounded down to a whole block, so a device holds
the four only from 65,536 + 4 × 262,144 bytes (`MIN_DEVICE_BYTES`). The
geometry is `label_byte` and `ring_slot_byte` in `src/uberblock_ring.ritz`.

The pool label block is the first block of each label. It is written at
format time and on device change, never per transaction group. Its block
is `LABEL_BLOCK_SIZE = 4096` bytes (`src/label.ritz`):

| Offset | Width | Field | Notes |
|---:|---:|---|---|
| 0 | 8 | magic | `GOLIATH2` |
| 8 | 2 | version | 1 |
| 10 | 1 | hash id | the pool hash: 1 or 2 |
| 11 | 5 | reserved | zero |
| 16 | 8 | compatible features | an older reader may ignore them |
| 24 | 8 | read-only compatible features | an older reader may only read |
| 32 | 8 | incompatible features | an older reader must refuse |
| 40 | 16 | pool id | 128 random bits |
| 56 | 8 | device id | |
| 64 | 8 | device size | bytes, when the pool was formatted: its layout |
| 72 | 8 | chunk size | blocks |
| 80 | 32 | hash | under the label's hash id |
| 112 | 812 | machine-key keyslots | a sealed pool's keyslot record (section 12.1), or zero for none |
| 924 | 512 | TPM record | the machine key sealed by a TPM (section 12.1), or zero without `FEATURE_TPM` |

The block is zero past byte 1,436, and past 112 in a pool that is not sealed. `label_decode` refuses a short block, a
wrong magic (`BadMagic`) or version (`BadVersion`), a hash id other than
1 or 2, an incompatible feature bit this reader does not know
(`BadFeature`), a device smaller than
`MIN_DEVICE_BYTES` or past `i64` and a chunk size that is not a power of
two in [4,096, 131,072] blocks (16 MiB to the 512 MiB four bitmap pages
map) (`BadSize`), and a non-zero reserved byte. Compatible and read-only
compatible bits are returned, not judged: what an unknown one means for a
mount is the mount's decision. `label_encode` refuses the same labels.

Eight incompatible feature bits are defined. Bit 0 (`FEATURE_ENCRYPTION`):
the pool is sealed under a machine key (section 12). Bit 1
(`FEATURE_COMMIT_MARKERS`): the uberblock carries a commit marker per device
(below). `format` sets bit 1 on every new pool; a reader that does not know
it refuses the pool rather than misread an uberblock whose marker region it
takes for a non-zero reserved one. Bit 2 (`FEATURE_DATASETS`): the pool
holds, or once held, datasets beside the system one (section 6.1). It is
set when the first is made; a reader that does not know it would take their
blocks for leaked ones. Bit 3 (`FEATURE_SNAPSHOTS`): the same of snapshots
(section 6.2), whose blocks such a reader would free. Bit 4
(`FEATURE_SYSTEM_DATASETS`): a system dataset lies beside the root tree, its
nodes under the pool's keys or plain (section 6.1). Bit 5
(`FEATURE_CLONES`): a dataset may share blocks with the snapshot it was made
from (section 6.3), which a reader that does not know it would free. Bit 6
(`FEATURE_NODE_GROUPS`): each tree node names the group that wrote it
(section 5). `format` sets it on every new pool; one made before the bit
keeps nodes without it. Bit 7
(`FEATURE_TPM`): bytes 924 to 1,436 hold a TPM record, which such a reader
would refuse as non-zero reserved bytes; only a pool with bit 0 may have it.
Each of bits 1 to 6 is set before the first commit that needs it and never
cleared; bit 7 comes and goes with the record (`goliath2 tpm on`, `off`).

The hash is computed over all 4,096 bytes with the hash field zero, under
the hash id the label names, so a pool keeps verifying under the hash it
was formatted with and the id itself is covered. `label_seal` encodes and
stores the digest; `label_verify` returns the label only when it decodes
and the digest matches, and None for a blank, torn or rotted label, since
any of the four will do. A device none of whose labels verifies does not
mount, but it is not blank either while a label still has its magic or a
ring a state that verifies: `label_area` (`src/label_area.ritz`) tells such a
pool from four labels never written, and whoever formats devices unasked
must format only the latter.

**The pool hash.** A pool formatted by Goliath 2 hashes with BLAKE3-256,
hash id 2 (`HASH_ALG_DEFAULT`): every new block, the label and the
uberblock. BLAKE2b-256, hash id 1, stays readable, so a Ref may still name
it for data written or imported under it. Both come from `cryptosec`'s
hash API (`cryptosec.hash.hash_256`), keyed by the same ids.

The uberblock is the root of one committed state. Its block is
`UBERBLOCK_SIZE = 4096` bytes:

| Offset | Width | Field | Notes |
|---:|---:|---|---|
| 0 | 4 | magic | `0x32425547` (`GUB2`) |
| 4 | 2 | version | 1 |
| 6 | 2 | flags | bit 0: signed |
| 8 | 16 | pool id | |
| 24 | 8 | txg | transaction group |
| 32 | 8 | lineage | renewed when history is deliberately forked |
| 40 | 8 | configuration generation | counts changes to the device set |
| 48 | 2 | device count | at most 16 |
| 50 | 2 | bootstrap count | at most 8 |
| 52 | 4 | writer version | informational |
| 56 | 8 | time | nanoseconds, informational |
| 64 | 80 | root | the Edge (section 4) to the root tree |
| 144 | 128 | device set | 16 × u64 |
| 272 | 128 | bootstrap map | 8 × {device u64, block u64} |
| 400 | 80 | key table | the Edge to the machine key's key table (section 12.1); zero for a plain pool |
| 480 | 2 | table tail | the chunk table's blocks after its first |
| 482 | 6 | reserved | zero |
| 488 | 128 | commit markers | 16 × u64: entry i, the txg of the last group device-set entry i committed; zero without `FEATURE_COMMIT_MARKERS` |
| 616 | 344 | reserved | zero |
| 960 | 32 | hash | the pool hash, BLAKE3-256 |
| 992 | 64 | signature | optional Ed25519 over the hash |

The block is zero past byte 1,056. The hash is computed over all 4,096
bytes with the hash and signature fields zero, since the signature is made
over the hash; the writer hashes the encoded block and then stores the
digest (`uberblock_seal`), and the reader zeroes both fields in a copy,
hashes it and compares (`uberblock_verify`). `uberblock_decode` refuses a short block, a wrong magic or
version, an unknown flag bit, more devices or bootstrap entries than the
set holds, and a non-zero reserved region.

Group N is written to slot `N % 32` of every label on every device in the
set (`uberblock_slot`). `ring_commit` flushes every device, writes the
copies, and flushes again (steps 4 to 6 of section 8). It refuses a txg that
is not newer than the newest on disk, or whose slot holds one of the three
newest states (invariant I3). A commit cut part way leaves the set at the
new state, if one whole copy landed after the first flush, or at the state
before it; a retry with the same txg is allowed.

**Degraded commits and the commit marker.** A device is *present* for a
group when every write and flush of that group to it returned Ok, and
*absent* otherwise: missing or offline at mount, its labels not verifying
or naming another pool, or refusing a write or flush during the mount. A
group commits when at least one device holding a copy of every block it
writes is present; on a `Mirror(2)` that is either device. The group's
blocks, bitmap pages, chunk table and uberblock go to the present devices
only. A device that refuses a write or flush is absent from then until the
mount ends: nothing more is written to it, and the open group commits on
the survivor. Since a device takes the uberblock only after its own flush
returned Ok (steps 4 to 6 of section 8), an absent device never holds a
state some of whose blocks it lacks. When no device is present the mount
fails with `MountError.NoDevices`, and a commit with `StoreError.Io`.

The commit markers record, in every state, how far each device has got.
State T sets the marker of each device present for T to T, and carries
the marker of each absent device over from the state before it unchanged.
The newest state, read from any present device, so names each device that
missed groups and the last group it holds. A device is *behind* when its
marker is below the newest state's txg.

A behind device that returns (present at mount) is resilvered before the
mount writes anything: every block of the held states (section 8) whose
Place records `written` above the device's marker is copied to it from a
copy that verified in the walk of its state, and so are the bitmap pages, the chunk table
and the intent log blocks the newest state names, which carry no Place of
their own. A block written at or before the marker was on the device when
it last committed, and a block freed and reused since then carries the
newer `written`, so nothing else differs. A block that verified only on the
behind device stays as it is there: no copy is overwritten from one nothing
checked. Once the resilver is flushed the mount writes
the newest state again, to every present label, with the device's marker
advanced to it: the same txg, lineage and root, so the same state, and a
copy torn or left with the old markers only makes the next mount resilver
again, comparing before it writes. The full
resilver, every reachable block compared on every copy, is the scrub's
(section 8, G4).

A pool without `FEATURE_COMMIT_MARKERS`, written before the marker
existed, has zero in every entry, and its mount writes none. Each device's
marker is read as the txg of the newest state its own labels hold, which a
degraded commit leaves behind too, since an absent device takes no
uberblock. On a pool with markers the resilver takes the lower of the two,
so a device whose ring took a state its marker does not credit is still
resilvered (`device_since` in `src/pool_mount.ritz`). A pool without the
feature mounts and commits degraded as above, but its newest state does not
name an absent device: only the mount that sees it absent does.

A mount names the absent devices by device id (`PoolDevices.absent_ids`)
and counts what its resilver read and copied (`PoolDevices.resilvered`).
`goliath2 dump` prints each state's markers (`committed <device id>:<txg>`),
and `goliath2 check` reports an offline device (`Finding.Absent`), walks
the copies the present devices keep, and reports a present device whose
marker is behind the newest state (`Finding.Behind`) until a mount
resilvers it.

**Choosing a state at mount** (section 5.2):

1. Read every label of every device. Take the valid uberblock with the
   highest txg whose hash verifies.
2. A device whose newest uberblock has an older configuration generation,
   or that is missing from the newest device set, is stale: it is
   resilvered, never used as the source of truth, and never mounted alone
   without an explicit override that renews the lineage.
3. Two valid uberblocks with the same txg and different roots or lineages
   are a diverged pool. Mount refuses and reports both.
4. Verify the newest state's chunk table and bitmaps, and the tree of every
   held state (section 8).
5. If the uberblock verifies but one of those does not, and no second copy
   repairs it, mount the newest held state whose tree verifies, read-only.
   That is the newest state itself when only its table, a bitmap or an
   older state is damaged. Returning to read-write is an explicit rollback
   at the highest txg seen plus one, renewing the lineage. A torn uberblock
   simply fails its hash and is ignored; that is the ordinary crash case and
   is not a rollback.
6. If no held state's tree verifies but the newest state's root node does,
   mount the newest state read-only without the nodes no copy holds, and
   name them and the files and datasets that were under them. A read that
   needs a lost node is an I/O error, and so is a listing that would have to
   leave a name out; everything else reads. What the lost nodes reached is
   unknown, so nothing is written and no rollback returns from it. A lost
   root node is refused by name. Two copies that each lost a different node
   lose nothing together: every read is served, still read-only.

`ring_import` applies rules 1 and 3 over a device set and, given a bound
(`RingScan.older_than`), finds the older states rule 5 falls back to.
Rule 2 needs the device id of the pool label block and rule 4 the tree;
both sit above the ring.

## 3. Chunks

The pool's logical space is cut into chunks of a power-of-two size fixed
at format time (256 MiB by default, 16 MiB on small devices). The chunk
tree maps each chunk id to a chunk item. The item is 364 bytes:

| Offset | Width | Field |
|---:|---:|---|
| 0 | 1 | purpose: `Meta` 0, `Data` 1, `Log` 2, `System` 3 |
| 1 | 1 | profile: `Single` 0, `Dup` 1, `Mirror` 2 |
| 2 | 2 | mirror_n, copies for `Mirror`; 0 otherwise |
| 4 | 2 | stripe count, at most 4 |
| 6 | 2 | bitmap page count, at most 4 |
| 8 | 8 | free blocks |
| 16 | 8 | largest free run |
| 24 | 1 | state: `Active` 0, `Moving` 1, `Empty` 2 |
| 25 | 1 | shared, 0 or 1 |
| 26 | 2 | reserved, zero |
| 28 | 64 | stripes: 4 × {device u64, block u64} |
| 92 | 272 | bitmap pages: 4 × the 68-byte slot below |

Each bitmap page slot is:

| Offset | Width | Field |
|---:|---:|---|
| 0 | 8 | txg that wrote the page |
| 8 | 4 | key index, zero for a plain page |
| 12 | 8 | counter, the nonce; zero for a plain page |
| 20 | 32 | hash: the pool hash over the stored block |
| 52 | 16 | tag: the AEAD tag; zero for a plain page |

Only the first `stripe_count` stripes and first `bitmap_page_count` pages
are meaningful; the rest are zero. `chunk_checked` refuses a count past
the array, a `Dup` whose stripe count is not 2, a `Mirror` whose stripe
count is not `mirror_n`, a `Single` whose stripe count is not 1, a
`mirror_n` past 4, and an `Empty` chunk that still names a stripe.

The item's fields are the allocator's summary; the bitmap pages are
believed only when a slot matches the item exactly, which authenticates
them through the root hash. A stale or rotted slot is ignored and that
chunk's bitmap is rebuilt from the trees.

**Bitmap pages** (`src/chunk_bitmap.ritz`). Bit b is block b of the
chunk, set when the block is allocated. A page is one block of bits, least
significant bit first: block b is bit `b % 8` of byte `b / 8` of page
`b / 32768`, so a chunk has at most 4 pages (131,072 blocks). Bits past the
chunk's last block are zero. The chunk's first blocks hold the bitmap
twice: slot A is blocks `[0, pages)` and slot B is blocks
`[pages, 2 · pages)`. Those blocks are always allocated, so recording an
allocation never needs one. A commit writes a changed page into the slot
the current item does not name and records the page's txg and its pool
hash over the whole block. A load refuses a page whose hash matches
neither slot, a header block marked free, a pad bit set, and free and
largest-run counts that disagree with the pages.

A page is *sealed* when its slot's key index, counter or tag is non-zero
(section 12, F7). A sealed page is the 4,096-byte ciphertext of the bits
under the machine key named by the key index, with the counter as its
nonce; the tag sits in the slot, so the page stays one block. The hash is
over the ciphertext, so check and scrub verify a page without the key.
A pool with the encryption feature writes every page sealed under its
space key (section 12.1); `ChunkBitmap.load` given the key opens a sealed
page and refuses one whose tag does not verify (`Unsealed`), and given none
refuses a sealed page (`Sealed`) rather than read ciphertext as bits.

**The chunk table** (`src/chunk_table.ritz`). Until the chunk tree is
built, a pool's chunk items live in a run of 4 KiB blocks, as many as
its items take (at most 256, 2,880 items), that the uberblock's
bootstrap entries name, one entry per copy its chunk keeps, and whose
blocks past the first the uberblock's table tail counts: entry c is
the device and physical block of copy c, so a mount finds the table
before it knows where the copies are, and entry 0 is the table's logical
address:

| Offset | Width | Field |
|---:|---:|---|
| 0 | 4 | magic `0x32544347` (`GCT2`) |
| 4 | 2 | version, 2 |
| 6 | 2 | chunk count, at most 2,880 |
| 8 | 8 | txg that wrote the table |
| 16 | 32 | hash: the pool hash over the run with this field zero |
| 48 | 4 | key index, zero for a plain table |
| 52 | 4 | reserved, zero |
| 56 | 8 | counter, the nonce; zero for a plain table |
| 64 | 16 | tag: the AEAD tag over the items; zero for a plain table |
| 80 | 364 × count | chunk items, chunk 0 first |

The run is zero past the last item; a table of 11 items or fewer is one
block. `chunk_table_open` refuses a run whose hash does not verify
(`Hash`), a run of other than the blocks its count takes (`Length`), a txg other than the uberblock's
(`Stale`), a non-zero reserved field, a version other than 2 (version 1
held 252-byte items with no key fields, and G1's images are test images
that are not migrated), and a header, item or tail that does not decode.
A table whose key index, counter or tag is non-zero is sealed: bytes 80 to
the end of the run are ciphertext under the machine key, the header is
plaintext and authenticated with them, and the hash is over the stored run. The
associated data is the 80-byte header with the hash and bytes 48 to 80
zero, since those are filled in after sealing. A pool with the encryption
feature writes its table sealed; `chunk_table_open` given the machine key
opens it and refuses a tag that does not verify (`Key`), and given none
refuses a sealed one (`Sealed`). The table's run is allocated in its
chunk's bitmap like any other run, and a commit frees the run it replaces.

**A pool's layout** (`src/pool.ritz`). Logical block n is block n of the
device. Chunks start at block 144, just past the front labels, and are
laid out whole up to the end labels: 16 MiB chunks on a device with room
for fewer than four of 256 MiB, 256 MiB chunks otherwise. A chunk's
logical blocks start at its first stripe's block, and stripe s holds
block b at its own block plus b's offset in the chunk
(`src/chunk_map.ritz`); copy c of a block is stripe c of its chunk. On one
device with room for two chunk-sized regions the Meta chunk (chunk 0) is
`Dup`: its second stripe is the device's last region, which is then no
chunk of its own, so a 36 MiB device has one chunk and a 52 MiB one a
Meta and a Data chunk. Data chunks stay `Single`; a device with one
region keeps a `Single` Meta chunk. `ProfileKind.meta_copies` is what one
block of metadata costs a chunk: 2 for `Dup`. `format` writes
the four labels; allocates the chunk table and the tree's empty root leaf
from chunk 0 (so a fresh pool has its bitmap slots at blocks 144 and 145,
the table at 146 and the root node at 147); commits every bitmap page into
its chunk's item; writes the table; and commits txg 1 through the ring.
Every block is written to each copy its chunk keeps. A device past the
chunks the table holds is refused (`TooBig`); a disk is covered to
`POOL_MAX_BYTES` (720 GiB, 2,880 large chunks) and a bigger one at its
front, until the chunk tree lifts the table's limit.

A disk grown since its pool was formatted grows the pool at its next
read-write mount: each device's four labels are written at the places
its size now gives, so the end labels move to its new end (the label
keeps the size the pool was laid out for, which the key table's copies
are found by), and a `Data` chunk of the pool's
chunk size is added for each region past every one its chunks' stripes
use (the Dup copy's region included). The new chunks' bitmaps and the
longer table are written at the next commit; a crash before it leaves the
old table, and the next mount grows the pool again.

A single-device mount reconstructs deferred frees from the verified tree
of each retained state. It holds each extent's run, reading gang headers
to locate every piece, without reading the file payload. File reads,
`check` and scrub still verify payloads. Multi-device mounts also verify
records before using them as sources for a resilver. This requires no
change to the on-disk format.

`check` (`pool_check`) verifies every label and ring slot and, in each
copy (copy c of every block, or the last copy of a block whose chunk
keeps fewer, its faults left to that copy's walk), walks the tree of the
chosen state and of the held states before it (section 8), verifying
each node against its parent's Ref and level and each file record against
its Extent item's Ref. It opens the chunk table, loads each chunk's bitmap
and compares it with the runs those trees, their records and their tables
hold
(`ChunkBitmap.check`). Each fault is a `Finding` naming its device, or
for a node, record, table or bitmap its copy, with a `message()`
(`copy 0: node 147: hash mismatch`); the hosted `goliath2` tool exits 1
when there is any.

**Mirror(2).** `format` takes one device or two. On two, each device gets
its own labels (device ids 1 and 2) and every other block is the same on
both, at the same address: the chunks are laid out for the smaller
device, each chunk item is `Mirror` with `mirror_n` 2 and a stripe per
device, and the uberblock names both devices. A Mirror(2) stays writable
with one device absent (section 2, degraded commits): every block goes to
the present stripe only, and the absent device's stripe is brought back by
the resilver its commit marker bounds. `dump` prints the labels,
the valid ring slots, each chunk's use, profile and stripes and what each
space tier leaves of the pool (`--chunks`), and the tree in a stable text form (`test/snapshots/test_pool_dump_*`).

## 4. Pointers: Ref and Place

Every pointer to a tree node or a data record has two parts.

**Ref** is 56 bytes and is hashed as part of whatever holds it:

| Offset | Width | Field |
|---:|---:|---|
| 0 | 32 | hash of the stored bytes |
| 32 | 4 | stored length, bytes on the device |
| 36 | 4 | logical length, bytes after decompression and decryption |
| 40 | 1 | codec: `Raw` 0, `Lz4` 1 (see below) |
| 41 | 1 | hash algorithm: 1 = BLAKE2b-256, 2 = BLAKE3-256 |
| 42 | 2 | flags: bit 0 encrypted, bit 1 sealed |
| 44 | 4 | key index, zero unless encrypted |
| 48 | 8 | counter (nonce), zero unless encrypted |

**Place** is 24 bytes and is not hashed:

| Offset | Width | Field |
|---:|---:|---|
| 0 | 8 | logical block; the top bit marks a gang (4.1) |
| 8 | 8 | born: the txg in which this tree gained the reference |
| 16 | 8 | written: the txg in which the block reached the device |

An **Edge** is a Ref followed by a Place, 80 bytes, the whole pointer a
parent holds.

`ref_decode` refuses an unknown codec, a hash id other than 1 or 2,
unknown flag bits, a `Raw` Ref whose stored and logical lengths differ, an `Lz4` Ref
whose stored length exceeds its logical length, a zero stored or logical
length, and a key index or counter that is non-zero while the encrypted
flag is clear. `place_decode` is structural. A wrong Place can make a read
fail verification; it cannot make a read return wrong bytes, because
nothing is believed until the bytes hash to the Ref.

**Codec `Lz4` is an id, not a codec of stage 0.** The decoders accept
codec 1 and check its lengths (stored no longer than logical), so the
layout is final, but no structure in stage 0 is compressed and Goliath has
no LZ4 encoder or decoder: LZ4 arrives with stage 3 (proposal section 14),
from a freestanding `squeeze` (proposal section 11). Until then
`node_open` refuses an `Lz4` node (`BlockFault.Compressed`) and nothing
writes one. Stage 0's codec list, the structures that each have a layout
test and a fuzz target, is: Ref, Place and Edge; the gang header; the chunk
item; the Extent key and the record; the tree node; the uberblock; the pool label.

### 4.1 Gangs

When no free run is long enough for a block (a node or a record), the
block is stored as a **gang**: its bytes are cut into pieces, each a run,
and one header block lists the pieces in order (`src/gang.ritz`). The
Place's address names the header with its top bit (`GANG_BIT`) set; the Ref
is unchanged and still hashes the block's bytes as one, so a read believes
the reassembled pieces only when they hash to it, and fragmentation changes
no hash. The allocator tries one run first, then halves the piece length
down to a single block (`place_alloc`), so a block fails for want of space
only when the free blocks cannot hold it and its header: a fragmented pool
never gives a false `NoSpace`.

The header is one block, integers little-endian:

| Offset | Width | Field |
|---:|---:|---|
| 0 | 4 | magic `0x474E4147` (`GANG`) |
| 4 | 2 | piece count, 1 to 256 (`GANG_MAX_PIECES`, a 1 MiB record in single blocks) |
| 6 | 1 | hash algorithm of the header's own hash: 1 or 2 |
| 7 | 1 | reserved, zero |
| 8 | 4 | blocks: the block's length, the sum of the pieces |
| 12 | 4 | reserved, zero |
| 16 | 12 each | pieces: address u64 (top bit clear), blocks u32 (non-zero) |
| ... | | zero up to 4064 |
| 4064 | 32 | hash of bytes [0, 4064) |

`GangHeader.decode` refuses a wrong magic, a count of 0 or past 256, an unknown
hash id, a header that does not hash to its trailer, a set reserved byte or
a non-zero byte past the pieces, an empty piece or one with the top bit
set, and a blocks field the pieces do not add up to; a reader also refuses
a gang whose blocks are not the length the Ref implies. Because the header
carries its own hash, a rotted header is refused rather than followed: a
read never assembles, and a free never releases, a run the header did not
list. The header and every piece are written before the root that reaches
them, like any block; a free (section 8) reads the header and releases the
header and every piece through the same deferred path as a plain run, and
`check` holds each piece and the header as reached.

On a mirror every device holds the same header and pieces at the same
addresses. A read takes each device's copy whole, its header and then its
pieces, and believes it only when the reassembled bytes hash to the Ref; a
copy whose header does not verify is a `Gang` finding. Its repair rewrites
the header and every piece in place on that device, from the first device
whose header verifies and the bytes that did. A write or a free reads the
header from the first device on which it verifies.

## 5. Tree nodes

A node is 16 KiB (`NODE_SIZE`):

```text
| header 32 B | body, [compressed] items | Places | trailer 32 B |
|<--------- covered by the parent's Ref ->|        |<-- not hashed -->|
```

Header, integers little-endian:

| Offset | Width | Field |
|---:|---:|---|
| 0 | 4 | magic `0x324E4C47` (`GLN2`) |
| 4 | 1 | tree kind |
| 5 | 1 | level, 0 for a leaf, below 8 |
| 6 | 2 | item count, at most 1024 |
| 8 | 4 | body length, raw |
| 12 | 4 | stored body length, on the device |
| 16 | 1 | codec: `Raw` 0 or `Lz4` 1 |
| 17 | 1 | flags: bit 0 *encrypted* (section 12, F2) |
| 18 | 2 | reserved, zero |
| 20 | 4 | reserved, zero |
| 24 | 8 | the group that wrote the node (`FEATURE_NODE_GROUPS`); zero in a pool without the bit |

The parent's Ref does not cover a node's Places, so two nodes with the same
items would hash alike wherever their children lie, and a stale copy that a
lost flush left at the newer one's address would pass for it and lead the
read to blocks used again since. The group in the header tells them apart.
A tree names it in every node or in none, as its root does.

Tree kinds: `Root` 1, `Chunk` 2, `Dataset` 3, `Refcount` 4, `Object` 5.

The body begins at byte 32 and is `stored_body_len` bytes: sorted items.
An internal node's item is (key, Ref); a leaf's item is (key, value), and
a value that points at data holds a Ref. The item encoding belongs to the
tree; the engine's (`src/tree_body.ritz`) is, integers little-endian:

| Item | Layout |
|---|---|
| leaf | key length u16, value length u16, key, value |
| internal | key length u16, key, Ref (56 bytes) |

Keys are at most 255 bytes and compare byte by byte, a key before every
longer key it prefixes. An item and its Place take at most a quarter of a
node (`TREE_ITEM_MAX`, 4,096 bytes), so a split always leaves both halves
inside a node. An internal item's key is the separator: no key in that
child's subtree sorts below it. A leaf value holds no Ref the tree itself
follows, so a leaf's Places are zero and a non-zero one is refused.
`decode_leaf_body` and `decode_branch_body` refuse an item past the body,
a key too long, an item too big, keys that do not strictly increase,
bytes after the last item, and (for a leaf) a non-zero Place.

The Places follow the body: `count` × 24-byte Place, one per Ref in the
body, in order. Body and Places are written in one device write, so a
Place is always the one written with its body.

The trailer begins after the Places and is 32 bytes: the node's own
address (u64), a 128-bit check over the Places and trailer, and 8 reserved
bytes. The check is the first 16 bytes of the node's hash (its Ref's hash
id) over the Places and the address field (`src/tree_block.ritz`). The parent's Ref covers the
header and the body, not the Places or the trailer; its stored length is
the header and stored body, `32 + stored_body_len` bytes.

`decode_node_header` refuses a short block, a wrong magic, an unknown
kind, a level of 8 or more, a count past 1024, a raw or stored body
length past the node, an unknown codec, a `Raw` node whose two lengths
differ (or, encrypted, a stored length other than the raw length, the
16-byte tag and a 56-byte Ref copy per child of a branch, or, in a leaf of
a dataset beside the system one, an 80-byte Edge copy per Extent item), an `Lz4` node
whose stored length exceeds its raw length, any flag other than bit 0, and
any non-zero reserved byte. A node whose flag disagrees with its parent
Ref's encrypted flag is refused (`BlockFault.Flag`). `decode_node` additionally refuses a node
whose total length exceeds 16 KiB or runs past the bytes given, and a
non-zero trailer reserved field. The reader refuses a child whose level is
not exactly one below its parent's, or whose first key is below the
parent's separator; with the hash, that makes a cycle or an unbounded
descent impossible to construct.

## 6. The trees and dataset keys

| Tree | Key | Value |
|---|---|---|
| Root | fixed ids | Pointers to the other trees; pool properties and feature flags |
| Root | dataset id | dataset record: kind, root pointer, origin snapshot, creation txg, properties, usage, high-water marks, intent-log head |
| Root | (parent dataset, name hash) | dataset id (the dataset namespace) |
| Root | (dataset, snapshot, segment) | deadlist segments |
| Root | (txg, sequence) | deferred frees |
| Root | (dataset, inode, offset) | damage records |
| Root | key family id | key table: key index to (generation, salt) |
| Root | (dataset, member key id) | member slot: the dataset's master key sealed to a member |
| Root | scrub and move cursors | progress of background work |
| Chunk | chunk id; (device, block) | chunk items; device space |
| Dataset | (object, kind, offset) | everything in one dataset |
| Refcount | address | extra references to a shared record |
| Object | content id | (dataset, inode) of a sealed object, a hint |

The table is the whole design. This revision encodes the root and dataset
trees as section 6.1 says, snapshots and their deadlists as section 6.2
does, clones as 6.3 and the boot item as 6.4: the root tree is the system
dataset's own tree, and deferred frees, usage and the chunk, refcount and
object trees take their items when their cards land.

A dataset-tree key is (object u64, kind u8, offset u64), 17 bytes,
big-endian, so byte order is key order. The byte layout implemented by
`src/record.ritz` is: object at 0, kind at 8, offset at 9. Values from
the proposal (5.7):

| Kind | Value |
|---|---|
| Inode | type, mode, uid, gid, link count, size, bytes used, record size, flags, four timestamps, change stamp, parent (directories), inline bytes |
| Parent | (parent ino, name): one item per link |
| Xattr | (name, value); a large value is a pointer |
| Dirent | (name, child ino, child type) |
| Extent | the record's Edge (section 7); a missing key is a hole |
| Orphan | unlinked while open, or being reaped |
| Intent | a truncate or clone in progress |
| Usage | per-project or per-user usage, when enabled |

`Inode` is kind 1, `Parent` kind 2, `Dirent` kind 4 and `Extent` kind 5.
The intent log's head is kind 6, the one item keyed (0, 6, 0): object 0 is
the dataset itself, since no inode is 0 (section 8, "The intent log").
`Orphan` is kind 7, keyed (0, 7, ino) with an empty value. A damage
record is kind 8 ("Damage records", below). The dataset record (F6,
section 12.2) is kind 9, the one item keyed (0, 9, 0), present only in a
keyed dataset. A dataset that holds it mounts locked and is unlocked only
by a key whose check matches and whose MAC the record carries (proposal
6.16, "Loading, unloading and a locked dataset"). `Intent` is kind 10, keyed (0, 10, ino); its
value (`src/intent.ritz`) is 16 bytes: the intent's kind at 0 (u8; 1 is
Truncate), seven reserved zero bytes, and at 8 the first record index
still to drop (u64, little-endian). A value of another length, an unknown
kind or a reserved byte set is refused. `Scrub` is kind 11, the one item
keyed (0, 11, 0): the cursor of a scrub pass in progress ("Scrub", below).
Kinds 12 to 16 are a shared dataset's and a drop box's items ("Share
items", below). `Reseal` is kind 19, the one item keyed (0, 19, 0) in a
dataset a graft brought records into (section 6.1, "Grafting a
directory"); its value (`src/graft.ritz`) is 24 bytes: version u64 (1),
then the next record to seal again, its inode u64 and index u64. The other kinds take their numbers when the dataset tree
first encodes them, and that change adds them to this table.

**Share items** (`src/share.ritz`, proposal 6.16 "How a master key is
stored" and "Rotation"). Each is of object 0, its key (0, kind, offset)
17 bytes, big-endian; integers in values are little-endian, and every
value starts with a version u16 (1) that a reader checks. They are read
while the dataset is locked, and a drop box's entries are written then.

| Kind | Key offset | Value |
|---|---|---|
| 12 Share head | 0 | version u16, reserved u16 (zero): 4 bytes. The key generation is the dataset record's |
| 13 Member slot | the member's X25519 public key, first 8 bytes | version u16, reserved u16, generation u32, the public key (32), and the master key sealed to it (80): 120 bytes |
| 14 Drop slot | 0 | version u16, reserved u16 and u32 (zero), the drop public key (32), a nonce (12), the drop private key under the wrap key (32) and its tag (16): 100 bytes |
| 15 Drop entry | seq × 65,536 + part | part 0: version u16, name length u16, parts u32, size u64, the entry's data key sealed to the drop key (80), the name under the data key and its tag. Parts 1 to `parts`: up to 3,968 bytes of the entry under the data key, and its tag |
| 16 Re-key cursor | 0 | version u16, reserved u16, the generation being retired u32, the next record's inode u64 and index u64: 24 bytes |

A sealed key is a `cryptosec.sealed_box`: the sender's ephemeral X25519
public key (32), the ciphertext, and the ChaCha20-Poly1305 tag (16), under
a key HKDF-SHA256 derives from the shared secret, salted with both public
keys. A member slot's associated data is `goliath2 member slot 1`, the
generation and the member's public key. The drop private key is wrapped
under HKDF-SHA256 of the master key, salted with the drop public key, info
`goliath2 drop key 1`, with the drop public key as associated data. A drop
entry's name is sealed with nonce 0 and part *i* with nonce *i*, each under
the entry's own data key, with the entry's sequence number in the
associated data.

Removing a member deletes its slot, seals a new master key of the next
generation to every member left, rewraps the drop private key under it,
gives it to the dataset record with the retiring key (section 12.2), loads
it under a new entry and starts the re-key cursor, all in one commit. Each
re-key step writes the records after the cursor again, under the data key
loaded now, and moves the cursor in the same commit; the last step removes
it, drops the retiring key and loads the key under a new entry. A member is
not removed while a pass runs (`ShareError.Rotating`). A locked dataset whose intent log holds operations takes no drop entry
(`VolumeError.ReplayDue`): the log replays on the state it was made on.

**Damage records.** A file record no copy holds (every copy failed to
read, hash or, for a gang, verify its header) is damage. The read that
meets it returns no bytes: it fails `FileError.Damaged`, naming the inode,
the record and why, and records the range in the open group, once, in the
file's own dataset. A damage record is keyed
(0, 8, ino, record index): object 0 is the dataset, as for Orphan items,
and the key is 25 bytes, big-endian, so the records of a dataset lie in
one run after its orphans. Its value is 25 bytes, little-endian
(`src/damage.ritz`):

| Offset | Width | Field |
|---:|---:|---|
| 0 | 8 | offset: the record's first byte in the file |
| 8 | 8 | the record's address, as its Place held it |
| 16 | 8 | the group that wrote the record |
| 24 | 1 | why: `Unreadable` 1, `Mismatch` 2, `Gang` 3 |

Any change that replaces the record (a write of the whole record, a
truncate at or below its start, the reaper dropping an unlinked file's
records) clears its damage record in the same group. A partial write into
a damaged record needs its old bytes, so it fails `Damaged` and changes
nothing. Damage never takes the pool offline: a mount does not refuse a
state whose file records fail to verify, only one whose tree does.
Replay records the damage an operation meets and carries on (section 8).
`goliath2 damage` lists the records by path, through the Parent items of
the file and each directory above it, and `goliath2 check` reports each
once (`Damaged`), and one that does not decode (`DamageRecord`).

**Scrub.** A scrub (`src/scrub.ritz`) is the pool walk of `pool_check`
(`src/pool_walk.ritz`) on a mounted pool, a budget of blocks a step. In
each copy it reads every node, file record, gang, table, intent log block
and bitmap page the held states reach, each against what names it, and
reports what `pool_check` would. A copy that does not verify is rewritten
in place, by the next commit, from a copy that does; a tree node no copy
of which verifies is made again from the mounted tree when it is in memory
there, and written only when the result verifies against the Ref that names
it, else it is counted lost, and one the newest state holds is reported by
the inodes whose items it held (`src/lost.ritz`); a record no copy of which
verifies is recorded as damage while its file still holds it (one only an
older state holds, replaced or unlinked since, is no file's damage, and the
pass goes on; one only a snapshot holds, a clone's shared one too, is
counted lost); a bitmap page that does not load is
written again, every page of its chunk into its other slot; and a bitmap
that lacks a block the held states reach is given it. A bitmap holding a
block nothing reaches is reported and left. After each step the cursor
and the pass's totals are written to the Scrub item in the open group, so
the next commit keeps them with the repairs, and a pass ends by removing
it. A pass resumes from the item after a remount: a cursor in the newest
state continues in the newest state then, and what a commit replaced
behind it is that commit's to have verified; a cursor in an older state
continues there, among the states older than the copy's walk began at. A
spot that no longer exists (the tree changed around it) starts its copy
again. The value is little-endian, 115 bytes and the key:

| Offset | Width | Field |
|---:|---:|---|
| 0 | 8 | copy: the stripe being walked |
| 8 | 8 | the txg of the state the spot is in |
| 16 | 8 | since: the newest txg when the copy's walk began |
| 24 | 1 | spot: Table 0, KeyTable 1, Root 2, Node 3, Item 4, Log 5, Bitmap 6, End 7 |
| 25 | 8 | the spot's level (Node), log block (Log) or chunk (Bitmap) |
| 33 | 8 | blocks visited |
| 41 | 8 | bytes visited |
| 49 | 16 | copies repaired, on device 0 and device 1 |
| 65 | 8 | nodes and log blocks no copy of which verifies and memory does not hold, and such records of locked datasets and of snapshots |
| 73 | 8 | records recorded as damage |
| 81 | 8 | chunk bitmaps rewritten or given blocks |
| 89 | 8 | restarts: copies whose walk began again |
| 97 | 2 | key length |
| 99 | 8 | the dataset whose tree or log the spot is in; 0 for others |
| 107 | 8 | the group that took the snapshot of it the spot is in; 0 for the dataset itself |
| 115 | n | the tree key of a Node or Item spot |

A value that does not decode starts a new pass. `goliath2 scrub` runs a
pass to its end, commits, and prints what it found, the copies it repaired
by device and the damage by path. A mounted kernel steps one in the
background (harland `docs/PERSISTENT_TREE.md`, "Scrub and damage").

`goliath2 locate IMAGE [IMAGE] PATH` (`src/locate.ritz`) prints the byte
each copy of a file's blocks starts at on its device, a line each: `inode
copy C device D byte N` for the tree node holding its inode, then `record I
copy C device D byte N` for each record (a gang by its header). It ties a
device's own error report to a file, and lets a test damage one copy and no
other.

Unlinking the last name of a file or symbolic link sets its link count to
zero and adds its Orphan item in the same group; the inode keeps its bytes
and records, so a handle open on it reads on. Each group, before it
closes, the reaper (`src/reaper.ritz`) takes the orphans in key order and
drops their Extent items and records, at most `REAP_RECORDS` a group, lowest
index first; the group that drops an object's last record also removes its
other items and its Orphan item. An orphan an open handle holds is passed
over until the last close. Open handles live in memory only, so after a
crash or an unmount the mount finds every orphan by key and the reaper
carries on. Replaying an unlink from the intent log leaves the orphan for
the reaper.

A truncate that cuts a file of records sets its size and rewrites the
record that straddles the new end in its group, and leaves the records
wholly past the end to the reaper behind an Intent item naming the first
of them (a pending drop's lower start wins). The reaper drops them from
the same `REAP_RECORDS` budget, before any orphan's, lowest index first,
taking their bytes off the inode's bytes used; the group that drops the
last removes the Intent item. Until then a write or a truncate that would
reach a record still to drop is refused `FileError.Busy`, which a Volume
waits out by committing, and a Volume opens only once no Intent item is
left. Reads stop at the size, so a dropped record never shows. Replaying a
truncate from the intent log writes the same Intent item. `pool_check`
reports an inode with no link and no Orphan item (`Unreaped`: nothing
reaches it to reap) and an Orphan item that names no unlinked inode
(`Orphan`).

A Dirent item is keyed (directory, 4, name hash) and a Parent item
(child, 2, offset), the offset being the name hash plus the parent
directory's inode number times `0x9E3779B97F4A7C15`, wrapping. Both values
are a bucket: one or more entries, each `name_len u8, name, ino u64 LE,
kind u8` (`src/bucket.ritz`), so names whose hashes collide share an item
and are told apart by their bytes. A Dirent entry's ino and kind are the
child's; a Parent entry's are the directory's, with kind `Directory`. A
bucket fits one tree item; an add that would pass it is refused (`Full`).
`readdir` lists a directory by key order, which is hash order, whole items
at a time, and its cursor is a name hash. A directory has link count 1 and
its parent inode in its header (the root's is zero). `rename` replaces a
target of the same kind (a directory only when empty), refuses to move a
directory below itself, and changes nothing when both names are the same
inode (`src/directory.ritz`).

An Inode item's key is (ino, 1, 0): its offset is zero, and a non-zero
offset is refused (`Reserved`). Its value is a 96-byte header, integers
little-endian, followed by the inline bytes (`src/inode.ritz`):

| Offset | Width | Field |
|---:|---:|---|
| 0 | 1 | type: `File` 1, `Directory` 2, `Symlink` 3 |
| 1 | 1 | reserved, zero |
| 2 | 2 | inline length, at most 3,072 |
| 4 | 4 | mode: permission bits only, within `0xFFF` |
| 8 | 4 | uid |
| 12 | 4 | gid |
| 16 | 4 | link count |
| 20 | 2 | flags, zero |
| 22 | 2 | reserved, zero |
| 24 | 4 | record size, zero while the data is inline |
| 28 | 4 | reserved, zero |
| 32 | 8 | size, bytes |
| 40 | 8 | bytes used |
| 48 | 8 | access time |
| 56 | 8 | modify time |
| 64 | 8 | change time |
| 72 | 8 | birth time |
| 80 | 8 | change stamp |
| 88 | 8 | parent inode (a directory's), zero otherwise |
| 96 | n | the inline bytes, n = inline length |

`inode_decode` refuses a value shorter than the header (`Short`), an
unknown type (`BadKind`), a non-zero reserved byte or a mode bit outside
`0xFFF` (`Reserved`), a non-zero flag (`BadFlag`), an inline length past
3,072 or bytes after the inline bytes (`BadLength`), fewer bytes than the
inline length names (`Short`), and an inode whose record size and inline
bytes disagree: with record size zero its size is its inline length
(`BadSize`); with a record size, that size is valid (section 7) and there
are no inline bytes (`BadLength`). `inode_encode` refuses the same inodes.

The root directory is inode 1. Inode numbers come from a dataset counter
and are never reused. An inode is a regular file, a directory or a
symbolic link, and a file may have several hard links (Parent items);
named pipes, sockets and device nodes are not stored (decision 11).

A name is 1 to 255 bytes with no `/` and no NUL; `.` and `..` are never
stored. A dataset's name policy is fixed at creation: `bytes` (any bytes;
the server default) or `utf8-fold` (valid UTF-8, lookup ignores case
under a pinned folding table; the desktop-home default) (decision 9). Timestamps are signed 64-bit nanoseconds.
The change stamp is drawn from a dataset-wide counter on every change and
never repeats; rollback restores content but keeps the change-stamp and
inode high-water marks, so a stamp or inode number seen before a rollback
is never issued again. The name hash is SipHash-2-4 keyed per dataset, and
is also the `readdir` cursor.

### 6.1 The datasets of one pool

The uberblock's root Edge names the root tree, which is the tree of the
system dataset, id 0, as well: a pool with no other dataset is laid out as
one always was. Every other dataset is a tree of its own, of one of two
kinds. A **user** dataset is made with its key and never without one: its
nodes, file records and log records are sealed under keys derived from that
key (section 12.2), so nothing of it but the items below can be read or
changed while the key is away. A **system** dataset holds a system tree
beside the root tree and takes no key: its nodes, file records and log
records are under the pool's machine key when it has one, as the root tree's
are, and plain when it has none. It is never locked. What the pool
must find without the key is in the root tree, under object 0
(`src/dataset_item.ritz`; integers in keys big-endian, in values
little-endian):

| Kind | Key | Value |
|---|---|---|
| 17 Dataset record | (0, 17, id u64): 17 bytes | version u16 (1, or 2 for a clone), kind u8 (0 system, 1 user), 5 reserved zero bytes, the group that made it u64, the Edge of its tree's root (80): 96 bytes. Version 2 goes on with the snapshot it is a clone of, that one's dataset u64 and group u64: 112 bytes (section 6.3) |
| 17 Public item | (0, 17, id u64, kind u8, offset u64): 26 bytes | the dataset's own item (0, kind, offset), its value unchanged: the log head (6), the key record (9) and the share items (12 to 16) |
| 18 Name | (0, 18, parent u64, name hash u64): 25 bytes | the dataset's id u64, then its name (at least one byte) |

A dataset's record sorts just before its public items. The name hash is the
root directory's (section 6, "The name hash"), the parent is 0 in this
revision, and two names of one hash are not both taken
(`TxgError.NameTaken`). An id is one past the highest in the root tree. A
record of another version, a length that is not its version's, an unknown
kind, a reserved byte set, a bad Edge or an origin that is a snapshot of
dataset 0 or of group 0 is refused, and check names the node that holds it
(`Finding.Dataset`).

A **commit** covers every system dataset and every other whose key is
loaded: each changed tree is
written, children first, and its record stored with the new root Edge; then
the root tree is written and the uberblock names it. One uberblock
therefore commits all of them or none. Creating a dataset stores its name,
record, key record and log head in one group. Destroying one, which needs
no key, frees every block its tree and its log reach and removes its items
in one group.

**Walks without the key.** Mount, check, scrub and destroy follow a sealed
tree by the plaintext copies its nodes carry (section 12, F2): a branch's
Ref copies, and in a leaf an Edge copy for each Extent item, which is how
they reach the file records. The nodes of a system dataset of a plain pool
have no copies and are read as they are; a plain node in a dataset that must
be sealed is a damaged one, and so is a sealed node in one that must be
plain. A walk goes over the root tree and its log,
then each dataset's tree and log in id order, its snapshots' trees after
them (section 6.2). It verifies every block of a
locked dataset and can mend a copy from another. What it cannot do is name
the file a lost record or node is of: that is in the leaf's sealed part.
While the dataset's key is loaded, scrub opens the leaf with it and notes a
lost record as damage of its file in that step. While it is not, scrub
counts the record lost and reports the dataset alone, and the first read of
it, with the key, notes the damage.

**What the disk may not say.** On a pool without the machine key the root
tree is plain, so these items are whatever the last writer of the disk left
there. The walk of a state believes none of the following, and the state is
damaged, so a mount does not open it for writing:

- a block claimed by two datasets of one state, or by a tree and a log,
  whole or in part (`Finding.Shared`); a dataset and its own snapshots are
  one claimant;
- a dataset with two names, or a name of the system dataset
  (`Finding.DatasetName`), which a lookup refuses too;
- a root written after the state that names it (`Finding.Dataset`): the
  replay of its log would skip what was synced.

Destroy also refuses a tree that names a block twice or one that is not
allocated, changing nothing. What a pool without a trusted root cannot tell
is an older state of a dataset put back whole: every byte of it is one the
key holder wrote.

A pool whose first dataset beside the system one is about to be made sets
label feature bit 2 (`FEATURE_DATASETS`, section 2) first.

**Grafting a directory** (`Volume.graft`, `src/graft.ritz`). A directory
of the system dataset moves into the same directory of a keyed dataset
without its bytes being written again: every item of each object below it
(inode, links, entries, extents, damage and intent items) is removed from
the system tree and inserted in the dataset's under a new inode number,
the directory's own entries merged into the one the dataset has (a plain
entry replaces the dataset's of the same name; one only the dataset has
stays). It runs in one group, so a state holds the directory on one side or
the other, and it is refused, nothing changed, while a file below it is
open or has a name outside it. Its cost is the nodes it dirties, so it is
priced by doing it and dropped from the open group when the pool has no
room for them. The records keep the seal they were written under, the
machine key's or none: the graft stores the `Reseal` item, and while the
dataset holds it, the dataset reads those records as the system dataset
would, beside its own. A background pass seals them again under the
dataset's key a few at a time, moves the item's cursor at each step, and
removes the item when none is left. The walk of each state (below) judges
the blocks of that state only, since a graft hands them from one dataset
to another between two states.

### 6.2 Snapshots of a dataset

A snapshot is a dataset's committed root, kept. It is named by its dataset
and the group that took it, `taken`, which its record is committed in: it
holds each block that tree reaches, every reference of which was born
before `taken`. The system dataset takes none. Both items are in the root
tree under object 0 (`src/snapshot_item.ritz`; integers in keys big-endian,
in values little-endian):

| Kind | Key | Value |
|---|---|---|
| 20 Snapshot record | (0, 20, dataset u64, taken u64): 25 bytes | version u16 (1), state u8 (0 living, 1 dying), 5 reserved zero bytes, the entries of its deadlist u64, the Edge of the root it keeps (80), then its name, 1 to 255 bytes |
| 21 Deadlist segment | (0, 21, dataset u64, taken u64, segment u64): 33 bytes | version u16 (1), count u16 (1 to 128), 4 reserved zero bytes, then count entries of 20 bytes: address u64, born u64, blocks u32 |

Segments count from 0 and every one but the last is full. A value of
another version or length, an unknown state, a reserved byte set, a bad
Edge or an entry of no blocks is refused.

**The rule.** A dataset drops a reference when its tree stops pointing at a
block, a node or a file record. Born in or after the group that took the
dataset's newest living snapshot, the block is freed as in a dataset without
one. Born before it, that snapshot holds the block: the reference goes on
that snapshot's deadlist, in the group that dropped it. A deadlist is
therefore what its snapshot holds and nothing newer does. Of what is on it,
an entry born before the next older living snapshot is held by that one
too.

**Taking one** (`Volume.take_snapshot`) commits the dataset, then stores the
record in the next group: one item, and no block of the dataset is written.
**Reading one** (`Volume.open_snapshot`) needs the dataset's key and gives a
dataset whose every change is refused `ReadOnly`.

**Destroying one** (`Volume.destroy_snapshot`) needs no key. Its record is
marked dying and committed; its tree is read no more, and it is no longer
the snapshot anything is kept for. Then its deadlist is taken from its end,
a segment a step and at most 8 steps a group: an entry born before the next
older living snapshot moves to that one's deadlist, every other is freed.
The group that takes the last segment removes the record. Each step leaves
the record's count true, so a cut goes on from there: every commit of a
mount does steps while a dying snapshot is left. The cost is that of the
deadlist, not of the snapshot's tree. `destroy_dataset` is refused while the
dataset has a snapshot (`VolumeError.HasSnapshots`).

**What the walk checks.** After a dataset's log the walk goes over the tree
of each living snapshot, newest first, skipping what a newer one holds. The
tree of a dying one may name blocks freed already and is not walked; what is
left of it is what its deadlist names. In the newest state every deadlist is
then checked, and these are findings:

- a record or segment that does not decode, or a record of the system
  dataset, of a dataset that is not there, of a group the state has not
  reached or of a root not older than the group that took it
  (`Finding.Snapshot`, `Finding.Deadlist`);
- a deadlist longer or shorter than its record says (`Finding.Torn`);
- an entry of a block named twice, one the dataset or a newer snapshot still
  holds, or one a living snapshot does not hold; one whose address, length or
  birth is not what the tree holding the block says; one no tree holds that
  was born before an older living snapshot, or not before its own; and, in
  every held state, one longer than any block or outside every chunk
  (`Finding.Dead`);
- blocks only snapshots hold that no deadlist names (`Finding.Unlisted`).
  They would stay allocated once the snapshots are gone; nothing would be
  freed early, so a mount still opens the state.

**Limits.** What a snapshot holds is never written again, so its keys must
stay:

- while a dataset has a snapshot its key is not rotated (`HasSnapshots`),
  and none is taken during a rotation (`Keys(Rotating)`) or while records of
  a graft wait for the dataset's key (`GraftPending`). A record a graft
  brings is born in the graft's group;
- the key table keeps every entry a snapshot names (section 12.2, "The table
  stays short"), and a snapshot that would leave the table with 48 entries
  or more after that is refused (`SnapshotKeys`).

### 6.3 Clones

A clone is a dataset whose first root is a snapshot's. That snapshot is its
**origin**: its record is of version 2 and names it, for as long as the
clone lives. A clone is of its origin's kind, has a higher id than the
origin's dataset, and may have snapshots, and so clones, of its own.

**Making one** (`Volume.clone_snapshot`) stores a name, a record, a log head
and, for a user's, a key record, in one group. No file record is written,
and of the snapshot's nodes only copies of those the new items change.

**The rule.** A reference in a clone born before its origin's group is the
origin's; one born in or after that group is the clone's own. The clone
drops its own as section 6.2 says. One of the origin's it only forgets: the
block is not freed, and is put on no deadlist. The origin holds it, and
cannot go while the clone names it, so there is nothing to remember: when
the origin is destroyed, no clone is left. (A promote, which would let the
origin's dataset go first, would need those entries; it can find them by
comparing the two trees.)

- Destroying a clone frees what it wrote and leaves its origin whole.
- `destroy_snapshot` is refused while the snapshot has a clone
  (`VolumeError.HasClones`), found by going over the dataset records; so its
  dataset stays too (`HasSnapshots`).

**A user's clone** opens with its origin's key alone. Its key record is a
copy of the origin's, of the same key family, with one more entry (section
12.2). It takes none of the origin's share items: whoever is to open it is
given it anew. Its key is not rotated (`VolumeError.IsClone`), since the
blocks it shares are never sealed again.

**What the walk checks.** The walk goes over datasets in id order, so a
clone's origin before the clone. In the clone's tree it passes over each
reference born before the origin. These are findings:

- an origin that is no living snapshot, is of a dataset of another kind or
  of no lower id, or was taken in or after the group that made the clone
  (`Finding.Dataset`);
- a block passed over that no tree of the clone's line of origins holds
  (`Finding.Borrowed`): the pool may give it to another. This is not judged
  when a node on the way did not read;
- an entry on the deadlist of a clone's snapshot that is the origin's
  (`Finding.Dead`), which is refused before it is freed as well.

### 6.4 The boot item

Which system dataset a boot runs from is one item of the root tree, key
(0, 22, 0), 17 bytes (`BootItem`, `src/dataset_item.ritz`; integers
little-endian):

| Offset | Width | Field |
|---:|---:|---|
| 0 | 2 | version, 1 |
| 2 | 1 | flags: 1 when there is a fallback |
| 3 | 1 | the current dataset's trial: 0 settled, 1 due, 2 running |
| 4 | 4 | reserved, zero |
| 8 | 8 | the current dataset's id |
| 16 | 8 | the fallback's id, zero without one |

Id 0 is the root tree. A pool without the item boots its root tree and has
no fallback, so a pool made before this item boots as it did. A value of
another length or version, an unknown flag or trial, a reserved byte set, or
a trial or fallback id without the fallback's flag is refused.

A dataset is on trial until a boot of it has reported success. The switch to
a new one stores it with its trial due; the boot that tries it stores
"running" before anything runs from it, and "settled" once the system is up.
A boot that finds "running" knows the one before it never came up, and goes
back to the fallback. What reports success is the system's to say
(`projects/harland/docs/ROOT_POOL.md`).

`Volume.set_boot` stores the item and commits. Both ids are in one value of
one group, so a power cut leaves both old or both new. It refuses an id the
pool has no dataset of (`NotFound`) and a user's dataset (`NotSystem`). A
dataset the item names is not destroyed (`BootDataset`). An item that does
not decode, or names a dataset that is not there or is a user's, is
`Finding.Boot`; a mount still opens the state, since a rescue must be able
to set it again.

An update is therefore: snapshot the running system's dataset, clone it,
write the new files in the clone, commit, then set the item to the clone
with its trial due and the old one as the fallback. Before the last step a boot runs the old
system; after it, the new one.

## 7. File data

- **Inline:** up to 3,072 bytes live in the inode item, after its header,
  and the file's size is their length; its bytes used is its size. A
  write past the end fills the gap with zeros (`src/file_data.ritz`).
- **Records:** the write or truncate that first takes a file past 3,072
  bytes gives it a record size R, a power of two from 4 KiB to 1 MiB,
  fixed from then on (the file keeps its records when it shrinks again).
  Its inline bytes become record 0. Record i covers bytes
  [i·R, (i+1)·R). A record's logical length may be less than R and the
  rest reads as zeros; a record longer than R is corrupt.
- **Holes:** a missing Extent key reads as zeros. A record that is all
  zeros is not stored, and a record is stored with its trailing zeros cut.
  Every byte past a file's size is zero, so a file grown by a truncate or
  a write past its end shows zeros.

Record i of inode `ino` is the Extent item (ino, 5, i), whose value is
exactly one 80-byte Edge (section 4): the record's Ref, then its Place. A
value of any other length is refused (`BadLength`). A file's bytes used
is the bytes of the blocks its records take. A size past 2^62
(`FILE_SIZE_MAX`) is refused (`FileError.TooLarge`) and changes nothing.

Records are copy on write. A write or truncate reads the record it
changes only in part, writes the new record to newly allocated blocks,
and only then changes the Extent items and the inode in the open group;
the blocks of a record it replaces are freed through the group's deferred
frees (section 8), so no record the last committed trees reach is
overwritten. A record the open group itself wrote is reached by no
committed tree, and its blocks come back at once. An operation that fails
before its items change hands its new blocks back and changes nothing; a
crash before the next commit leaves the last committed file.

A record a write changes in part stays open in memory (`open_records.ritz`)
with the bytes that write stored it from, so the next write in the group
does not read and open the block it just wrote: reads and writes take its
bytes from there. Once a write changes it again it is hashed and written
once more, when a write reaches its end, when `OPEN_RECORDS` others are
open, or before the group closes; one no write changed since is dropped
then, not written. Its Extent item names the block written first until
then. The bytes are in the intent log like any other write's, so a sync
does not write an open record. A group with a changed record still open is
refused (`TxgError.RecordsOpen`).

A read checks a record's Ref against R
(`record_check`) before reading it, and its bytes against the Ref's hash
before using them: when no copy matches, the read fails
`FileError.Damaged` and the range is recorded (section 6, "Damage records").

A record's bytes carry no header: its Extent item's Ref carries the hash,
the stored and logical lengths, and the codec, and its Place carries the
address. `record_size_valid` accepts only a power of two in
[4 KiB, 1 MiB]; `record_check` refuses a logical length past R, a stored
length that disagrees with the bytes read, a `Raw` record whose lengths
differ, and an `Lz4` record whose stored length exceeds its logical
length. `record_decode` returns the stored view after those checks.

R comes from a dataset property (128 KiB by default) or from the opener;
`file_write` and `file_truncate` take it as a `RecordSize`, which only a
valid size makes, and use it only when the file first takes records. This
revision writes records `Raw`; reading an `Lz4` record is refused
(`BadCodec`) until a decoder lands.
Fixed records are chosen so that there are no overlapping extents and no
partial references pinning dead space, and so that reflink and dedup line
up exactly (decision 5).

## 8. Commit, durability and replay

Every operation is applied in memory to the open group. A group closes
after 5 seconds if anything is dirty, when dirty data passes its limit, on
an explicit sync, or for a snapshot. While group N syncs, N+1 takes new
work.

```text
  syncing group N                              open group N+1 takes new work
    1  write data records not yet on disk    \
    2  write dirty tree nodes                 |  any order, any queue depth
    3  release the frees of N-2; write the     /
       changed bitmap pages and a new table
    4  FLUSH                                  <- everything N reaches is durable
    5  write uberblock N to slot N mod 32 of every label
    6  FLUSH                                  <- N is the committed state
    7  wake sync waiters; queue N's frees
```

A block group N+1 takes while N syncs is free in the bitmaps step 3 writes:
nothing N reaches is in it, and a crash before N+1 commits must not leave it
held by nobody. Group N+1's own pages record it. The intent log's blocks
among them are held at mount like any the space map does not record yet
("The intent log" below).

Three invariants make this safe at every instant:

- **I1.** No block reachable from the last three committed roots is
  overwritten. Allocation takes only blocks free in all three: a free made
  in group N names blocks root N-1 reaches, and group N+2 releases it in
  step 3, after its last allocation, so group N+3 is the first that can
  hand it out again. A rollback's group leaves the states before it
  behind, so it releases its own frees too.
- **I2.** An uberblock is written only after everything it reaches is
  behind a completed flush.
- **I3.** An uberblock is valid or ignored, and writing slot N mod 32
  never touches one of the three most recent.

The device therefore always holds a complete, verifiable tree for its
newest valid uberblock. Cut the power anywhere and mount finds it.

Because a Place is not hashed, step 2 is two passes: give every dirty
block an address, then hash bottom-up and fill in Places.

The engine's cycle is `src/txg.ritz` over the tree in `src/tree.ritz`.
`quiesce` closes the open group and freezes its tree; the first change in
the next group to a frozen or clean node copies it, and the copy's path up
to the root, so the closed group's tree is unchanged while it syncs. A
node replaced in group N is freed in N, and its block returns to the
space map as N+2 seals. The space map group N commits therefore holds
exactly the blocks roots N, N-1 and N-2 reach (`HELD_STATES`), and all
three are whole on the device while N is its newest state: the next
group's allocations take only blocks none of them reaches. A sync that
fails leaves the last committed state on the device and refuses further
work until the volume is opened again.

**A pool opened** (`src/pool_mount.ritz`). `pool_open` imports the rings
of one device or a Mirror(2), takes the newest state, loads its chunk
table and bitmaps, and opens its tree as a Groups over two halves: the
device set (nodes and records written to every copy their chunk keeps
and read from each copy in turn until one verifies against the Ref that
names it;
each copy that did not is a finding, `PoolDevices.read_findings`, and is
rewritten in place from the verified bytes before the next flush, at an
address a committed state still holds; a commit flushes them all and
writes the uberblock through `ring_commit`), and the space map
(`src/pool_space.ritz`, loaded by `src/mount_space.ritz`: sealing a group
writes each changed bitmap page to its other slot and the table to a new
block the uberblock's bootstrap entries name; the old table is freed like
any block the group stopped reaching). The space map gives a block a
chunk of its own use where one has room, nodes, log blocks and the table
a Meta, System or Log chunk and records a Data chunk, and another chunk
where none does; a node, log block or table placed in a Data chunk is
flagged for migration back (`PoolSpace.migrating`) until it is freed. It
walks the newest state and the held states before it, restores the frees
still pending from the blocks each stopped reaching (less any the newer state
holds: after a flush that lied, its log can have taken blocks the lost group
freed), and finds the newest
state's table or a bitmap, or a held state's tree, not verifying in any one
copy. `pool_open` then refuses (`MountError.Damaged`);
`pool_mount` instead mounts the newest held state whose tree verifies,
read-only (`MountMode.ReadOnly`, naming the
damaged group and its first fault): every write, free and commit is refused
(`TxgError.ReadOnly`, `StoreError.ReadOnly`, `VolumeError.ReadOnly`), the
intent log is not replayed, a truncate's pending drop stays pending, and
nothing is written to the devices. That mount reads no bitmap: the blocks its
state reaches are the ones in use. It places blocks through the newest held
state's chunk table that opens, since a chunk's stripes never change; a
state with a block in a chunk that table lacks is passed over. When no held
state's tree verifies, it mounts the newest without the nodes no copy holds
(`MountMode.Partial`, section 2 rule 6), as read-only as above. Its reason
names each lost node, the paths of the inodes whose items it held, as far as
the directory entries left tell them, and the datasets whose trees it was
of, a clone that shares the node with its origin among them;
`test/test_pool_missing.ritz` and `test/test_missing_systems.ritz` prove it.
`pool_open` and `pool_rollback` refuse that pool as damaged.
`pool_rollback(devs, to)` (`goliath2 rollback IMAGE`) returns it to
read-write: it opens that state, which may be the newest when the pool mounts
read-only at it, rebuilds the space map from the blocks it reaches, and
commits group highest seen + 1 naming its root, with the
lineage renewed. That group also cuts every dataset's log at the group
returned to (section 8, "The head"), so none replays what came after it; a
keyed dataset's log that waited for its key since before then still
replays. The held states then end at the lineage change
(`held_states`), so the abandoned states are not read again, and the blocks
they held come back as free space in that commit. It holds, in the bitmaps it loaded, the intent
log blocks those states reach that the newest space map does not yet
record ("The intent log" below). A state only some labels hold, the trace
of a commit cut part way through step 5, is first written to every label
(`ring_rewrite`). A pool sealed under a machine key (section 12) mounts and rolls
back the same way with the key (`pool_mount_sealed`, `pool_rollback_sealed`,
`goliath2 rollback --key`). The key is checked against the newest chunk
table before any tree is read, and the newest state's key table opens the
older state. A read-only mount opens with that table alone and adds no
entry. A rollback holds the newest state's key table until its commit,
which writes a new one and frees the newest state's and the target's.

### The durability contract

What an application may rely on after a crash:

1. **Atomic operations.** Every namespace operation and every single
   write call happened completely or not at all.
2. **A consistent past.** The recovered dataset is the state at the last
   committed group, plus the logged operations after it, in order.
3. **`sync` means durable.** When a sync of a file returns, its bytes, its
   attributes and every name it has are on the media.
4. **No metadata before its data.** A log flush never makes a create,
   link, rename or truncate durable while the data that inode holds at the
   time of the flush is not.
5. **No stale bytes.** A file never shows bytes it did not contain. Size
   grows only together with the data that fills it.
6. **Unsynced work is bounded.** Without a sync, a change is durable
   within one group interval.
7. **Errors are reported once to everyone who must know.** If a write
   behind a file could not be made durable, the next sync on every open
   handle to that file reports it; none reports success first.

All of it rests on I2, so on a device whose completed flush is durable. When
a flush lies and no other device holds the blocks, a pool may lose what it
acknowledged, and 2 and 3 fail; 1 and 5 do not. What it then promises:

- One flush that lied, the power going at any of the four after it, leaves a
  pool that mounts: read-write, or read-only at the newest held state whose
  tree is whole, naming the damage. A lost file record reads as Damaged,
  never as other bytes.
- A rollback to the state a read-only mount serves returns it to read-write.
  It drops the synced operations that state's intent log held past it.
- A pool none of whose held states is whole mounts read-only at the newest
  without the nodes it lost, for good: what they held is an I/O error, never
  other bytes and never a name silently left out. The way on is to copy off
  what reads.
- A pool whose newest root node is lost with no held state whole, or none of
  whose chunk tables opens and places its blocks, does not mount: the refusal
  names the damage, and salvage reads what is left. So does a sealed pool that lost the key table
  its newest state names (section 12.1).

### The intent log

The intent log records the operations that walk the last committed state
forward without a group commit (proposal 5.9 and 6.2). `src/zil_block.ritz`
owns the head and block codecs, `src/zil_record.ritz` the records,
`src/zil_chain.ritz` the chain as a reader finds it, and `src/zil.ritz` the
writer and replay.

**The head.** The dataset item (0, 6, 0) holds where the chain continues
past the state that holds it, 48 bytes:

| Offset | Size | Field |
|---:|---:|---|
| 0 | 8 | block: where the chain's next block goes |
| 8 | 8 | sequence: the sequence that block carries |
| 16 | 32 | previous: the hash that block carries as `previous` |
| 48 | 8 | only in a head a rollback cut: the last group whose records replay |

A value of any length but 48 and 56 is refused (`BadLength`). A chain's
first block carries as `previous` the BLAKE3-256 of the dataset id and the
group that started it, both u64, so a block an earlier chain left at that
address, any dataset's, is not taken for it (`LogHead.starting`). The commit
that follows the replay of a cut log writes a head that is not cut, past
everything the cut left out.

**A log block** is one 4,096-byte block:

| Offset | Size | Field |
|---:|---:|---|
| 0 | 4 | magic `GLG2` |
| 4 | 2 | version, 1 |
| 6 | 1 | flags: bit 0, the last block of its batch; bit 1, sealed |
| 7 | 1 | reserved, zero |
| 8 | 4 | payload length, at most 3,976 |
| 12 | 4 | key index: the key a sealed payload is under; zero when plain |
| 16 | 16 | pool id |
| 32 | 8 | sequence: one more than the previous block's |
| 40 | 8 | batch: the flush the block was written in |
| 48 | 8 | next: the block reserved for the next one |
| 56 | 32 | previous: the hash of the previous block |
| 88 | 32 | hash: BLAKE3-256 of the block with this field zero |
| 120 | | payload: records, then zero to the end of the block |

A block carries at most 3,952 bytes of records, sealed or not. A
**sealed** block (F8) has bit 1 set and a non-zero key index, and its
payload is the counter (u64), the records' ciphertext and the 16-byte
tag: ChaCha20-Poly1305 under the key index's log key, the counter the
nonce as in section 12.1, with the block's first 88 bytes, its key index
zero, as associated data. A key index without bit 1, bit 1 without one,
or a sealed payload too short for its counter and tag does not decode.
The hash covers the stored bytes, so the chain is walked and its copies
checked without the key. A Groups that seals its records seals its log
blocks too, under the same owner's key: the machine key's (`goliath2
log`), or the dataset's own (section 12.2). Replay opens each block under
the key its index names, so a keyed dataset's log waits for its key, and
on a pool under the machine key it refuses a plain block
(`LogError.Plain`), which no key holder wrote; the volume reports it, and a
block whose tag does not verify, as `VolumeError.LogDamaged`.

A block is believed only when it hashes to its own hash, holds the pool's
id, decodes, and carries the sequence and previous hash the chain expects
(the head's for the first block, and for each later one the sequence after
its predecessor's and its predecessor's hash). A stale block at a reused
address therefore ends the chain. The walk ends at the first block that no
device's copy holds that way. A crash can leave a block on some of its
copies only; a read-write mount writes it to the others, and flushes them,
before it writes anything else. So `pool_check` of a pool not mounted since
does not name such a copy, and a scrub of a mounted one names it as a
fault (`LogBlock`).

**A damaged block.** The writer flushes each batch before it writes the
next, so where the walk ends, what follows tells damage from the end of the
log (`LogEnd`, `src/zil_chain.ritz`). A block that does not verify belongs to
the chain when its header says so, or when it hashes to the hash it carries
once its magic, version, pool id, sequence and previous hash are put right
(`log_block_claim`). Any other block, blank or stale, is where the next one
goes (`Reserved`). From a damaged block the walk follows `next` for a block
that verifies and carries the damaged one's hash, and past further damaged
blocks the same way:

| Found | Then |
|---|---|
| a verified block of another batch | `Broken`: the damaged block was flushed, so a sync returned for it and the device lost it |
| none, or only blocks of the same batch | `Torn`: a write a power cut tore, or damage to the last batch or to a block's `next`; the media does not tell them apart |

A block whose every copy fails to read is `Torn` too.

The rest of the chain past a `Broken` block, to the block its last one
reserved, stays allocated while the log waits (`LogGap.past`). A keyed
dataset's log can wait through any number of the other datasets' commits,
and a pool that reused the blocks that prove the gap would read it as
`Torn`, or as the end of the log, at the next load. They are freed with the rest of the log when the dataset is
destroyed, or a replay goes on past the gap.

**A record** is a kind byte, a body length (u16), the group it changed
(u64) and the body. A body holds every input of its operation, the time
and change stamp included, so replay on the state it was made on gives the
same result. A stamp is a time (i64) and a change stamp (u64), an owner is
mode, uid and gid (u32 each), and a name is a length byte and its bytes:

| Kind | Record | Body |
|---:|---|---|
| 1 | FileCreate | ino, owner, stamp |
| 2 | RootCreate | owner, stamp |
| 3 | Mkdir | directory, ino, owner, stamp, name |
| 4 | Create | directory, ino, owner, stamp, name |
| 5 | Link | directory, target, stamp, name |
| 6 | Unlink | directory, stamp, name |
| 7 | Rmdir | directory, stamp, name |
| 8 | Rename | from directory, to directory, stamp, from name, to name |
| 9 | Write | ino, offset, record size (u32), stamp, the bytes (the rest of the body) |
| 10 | Truncate | ino, size, record size (u32), stamp |
| 11 | FileUnlink | ino, stamp |
| 12 | GroupClosed | empty: every record of its group is in the log before it |
| 13 | Symlink | directory, ino, owner, stamp, name, the target (the rest of the body, at most 3,072 bytes) |
| 14 | SetAttr | ino, mode (u32), modification time (i64), change time (i64), change stamp (u64) |

A record fits one block's 3,952 bytes of records: a write is logged as
pieces of at most 3,905 bytes, which replay applies in order. A record is refused for an
unknown kind (`BadKind`), a body shorter or longer than its kind's
(`Short`, `BadLength`) or a record size that is none (`BadLength`).

**Writing.** An operation run through the log changes the open group and
appends its record to a buffer. A sync writes the whole buffer as one
batch, block by block along the chain, each block reserving the next, then
flushes; the sync returns when that flush does. With no committed head
naming the chain, a sync commits a group instead. The first record of a
later group follows the GroupClosed of every group before it that has not
committed, one that changed nothing included; they are
dropped from the buffer with the rest of a group that commits. A block
whose write fails gives back the block it reserved, and the log takes no
sync until a commit, which starts a new chain at a fresh block. A commit
through the log writes the head at the chain's end into the group, and
frees the blocks before it as that group's frees (section 8).

**What a state reaches.** A state reaches its head's block, each block of the
chain that verifies, the block the last of them reserved, and the blocks past
a gap. Blocks written since the newest commit are not in its space map:
`pool_open` holds them in the bitmaps it loads, and `pool_check` compares the
bitmaps with them held, so a crash leaves no leak and no double allocation.
Damage can leave one: the block a `Torn` one had reserved, when another
dataset's commit recorded it, stays allocated, since a damaged block's `next`
is not proof of whose it is. `pool_check` names it.

**Replay**, on a pool just opened at group M: walk the chain. When it is
`Broken` and the block after the damage holds a record of a group after M, a
synced operation is lost: replay applies nothing and is refused
(`LogError.Broken`, `VolumeError.LogDamaged`). The pool still opens read-only
at M (`Groups.refuse_writes`, then `Volume.open`), which is how Harland mounts
it, and `goliath2 rollback` returns it to read-write. A keyed dataset's
`Broken` log refuses only its own key: Harland leaves that home locked and
says why in its log, and the rest of the pool goes on. When M holds everything
past the gap, or a rollback cut the log, the gap ends the log instead, a cut
one's reported as a `Torn` block is, and a new chain starts at a fresh block.
In a cut log a block the dataset's key does not open ends the log and is
reported the same way: a load after the group returned to sealed it under a
key entry that state's record does not have. A `Torn` block ends the log; the
volume reports it (`Volume.torn_log`) and Harland logs it. Otherwise take the
blocks batch by batch, and apply a batch only when its last block is present,
since an incomplete batch was never acknowledged. Skip records of groups up to
M (of a dataset beside the system one, the group its own tree was last written
in, since other datasets' commits move the pool's M and not its log), apply
those of M + 1, and those of each later group only after the GroupClosed of
the one before it. Then commit, which moves the head past what was walked.
Such a dataset's first record applied starts at whatever later group first
changed it. A record that does not decode or an operation that is refused ends
replay with that error and changes nothing durable, except an operation that
needs a file record no copy holds: that record's range is recorded as damage
(section 6), the operation changes nothing else, and replay carries on, since
the operations after it were acknowledged too (the proposal's 6.2, step 4).
Records written as copies of their bytes need no block outside the log; the
proposal's `WriteRecord` and `ShareRecord`, which name a record already on the
device, are not encoded by this revision.

## 9. Versioning

Three feature masks live in the pool label: compatible (an older reader
may ignore), read-only compatible (an older reader may mount read-only)
and incompatible (an older reader must refuse). Compression codecs, hash
algorithms, encryption, new profiles and a persistent dedup index are
each a flag. An unknown codec or hash id in a Ref fails that block, not the
pool. The format is specified once, for the end state; staging turns
features on without changing the layout.

## 10. What proves the format

The test design is part of the format, because a filesystem is trusted for
what it has been shown not to do.

- **A layout test per codec.** `test/test_format_ref.ritz`,
  `test_gang.ritz`, `test_format_chunk.ritz`, `test_format_record.ritz`,
  `test_format_inode.ritz`,
  `test_format_node.ritz`, `test_format_uberblock.ritz`,
  `test_format_label.ritz`, `test_format_log.ritz`,
  `test_snapshot_item.ritz` and `test_format_damage.ritz` assert every
  size, every field offset, encode, round trip, and each refusal a decoder
  can return. A layout change without its test is a failing test.
- **A deterministic fuzz target per decoder.** `test/test_fuzz.ritz`
  feeds each decoder bytes from a seeded LCG (`test/support/fuzz.ritz`)
  and requires Ok or `FormatError`, never a trap, and termination: 2,000
  rounds for Ref/Place/Edge, 1,000 for the gang header, chunk, record (the Extent key,
  `record_check` and `record_decode`) and inode (the Inode item, half the
  rounds with a plausible header that must decode, and its key) and the
  intent log (records, half the rounds a Write record with one byte
  flipped, the head, and a block that must fail its hash) and the damage
  record (half the rounds a real key and a value of the right length), 128 for
  node and 64 each for the
  uberblock and the pool label, each followed by an all-ones buffer that
  must be refused. A finding replays from the seed.
- **A coverage-guided fuzz target per codec.** `fuzz/<codec>.ritz` holds
  one `[[fuzz]]` target per decoder: `ref` (Ref, Place and Edge),
  `gang` (the header, and its round trip), `chunk`, `record` (the Extent key, and `record_decode` under a Ref the
  input chooses), `inode` (the Inode item and its key), `node` (the envelope, then the leaf or branch body),
  `uberblock` (decode and verify), `label` (decode and verify), `log`
  (the head, the records and a block), and `damage` and `snapshot` (a key
  and value the input splits).
  `fuzz/<codec>/corpus/` holds valid encodings as seeds and the inputs
  campaigns kept for new coverage. `./rz fuzz goliath` runs a campaign;
  `./rz test goliath` replays every corpus and crash file on each change.
- **An executable specification.** `test/support/model.ritz` is a
  filesystem of plain maps: datasets, files, snapshots, clones, rollback
  and reflinks. `model_serialize` writes the whole observable state as
  bytes, so the volume and the model are compared byte for byte rather
  than field by field.
- **A simulated device with a write cache.**
  `test/support/sim_device.ritz` holds 512-byte sectors, a write-back
  cache and explicit faults: a write budget that fails before it lands, a
  torn sector, a flush that lies, a rotted byte on every read, a power
  loss that discards everything not flushed, and one that keeps a chosen
  set of unflushed sectors, as a cache that writes back out of order does.
  Each device carries its own faults, so a pool of two simulated devices
  fails one side while the other stays whole. Everything is deterministic.
- **The uberblock ring under torn writes.** `test/test_uberblock_ring.ritz`
  pins the label geometry, the seal and its verification, the
  flush-write-flush order of a commit on one device and on a mirror, the
  slot rule I3, and the choice at import: the newest across the wrap,
  every device of a set, a diverged txg refused, and the fallback below a
  bound. It cuts a commit at a torn hash sector, after one whole copy and
  before the final flush, corrupts the hash on some and on all labels, and
  reorders a cut's sectors so that copies mix two states or only a later
  label's copy survives; import takes the new state or the one before it.
- **The model on the device.** `test/support/volume.ritz` commits one
  record block per transaction group, after the front labels, and its
  uberblock through `src/uberblock_ring.ritz` to every label; mount imports
  the ring and falls back below a state whose record fails. It uses the
  real Ref, Place and uberblock codecs, hashing BLAKE3-256 through
  `cryptosec.hash` and verifying each record under its Ref's hash id.
  `test/test_model_device.ritz` checks the model operations, a
  multi-commit round trip, a state too big and txg zero, a surviving
  power loss, a failed write, a torn uberblock, a rotted record falling
  back to the older txg, a lying flush followed by a power loss, a copy
  in every label with mount surviving on the last one, a txg that is not
  newer refused, a volume opened again continuing the ring it finds, and a
  model whose snapshots and rollback round-trip through the device, and
  that a committed root Ref names BLAKE3 and carries the record's
  BLAKE3-256. The same volume runs `Mirror(2)` (decision 13) on two
  simulated devices: a commit writes the record and every label on both
  sides and is Ok only when both are durable, and mount reads the rings of
  the sides that answer and takes the record from the first side whose
  copy verifies. The tests write both sides, inject faults into one side
  only, and mount the newest state from the other when one side's record
  is torn or rotted or the side is offline; they fall back to the state
  before only when no side holds a good copy, refuse a commit with a side
  offline or torn, and run the model's snapshots and rollback through the
  mirror with one side failing. `test/test_scrub.ritz` flips one copy of
  a node, a record, a log block and a bitmap page of a mounted pool, on
  one device (Meta Dup) and on a Mirror(2), for 50 seeds each: the scrub
  names each by copy and block, the next commit repairs it, a second scrub
  finds nothing and the files read the same. A record flipped in every
  copy is recorded as damage and named by path, and the pool stays
  mounted; a scrub stopped after every block and remounted visits each
  block older than its pass once, in every copy; and a bitmap lacking a
  block the states reach is given it, one holding a block none reaches
  reported.

- **The tree and its groups.** `test/test_tree_body.ritz` checks the
  item encoding and each refusal; `test/test_tree_block.ritz` checks that
  a sealed node's Ref is the hash of its header and body, and each way
  `node_open` (`src/tree_block.ritz`) refuses a block: a failed hash or
  trailer check, a misplaced or foreign node, a length, codec or hash id
  it cannot follow. `test/test_tree.ritz` checks lookup,
  insert, remove and seek through splits to three levels and merges back
  to one leaf, against keys whose values are a function of the key.
  `test/test_txg.ritz` (over `test/support/tree_disk.ritz`) checks the
  open, quiesce and sync cycle, the order of node writes, flushes and the
  root commit, frees held for three groups, the last three roots read
  whole while freed blocks are reused, a failed sync leaving the previous
  state after a power loss, a rotted node, a misdirected Place and a node
  of the wrong tree refused, and the model's files committed as items and
  read back from the device byte for byte.
- **Crash enumeration.** `test/test_crash_enum.ritz` runs a scripted
  workload (create two inline files, grow one past the inline limit into
  4 KiB records, cut it to one byte so the reaper drops four records over
  two groups, grow it back to zeros and grow the other, unlink one,
  rewrite every record and unlink again, then directories, renames across
  and over, unlink and rmdir: eleven groups), every operation through the
  intent log, with eight syncs of the log between the commits, one of
  them a batch of several blocks. It runs on a pool of one simulated
  device and on a Mirror(2), and cuts it after each write the faulting
  device takes: that device drops that write and every later one, the
  engine stops at its first failure, and the power goes, losing every
  unflushed write or keeping all of them. On the mirror each device takes
  its turn as the faulting one. Every crash state mounts (`pool_open`),
  replays its log, passes `pool_check`, and holds exactly the files of the
  last sync or commit acknowledged or of the one after it, compared byte
  for byte with the model at each; the mount then finishes every orphan and
  every truncate's drop, and the pool checks clean again.
- **Crash enumeration over every path.** `test/test_crash_paths_*.ritz`
  run one script over the paths that keep a pool consistent, together, on
  a pool about full: log syncs while a group is syncing, the reap of a
  file unlinked while open and a truncate's drop, each over several
  groups, a fill to NoSpace, a scrub that meets a rotted copy, and the
  emptying through the reserve. The device at fault stops after a write
  and the power goes: its unflushed writes are lost, kept, kept in part
  or kept with the next one torn, or, on a mirror, it comes back as it
  was before the script. Each of its flushes lies in turn too, the power
  going at each of the four after it. Every state mounts, replays its log
  and holds the files as an operation from the last acknowledged on left
  them; check names nothing but the rotted copy and what a lying side
  lost, a scrub leaves neither, and every file then unlinks and the pool
  checks clean. A single device that lied may lose more: it still mounts,
  read-only when part of a held state is lost, its files as some operation
  left them, a lost range reading as damage, and a rollback to the state it
  serves makes it writable. The tests take every eighth write and
  flush, the faults in turn, one cut a test; `tools/test_crash_soak.sh`
  runs all 7157 cuts, in most of an hour of CPU.
- **Random histories.** `test/test_crash_seeds.ritz` cuts a history drawn
  from a seed (`test/support/g2_random.ritz`), on one device and on either
  side of a mirror, at random writes and lying flushes, and holds each cut
  to the same contract. The gate takes one seed and a few cuts;
  `tools/crash_seeds.py --seeds FIRST:COUNT --cuts N` takes as many as it is
  given and names each seed that fails.
- **The intent log.** `test/test_zil.ritz` syncs operations and cuts the
  power: what a sync covered is replayed and what it did not is lost
  whole, a sync with no committed head commits, a second mount replays
  nothing again, a write larger than a block replays whole, records of a
  committed group are skipped, a batch missing its last block is not
  replayed, a rotted block with a later sync after it refuses the replay on
  one device and is read from the other copy on a mirror, a rotted last
  block is dropped and reported, a failed write refuses every sync until a
  commit, a group logged after a quiesced one replays after its
  GroupClosed, names, renames and unlinks replay, and a head that does not
  decode is refused by replay and named by `pool_check`.
  `test/test_zil_chain.ritz` flips each header byte of a synced block: the
  walk never takes it for the end of the log.
- **Damage beside other datasets.** `test/test_dataset_damage.ritz` damages
  one dataset's log and checks that its load is refused by name, still so
  after twelve commits of the others, that a rollback or a destroy clears
  it and leaks nothing, that a rollback keeps a sync older than its target,
  that a new log never continues a stale one, and that a dataset in a full pool opens, is emptied
  and is destroyed.
- **Tampering.** `test/test_tamper.ritz` flips stored bytes of a pool whose
  dataset has its own key: a file record (scrub names it without the key),
  a node, the node that holds the dataset record, the chunk table, a bitmap,
  the key table and a log block. Each read or mount is refused with an error
  that names it, and no forged byte reaches the caller.
  `test/test_pool_mount.ritz` opens a pool on one device and on a mirror,
  reopens it with frees pending and ends with the space map of a pool
  that never closed, finishes a commit cut after some labels' copies,
  refuses a damaged newest tree, and names the mirror device holding a
  damaged record.

- **The machine key.** `test/test_pool_key.ritz` pins the key table's
  layout and refusals, and seals and opens under each purpose's key, a
  flipped byte, a flipped tag, another key and another purpose refused.
  `test/test_pool_sealed.ritz` formats a pool under a machine key on
  simulated devices: mount without the key is `NeedsKey` and with another
  `KeyRefused`; a file written through it reaches no device in the clear,
  reopens and checks clean with the key and `NeedsKey` without; counters
  rise across commits and each mount writes under a new index; an entry no
  block names is dropped; and a scrub repairs a mirror copy of a record of
  a locked dataset. Sealed bitmap pages, chunk tables and nodes round-trip
  and refuse a flipped ciphertext byte (hash) and a flipped tag (AEAD) in
  `test_chunk_bitmap.ritz`, `test_chunk_table.ritz` and `test_tree_block.ritz`.

- **The datasets of one pool.** `test/test_dataset_item.ritz` pins the root
  tree's items and their refusals. `test/test_datasets.ritz` keys two
  datasets apart, locks one while the other is read, replays one's log past
  commits of the other, destroys one locked and one open with every block
  back, rotates one's key, and scrubs and checks them without a key.
  `test/test_dataset_key_table.ritz` loads a key more times than its table
  has entries, in one mount and across mounts, and cuts the power after every
  write of a pass that shortens the table, and changes files between its
  steps.
  `test/test_dataset_crash.ritz` cuts the power after every write of a
  commit and of a sync that touch both: each comes back whole and of the
  same group. `test/test_sec_datasets.ritz` stores what a disk writer
  could: every refusal of section 6.1, a scrub cursor out of range, and a
  leaf whose Edge copies differ from its items.
  `test/test_sec_freed_plaintext.ritz` unloads a dataset's key and searches
  the process's heap, freed memory too, for the bytes its log, inline files,
  symbolic links, directories, drop box and grafts held, and for the paths
  its inodes and damaged ranges were named by.

- **Handing a pool over.** `test/test_adopt.ritz` takes a pool with open
  unlinked files, an open snapshot, a truncating open's shadow and keyed
  datasets from its writer on a device that counts writes: none before
  activation, by a first adopter or a later one, and the power cut after
  every write of the first commit. It counts reads as the files grow, and
  gets every refusal. `test/test_sec_adopt.ritz` cuts a log short and takes
  the disk back to an older state. `test/test_volume_holding.ritz` recovers with handles
  held, and `test/test_volume_sync.ritz` counts the flushes of a sync.
- **Snapshots.** `test/test_snapshots.ritz` takes snapshots of a dataset and
  moves it on: one costs no data block, each reads its own bytes, and in
  whatever order they are destroyed the pool's free blocks are those of one
  that never had them, check clean at every step.
  `test/test_snapshot_crash.ritz` cuts the power after every write of
  taking, writing past and destroying: each step is there or not begun, and
  once the snapshots are gone no block is left behind.

- **Inline files over the groups.** `test/test_file_data.ritz` creates,
  writes, reads and truncates inline files through the groups and reads
  each result back from a copy of the device opened at its newest
  uberblock: a write at an offset, a gap filled with zeros, a cut and a
  zero extension, exactly 3,072 bytes kept and a 3,073rd refused with the
  file unchanged, a missing or taken inode and a directory named, and a
  crash before the commit or inside its sync losing only the uncommitted
  write.

A decoder verifies structure only. The hash that authenticates bytes is
checked by the layer above, which is why the model volume, not the codec,
owns the hash checks.

## 11. Decision ledger

The accepted answers to section 15 of the proposal, and where this
document applies each. None is open.

| # | Decision | Accepted answer | Applied here |
|---:|---|---|---|
| 1 | Addressing | The pointer holds the address; the hash verifies. A Place is a hint, never proof. | Section 4 |
| 2 | Allocation | Free-space bitmaps with copy-on-write; every free deferred three groups. | Sections 3, 8 |
| 3 | Hash | BLAKE3-256, hash id 2, from the first pool. BLAKE2b-256 keeps hash id 1 so existing and imported data stays readable. | Sections 1, 2, 4; `HASH_ALG_DEFAULT` |
| 4 | Always a cryptographic hash on data | Yes, no cheaper mode; every pool can be checked against a trusted root. | Section 4 |
| 5 | Record model | Fixed records, a size per file, R a power of two in [4 KiB, 1 MiB]. | Section 7 |
| 6 | Binding order | A kernel library first, the filesystem service later; the format does not change between them. | Section 9 |
| 7 | Discretionary permissions | Capabilities only. Mode and owner are stored and reported, never checked by the volume. | Section 6 (Inode) |
| 8 | Dedup | Opportunistic and per dataset where enabled; no index spans the pool. | Section 9 (feature flag) |
| 9 | Name policy | `utf8-fold` for a desktop home, `bytes` for server datasets. | Section 6 |
| 10 | Layering | Goliath imports `cryptosec` (hashes, AEAD) and `squeeze` (LZ4); the layering diagram is corrected to put them below the OS layer. | Sections 2, 4 |
| 11 | Namespace contents | Files, directories, symbolic links and hard links only. | Section 6 |
| 12 | Tunables | Accepted: group interval 5 s, 3 intact states, ring 32, node 16 KiB, default record 128 KiB, inline limit 3 KiB. | Sections 1, 2, 5, 7, 8 |
| 13 | First hardware target | `Mirror(2)` on two devices. | Section 3 (`Mirror`, `mirror_n` 2) |
| 14 | A damaged held state | Mount the newest whole one read-only and wait for an explicit rollback; when none is whole, the newest read-only without its lost nodes. | Section 2, rules 5 and 6 |

## 12. Encryption: the format deltas

Proposal section 6.16 encrypts each block once, under its owner's key: pool
metadata and the system dataset under the machine key, each user or shared
dataset under its own master key. K2 encrypts pool metadata and the system
dataset under the machine key (F1 to F4, F7; section 12.1), and a user
dataset's file records and intent log under its own key (F6, F8; section
12.2). A dataset beside the system one has its tree nodes under its own key
too (section 6.1); the system dataset's nodes are the root tree's, under the
machine key when the pool has one, and plain when it does not. Each delta below is checked against what G1 already writes
(`src/label.ritz`, `uberblock.ritz`, `ref.ritz`, `node.ritz`,
`chunk.ritz`, `chunk_table.ritz`, `chunk_bitmap.ritz`). Each delta's card
fixes its byte layout and changes this page, the decoder and its layout
test in the same commit (section 10).

| # | Structure | Delta | Fits G1's format? | Card |
|---|---|---|---|---|
| F1 | Ref (section 4) | An encrypted Ref's stored bytes are the ciphertext and a 16-byte tag. `Raw`: stored = logical + 16. `Lz4`: stored ≤ logical + 16. `ref_decode` relaxes its length rule only when the encrypted flag is set. | Yes. The encrypted flag, key index and counter are already laid out and zero today | K2 #6004 |
| F2 | Tree node (section 5) | Header flag bit 0, *encrypted*. The stored body is the ciphertext of the items, a 16-byte tag, and a plaintext copy of each Ref in the body (56 bytes each, in Place order). The parent's Ref covers all of it. A reader refuses a node whose decrypted Ref differs from its copy. Under the flag, a `Raw` node's stored length is its raw length + 16 + 56 × Refs. A leaf of a dataset beside the system one carries an 80-byte Edge copy per Extent item, in item order, in the Refs' place: file records are what a walk without the key must reach. The copies are under the parent's Ref, and a reader with the key refuses a leaf whose items differ from them. | Yes. The flags byte at 17 is refused when non-zero today, so an older reader refuses an encrypted node | K2 #6004 (pool trees and dataset trees) |
| F3 | Uberblock (section 2) | An Edge (80 bytes) to the machine key's key-table block, at the start of the reserved region (offset 400). | Yes. It takes 80 of the 560 reserved bytes | K2 #6004 |
| F4 | Machine key table | A new plaintext block (magic `GKT2`): the header, then (key index u32, generation u32, salt [16]u8) per entry. It is copied on write like any block, and its hash is in the F3 Ref. | Yes. It is a new structure | K2 #6004 |
| F5 | Pool label (section 2) | Incompatible feature bit 0, *encryption*. Machine-key keyslots (passphrase, recovery, TPM) in bytes 112 to 4,096, which are zero today and covered by the label hash. A keyslot change rewrites the four labels one at a time, and any one that verifies will do. | Yes. Bytes 112 to 4,096 are refused when non-zero today | K6 #6007 (passphrase and recovery slots), K7 #6008 (TPM record: feature bit 7) |
| F6 | Root tree items (section 6) | The dataset record gains the key family id, the master key generation, a MAC under the dataset's key, and for a drop box the drop public key and an Edge to the staging tree. New items: a key table per key family, a member slot per (dataset, member key id) holding an X25519 sealed box, and the re-key cursor. | Yes. The record, with the family's key table inside it, is the item (0, 9, 0) of the dataset (section 12.2), which for a dataset beside the system one is stored in the root tree (section 6.1) | K2 #6004 (record, key table). K5 #6006: member and drop slots, drop entries and the re-key cursor are encoded (section 6, "Share items"), stored where the record is; the record carries the generation and, during a rotation, the retiring key |
| F7 | Chunk table and bitmap pages (section 3) | Encrypted under the machine key. A bitmap page is sealed in place: its slot in the chunk item carries the key index, the counter and the 16-byte tag, so the page stays one block. The chunk table's items are sealed with its header as associated data; the header carries the key index, counter and tag. Both hashes are over the stored bytes. | Not in G1: its 40-byte slot and 48-byte table header had no room for a key index, a nonce or a tag. Decision #6023 (Option A) revised the format: the slot is 68 bytes, the item 364, and the table is version 2 with an 80-byte header and its items after it, 11 to a block. G1 images are not migrated | K2 #6004 |
| F8 | Intent log records (section 8) | Encrypted under the dataset's key, header plain, as section 6.16 says: the payload is the counter, the ciphertext and a 16-byte tag, the key index is in the header's word at 12 and its flag in bit 1, and the hash covers the stored bytes. | Yes. The word at 12 and bit 1 were refused when set | K2 #6004 |

The chunk table holds at most 2,880 chunks; the chunk tree replaces it, and
takes its encryption from the Ref (F1, F2), before a pool past that size
ships.

### 12.1 The machine key

A pool formatted with a machine key (`pool_format_sealed`, `goliath2 format
--key FILE`) sets incompatible feature bit 0 in its labels. Mount, check and
dump refuse it without the key (`MountError.NeedsKey`, `PoolError.NeedsKey`)
and take it with one (`pool_open_sealed`, `pool_check_sealed`,
`pool_dump_sealed`, `--key FILE`); a key that does not open the chunk
table is `MountError.KeyRefused`.

**The key table** (F4, `src/pool_key.ritz`) is one plain block, integers
little-endian, named and hashed by the uberblock's key table Edge (F3):

| Offset | Width | Field |
|---:|---:|---|
| 0 | 4 | magic `0x32544B47` (`GKT2`) |
| 4 | 2 | version, 1 |
| 6 | 2 | entry count, at most 170 |
| 8 | 8 | reserved, zero |
| 16 | 24 × count | entries: key index u32, master key generation u32, salt [16]u8 |

The block is zero past the last entry. `key_table_decode` refuses a wrong
magic or version, a count past the block, a non-zero reserved field or
tail, a zero index and indices that do not strictly increase.

**Keys.** Entry i's key for a purpose is HKDF-SHA256 with the entry's
salt, the 32-byte machine key as input key material and the purpose as
info: `goliath2 node` for tree nodes, `goliath2 space` for bitmap pages
and the chunk table, `goliath2 data` for the system dataset's records.
Blocks are sealed with ChaCha20-Poly1305 under that key; the nonce is the
Ref's or slot's counter, u64 little-endian, then four zero bytes. The
associated data is a node's 32-byte header, the chunk table's header
(section 3), and nothing for a bitmap page or a record, whose hash is held
by an authenticated parent.

**Copies.** A block is sealed once, and every copy its chunk keeps (a
Mirror's devices, a Dup chunk's two stripes, section 3) holds the same
ciphertext. The key table is read before the chunk table that says where
a block's copies are, since that table opens only with the keys it holds,
so its copies are found by the layout the pool was formatted with
(`format_map`: the label's geometry, which no commit moves). The mount
takes the first copy that hashes to the Edge; `pool_check` verifies each
copy (`Finding.KeyTableCopy`). A damaged copy is not repaired in place:
the next mount that writes names a new table, and the damaged one is freed
once no held state names it. Because the ciphertext is the same on every
copy, the resilver of a lagging device (`pool_copies.ritz`) copies sealed
blocks as raw bytes, needing no key. It copies a
record, a chunk table or a key table only from a copy it verified in, and leaves alone one
that verified in none: the lagging device's copy may be the only good one.

**The keyslots** (F5, `src/label.ritz`, `src/pool_keyslots.ritz`) let a
passphrase or a recovery code stand in for the 32-byte key. They are FDE's
header record (harland
[`FULL_DISK_ENCRYPTION.md`](../../harland/docs/FULL_DISK_ENCRYPTION.md),
"On-disk header and keyslots") at bytes 112 to 924 of each label, with
cipher id 3 (a pool), the pool id for the volume UUID and a zero payload
geometry. A slot's tag covers those fields, so a slot copied to another pool
or presented as a volume's does not open. An opened slot's master key *is*
the machine key: no second derivation, since the key table's salts already
separate every use. `goliath2 format --passphrase-file FILE` draws the
machine key, fills slot 0 for the passphrase and slot 1 for a recovery code,
and prints the code once. A pool may instead be sealed under a key its
caller keeps (`--key FILE`), and then has no keyslots. All four labels carry
the same record. The label's hash is not keyed: someone who can write the
disk can remove the keyslots or replace the pool, as they can FDE's header,
but cannot learn the key or make another one open this pool.

**The TPM record** (`src/pool_tpm.ritz`, cryptosec `lib/tpm_seal.ritz`) lets
the computer's TPM 2.0 hand over the machine key on the boot it was sealed
to; the keyslots stay as they are. Integers are big-endian, as the TPM's:

| Offset | Width | Field |
|---:|---:|---|
| 0 | 2 | version, 1 |
| 2 | 4 | the PCRs sealed to, PCR n as bit n; zero until a key is sealed |
| 6 | 2 | length of the sealed object's public area, zero likewise |
| 8 | 2 | length of its private area, zero likewise |
| 10 | 32 | consent: HKDF-SHA256, salt the pool id, input the machine key, info `tpm-unlock-v1` |
| 42 | | the public area, then the private area, then zero to 512 |

`goliath2 tpm on` writes a record that holds the consent and no key; the
unlock client seals the key at the next passphrase, on the machine that will
open it, and only into a record whose consent the machine key makes. The label
is not authenticated, so without the consent someone who can write the disk
could turn the TPM on. What a boot is, and what this protects against:
[`FULL_DISK_ENCRYPTION.md`](../../harland/docs/FULL_DISK_ENCRYPTION.md),
"Unlock by TPM".

**Nonces never repeat.** Each mount that writes adds an entry with a salt
from the system's random source and seals everything under that new index,
its counters starting at 1 and spent before each seal. Its key table goes
out with its first commit. Within a mount a counter is never spent twice,
retried commits included. A mount cut short before its first commit leaves
its index out of the committed table, so the next mount takes that index
and counts from 1 again; its new salt makes the index name a new key, so no
(key, nonce) pair seals two plaintexts. When it
adds its entry, a mount drops every entry no block it reaches names: the
Refs of the held states' nodes and records and the chunk table's bitmap
slots. The 170 entries bound the mounts whose blocks are still reachable,
not the mounts over the pool's life.

**Scrub without the key.** A Ref hashes the stored bytes, the ciphertext,
so `pool_check` and a scrub (`src/scrub.ritz`) verify every copy of a
record whose key they do not hold, and a scrub rewrites a damaged copy
from one that verifies. A Groups whose data key is not loaded
(`load_data_key(None)`) is locked: a sealed record reads as
`FileError.Sealed` and a write is refused (`KeyError.Locked`).

**The intent log** of a pool under the machine key is sealed (F8, section
8) under `goliath2 log`, derived as the other purposes are. The walk that
picks the entries a mount keeps notes each log block's key index with the
Refs', so an entry a log still needs is not dropped before its replay.

### 12.2 A dataset's own key

A dataset made with a key (`Volume.create_dataset`), or the system dataset
given one (`Volume.assign_key`), seals its file records and log records
under keys derived from its master key, and a mount opens it
locked (`load_key` and `unload_key`, section 6). Its record (F6,
`src/dataset_key.ritz`) is the value of item (0, 9, 0), integers
little-endian:

| Offset | Width | Field |
|---:|---:|---|
| 0 | 4 | magic `0x32534447` (`GDS2`) |
| 4 | 2 | version, 1 |
| 6 | 2 | entry count, at most 64 |
| 8 | 4 | key family id: one past the id of the dataset the key was first given to; a clone keeps its origin's |
| 12 | 4 | master key generation: 1, raised by each rotation |
| 16 | 32 | key check: HMAC-SHA256 under the master key of `goliath2 dataset key check 1` |
| 48 | 24 × count | entries: key index u32, master key generation u32, salt [16]u8 |
| 48 + 24 × count | 40 | only while a rotation runs: the retiring generation u32 (the record's less one), reserved u32 (zero), and the retiring master key XORed with HMAC-SHA256 under the master key of `goliath2 retiring key 1` and the retiring generation (u32) |
| end | 32 | MAC: HMAC-SHA256 under the master key of every byte before it |

`dataset_record_decode` refuses a wrong magic or version, a count past 64
or a length that is neither form's for the count, indices below
`0x8000_0000` or not strictly increasing, and a retiring key of another
generation or with its reserved field set. While the retiring key is held,
an entry of its generation opens under keys derived from it: a rotation's
records read until the re-key pass has written them again, across mounts.
New entries name the record's generation, and the pass's last step writes every node of
such a dataset again, then drops the retiring key and every entry of another generation. A dataset table's indices start at `0x8000_0000`
and a machine table's stay below it, so the index a Ref or log block
names says which table holds its salt. `load_key` refuses a key whose
check does not match (`WrongKey`) and, with the right key, a record whose
MAC does not verify (`Forged`), the dataset still locked.

Each load that writes (and `assign_key`) adds an entry with a salt from
the system's random source, refusing one an entry already holds
(`KeyError.SaltReused`), and commits the record before anything is sealed
under it. Its keys are HKDF-SHA256 with the entry's salt, the dataset's
master key and the purposes `goliath2 data`, `goliath2 log` and, for the
nodes of a dataset beside the system one, `goliath2 node`, so no
(key, nonce) pair repeats across loads, mounts or copies of an image. The
same load drops every entry that no node, record or log block of the held
states names (the mount's walk) and that no earlier load of the volume
added. A read-only load adds nothing and opens with every entry.

**The table stays short.** The caller shortens a table of more than 32
entries (`DATASET_KEYS_KEPT`) in the background, a step at a time between
its other work (`Volume.shorten_keys`), so 64 bounds neither the loads of a
mount nor the mounts whose blocks are still reached. A load does no part of
it, and is refused (`TableFull`) on a table nobody shortened. One pass:

1. It walks the dataset's tree and counts the blocks of the nodes and
   records under each entry (`src/key_usage.ritz`).
2. While more than 16 entries seal something, it writes what the smallest of
   them seal again, under the entry loaded now: at most 64 MiB in one
   pass, or, past 48 entries, whatever leaves 48. The small remains of many
   sessions merge, and an entry that holds most of the dataset is left alone.
   The walk of step 1 then runs again, over the tree as it is by then.
3. It stores the record without the entries that no longer seal anything.

An entry a living snapshot's tree names is never one to write again or drop
(section 6.2). It counts among those the table holds, so each raises the 16
of step 2 by one, to 47 at most.

Each step is an ordinary group. The record drops an entry in the group that
holds the last block written again from under it, or a later one, so every
committed state's record has each entry its own tree names, and a cut leaves
a longer table for the next pass. The salts of the entries that stay do not
change and a dropped entry's key seals nothing more, so no (key, nonce) pair
repeats. A pool with no room to write blocks again still drops the entries
that seal nothing. A volume opened without its log also keeps every entry
the mount's walk found, since a waiting log's blocks may be under them. A
record no copy holds keeps its entry, and a tree with a node no copy holds
is not shortened, for what is under it is unknown.
A record a graft brought (section 6.1) is under no entry of the dataset's
table: this pass leaves it to the graft's own.

**System datasets and clones repeat no nonce either.** What could go wrong
is two trees that share blocks, or a key, counting from the same number:

- Every system dataset, a clone or not, is written under the machine key
  entry of the mount (section 12.1), the one the root tree is written under.
  There is one writer for the nodes of all these trees and one for their
  records and logs, each with one counter that goes up before each seal, so
  two datasets never draw the same number. A tree itself holds only a copy
  that opens and does not seal.
- A user's clone is written under an entry of its own, added as it is made,
  whose salt is new to the record it copies (`SaltReused` otherwise). Its
  origin adds its entries to its own record from then on. The two records
  may give one key index to two entries, but each has its own random salt,
  so the derived keys differ, and a (key, nonce) pair seals one plaintext.
- What a clone shares it opens with the entries it copied. It never seals
  under one: each load that writes adds an entry. Those entries stay in its
  record while its origin's blocks name them.

The records of the dataset open only under its key: the machine key alone
names a dataset index it does not hold (`KeyError.NoEntry`), and an
unloaded key reads as locked (`FileError.Sealed`, `VolumeError.Locked`).
Records written before the dataset was keyed keep the key they were
written under. A Ref hashes the ciphertext, so check and scrub verify and
mend a keyed dataset's records without its key. A plain record is refused
only on a pool under the machine key: a plain pool authenticates nothing,
so a dataset keyed there still reads the plain records written before.

## 13. Handing a pool to another writer

A writer can leave a pool to another while files are open, without a mount
between them: the storage service's swap
(`projects/harland/docs/STORAGE_SERVICE.md`, sections 6 to 8). Nothing on
disk is new. What the disk does not say goes by memory, in a `Handover`
(`src/handover.ritz`): the caller carries it, and vouches for it.

**The writer that leaves** calls `record_successors`, a commit that adds to
the machine key's table and to each loaded dataset's an entry under a fresh
salt that it never seals under, and refuses (`TableFull`, naming the table)
when one has no room. It goes on until `hand_over`, which syncs every dataset
and gives the Handover:

| It holds | Because |
|---|---|
| the group, ring slot and uberblock hash of the newest state | the next writer refuses any other (`OtherState`) |
| each dataset held: its handles, next inode number and newest time, and whether its key was loaded | a mount reaps what no handle holds, and seeks every inode for the other two |
| where each log ends and which blocks it holds | replay must reach that end (`OtherLog`), and the committed space map does not hold the blocks |
| the frees that committed groups deferred (section 8) | a mount finds them by walking the held states' trees |
| each entry of a dataset's key table a block may name | the same walk finds those |
| the entries recorded for the next writer | it seals under them |
| the devices that missed a write | one may have failed since the last commit, and its labels do not say so |
| open snapshots, the id of the next one, the caller's shadows | they are in memory only |
| the last dataset id given out | a handle on a destroyed dataset must not name the next one made, and the pool no longer lists the destroyed one |

The volume then refuses changes until `thaw`. The entries of a swap that
came to nothing go with the commit after it.

**The writer that comes** calls `adopt` (`src/adopt.ritz`). It checks the
state, reads the space map, holds the logs' blocks, checks each deferred free
against the map (`BadFree`), replays the logs into the open group and holds
every handle. It commits, reaps and scans nothing. The blocks that replay
writes stay in memory (`src/held_writes.ritz`), and a flush, a commit and a
label are refused, so the disk is as it was until `activate` and a second
adopter can take the same Handover. It reads the space map and a path a
dataset: 33 reads with a thousand files and 37 with a million, where the
mount of the same pools reads 287 and 213,002 blocks.

**Nonces.** The first adopter seals under the entries recorded for it, whose
salts nothing sealed under before and which are durable, so its first sync
may be a log write. One that is not the first can not know what an earlier
one sealed: it draws its own salts, leaves the recorded entries out, and its
first sync is a commit, which has its entries on disk before any log block
names them. The caller says which it is (`Adopter`).

A dataset's table loses the entries no block names at each adoption. The
machine key's table is only shortened by a mount, so it bounds the swaps
between two mounts: each takes one of its 170 entries.

**After a crash** there is no Handover, but clients may hold files.
`volume_open_holding` recovers as a mount does and takes a list of handles
before its first commit; one on an inode the crash lost is dropped, and its
number is not given again. Both opens tell a `ReplaySink` of each write they
replay, so that a caller that keeps files' pages need not copy what a page
already holds.
