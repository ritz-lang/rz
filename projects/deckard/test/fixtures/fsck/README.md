# fsck fixtures

The repositories these tests corrupt are built at run time by real git in a
sandbox, not checked in. That keeps each corruption recipe next to the
assertion that reads it, and makes `git fsck --no-dangling` on the same
directory the oracle for both the findings and the exit status — a stored
repository could drift from the git that judges it.

The recipes are in `test/test_fsck.ritz`: a bit flipped in a loose object's
zlib stream, a deleted tree, a deleted parent commit, a tree entry with the
mode `100999`, a commit with no `author` line, and one CRC byte changed in a
pack index after `git gc`.
