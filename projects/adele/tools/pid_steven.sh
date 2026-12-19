#!/bin/sh
# The real steven at $REAL_STEVEN, which says, in Steven's workspace, its
# pid (steven.pid, so a test can kill it) and each start's arguments
# (starts.log, one line per start).
echo $$ > "$STEVEN_WORKSPACE/steven.pid"
echo "$*" >> "$STEVEN_WORKSPACE/starts.log"
exec "$REAL_STEVEN" "$@"
