#!/bin/bash
# Golden test for snapshotdemo (examples/tier2_stdlib/84_snapshot):
# ritzlib.snapshot read across a version skew, and ritzlib.profiler.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./snapshotdemo linked to that compiler's build. Every byte is built from
# constants, and the profiler's answer off Harland is always ENOSYS.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

want='saved 78 bytes
older reader:
  version 1, build 0x2026121600000001
  player ada: level 12, lives 3 (the default)
  skipped record type 9, 18 bytes
cut inside the first record:
  version 1, build 0x2026121600000001
  refused: truncated
bad magic:
  refused: bad tag
nameless player:
  version 1, build 0x2026121600000001
  refused: missing name
an 8-byte buffer: truncated
profile record: 32 bytes
profile self: ENOSYS, Function not implemented'

out=$(./snapshotdemo 2>"$T"/err); rc=$?
err=$(cat "$T"/err)
[[ "$rc" == 0 ]]        || fail "snapshotdemo: exit $rc, want 0"
[[ "$out" == "$want" ]] || fail "snapshotdemo: stdout
--- got ---
$out
--- want ---
$want"
[[ -z "$err" ]]         || fail "snapshotdemo: stderr '$err', want nothing"

echo "snapshotdemo: all cases passed"
