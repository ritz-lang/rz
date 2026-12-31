#!/bin/bash
# tf.sh TREE OUT
rm -rf $2; mkdir -p $2; cd $1
SKIP_BUILD=1 OS_PROFILE=release BENCH_DIR=$TMPDIR/bench STAGES=bench KEEP_WORK=$2 BOOT_TIMEOUT=1700 bash projects/harland/tools/bench_boot.sh vmx > $2/run.log 2>&1; echo "tf rc $?" >> $2/run.log
