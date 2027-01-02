#!/bin/bash
# plain.sh LANE TREE ARM CORES BOOTS: threads boots beside 4 busy loops, one after another; stops at p7760/stop.
for ((i=1;i<=$5;i++)); do [ -e "$TMPDIR/p7760/stop" ] && exit 0
n=p7760-$3-$1-$i; bash "$TMPDIR/load.sh" "$2" "$n" ${B:-4} "$4" BOOT_SUITE_SHARD=5/16 > "$TMPDIR/runs/$n.log" 2>&1; done
