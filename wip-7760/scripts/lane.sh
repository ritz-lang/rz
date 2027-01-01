#!/bin/bash
# lane.sh TREE PREFIX CORES "SHARD:BURNERS ..."
for s in $4; do k=${s%%:*}; b=${s##*:}; n=$2-s$k-b$b-$(date +%H%M%S)
bash "$TMPDIR/load.sh" "$1" "$n" "$b" "$3" BOOT_SUITE_SHARD=$k/16 > "$TMPDIR/runs/$n.log" 2>&1; done
echo lane-done > "$TMPDIR/runs/$2.done"
