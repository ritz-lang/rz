#!/bin/bash
# ab.sh BOOTS BURNERS ARM:TREE...: threads boots, one lane of 6 CPUs an argument.
b=$1 k=$2; shift 2; c=44; l=0
for a in "$@"; do l=$((l+1)); (for ((i=1;i<=b;i++)); do [ -e $TMPDIR/p7760/stop ] && exit; n=ab$k-${a%:*}-$l-$i; bash $TMPDIR/load.sh $TMPDIR/${a#*:} $n $k $c-$((c+5)) BOOT_SUITE_SHARD=5/16 > $TMPDIR/runs/$n.log 2>&1; done) & c=$((c+6)); done; wait; date > $TMPDIR/AB$k
