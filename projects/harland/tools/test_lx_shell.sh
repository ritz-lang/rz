#!/bin/bash
# Run the same shell-language and utility checks in Alpine on Linux and lx.
set -eu
tools=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
logs=${KEEP_WORK:-$work/log}
mkdir -p "$logs"
tree=$work/alpine
python3 "$tools/alpine_tree.py" packages "$tree" busybox musl dash coreutils
mkdir -p "$tree/tmp" "$tree/suite"
cp "$tools/lx_shell/check" "$tools/lx_shell/run" "$tree/suite/"
unshare -Ur chroot "$tree" /bin/busybox sh /suite/run >"$logs/shell-linux.log"
diff -u "$tools/lx_shell/expected" "$logs/shell-linux.log"
KEEP_WORK=$logs ALPINE_ROOT=$tree bash "$tools/test_lx_l9_boot.sh"
tr -d '\r' <"$logs/lx_l9_boot.log" | grep -E '^(shell-case |shell-end |suite-complete$)' >"$logs/shell-lx.log"
diff -u "$logs/shell-linux.log" "$logs/shell-lx.log"
echo 'PASS: Alpine ash and dash with BusyBox and GNU coreutils'
