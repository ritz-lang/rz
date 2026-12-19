#!/bin/bash
# Golden test for futexturns (examples/tier2_stdlib/87_futex_turns):
# ritzlib.futex's futex_wait_shared and futex_wake_shared, alone and across
# a fork.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./futexturns linked to that compiler's build. The parent and child write
# in strict turns, so their interleaving is fixed; a lost wake would show as
# a missing line and a five-second timeout on stderr.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

want='wait while 0, no time: timed out
wait while 0, 10 ms: timed out
wait while 7, no deadline: changed
wait with a negative timeout: Invalid argument
wake with nobody waiting: 0 woken
ping 1
pong 1
ping 2
pong 2
ping 3
pong 3
child exited with 0'

out=$(./futexturns 2>"$T"/err); rc=$?
err=$(cat "$T"/err)
[[ "$rc" == 0 ]]        || fail "futexturns: exit $rc, want 0"
[[ "$out" == "$want" ]] || fail "futexturns: stdout
--- got ---
$out
--- want ---
$want"
[[ -z "$err" ]]         || fail "futexturns: stderr '$err', want nothing"

echo "futexturns: all cases passed"
