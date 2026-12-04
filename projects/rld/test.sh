#!/bin/bash
# rld against its oracles (`ld.lld`, and `clang -nostdlib` for --hosted): each
# corpus program linked both ways, both run, and their output and exit status
# compared; the freestanding PIEs compared on their dynamic tags and
# relocations (DESIGN.md "rld tests").
set -u
cd "$(dirname "$0")"
# The bin link build_package makes here, or in test_run_dir's shadow.
[ -x rld ] && export RLD="$PWD/rld"
# The kernel-link oracle assembles with the razm bin, and one left in the
# tree by an older build rejects a newer corpus (#5617). Build it first:
# when it is current this is a no-op, and when it is not the oracle would
# otherwise test the old binary, not this tree's sources.
../../rz build razm >/dev/null || { echo "FAIL: cannot build razm for the link oracle" >&2; exit 1; }
export RAZM="$PWD/../razm/build/debug/razm"
exec python3 -m pytest -q -rxX -p no:cacheprovider tests
