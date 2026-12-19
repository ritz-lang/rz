#!/bin/sh
# A steven that dies in its first turn, as one missing its account does:
# it takes the turn, says why on stderr and exits 3. Every later start is
# the real steven at $REAL_STEVEN, so the agent's next turn is answered.
marker="$STEVEN_WORKSPACE/died-once"
if [ -e "$marker" ]; then
    exec "$REAL_STEVEN" "$@"
fi
: > "$marker"
read -r _turn
echo "steven: cannot read the account file: No such file or directory" >&2
exit 3
