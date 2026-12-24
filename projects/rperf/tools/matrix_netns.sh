#!/bin/bash
# matrix.py as root of a rootless runc container's user and network
# namespaces (queue_bundle.py): the tap bridge, its DHCP server and vhost
# need no privilege on the host, and nothing outside the namespace sees
# the bridge. For the bridge-* rows; the internet rows need the host's
# uplink, which the namespace does not have.
#
#   bash projects/rperf/tools/matrix_netns.sh run --rows bridge-harland-host,bridge-linux-guest
#
# RPERF_LINUX_KERNEL names the Linux guest's kernel when /boot's is
# root-only. Exit: matrix.py's own; 3 when a tool or OVMF is missing.
set -u
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
for tool in runc busybox ip qemu-system-x86_64; do
    command -v "$tool" >/dev/null || { echo "SETUP ERROR: $tool not found" >&2; exit 3; }
done
if [ -z "${OVMF_CODE:-}" ]; then
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        [ -f "$p" ] && { OVMF_CODE="$p"; break; }
    done
fi
[ -f "${OVMF_CODE:-}" ] || { echo "SETUP ERROR: OVMF firmware not found" >&2; exit 3; }
WORK="$(mktemp -d)"
CONTAINER="rperf-matrix-$$"
cleanup() {
    runc --root "$WORK/runc" delete --force "$CONTAINER" >/dev/null 2>&1
    rm -rf "$WORK"
}
trap cleanup EXIT
python3 "$SCRIPT_DIR/queue_bundle.py" "$WORK/bundle" "$OVMF_CODE" -- \
    python3 "$SCRIPT_DIR/matrix.py" "$@" || exit 3
runc --root "$WORK/runc" run --bundle "$WORK/bundle" "$CONTAINER"
