#!/bin/bash
# queue.sh: waits for round 0, then rounds in this order until stopped (touch STOP).
T=$(dirname "$(readlink -f "$0")"); cd $T; export BT=1800
until grep -q '^round' round0.out; do sleep 2; done
r=1
for stage in bench-sealed bench bench-sealed bench-sealed bench bench-sealed bench-sealed bench-sealed bench-sealed; do
    [ -e STOP ] && break
    bash round.sh $T/runs $r $stage > round$r.out 2>&1; r=$((r+1))
done
echo "queue exited" > queue.out
