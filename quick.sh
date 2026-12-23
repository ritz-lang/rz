#!/bin/bash
# quick.sh <tag>: build rllvm, run its suite, measure ritz1 built by it; stops at a failed build
cd $TMPDIR/dev
timeout 500 ./rz build rllvm > $TMPDIR/build-$1.log 2>&1 || { grep -iE 'error' -A3 $TMPDIR/build-$1.log | head -12; exit 1; }
grep -i warning $TMPDIR/build-$1.log | head -5
cp projects/rllvm/build/debug/rllvm $TMPDIR/rllvm-$1
(cd projects/rllvm && python3 -m pytest -q -x -p no:cacheprovider tests 2>&1 | grep -E '^(FAILED|ERROR|E   |[0-9]+ )' | cut -c1-160 | tail -45)
cd $TMPDIR; python3 mk.py $1 $TMPDIR/rllvm-$1 && timeout 400 python3 bench.py $1
