#!/bin/bash
# v7708.sh LANE ARM CORES BURNERS BOOTS: one-shard threads boots of #7708's commit, one after another.
for ((i=1;i<=$5;i++)); do [ -e "$TMPDIR/v7708.stop" ] && exit 0
n=v7708-$2-$1-$i; bash "$TMPDIR/load.sh" "$TMPDIR/wt-$2" "$n" "$4" "$3" BOOT_SUITE_SHARD=5/16 > "$TMPDIR/runs/$n.log" 2>&1; done
