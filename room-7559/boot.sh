#!/bin/bash
# boot.sh LABEL: one profiled bench boot
T=$HOME/tmp/rz-room-7559; cd $T/prof; export TMPDIR=$T
echo "start $(date -u +%T) load $(cut -d' ' -f1-3 /proc/loadavg)" > load_$1.txt
OS_PROFILE=release PROFILE=release SKIP_BUILD=1 BENCH_DIR=$T/prof/bench STAGES=bench BOOT_TIMEOUT=1500 KEEP_WORK=$T/prof/b_$1 nice -n 19 bash bench_boot.sh vmx > b_$1.log 2>&1
echo "rc=$? end $(date -u +%T) load $(cut -d' ' -f1-3 /proc/loadavg)" >> load_$1.txt; cat load_$1.txt
