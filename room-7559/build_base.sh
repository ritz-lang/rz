#!/bin/bash
# baseline image: d2d80241 + linuxinit's bench stage, no counters
cd ~/tmp/rz-room-7559/prof/src || exit 1
echo "start $(date -u +%T) load $(cut -d' ' -f1-3 /proc/loadavg)"
git checkout d2d80241 -- projects/harland/kernel/src/vm/svm.ritz projects/lx/src/lxk.ritz || exit 1
echo "against d2d80241:"; git diff --stat d2d80241 -- projects
cd .. && bash setup.sh
cd src; python3 -I -c "import json,glob;[print(f,len(json.load(open(f))['files'])) for f in glob.glob('out/*/*/MANIFEST')]"
echo "end $(date -u +%T) load $(cut -d' ' -f1-3 /proc/loadavg)"
