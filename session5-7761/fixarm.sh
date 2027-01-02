#!/bin/bash
# fixarm.sh BOOTS: three plain lanes of the fixed image, and one lane of the probed fixed image.
rm -f "$TMPDIR/p7760/DONE2"
for l in 1:54-59 2:66-71 3:78-83; do bash "$TMPDIR/p7760/plain.sh" ${l%%:*} "$TMPDIR/wt-fix" fix ${l#*:} "$1" & done
sed 's/wt-probe/wt-probefix/;s/p7760-probe/p7760-pfix/' "$TMPDIR/p7760/probe.sh" > "$TMPDIR/p7760/probefix.sh"
bash "$TMPDIR/p7760/probefix.sh" a 48-53 4 "$1" & wait; date -u > "$TMPDIR/p7760/DONE2"
