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
# The Linux reference runs in the tree as root: in a user namespace, or in
# docker where the host forbids unprivileged ones (AppArmor on Ubuntu).
if unshare -Ur true 2>/dev/null; then
    unshare -Ur chroot "$tree" /bin/busybox sh /suite/run >"$logs/shell-linux.log"
elif command -v docker >/dev/null; then
    image="lx-shell-ref:$$"
    tar -C "$tree" --owner=0 --group=0 -c . | docker import - "$image" >/dev/null
    trap 'docker rmi -f "$image" >/dev/null 2>&1; rm -rf "$work"' EXIT
    docker run --rm --network none "$image" /bin/busybox sh /suite/run >"$logs/shell-linux.log"
else
    echo "SETUP ERROR: the Linux reference needs unprivileged user namespaces or docker" >&2
    exit 3
fi
diff -u "$tools/lx_shell/expected" "$logs/shell-linux.log"
KEEP_WORK=$logs ALPINE_ROOT=$tree bash "$tools/test_lx_l9_boot.sh"
tr -d '\r' <"$logs/lx_l9_boot.log" | grep -E '^(shell-case |shell-end |suite-complete$)' >"$logs/shell-lx.log"
diff -u "$logs/shell-linux.log" "$logs/shell-lx.log"
echo 'PASS: Alpine ash and dash with BusyBox and GNU coreutils'
