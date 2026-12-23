#!/bin/bash
# mix.sh <tag> <project> <pattern> <regex>: hb.sh with only modules matching regex built by rllvm; fresh cache each run
n=$(date +%s%N); export RITZ_CACHE_DIR=$TMPDIR/hc-m/$n RLLVM_TAG=$1 ONLY=$4 KEEP_LL=$TMPDIR/ll/$2-$3 RITZ_RLLVM=$TMPDIR/rllvm-mix
export KEEP_LL=$TMPDIR/ll/${2//\//_}-$3; mkdir -p $RITZ_CACHE_DIR $KEEP_LL
cd $TMPDIR/hosted; ./rz test $2 $3 > $TMPDIR/ll/last.log 2>&1; echo "$1 $3 only=$4 rc=$? $(grep -E '^ +[✗✓] test_' $TMPDIR/ll/last.log | cut -c1-80)"; grep -E "^ +- " $TMPDIR/ll/last.log | head -${N:-3}
