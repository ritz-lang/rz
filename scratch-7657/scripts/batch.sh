#!/bin/bash
# One soak batch: wait until nobody measures, let go of the lock, run <= 290 s.
flock -s -w 3600 /tmp/rz-quiet.lock true || { echo "quiet lock never came free" >&2; exit 98; }
exec nice -n 19 taskset -c 128-191 timeout -k 5 290 "$@"
