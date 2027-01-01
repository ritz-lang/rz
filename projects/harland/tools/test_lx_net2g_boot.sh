#!/bin/bash
# lx tier 2g (docs/NETWORK_FASTPATH.md section 3): netd's exchange mapped
# into the guest's physical memory. The Indium shell image boots with the
# Linux rperf at /opt/rperf-linux; from rzsh, /bin/lx runs it as a client
# that sends BYTES (default 256 MiB) to the host's rperf through slirp,
# first over the mapped exchange, then with LX_NET=1g over the hypercall
# path. Both transfers must arrive whole, lx must say which tier carried
# them, and 2g must make at most a quarter of 1g's VM exits. On each tier
# the guest also serves: the host's rperf sends to /bin/lx rperf -s through
# a hostfwd, so accept and receive are checked too
# (tools/lx_net2g_session.py). The numbers land in RESULTS.
#
# The default is the SVM backend under TCG's qemu64 with svm and npt: a correctness check, and the exit counts compare the tiers.
# The tier-1 list does not name this boot.
#
# Usage: tools/test_lx_net2g_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image
#        LX_BACKEND=B   svm (TCG, the default), svm-kvm or vmx (accel.sh)
#        BOOT_TIMEOUT=N seconds the boot may take (default 600; TCG: x4)
#        BYTES=N        bytes each tier sends (default 268435456)
#        RESULTS=F      where the JSON goes (default: the work directory)
#        KEEP_WORK=DIR  keep the serial log there
#        OVMF_CODE=F    OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass; 1 a check or a build failed; 3 a required tool is missing.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v python3 >/dev/null || setup_error "python3 not found"
command -v timeout >/dev/null || setup_error "timeout not found"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi
OVMF_VARS=""
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then OVMF_VARS="$p"; break; fi
done

. "$SCRIPT_DIR/accel.sh"
accel_lx "${LX_BACKEND:-svm}" +rdrand
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-600}")
BYTES="${BYTES:-268435456}"

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
HOST_RPERF="$PROJECTS_DIR/rperf/build/debug/rperf"
if [ -z "${SKIP_BUILD:-}" ] || [ ! -f "$HOST_RPERF" ]; then
    ( cd "$ROOT_DIR" && ./rz build rperf ) >/dev/null || { echo "FAIL: rperf did not build"; exit 1; }
fi
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/lx.elf" "$INITRAMFS_BIN/rzsh.elf" "$HOST_RPERF"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
trap '[ -n "${KEEP_WORK:-}" ] && mkdir -p "$KEEP_WORK" && cp "$WORK"/*.log "$WORK"/*.json "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
RESULTS="${RESULTS:-$WORK/lx-net2g.json}"
mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"

# lx's guest has no ld.so: the hosted rperf runs with its interpreter
# header dropped (rperf's tools/matrix.py without_interp).
GUEST_RPERF=/opt/rperf-linux
PYTHONPATH="$PROJECTS_DIR/rperf/tools" python3 - "$HOST_RPERF" "$WORK/rperf-linux" <<'PY' || { echo "FAIL: the Linux rperf is not static-ready"; exit 1; }
import sys
from matrix import without_interp
data = open(sys.argv[1], "rb").read()
open(sys.argv[2], "wb").write(without_interp(data))
PY
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --file "$WORK/rperf-linux:$GUEST_RPERF" --output "$WORK/initramfs.qcow2" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
# services-log=console: svcd's netd's lines on the serial log, where the
# session waits for its `[netd] configured` lease line.
printf '%s\n' "-- mode=shell services-log=console" > "$WORK/esp/harland/cmdline"

vars=()
if [ -n "$OVMF_VARS" ]; then
    cp "$OVMF_VARS" "$WORK/vars.fd"
    vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
fi

# Free host ports for the hostfwds to the guest's servers: TCP 5201, UDP 5202.
FWD=$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
FWD_UDP=$(python3 -c 'import socket; s = socket.socket(type=socket.SOCK_DGRAM); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')

SERIAL="$WORK/lx-net2g.log"
: > "$SERIAL"
echo "=== Boot: /bin/lx rperf sends $BYTES bytes over 2g, then 1g (timeout ${TIMEOUT}s, ${ACCEL_ARGS[*]})"
timeout "$TIMEOUT" python3 "$SCRIPT_DIR/lx_net2g_session.py" \
    "$SERIAL" "$TIMEOUT" "$HOST_RPERF" "$GUEST_RPERF" "$BYTES" "$RESULTS" "$FWD" "$FWD_UDP" -- \
    qemu-system-x86_64 -audio none -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
    -smp 4 -m 2G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -device "virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" \
    -netdev "user,id=net0,hostfwd=tcp:127.0.0.1:$FWD-:5201,hostfwd=udp:127.0.0.1:$FWD_UDP-:5202"
rc=$?

[ "$rc" -eq 3 ] && setup_error "QEMU could not be started"
if [ "$rc" -ne 0 ] || grep -aq "KERNEL PANIC\|EXCEPTION\|\[vm\] exit" "$SERIAL"; then
    echo "--- serial (tail) ---"
    tail -n 120 "$SERIAL" 2>/dev/null
    echo "FAIL: lx over the mapped exchange"
    exit 1
fi
echo "PASS: lx's rperf sent $BYTES bytes and served TCP and UDP over 2g and over 1g; 2g made a fraction of 1g's exits"
exit 0
