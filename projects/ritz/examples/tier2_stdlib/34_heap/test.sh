#!/bin/bash
# Golden output of heapdemo (examples/tier2_stdlib/34_heap).
#
# Run by scripts/regression.sh once per compiler with CWD=pkg_dir and
# ./heapdemo linked to that compiler's build.
set -uo pipefail

want='next up: deploy (priority 9)
dispatch: deploy (priority 9)
dispatch: hotfix (priority 7)
dispatch: review (priority 7)
dispatch: build (priority 5)
dispatch: lint (priority 1)
queue empty: true
three shortest: 4 9 12
sorted: 3 8 15 21 42'

got=$(./heapdemo); rc=$?
[[ $rc == 0 ]] || { echo "FAIL: heapdemo exit $rc" >&2; exit 1; }
[[ "$got" == "$want" ]] || { printf 'FAIL: heapdemo output\n--- got ---\n%s\n--- want ---\n%s\n' "$got" "$want" >&2; exit 1; }
echo "heapdemo: all cases passed"
