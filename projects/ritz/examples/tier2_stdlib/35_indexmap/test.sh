#!/bin/bash
# Golden output of indexmapdemo (examples/tier2_stdlib/35_indexmap).
#
# Run by scripts/regression.sh once per compiler with CWD=pkg_dir and
# ./indexmapdemo linked to that compiler's build.
set -uo pipefail

want='distinct: 6
  the: 3
  cat: 2
  sat: 1
  on: 1
  mat: 1
  dog: 1
dog: 1
fox: not seen
second: cat
dropped on: true
shifted the: 3
  cat: 2
  sat: 1
  mat: 1
  dog: 1
fourth: dog'

got=$(./indexmapdemo); rc=$?
[[ $rc == 0 ]] || { echo "FAIL: indexmapdemo exit $rc" >&2; exit 1; }
[[ "$got" == "$want" ]] || { printf 'FAIL: indexmapdemo output\n--- got ---\n%s\n--- want ---\n%s\n' "$got" "$want" >&2; exit 1; }
echo "indexmapdemo: all cases passed"
