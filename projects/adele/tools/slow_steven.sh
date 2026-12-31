#!/bin/sh
# The real steven at $REAL_STEVEN, two seconds before it reads anything.
sleep 2
exec "$REAL_STEVEN" "$@"
