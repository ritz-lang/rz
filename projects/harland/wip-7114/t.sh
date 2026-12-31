#!/bin/bash
n=$1; shift
timeout 580 ./rz test "$@" > $TMPDIR/$n.log 2>&1; rc=$?
grep -n -A6 'error\|✗\|FAIL' $TMPDIR/$n.log | head -${L:-40}; tail -4 $TMPDIR/$n.log; echo "rc $rc"
