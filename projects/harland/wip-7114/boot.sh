#!/bin/bash
# boot.sh NAME SCRIPT: build the image, run a boot script, show what failed
n=$1; mkdir -p $TMPDIR/$n
bash projects/indium/tools/build_os.sh > $TMPDIR/os.log 2>&1 || { grep -A6 "error\|FAIL" $TMPDIR/os.log | head -40; exit 1; }
SKIP_BUILD=1 KEEP_WORK=$TMPDIR/$n timeout 500 bash $2 > $TMPDIR/$n.log 2>&1; echo "rc $?"
grep "FAIL" $TMPDIR/$n.log | cut -c1-600; grep -c "^PASS" $TMPDIR/$n.log
