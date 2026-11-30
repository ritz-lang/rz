# Delta fixtures from real git packs

Each `delta_git_<n>_{base,delta,result}.bin` triple was taken from a pack in
this repository's own object store, so the codec is checked against deltas a
real git wrote rather than against itself.

For each triple:

- `base` is `git cat-file -p <base-object>`.
- `result` is `git cat-file -p <target-object>`, the object git reconstructs.
- `delta` is the inflated body of the target's pack entry, an OFS_DELTA whose
  base is a whole object (`git verify-pack -v` reports depth 1).

The pack entry is read at the offset `git verify-pack -v <idx>` prints: parse
the object header, skip the OFS_DELTA base-distance bytes, then inflate the
rest. `test_delta.ritz` applies `delta` to `base` and compares the result with
`result`.
