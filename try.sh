#!/bin/bash
# try.sh <tag>: build rllvm, run its suite, build ritz1 with it and measure
cd $TMPDIR/dev
timeout 500 ./rz build rllvm > $TMPDIR/build-$1.log 2>&1 || { grep -B2 -A12 -i error $TMPDIR/build-$1.log | head -40; exit 1; }
grep -i warn $TMPDIR/build-$1.log | head
cp projects/rllvm/build/debug/rllvm $TMPDIR/rllvm-$1
(cd projects/rllvm && python3 -m pytest -q -p no:cacheprovider tests 2>&1 | grep -E '^(FAILED|ERROR|E   |[0-9]+ )' | cut -c1-200 | head -40)
cd $TMPDIR; python3 mk.py $1 $TMPDIR/rllvm-$1 && timeout 400 python3 bench.py $1
