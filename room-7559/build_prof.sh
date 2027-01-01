#!/bin/bash
cd ~/tmp/rz-room-7559/prof/src || exit 1
echo "start $(date -u +%T)"; git diff --stat d2d80241 -- projects
PROFILE=release nice -n 19 bash projects/indium/tools/build_os.sh ritz1 > ../build_prof.log 2>&1; echo "os rc=$?"; echo "end $(date -u +%T)"
