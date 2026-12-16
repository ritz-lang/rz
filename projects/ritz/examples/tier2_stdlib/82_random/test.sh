#!/bin/bash
# Golden test for randomdemo (examples/tier2_stdlib/82_random):
# ritzlib.random's CSPRNG fill and ritzlib.rand's seeded generators.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./randomdemo linked to that compiler's build. The CSPRNG's bytes are never
# printed, only facts about them; the seeded streams are fixed by their
# seeds, and MT19937's values are CPython's random.seed(42) output.
set -uo pipefail
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

want='32 bytes filled: yes
two fills differ: yes
getrandom into nothing writes: 0
splitmix64(42): 0xbdd732262feb6e95 0x28efe333b266f103 0x47526757130f9f52
xoshiro256**(42): 0x15780b2e0c2ec716 0x6104d9866d113a7e 0xae17533239e499a1
ten d6 rolls: 6 6 5 5 6 5 4 5 2 5
mt19937(42).next_f64, as CPython random.random(): 0.6394267984578837
mt19937(42).getrandbits(16): 1639
the same seed replays: yes
deck shuffled from seed 42: 8 2 7 4 6 5 3 1
deck shuffled from seed 42: 8 2 7 4 6 5 3 1'

out=$(./randomdemo 2>"$T"/err); rc=$?
err=$(cat "$T"/err)
[[ "$rc" == 0 ]]        || fail "randomdemo: exit $rc, want 0"
[[ "$out" == "$want" ]] || fail "randomdemo: stdout
--- got ---
$out
--- want ---
$want"
[[ -z "$err" ]]         || fail "randomdemo: stderr '$err', want nothing"

echo "randomdemo: all cases passed"
