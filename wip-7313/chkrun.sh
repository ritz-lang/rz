#!/bin/bash
cd /home/aaron/dev/ritz-lang/rz-task-7313
rm -f $TMPDIR/ltp2/testcases/kernel/syscalls/splice/splice01; cp $TMPDIR/chk/chk $TMPDIR/ltp2/testcases/kernel/syscalls/splice/splice01
rm -rf $TMPDIR/c1
timeout 580 python3 projects/harland/tools/lx_ltp.py $TMPDIR/ltp2 $TMPDIR/c1 --only splice01 > $TMPDIR/c1.log 2>&1
sed -n '/^begin ltp:splice01/,/^end ltp:splice01/p' $TMPDIR/c1/0/lx_l9_boot.log | tr -d '\r' | sed '1d' > $TMPDIR/chk/lx.txt
diff $TMPDIR/chk/host.txt $TMPDIR/chk/lx.txt; tail -3 $TMPDIR/c1.log
