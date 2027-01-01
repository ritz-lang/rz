#!/bin/bash
cd $TMPDIR/snap/ritz; mkdir -p $1; exec $TMPDIR/batch.sh python3 tools/program_fuzz.py run --seed $2 --count 100000 --seconds ${3:-140} --jobs 22 --keep ${4:-2} --out $1 > $1/sum.$2.json
