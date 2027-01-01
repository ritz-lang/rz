#!/bin/bash
# load.sh TREE NAME BURNERS CORES [SUITE-ENV...]: the lx suite confined to CORES beside BURNERS busy loops there.
tree=$1 name=$2 burners=$3 cores=$4; shift 4
out=$TMPDIR/runs/$name; mkdir -p "$out"
cd "$tree" || exit 9
pids=()
for ((i=0;i<burners;i++)); do nice -n 19 taskset -c "$cores" bash -c 'while :; do :; done' & pids+=($!); done
trap 'kill "${pids[@]}" 2>/dev/null' EXIT
echo "start $(date -u +%T) $(git rev-parse --short=12 HEAD) burners=$burners cores=$cores load $(cut -d' ' -f1-3 /proc/loadavg)"
env "$@" KEEP_WORK="$out/logs" SKIP_BUILD=1 BOOT_TIMEOUT=180 RZ_GATE_TIER=train nice -n 19 taskset -c "$cores" bash projects/harland/tools/boot_suite.sh lx
echo "run exited $? $(date -u +%T) load $(cut -d' ' -f1-3 /proc/loadavg)"
