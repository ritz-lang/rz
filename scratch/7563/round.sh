#!/bin/bash
# round.sh RUNS_DIR RUN STAGE [ARM...]: the arms at once, a NUMA node each, rotated by RUN.
# Each arm's boots go in RUNS_DIR/ARM; the arm order over the nodes changes with RUN.
T=$(dirname "$(readlink -f "$0")"); D=$1 r=$2 stage=$3; shift 3
N=(24-31,120-127 56-63,152-159 88-95,184-191); A=("$@"); [ $# -gt 0 ] || A=(preA before after); P=()
for i in "${!A[@]}"; do
    taskset -c ${N[$(((i+r)%3))]} bash $T/boots.sh $D/${A[$i]} ${A[$i]}:$stage & P+=($!)
done
wait "${P[@]}"; echo "round $r $stage exited"
