#!/bin/bash
# Golden output of arenademo (examples/tier2_stdlib/30_arena).
#
# Run by scripts/regression.sh once per compiler with CWD=pkg_dir and
# ./arenademo linked to that compiler's build.
set -uo pipefail

want='live: 3
  build
  test
  deploy
build: build (slot 0, gen 0, runs 2)
finished test after 1 runs
finish: already finished
run: stale handle
test: gone (slot 1, gen 0)
lint: lint (slot 1, gen 1, runs 0)
test: gone (slot 1, gen 0)
deploy: deploy (slot 2, gen 0, runs 0)
live: 3
  build
  lint
  deploy'

got=$(./arenademo); rc=$?
[[ $rc == 0 ]] || { echo "FAIL: arenademo exit $rc" >&2; exit 1; }
[[ "$got" == "$want" ]] || { printf 'FAIL: arenademo output\n--- got ---\n%s\n--- want ---\n%s\n' "$got" "$want" >&2; exit 1; }
echo "arenademo: all cases passed"
