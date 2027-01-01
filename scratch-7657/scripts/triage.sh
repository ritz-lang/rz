#!/bin/bash
# Replay every stored finding under a 10 s deadline; print one line each.
cd $TMPDIR/fz
for d in work/*; do t=$(basename $d); for f in $d/crashes/*; do [ -f "$f" ] || continue
 k=$t/$(basename $f); grep -qF "$k " triaged.txt 2>/dev/null && continue
 o=$(mktemp -d $TMPDIR/fz/r.XXXX); cp $f $o/; r=$(nice -n 19 ./bin/$t --replay --corpus $o --timeout 10000 2>&1 | grep -v replayed | tail -2 | tr '\n' ' '); mv $o/* $TMPDIR/fz/.last; rmdir $o
 echo "$k $(stat -c %s $f)b ${r:-slow-only}" | tee -a triaged.txt; done; done
