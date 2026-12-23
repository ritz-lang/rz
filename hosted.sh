#!/bin/bash
# hosted.sh <clone> <tag>: every hosted suite in <clone>, with its own caches
cd $TMPDIR/$1; mkdir -p $TMPDIR/hc-$2
export RITZ_CACHE_DIR=$TMPDIR/hc-$2 RITZ_RLLVM=$TMPDIR/rllvm-wrap
date -u +%T; ./rz test --all; echo "EXIT=$?"; date -u +%T
