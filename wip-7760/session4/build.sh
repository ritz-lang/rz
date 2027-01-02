#!/bin/bash
# build.sh TREE: l4test, ritz1, then the OS image of a scratch tree.
cd "$TMPDIR/$1" || exit 9
date -u +%T
export MAKEFLAGS=-j32
[ -x projects/ritz/ritz1/build/ritz1_bootstrap ] || make -C projects/ritz ritz1-bootstrap || exit 1
bash projects/indium/tools/build_os.sh ritz1; rc=$?
echo "build exit $rc $(date -u +%T)"; exit $rc
