#!/bin/sh
# A steven that takes its turn and then hangs, silent, on a program it
# started (its pid in $STEVEN_WORKSPACE/sleeper.pid): what a stopped
# Steven's process group must take down with it.
read -r _turn
sleep 1000 &
echo $! > "$STEVEN_WORKSPACE/sleeper.pid"
wait
