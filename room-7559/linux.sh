#!/bin/bash
# linux.sh LABEL [N]: the same steps on plain Linux, N rounds, all CPUs then pinned to one
T=$HOME/tmp/rz-room-7559/prof; export HOME=$T/host/home
for i in $(seq ${2:-3}); do
  for pin in all one; do
    P=; [ $pin = one ] && P="taskset -c 5"
    for s in version bare schema; do
      l0=$(cut -d' ' -f1 /proc/loadavg); a=$(date +%s%N); /usr/bin/time -f 'maxrss_kb=%M minflt=%R majflt=%F vol=%w invol=%c user=%U sys=%S' -o $T/host/t $P sh $T/run $s > $T/host/o 2>&1; b=$(date +%s%N)
      echo "linux $1 round=$i cpus=$pin $s ms=$(((b-a)/1000000)) load=$l0 $(tr '\n' ' ' < $T/host/t) $(grep -ao 'rc=[0-9]*' $T/host/o | head -1) $(grep -a bench-schema $T/host/o)"
    done
  done
done
