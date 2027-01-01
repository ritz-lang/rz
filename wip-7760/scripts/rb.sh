#!/bin/bash
# rb.sh LANE CORES BURNERS BOOTS
for ((i=1;i<=$4;i++)); do n=rb-b$3-l$1-$i; bash "$TMPDIR/load.sh" "/home/aaron/dev/ritz-lang/rz-task-7472" "$n" "$3" "$2" BOOT_SUITE_SHARD=5/16 > "$TMPDIR/runs/$n.log" 2>&1; done
