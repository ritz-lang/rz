#!/bin/bash
# rperf's Linux binary needs no ld.so: lx's guest has none, and runs a copy
# with the interpreter header dropped (tools/matrix.py `without_interp`,
# used by harland's test_lx_vf_boot.sh and test_lx_net2g_boot.sh). This
# checks that copy can be made, so a change that gives the binary a dynamic
# relocation or a library import fails here, not in a boot.
set -u
cd "$(dirname "$0")"
# The bin link build_package makes here, or in test_run_dir's shadow.
[ -x rperf ] || { echo "FAIL: no rperf binary in $PWD" >&2; exit 1; }
exec python3 -I - "$PWD/tools" "$PWD/rperf" <<'PY'
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from matrix import NotStaticReady, without_interp

try:
    without_interp(Path(sys.argv[2]).read_bytes())
except NotStaticReady as e:
    sys.exit(f"FAIL: rperf is no static PIE: {e}")
print("rperf loads without its interpreter")
PY
