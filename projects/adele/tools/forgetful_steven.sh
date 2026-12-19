#!/bin/sh
# pid_steven.sh, but a restart is asked to resume a session that is not
# there, as a Steven whose transcript was lost is: the real steven exits
# before its init line.
echo $$ > "$STEVEN_WORKSPACE/steven.pid"
echo "$*" >> "$STEVEN_WORKSPACE/starts.log"
prev=""
for a in "$@"; do
    shift
    if [ "$prev" = "--resume" ]; then
        set -- "$@" no-such-session
    else
        set -- "$@" "$a"
    fi
    prev=$a
done
exec "$REAL_STEVEN" "$@"
