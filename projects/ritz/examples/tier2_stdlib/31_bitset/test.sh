#!/bin/bash
# Golden output of bitsetdemo (examples/tier2_stdlib/31_bitset).
#
# Run by scripts/regression.sh once per compiler with CWD=pkg_dir and
# ./bitsetdemo linked to that compiler's build.
set -uo pipefail

want='primes below 50: 2 3 5 7 11 13 17 19 23 29 31 37 41 43 47
count: 15
primes below 20 (rank): 8
odd: 1 3 5 7 9 11 13 15 17 19
odd primes: 3 5 7 11 13 17 19
even primes: 2
odd or prime: 1 2 3 5 7 9 11 13 15 17 19
odd xor prime: 1 2 9 15
odd primes are primes: true
evens and odd primes disjoint: true
after toggle 9: 3 5 7 9 11 13 17 19
cleared, empty: true'

got=$(./bitsetdemo); rc=$?
[[ $rc == 0 ]] || { echo "FAIL: bitsetdemo exit $rc" >&2; exit 1; }
[[ "$got" == "$want" ]] || { printf 'FAIL: bitsetdemo output\n--- got ---\n%s\n--- want ---\n%s\n' "$got" "$want" >&2; exit 1; }
echo "bitsetdemo: all cases passed"
