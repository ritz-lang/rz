# Goliath

Goliath is Harland's filesystem, written in Ritz as a library and a small
CLI. It is in transition. **Goliath 1** is the store that runs today.
**Goliath 2** is the accepted design that replaces it: a copy-on-write
B-tree filesystem whose pointers each carry the address of a block and the
hash that verifies it. Only Goliath 2's format layer is built so far.

**Part of the [Ritz Ecosystem](../ritz/docs/ECOSYSTEM.md)**

## Goliath 2: the design

Goliath 2 hangs a whole volume off one root hash. A commit atomically
replaces that root. The design and its reasoning are in
[`docs/GOLIATH2_PROPOSAL.md`](docs/GOLIATH2_PROPOSAL.md). The fourteen
decisions it was built on are answered in **§15**, and §15 is the
authority: read it there rather than from a summary.
In brief, the design is:

- **The pointer holds the address; the hash verifies it.** A read goes
  straight to the block and checks its hash. There is no
  hash-to-location index on the read or write path.
- **Free space is bitmaps with copy-on-write.** Each chunk has a bitmap,
  and every free waits three transaction groups, so the last three
  committed states always stay intact.
- **Every block carries a BLAKE3-256 hash.** No cheaper mode exists.
  Each pointer also records which algorithm made its hash.
- **Files are inodes with fixed-size records.** Small files live inline
  in the inode. A larger file has one record size, a power of two from
  4 KiB to 1 MiB. There are no variable extents.
- **Dedup is opportunistic and per dataset.** No index spans the pool.
- **Capabilities are the only authority.** Mode and owner are stored and
  reported, never checked.
- **The namespace holds files, directories, symbolic links and hard
  links,** and nothing else.
- **The first hardware target is a two-way mirror on two devices.**
- **A damaged held state** mounts the newest whole one read-only until
  someone explicitly rolls back.

The on-disk bytes are fixed in [`docs/GOLIATH2_FORMAT.md`](docs/GOLIATH2_FORMAT.md):
labels, the uberblock ring, chunks, `Ref`/`Place` pointers, tree nodes,
dataset keys, records, and the commit and mount rules.

### What exists of it

The proposal builds Goliath 2 in stages, and each stage ends with something
usable. This tree holds stage 0, the specification and its oracle:

- the codecs for refs, chunks, records, tree nodes and the uberblock
  (`src/format.ritz`, `ref.ritz`, `chunk.ritz`, `record.ritz`,
  `node.ritz`, `uberblock.ritz`), each with a layout test and a seeded
  fuzz target (`test/test_format_*.ritz`, `test/test_fuzz.ritz`);
- a model filesystem of plain maps, the executable specification
  (`test/support/model.ritz`);
- a simulated device with a write cache and injected faults: torn
  sectors, lying flushes, rot and power loss
  (`test/support/sim_device.ritz`). The model runs on it in
  `test/test_model_device.ritz`;
- the start of the engine (stage 1): the copy-on-write Merkle B+tree
  (`src/tree.ritz`; its item encoding in `src/tree_body.ritz`, a node as
  a sealed and verified block in `src/tree_block.ritz`) and the
  transaction-group cycle that writes it (`src/txg.ritz`), tested in
  `test/test_tree.ritz` and `test/test_txg.ritz`;
- the hosted pool tools: `goliath2 format | check | dump` over an image
  file (`src/pool.ritz` over the host-file device in
  `src/image_device.ritz`), tested in `test/test_pool.ritz` and `test.sh`.

The model volume hashes every block with
BLAKE3-256, hash id 2, the default for a new pool (`HASH_ALG_DEFAULT` in
`src/ref.ritz`). A Ref may also name BLAKE2b-256, hash id 1, so data
written under it stays readable; any other id is refused. Both come
from `cryptosec`'s hash API, keyed by the same ids.

## Goliath 1: what runs today

Goliath 1 is the store the Harland kernel mounts
(`harland/kernel/src/fs/kfs.ritz`; see
[`harland/docs/GOLIATH_INTEGRATION.md`](../harland/docs/GOLIATH_INTEGRATION.md)).
It is content-addressed. Each blob is named by the SHA-256 of its bytes,
and a reference-counted store in memory holds every blob. A path namespace
maps names to blobs: you can write, mkdir and delete at any depth, and
deleting a file frees its blobs. `TreeBuild` (`src/tree_build.ritz`)
stores a whole tree at once, writing each directory once. Harland's
initramfs loader builds the boot tree with it.

The durable form is an image of the live blobs (`src/image.ritz`). A host
file (`src/file_store.ritz`) holds one. A block device
(`src/block_store.ritz`) holds a chain: a whole image, then an image per
save of only the blobs that save changed, until the chain outgrows twice
the tree and a save writes it whole again. Two slot headers name the chain
so that an interrupted save still loads the previous tree.
Loading checks every blob against its id and refuses the whole image on
one mismatch.

These are the limits that Goliath 2 removes:

- a save rewrites every blob it changed in whole, and periodically the
  whole tree;
- a write rebuilds every ancestor directory;
- a directory holds at most 65536 entries;
- a blob is at most 1 GiB;
- the whole store lives in RAM.

The core builds freestanding. Memory comes from an `Allocator` and a disk is
a `BlockDevice`. Only `hosted.ritz`, `file_store.ritz`, `image_device.ritz`,
`pool_image.ritz` and the two CLIs use the hosted ritzlib.

## Documents

| Document | What it is |
|---|---|
| [`docs/GOLIATH2_PROPOSAL.md`](docs/GOLIATH2_PROPOSAL.md) | The Goliath 2 design: format, algorithms, guarantees, Harland binding, Ritz shape, proof, stages. §15 holds the accepted decisions. |
| [`docs/GOLIATH2_FORMAT.md`](docs/GOLIATH2_FORMAT.md) | The normative Goliath 2 byte layout, the checks each decoder makes, the commit and mount rules, and the tests that hold them. |
| [`docs/GENERAL_PURPOSE.md`](docs/GENERAL_PURPOSE.md) | Goliath as a filesystem for desktop documents and server trees, measured against what Goliath 1 does today. |
| [`docs/DESIGN.md`](docs/DESIGN.md) | Goliath 1's original design notes. Its on-disk format and garbage-collection sections describe the code. The rest is a sketch that Goliath 2 replaces. |

Where these documents disagree, the proposal's §15 wins, then the format
document.

## Build and test

Run these from the monorepo root. `./rz` sets `RITZ_PATH` itself.

```bash
./rz build goliath
./rz test goliath      # every test/ file, then test.sh
```

`test.sh` drives the CLI end to end against a temporary store and checks
that the core stays freestanding. To use the library from another
project:

```toml
[dependencies]
goliath = { path = "../goliath" }
```

Goliath depends on `cryptosec`, which supplies SHA-256 for Goliath 1 and
BLAKE3-256 (and BLAKE2b-256) for Goliath 2. Goliath 2 will also import
`squeeze` for LZ4.

## The CLI (Goliath 1)

```bash
export GOLIATH_STORE=/tmp/demo.store   # default: ./goliath.store
goliath put notes.txt                  # stores it as /notes.txt, prints its blob id
goliath get <blob id> > copy.txt       # the exact bytes back
goliath ls /                           # ID  SIZE  NAME, one line per entry
goliath ls /notes.txt                  # just that file's line
```

`put` links the file at `/<its name>`, replacing an older file of that
name. `get` and `ls` only read, and a missing store counts as an empty one.
The exit status is 0 when done, 1 on failure (not found, unreadable, a
corrupt store) and 2 on a usage error.

`put` writes the whole store to `<store>.tmp.<pid>` and renames it over the
store. It holds an exclusive `flock` on `<store>.lock` from load to save,
so concurrent `put`s wait in turn instead of losing each other's updates.
A file that is not a complete, intact store is refused, never half-read.
Two things are missing: the CLI has no `mkdir`, so it fills only `/`, and
there is no garbage collection across `put`s, so the store keeps every
superseded root directory and grows.

## The pool tools (Goliath 2)

```bash
goliath2 format pool.img --size 64M    # four labels, an empty tree, txg 1
goliath2 check pool.img                # one line per fault; exit 1 if any
goliath2 dump pool.img --tree          # or --labels, --uberblocks, --chunks; all by default
goliath2 format a.img b.img --size 64M # a Mirror(2) pool; check and dump take both
```

`check` and `dump` open the images read-only. `check` exits 0 for a clean
pool, 1 when it finds a fault and 2 when it cannot run at all.

To build a pool on the host from a staged tree:

```bash
goliath2 pack sys.img --size 1G --pool-id 00112233445566778899aabbccddeeff stage/ extra.tar
```

`pack` formats a new pool and fills it from each source in turn: the
descendants of a directory, or the entries of a tar archive. When a later
source has an entry at the same path as an earlier one, the later entry
replaces it, and directories at the same path are merged. Modes, hard
links and symlinks are kept. Every entry is stamped with time 0, so the
same sources and pool id always pack to the same image bytes. The pool is
not sealed, so `pack` takes no `--key`.

With `--dataset NAME` the tree goes into a system dataset of that name
beside the root tree, which stays empty, and the pool boots that dataset. An
update can then clone it and write the new system beside the running one.
`goliath2 ls sys.img --dataset NAME` lists the files of one, and `ls` without
it ends with a line per dataset.

To seal a pool under a passphrase, which Harland's boot then asks for:

```bash
goliath2 format pool.img --size 1G --passphrase-file FILE   # prints the recovery code, once
goliath2 check pool.img --passphrase-file FILE              # as do the other commands
```

`FILE` holds the passphrase on one line. The `--kdf-*` options fix the
Argon2id cost for a test pool; without them it is measured on this host.

A computer with a TPM 2.0 can open such a pool with nobody typing:

```bash
goliath2 tpm on pool.img --passphrase-file FILE     # its TPM may open it
goliath2 tpm off pool.img --passphrase-file FILE    # only the passphrase again
```

The first boot after `tpm on` still asks for the passphrase, and seals the
key to that boot; so does the first boot after the system changed. See
[`FULL_DISK_ENCRYPTION.md`](../harland/docs/FULL_DISK_ENCRYPTION.md), "Unlock by TPM".

For a pool that will not mount:

```bash
goliath2 salvage list pool.img                      # every state any label slot holds
goliath2 salvage export pool.img --txg 7 out/       # that state's files, into a new directory
goliath2 salvage export pool.img --txg 7 out/ --scan  # and find moved blocks by hash
goliath2 salvage export pool.img --txg 7 out/ --home ann=ann.key  # and ann's home, to out/home/ann
```

`salvage` opens the images read-only and never writes them. `list` prints
each state's group, lineage, root block and the `device:label` slots that
hold it. `export` copies every file, directory and link it can read, a
system dataset's below `out/datasets/NAME`, and
exits 1 when something of the state is not in the export, naming each:

- `damaged: PATH`: a path it could not copy whole, or one whose place in
  the export was already taken.
- `locked: /home/NAME, not exported`: a home no key was given for. Each
  home is sealed under a key of its own; `--home NAME=KEYFILE`, once for
  each, gives a file of that key's 32 bytes. `goliath2` cannot get the key
  out of authd's account store, where the user's password seals it. A key
  that is not the home's is refused before anything is written.
- `log: PATH: ...`: a dataset whose intent log is damaged, or holds synced
  changes. Each dataset is exported at its last commit.

A state older than
the three a mount keeps survives only until later groups reuse its
blocks.

## License

MIT License - see LICENSE file
