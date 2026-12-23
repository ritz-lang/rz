#!/bin/bash
# prof.sh <tag>: instruction shapes ritz1 built by <tag> executes on toml.ritz
W=/home/aaron/dev/ritz-lang/rz-task-6555/projects/ritz; cd $W/ritz1
RITZ_PATH=$W RITZ_CACHE_DIR=$(mktemp -d -p $TMPDIR/runs) HOME=$TMPDIR/runs/pat valgrind --tool=callgrind --dump-instr=yes --callgrind-out-file=$TMPDIR/runs/pat/cg $TMPDIR/m/$1/ritz1 ../ritzlib/toml.ritz -o $TMPDIR/runs/pat/o.ll >/dev/null 2>&1
cd $TMPDIR; python3 pat.py m/$1/ritz1
