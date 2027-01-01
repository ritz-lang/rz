#!/bin/bash
# build-110.sh TREE: ritz1, then the OS image, of a scratch tree.
cd "$TMPDIR/$1" || exit 9
date -u +%T
run() { nice -n 19 taskset -c 72-95 "$@"; }
run make -C projects/ritz ritz1-bootstrap && run bash projects/indium/tools/build_os.sh ritz1; rc=$?
echo "build exit $rc $(date -u +%T)"; exit $rc
