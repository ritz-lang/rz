#!/bin/bash
# hb.sh <rllvm tag|stock> <project> <pattern>: one hosted suite on that build's -O2 objects
c=hosted; [ $1 = stock ] && c=boot
export RITZ_CACHE_DIR=$TMPDIR/hc-fresh-$1 RLLVM_TAG=$1; mkdir -p $RITZ_CACHE_DIR
[ $1 = stock ] || export RITZ_RLLVM=$TMPDIR/rllvm-wrap
cd $TMPDIR/$c; ./rz test $2 $3 > $TMPDIR/hb-$1-${2//\//_}-$3.log 2>&1; rc=$?
echo "$1 $2 $3 rc=$rc $(grep -E '^ +[✗✓] test_' $TMPDIR/hb-$1-${2//\//_}-$3.log | cut -c1-90 | tr '\n' ' ')"
