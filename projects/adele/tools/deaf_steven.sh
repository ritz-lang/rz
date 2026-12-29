#!/bin/sh
# A steven asked to resume a session closes its stdin before adele can
# write a turn, says so in $STEVEN_WORKSPACE/deaf (the room peer sends its
# chat only then), and exits with stdout still open a while longer, before
# any init line: a resume that failed with nobody left to read the chat.
# A fresh start is the real steven at $REAL_STEVEN.
for a in "$@"; do
    if [ "$a" = "--resume" ]; then
        exec 0<&-
        : > "$STEVEN_WORKSPACE/deaf"
        sleep 2
        exit 1
    fi
done
exec "$REAL_STEVEN" "$@"
