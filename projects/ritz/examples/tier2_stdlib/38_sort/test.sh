#!/bin/bash
# Golden output of sortdemo (examples/tier2_stdlib/38_sort).
#
# Run by scripts/regression.sh once per compiler with CWD=pkg_dir and
# ./sortdemo linked to that compiler's build.
set -uo pipefail

want='numbers: -4 0 3 3 8 15
by name:
  ana 30
  bo 45
  cy 30
  dee 45
  eve 12
by score, highest first (ties keep name order):
  bo 45
  dee 45
  ana 30
  cy 30
  eve 12
by score, lowest first:
  eve 12
  ana 30
  cy 30
  bo 45
  dee 45
with an unscored entry: refused (fay has no score)
  still 6 entries'

got=$(./sortdemo); rc=$?
[[ $rc == 0 ]] || { echo "FAIL: sortdemo exit $rc" >&2; exit 1; }
[[ "$got" == "$want" ]] || { printf 'FAIL: sortdemo output\n--- got ---\n%s\n--- want ---\n%s\n' "$got" "$want" >&2; exit 1; }
echo "sortdemo: all cases passed"
