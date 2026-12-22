#!/bin/bash
# The Goliath 2 crash soak: the whole crash enumeration of
# test/support/g2_crash.ritz, where the package's tests take every 8th cut.
# Every write of the device at fault under each fault, and every flush lying
# with each of the four cuts after it, on one device and on a Mirror(2) with
# each side at fault in turn: 7157 cuts, most of an hour of CPU.
#
# Usage, from the workspace root:
#   projects/goliath/tools/test_crash_soak.sh [test/test_crash_paths_<x>.ritz ...]
#     no file: every test/test_crash_paths_*.ritz
#
# Env: CASE_TIMEOUT_MS  per-test CPU budget (default 1800000)
#      FILE_TIMEOUT     seconds a test file's binary may run (default 14400)
#
# Exit: `./rz test`'s: 0 when every crash state holds the contract.

set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
cd "$root"

if [[ $# -gt 0 ]]; then
    files=("$@")
else
    files=()
    for f in projects/goliath/test/test_crash_paths_*.ritz; do
        files+=("test/$(basename "$f")")
    done
fi

export G2_CRASH_EXTENT=every
export RITZ_TEST_CASE_TIMEOUT_MS="${CASE_TIMEOUT_MS:-1800000}"
export RITZ_TEST_TIMEOUT="${FILE_TIMEOUT:-14400}"
exec ./rz test goliath "${files[@]}"
