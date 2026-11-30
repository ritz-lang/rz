# tree_build fixtures

`commit_body` is the exact commit body for an empty tree, a fixed author and
committer, and the message `fixture message\n`. `commit.hex` is its object ID,
which real git prints for the same bytes:

```sh
git hash-object -t commit commit_body
```

Because the tree is empty, the fixture fixes only the encoder's layout: the
header order, the `<epoch> <+hhmm>` date spelling and the message bytes. The
tree itself is exercised against `git write-tree` in `test_tree_build.ritz`.
