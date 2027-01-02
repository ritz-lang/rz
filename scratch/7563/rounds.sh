#!/bin/bash
# rounds.sh N: N rounds of before/after x plain/sealed, one VM at a time, the order mirrored each round. touch STOP ends it after the current boot.
cd "$(dirname "$(readlink -f "$0")")"
o=(after:bench after:bench-sealed before:bench-sealed before:bench)
for i in $(seq $1); do
  for k in 0 1 2 3; do
    [ -e STOP ] && { echo "rounds exited (stopped)"; exit; }
    j=$k; [ $((i%2)) -eq 0 ] && j=$((3-k))
    BT=500 bash boots.sh $PWD/runs ${o[$j]}
  done
done
echo "rounds exited"
