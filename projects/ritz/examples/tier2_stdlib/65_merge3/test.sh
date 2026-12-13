#!/bin/bash
# Golden test for merge3demo (examples/tier2_stdlib/65_merge3): ritzlib.merge3's
# three-way merge.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./merge3demo linked to that compiler's build. Each merged text is what
# `git merge-file -p ours base theirs` prints for the same files (with
# `--diff3 --marker-size=3 -L ours -L base -L theirs`, and `--union`, for
# the two variants), except that with no labels set the markers are bare.
set -uo pipefail
# Scratch from mktemp -d, removed only by this trap: gates share /tmp.
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

cat > "$T"/want <<'EOF'
clean: 0 conflicts, has conflicts: no
ONE
two
three
four
FIVE
conflicting: 1 conflicts, has conflicts: yes
apricot
banana
<<<<<<<
cherry pie
=======
cherry tart
>>>>>>>
date
elder
fig
grape
honey
diff3, labelled: 1 conflicts, has conflicts: yes
apricot
banana
<<< ours
cherry pie
||| base
cherry
===
cherry tart
>>> theirs
date
elder
fig
grape
honey
union: 0 conflicts, has conflicts: no
apricot
banana
cherry pie
cherry tart
date
elder
fig
grape
honey
ours untouched: 0 conflicts, has conflicts: no
apricot
banana
cherry tart
date
elder
fig
grape
EOF

./merge3demo > "$T"/got; rc=$?
[[ "$rc" == 0 ]] || fail "merge3demo: exit $rc, want 0"
diff -u "$T"/want "$T"/got || fail "merge3demo: stdout differs (- want, + got)"

echo "merge3demo: all cases passed"
