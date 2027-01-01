#!/bin/bash
# ab2.sh FIRST LAST CORES: as ab.sh, for boots FIRST to LAST.
for ((i=$1;i<=$2;i++)); do for a in base clock; do
  [ -e "$TMPDIR/ab.stop" ] && exit 0
  n=ab-$a-$i; out=$TMPDIR/runs/$n; mkdir -p "$out/tmp"; touch "$out/sampling"
  nice -n 5 taskset -c "$3" python3 "$TMPDIR/steal_sampler.py" "$out" "$out/steal.txt" & s=$!
  (cd "$TMPDIR/wt-$a" && echo "start $(date -u +%T) $(git rev-parse --short HEAD) load $(cat /proc/loadavg)" &&
   TMPDIR=$out/tmp KEEP_WORK=$out/logs SKIP_BUILD=1 BOOT_TIMEOUT=180 RZ_GATE_TIER=train BOOT_SUITE_SHARD=5/16 \
     nice -n 19 taskset -c "$3" bash projects/harland/tools/boot_suite.sh lx; echo "exit $? load $(cat /proc/loadavg)") > "$out.log" 2>&1
  rm -f "$out/sampling"; wait $s
done; done; echo done > "$TMPDIR/runs/ab.done$1"
