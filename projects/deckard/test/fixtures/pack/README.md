# Pack fixtures from real git

Two packs hold the same 73-object history, written by git 2.53.0 from a
throwaway repository (18 commits of a small text file and a second file, plus
an annotated tag), so the reader is checked against packs git wrote rather
than against a writer of ours:

- `ofs.pack` names each delta base by its distance back in the file
  (`OFS_DELTA`); its 18 delta entries include chains three deep.
- `ref.pack` names each delta base by object id (`REF_DELTA`); it was written
  with `git pack-objects --no-delta-base-offset` over the same objects.

Both were produced with `--depth=50 --window=250`. The history is small on
purpose; the delta picks, not the object count, are what is under test.

For each pack, `<name>.manifest` is one line per object, in `.idx` order
(sorted by id):

    <id> <type> <offset-in-pack> <size>

It is `git verify-pack -v`'s object list reordered by id (`verify-pack` lists
entries in pack order). `objects/<id>.bin` is the object's body exactly as
`git cat-file <type> <id>` writes it. A reader that returns those bytes for
every id has read every plain object and every delta chain, at every depth,
back byte-identically.

Each `.pack` has the `.idx` `git index-pack` wrote for it. The index names
the same 73 objects in id order with their CRCs and offsets, and carries the
pack's trailer hash; it is what `pack/idx` reads and what feeds the reader.

`test_pack_reader.ritz` opens each pack with the manifest's entries and
compares every body; the synthetic packs it builds cover the failure paths
git does not produce (a chain past the depth cap, a missing base, a body that
is not zlib, a declared size that disagrees with the stream).

`test_pack_idx.ritz` opens each `.idx`, checks its tables against the
manifest (offset for every id, and declared type and size through the pack),
recomputes the CRCs over the pack's entry spans, and builds synthetic indexes
for what git does not write: a 64-bit offset, an out-of-range slot, an
unsorted id table and a lying fanout.
