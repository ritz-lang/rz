#!/bin/bash
# build3.sh NAME SHA...: each release OS image, linuxinit patched, in its own worktree $T/wt-NAME.
set -u
T=$(dirname "$(readlink -f "$0")"); REPO=/home/aaron/dev/ritz-lang/rz-task-7563
while [ $# -gt 0 ]; do
    name=$1 sha=$2; shift 2; wt=$T/wt-$name; s=$SECONDS
    [ -d "$wt" ] || git -C $REPO worktree add -q --detach "$wt" "$sha" || { echo "build $name rc=worktree"; continue; }
    cd "$wt"
    grep -q BenchSealed projects/lx/src/linuxinit.ritz || python3 -I $T/patch.py projects/lx/src/linuxinit.ritz $T/bench_patch_7559.py || { echo "build $name rc=patch"; continue; }
    j=${BUILD_JOBS:-12}
    RITZ_PATH= RZ_GATE_JOBS=$j MAKEFLAGS=-j$j PROFILE=release nice -n 19 bash projects/indium/tools/build_os.sh ritz1 > $T/build-$name.log 2>&1; rc=$?
    [ $rc -eq 0 ] && git rev-parse --short=12 HEAD > out/ritz1/release/SHA
    echo "build $name $sha rc=$rc secs=$((SECONDS-s))"
done
echo "builds exited"
