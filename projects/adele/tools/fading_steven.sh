#!/bin/sh
# A steven whose output ends in its first turn, and which takes most of two
# seconds more to exit: adele waits for its status that long. Every later
# start is the real steven at $REAL_STEVEN.
marker="$STEVEN_WORKSPACE/faded-once"
if [ -e "$marker" ]; then
    exec "$REAL_STEVEN" "$@"
fi
: > "$marker"
read -r _turn
exec >&-
sleep 1.7
exit 3
