#!/bin/bash
# boots.sh RUNS_DIR NAME:STAGE...: one boot each, in order, into RUNS_DIR/<n>-NAME-STAGE.
set -u
T=$(dirname "$(readlink -f "$0")"); runs=$1; shift; mkdir -p "$runs"
CG=/sys/fs/cgroup$(cut -d: -f3 /proc/self/cgroup)
n=$(ls "$runs" | grep -c '^[0-9]')
for item in "$@"; do
    name=${item%%:*} stage=${item#*:}; n=$((n+1)); out=$runs/$(printf %02d $n)-$name-$stage; mkdir -p "$out"
    img=$T/wt-$name/out/ritz1/release; cp "$img/SHA" "$out/sha"
    sha256sum "$img/harland.elf" > "$out/kernel.sha256"
    grep full $CG/memory.pressure > "$out/psi.txt"; pgrep -c qemu-system > "$out/vms.txt";     uptime > "$out/load.txt"; grep '^high ' $CG/memory.events > "$out/mem.txt"
    s=$SECONDS
    BENCH_IMG=$img BENCH_STAGE=$stage SKIP_BUILD=1 OS_PROFILE=release BENCH_DIR=$T/bench STAGES=bench \
        KEEP_WORK=$out BENCH_MEM=5G BOOT_TIMEOUT=${BT:-1000} bash "$T/boot.sh" svm-kvm > "$out/run.log" 2>&1
    echo "boot rc=$? secs=$((SECONDS-s))" >> "$out/load.txt"; uptime >> "$out/load.txt"
    grep '^high ' $CG/memory.events >> "$out/mem.txt"
    tr -d '\r' < "$out/lx_linux_bench.log" > "$out/clean.log" 2>/dev/null
    grep full $CG/memory.pressure >> "$out/psi.txt"; pgrep -c qemu-system >> "$out/vms.txt"
    echo "== $(basename $out) $(sed -n 2p $out/load.txt) load $(sed 's/.*average: //;s/,.*//' $out/load.txt | tr '\n' ' ')mem-high $(cut -d' ' -f2 $out/mem.txt | tr '\n' ' ')$(grep -ah '^bench-step' $out/clean.log | cut -d' ' -f2- | tr '\n' ' ') $(grep -a 'bench-seal' $out/clean.log)"
done
echo "boots exited"
