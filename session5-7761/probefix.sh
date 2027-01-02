#!/bin/bash
# probe.sh LANE CORES BURNERS BOOTS: as plain.sh on the probe image, with the host sampler beside each boot.
for ((i=1;i<=$4;i++)); do [ -e "$TMPDIR/p7760/stop" ] && exit 0
n=p7760-pfix$3-$1-$i; out=$TMPDIR/runs/$n; mkdir -p "$out/tmp"; touch "$out/sampling"
"$TMPDIR/p7760/sampler" "$out" "$out/steal.txt" & s=$!
bash "$TMPDIR/load.sh" "$TMPDIR/wt-probefix" "$n" "$3" "$2" BOOT_SUITE_SHARD=5/16 TMPDIR="$out/tmp" > "$TMPDIR/runs/$n.log" 2>&1
rm -f "$out/sampling"; wait $s; done
