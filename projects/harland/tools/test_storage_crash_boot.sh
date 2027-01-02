#!/bin/bash
# Kill goliathd again and again while its pool is at work: mode=services with
# a second virtio disk behind the IOMMU that `service-disk=` leaves for
# goliathd, root-critical under svcd, and /test/crash_check after it
# (svc/test/fixtures/services_storage_crash; docs/STORAGE_SERVICE.md section
# 7). The checks:
#
#   - five kills, each under three clients that sync every line and a
#     diskperf, and each followed by a new goliathd that opens the pool;
#   - a handle from before a kill is told Restarted once, then BadF; an open
#     made with no service there waits and is answered;
#   - svcd starts goliathd again though it is asked, at each kill, for a
#     program that is on the pool;
#   - every line a client synced is there;
#   - svcd's start of a program held by a service that answers nothing ends;
#   - diskperf runs to its end on the crashed pool;
#   - the host's goliath2 check finds the pool whole;
#   - no panic, exception or kernel complaint.
#
#   bash projects/harland/tools/test_storage_crash_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   KEEP_WORK=DIR ...         keep the serial log there (storage-crash-serial.log)
#   COMPILER=ritz1 ...        which OS image (default ritz1)
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
MANIFESTS="$PROJECTS_DIR/harland/svc/test/fixtures/services_storage_crash"

# Where QEMU puts the disk.
DISK_ADDRESS="00:09.0"
DISK_MIB=256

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
. "$SCRIPT_DIR/accel.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-900}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
# The host tool that reads a pool: build_os.sh builds it with the OS.
GOLIATH2="$PROJECTS_DIR/goliath/build/debug/goliath2"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/svcd.elf" "$INITRAMFS_BIN/svc.elf" "$INITRAMFS_BIN/goliathd.elf" \
         "$INITRAMFS_BIN/diskperf.elf" "$INITRAMFS_TEST/crash_check.elf" "$GOLIATH2"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
QEMU_PID=""
cleanup() {
    [ -n "$QEMU_PID" ] && kill "$QEMU_PID" 2>/dev/null
    [ -n "${KEEP_WORK:-}" ] && { mkdir -p "$KEEP_WORK"; cp "$WORK"/storage-crash-*.log "$KEEP_WORK"/ 2>/dev/null; }
    rm -rf "$WORK"
}
trap cleanup EXIT

mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --services "$MANIFESTS" --output "$WORK/initramfs.qcow2" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
# services-log=console: goliathd's own lines are read from the serial log.
printf '%s\n' "service-disk=$DISK_ADDRESS -- mode=services services-log=console" > "$WORK/esp/harland/cmdline"

truncate -s "${DISK_MIB}M" "$WORK/service.img"

vars=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

SERIAL="$WORK/storage-crash-serial.log"
echo "=== Boot: mode=services, crash_check killing goliathd, timeout ${TIMEOUT}s"
: >"$SERIAL"
qemu-system-x86_64 -audio none \
    -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
    -smp 4 -m 2G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -device virtio-blk-pci,drive=service,addr=09.0,disable-legacy=on,iommu_platform=on \
    -drive "file=$WORK/service.img,format=raw,if=none,id=service" \
    -device virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on \
    -netdev user,id=net0 \
    -serial "file:$SERIAL" >"$WORK/qemu.log" 2>&1 &
QEMU_PID=$!

# mode=services never powers off: wait for the check's verdict,
# for a failure, for QEMU to exit early, or for the boot cap.
waited=0
while kill -0 "$QEMU_PID" 2>/dev/null; do
    grep -aqE "^\[crash_check\] (done|FAIL)|KERNEL PANIC|!!! EXCEPTION !!!" "$SERIAL" && break
    [ "$waited" -ge "$TIMEOUT" ] && { echo "FAIL: no verdict from crash_check within ${TIMEOUT}s"; break; }
    sleep 1
    waited=$((waited + 1))
done
kill "$QEMU_PID" 2>/dev/null
wait "$QEMU_PID" 2>/dev/null
QEMU_PID=""
LOG="$WORK/storage-crash-serial.clean.log"
tr -d '\r' <"$SERIAL" >"$LOG"

ok=1
fail() { echo "FAIL: $*"; ok=0; }
has() { grep -aqF -- "$1" "$LOG"; }

grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG" && fail "kernel exception or panic"
bash "$SCRIPT_DIR/kernel_complaints.sh" "$LOG" || ok=0
has "[goliathd] FAIL" && fail "$(grep -aF "[goliathd] FAIL" "$LOG" | head -n 1)"
grep -aE "^\[crash_(check|client)\] FAIL" "$LOG"
has "[crash_check] done" || fail "crash_check did not finish"
kills=$(grep -ac "^\[crash_check\] kill " "$LOG")
[ "$kills" -eq 5 ] || fail "$kills of 5 kills were recovered from"
has "[crash_check] 3 clients were told of each restart once" || fail "a client lost a line or a restart"
has "[crash_check] svcd ran a program from the pool" || fail "the program on the pool did not run"
has "[crash_check] a hung service held svcd" || fail "svcd did not get past a hung service"
has "[crash_check] diskperf ran on the pool" || fail "diskperf did not run on the crashed pool"

# The host's view: the pool the last process left is whole.
if ! "$GOLIATH2" check "$WORK/service.img" >"$WORK/check.log" 2>&1; then
    fail "goliath2 check: $(tail -n 3 "$WORK/check.log")"
fi

if [ "$ok" -eq 0 ]; then
    echo "--- serial (svcd, goliathd, crash_check, device) ---"
    grep -aE "\[(svcd|goliathd|crash_check|crash_client|device|quiesce|init|blk)\]" "$LOG" | tail -n 80
    echo "--- serial (tail) ---"
    tail -n 40 "$LOG"
    echo "--- qemu ---"
    tail -n 20 "$WORK/qemu.log" 2>/dev/null
    exit 1
fi
grep -aE "^\[crash_(check|client)\]" "$LOG"
echo "PASS: goliathd was killed 5 times under load, and its clients, svcd and the pool came through"
exit 0
