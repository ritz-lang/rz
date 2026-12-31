#!/bin/bash
timeout 580 ./rz build projects/harland/svc --bin ${1:-svcd} > $TMPDIR/build.log 2>&1; rc=$?
grep -n 'error\|warning' -A3 $TMPDIR/build.log | grep -v '^--' | head -${L:-40}; tail -2 $TMPDIR/build.log; echo "rc $rc"
