#!/bin/bash
# What system calls, page faults, pipes, forks and execs cost under lx,
# beside the same binary (projects/lx/guest/speedtest.c) on this Linux host.
# A measurement, not a test: it prints a table and judges no number. It runs
# where harland's guests run on the hardware; TCG's times mean nothing.
#
# Usage: LX_BACKEND=svm-kvm|vmx tools/lx_speed.sh
#        SKIP_BUILD=1, BOOT_TIMEOUT=N, OVMF_CODE=F   as test_lx_l9_boot.sh
#        KEEP_WORK=DIR  keep both runs' output there
#
# Exit: 0 with the table; 1 when a run did not finish.

set -eu

TOOLS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SPEEDTEST="$TOOLS/../../lx/guest/speedtest"

. "$TOOLS/accel.sh"
case "${LX_BACKEND:-}" in
    svm-kvm|vmx) accel_lx "$LX_BACKEND" ;;
    *) echo "FAIL: set LX_BACKEND to svm-kvm or vmx" >&2; exit 1 ;;
esac

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
OUT="${KEEP_WORK:-$WORK/out}"
TREE="$WORK/tree"
mkdir -p "$OUT"
python3 "$TOOLS/alpine_tree.py" packages "$TREE" busybox musl >/dev/null
mkdir -p "$TREE/suite" "$TREE/tmp"
cp "$SPEEDTEST" "$TREE/bin/speedtest"
echo "/bin/speedtest /lib/ld-musl-x86_64.so.1 /bin/busybox true" > "$TREE/suite/run"

"$SPEEDTEST" "$TREE/lib/ld-musl-x86_64.so.1" "$TREE/bin/busybox" true > "$OUT/linux.txt"
KEEP_WORK="$OUT" ALPINE_ROOT="$TREE" bash "$TOOLS/test_lx_l9_boot.sh" > "$OUT/boot.out" 2>&1 \
    || { tail -n 40 "$OUT/boot.out"; echo "FAIL: the guest did not finish"; exit 1; }

python3 - "$OUT/linux.txt" "$OUT/lx_l9_boot.log" "$LX_BACKEND" <<'PY'
import re
import sys

linux, lx = (dict(re.findall(r"^speed (\S+) (\d+)\r?$", open(path, errors="replace").read(), re.M))
             for path in sys.argv[1:3])
if not linux or linux.keys() != lx.keys():
    sys.exit(f"FAIL: Linux timed {sorted(linux)}, lx {sorted(lx)}")
print(f"| ns per operation | Linux | lx, {sys.argv[3]} | ratio |\n|---|---:|---:|---:|")
for name in linux:
    host, guest = int(linux[name]), int(lx[name])
    print(f"| {name} | {host} | {guest} | {guest / host:.1f} |")
PY
