#!/bin/bash
# lanes.sh PREFIX KELF LANES BOOTS: LANES lanes of 4 CPUs from CPU 32, BOOTS boots each; keeps the runs that did not PASS.
for ((l=0;l<$3;l++)); do ( c=$((32+l*4)); for ((b=0;b<$4;b++)); do n=$1-$l-$b; r=$(KELF=$2 nice -n 10 bash $TMPDIR/dbboot.sh $TMPDIR/wt-db $n $c-$((c+3)) 120); echo "$r"; rm -f $TMPDIR/runs/$n/core; case "$r" in PASS*) rm -rf $TMPDIR/runs/$n;; esac; done ) & done; wait; echo done
