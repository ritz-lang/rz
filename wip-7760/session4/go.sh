#!/bin/bash
# go.sh SCRIPT LOADCOUNT BOOTS LANE:CORES...: one lane a core set, all at once; writes DONE when every lane ends.
s=$1 b=$2 n=$3; shift 3; rm -f "$TMPDIR/p7760/stop" "$TMPDIR/p7760/DONE"
for l in "$@"; do bash "$TMPDIR/p7760/$s" "${l%%:*}" "${l#*:}" "$b" "$n" & done; wait; date -u > "$TMPDIR/p7760/DONE"
