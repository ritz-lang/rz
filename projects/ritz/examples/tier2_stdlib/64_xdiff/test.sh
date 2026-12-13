#!/bin/bash
# Golden test for xdiffdemo (examples/tier2_stdlib/64_xdiff): ritzlib.xdiff's
# change runs.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./xdiffdemo linked to that compiler's build. Each run is the hunk
# `git diff --no-index -U0 --no-indent-heuristic` prints for the same pair
# (one item per line for the numbers): `@@ -s,n +t,m @@` is old s-1+n new
# t-1+m, or old s+0 / new t+0 for an empty side.
set -uo pipefail
# Scratch from mktemp -d, removed only by this trap: gates share /tmp.
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

cat > "$T"/want <<'EOF'
lines, repeated e: 4 runs
  delete  old 0+1 new 0+0
  insert  old 3+0 new 2+1
  insert  old 5+0 new 5+1
  insert  old 6+0 new 7+1
lines, replaced: 1 runs
  replace old 1+1 new 1+2
numbers, one out one in: 2 runs
  delete  old 1+1 new 1+0
  insert  old 4+0 new 3+1
numbers, swapped: 2 runs
  replace old 2+1 new 2+1
  replace old 5+1 new 5+1
numbers, unchanged: 0 runs
numbers, from nothing: 1 runs
  insert  old 0+0 new 0+2
EOF

./xdiffdemo > "$T"/got; rc=$?
[[ "$rc" == 0 ]] || fail "xdiffdemo: exit $rc, want 0"
diff -u "$T"/want "$T"/got || fail "xdiffdemo: stdout differs (- want, + got)"

echo "xdiffdemo: all cases passed"
