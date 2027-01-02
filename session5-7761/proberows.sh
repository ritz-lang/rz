#!/bin/bash
# probed4.sh TREE TAG LANE CORES BOOTS: traced disk4 boots beside 4 loops, host sampler beside each.
for ((i=1;i<=$5;i++)); do [ -e "$TMPDIR/p7760/stop" ] && exit 0
n=prow-$2-$3-$i; out=$TMPDIR/runs/$n; mkdir -p "$out/tmp"; touch "$out/sampling"
"$TMPDIR/p7760/sampler" "$out" "$out/steal.txt" & s=$!
bash "$TMPDIR/load600.sh" "$TMPDIR/$1" "$n" 4 "$4" BOOT_SUITE_SHARD=5/16 TMPDIR="$out/tmp" > "$TMPDIR/runs/$n.log" 2>&1
rm -f "$out/sampling"; wait $s; done
