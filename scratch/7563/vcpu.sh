#!/bin/bash
# vcpu.sh OUT: every 30 s, each of my VMs' threads' CPU seconds, until STOP or the queue ends.
T=$(dirname "$(readlink -f "$0")"); H=$(getconf CLK_TCK)
until [ -e $T/STOP ] || [ -e $T/queue.out ]; do
    for q in $(pgrep -x qemu-system-x86); do
        k=$(tr '\0' ' ' < /proc/$q/cmdline 2>/dev/null | grep -o '7563/tf/runs/[^ ]*' | cut -d/ -f5) || continue
        [ -n "$k" ] || continue
        echo "$(date +%s) $k $(ps -o etimes= -p $q) $(for t in /proc/$q/task/*; do awk -v h=$H '{sub(/^.*\) /,""); printf "%.0f ", ($12+$13)/h}' $t/stat; done 2>/dev/null)"
    done
    sleep 30
done
