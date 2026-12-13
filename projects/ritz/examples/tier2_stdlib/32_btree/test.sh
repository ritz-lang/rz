#!/bin/bash
# Golden output of btreedemo (examples/tier2_stdlib/32_btree).
#
# Run by scripts/regression.sh once per compiler with CWD=pkg_dir and
# ./btreedemo linked to that compiler's build.
set -uo pipefail

want='schedule (5):
  09:00 standup
  10:30 pairing
  12:00 lunch
  14:00 design review
  16:30 retro
replaced: lunch
at 12:00: lunch with the team
at 13:00: free
morning:
  09:00 standup
  10:30 pairing
from noon:
  12:00 lunch with the team
  14:00 design review
  16:30 retro
first: standup
last: retro
cancelled: pairing
done: standup
schedule (3):
  12:00 lunch with the team
  14:00 design review
  16:30 retro
101 added twice: false
rooms: 101 204 310
has 204: true
has 204: false
highest: 310'

got=$(./btreedemo); rc=$?
[[ $rc == 0 ]] || { echo "FAIL: btreedemo exit $rc" >&2; exit 1; }
[[ "$got" == "$want" ]] || { printf 'FAIL: btreedemo output\n--- got ---\n%s\n--- want ---\n%s\n' "$got" "$want" >&2; exit 1; }
echo "btreedemo: all cases passed"
