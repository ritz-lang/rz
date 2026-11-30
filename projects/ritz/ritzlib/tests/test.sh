#!/bin/bash
# ritzlib/math: the trig differential check against the platform libm.
#
# diff_trig.py compiles diff_main.ritz, runs it over random inputs and compares
# every result with Python's `math` (the host libm), within 1 ulp: for each
# function, C Annex F's special values and the module's accuracy claim.
#
# TRIG_DIFF_N is the case count per function. The default runs 100000 (13
# functions, ~1.3M cases) in a few minutes; a full sweep passes 1000000.
set -u
cd "$(dirname "$0")"
exec python3 -I diff_trig.py "${TRIG_DIFF_N:-100000}"
