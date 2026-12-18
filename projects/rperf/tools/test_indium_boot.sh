#!/bin/bash
# Boot the Indium shell image on QEMU's user network and run /bin/rperf from
# rzsh against the Linux rperf on the host.
#
# The guest reaches the host's loopback as 10.0.2.2, so the host's rperf
# listens there for `rperf -c 10.0.2.2 -n 1048576`; for `rperf -s -p 0`
# the guest reports the port netd picked and tools/indium_session.py adds a
# slirp forward to it through QEMU's monitor. Both ends of each direction
# must report 1048576 bytes, and `rperf --help` must print its usage on
# stdout and exit 0. tools/matrix.py measures by booting the ELF
# directly as PID 1; this is the installed tool, typed at a shell.
#
#   bash projects/rperf/tools/test_indium_boot.sh
#   SKIP_BUILD=1 bash ...     consume the existing out/<compiler>/<profile>/ image
#   KEEP_WORK=DIR ...         keep the serial log there
#   BOOT_TIMEOUT=N            seconds the boot may take (default 300)
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RPERF_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$RPERF_DIR")"
HARLAND_DIR="$PROJECTS_DIR/harland"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v python3 >/dev/null || setup_error "python3 not found"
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
. "$HARLAND_DIR/tools/accel.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
# The host end is the Linux build, built with the rest by `./rz build --all`
# (or `./rz build rperf`), not by this script.
HOST_RPERF="$RPERF_DIR/build/debug/rperf"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/rzsh.elf" "$INITRAMFS_BIN/rperf.elf" "$INITRAMFS_BIN/wc.elf" \
         "$HOST_RPERF"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
trap '[ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/initramfs.qcow2" >/dev/null \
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

SERIAL="$WORK/rperf-indium.log"
: > "$SERIAL"
echo "=== Boot: /bin/rperf from rzsh against the host's rperf"
timeout "$TIMEOUT" python3 "$SCRIPT_DIR/indium_session.py" \
    "$SERIAL" "$TIMEOUT" "$HOST_RPERF" -- \
    qemu-system-x86_64 -audio none -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
    -smp 4 -m 2G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -device "virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" \
    -netdev "user,id=net0"
rc=$?

[ "$rc" -eq 3 ] && setup_error "QEMU could not be started"
if [ "$rc" -ne 0 ] || grep -aq "KERNEL PANIC\|EXCEPTION" "$SERIAL"; then
    echo "--- serial (tail) ---"
    tail -n 100 "$SERIAL" 2>/dev/null
    echo "FAIL: /bin/rperf on Indium"
    exit 1
fi
echo "PASS: /bin/rperf on Indium: --help, a client to the host and a server on a picked port"
exit 0
