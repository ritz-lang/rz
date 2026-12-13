#!/bin/bash
# Golden output of interndemo (examples/tier2_stdlib/36_intern).
#
# Run by scripts/regression.sh once per compiler with CWD=pkg_dir and
# ./interndemo linked to that compiler's build.
set -uo pipefail

want='let: keyword 0
count: name 4
=: name 5
count: name 4
+: name 6
step: name 7
if: keyword 1
step: name 7
distinct: 8
same symbol for both counts: true
while interned: true, fox interned: false
step resolves to: step
capped: alpha beta
refused: the interner'\''s byte limit is reached'

got=$(./interndemo); rc=$?
[[ $rc == 0 ]] || { echo "FAIL: interndemo exit $rc" >&2; exit 1; }
[[ "$got" == "$want" ]] || { printf 'FAIL: interndemo output\n--- got ---\n%s\n--- want ---\n%s\n' "$got" "$want" >&2; exit 1; }
echo "interndemo: all cases passed"
