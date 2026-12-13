#!/bin/bash
# Golden test for instantdemo (examples/tier2_stdlib/68_instant):
# ritzlib.instant's Instant and CpuInstant.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./instantdemo linked to that compiler's build. Both types read a clock, so
# the program prints only what holds whatever the clock reads: orderings,
# round trips, and differences built from fixed Durations.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

want='elapsed is never negative: yes
later.duration_since(start): 1.5s
start.duration_since(later): none
start.duration_since(start): 0ns
checked_sub undoes checked_add: yes
start < later: yes
later > start: yes
start == start: yes
start + i64 max nanoseconds: none
start - i64 max nanoseconds: earlier than start
cpu elapsed is never negative: yes
cpu clock read later is not less: yes'

out=$(./instantdemo 2>"$T"/err); rc=$?
err=$(cat "$T"/err)
[[ "$rc" == 0 ]]        || fail "instantdemo: exit $rc, want 0"
[[ "$out" == "$want" ]] || fail "instantdemo: stdout
--- got ---
$out
--- want ---
$want"
[[ -z "$err" ]]         || fail "instantdemo: stderr '$err', want nothing"

echo "instantdemo: all cases passed"
