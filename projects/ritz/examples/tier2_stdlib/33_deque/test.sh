#!/bin/bash
# Golden output of dequedemo (examples/tier2_stdlib/33_deque).
#
# Run by scripts/regression.sh once per compiler with CWD=pkg_dir and
# ./dequedemo linked to that compiler's build.
set -uo pipefail

want='queue: fetch parse emit
ran fetch (left 2)
ran parse (left 0)
ran emit (left 1)
ran fetch (left 1)
ran emit (left 0)
ran fetch (left 0)
all done: true
history: 1 2 3 4 5 6
undo: 6
undo: 5
redo first: 0
history: 0 1 2 3 4
front 0, back 4, third 2
slices: 1 + 4 = 5
past the end: none
cleared: 0'

got=$(./dequedemo); rc=$?
[[ $rc == 0 ]] || { echo "FAIL: dequedemo exit $rc" >&2; exit 1; }
[[ "$got" == "$want" ]] || { printf 'FAIL: dequedemo output\n--- got ---\n%s\n--- want ---\n%s\n' "$got" "$want" >&2; exit 1; }
echo "dequedemo: all cases passed"
