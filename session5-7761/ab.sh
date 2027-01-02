#!/bin/bash
# ab.sh BOOTS: the fixed and the base image, plain lx/threads beside 4 busy loops, three lanes of 6 CPUs each.
rm -f "$TMPDIR/p7760/stop" "$TMPDIR/p7760/DONE"; c=54
for l in 1 2 3; do for a in main base; do bash "$TMPDIR/p7760/plain.sh" "$l" "$TMPDIR/$([ $a = main ] && echo main || echo wt-base)" "$a" "$c-$((c+5))" "$1" & c=$((c+6)); done; done
wait; date -u > "$TMPDIR/p7760/DONE"
