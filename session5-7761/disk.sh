#!/bin/bash
# disk.sh BOOTS: the disk4 shard beside 4 busy loops, fixed and base images, two lanes each.
c=50; for l in 1 2; do for a in fix base; do (for ((i=1;i<=$1;i++)); do [ -e $TMPDIR/p7760/stop ] && exit; n=d4-$a-$l-$i; bash $TMPDIR/load.sh $TMPDIR/wt-$a $n 4 $c-$((c+5)) BOOT_SUITE_SHARD=${SH:-3}/16 > $TMPDIR/runs/$n.log 2>&1; done) & c=$((c+6)); done; done; wait; date > $TMPDIR/DISK
