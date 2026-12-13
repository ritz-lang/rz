#!/bin/bash
# Golden output of rcdemo (examples/tier2_stdlib/37_rc).
#
# Run by scripts/regression.sh once per compiler with CWD=pkg_dir and
# ./rcdemo linked to that compiler's build.
set -uo pipefail

want='owners: 1
views open: 3 owners
same document: true
edit while shared: refused
view 2 closed: 2 owners
view 1 closed: 1 owners
edit alone: ok (1 edits)
watcher sees: notes (1 edits), 2 owners
watcher let go: 1 owners
unwrap with a watcher: ok
took notes (1 edits)
dropped notes
watcher after unwrap: gone, 0 owners'

got=$(./rcdemo); rc=$?
[[ $rc == 0 ]] || { echo "FAIL: rcdemo exit $rc" >&2; exit 1; }
[[ "$got" == "$want" ]] || { printf 'FAIL: rcdemo output\n--- got ---\n%s\n--- want ---\n%s\n' "$got" "$want" >&2; exit 1; }
echo "rcdemo: all cases passed"
