#!/bin/bash
# Boot Harland in mode=services with a second disk behind the IOMMU
# that `service-disk=` leaves for a service. svcd starts /test/blk_probe five
# times from the manifests in projects/harland/svc/test/fixtures/services_blk
# (the roles are in system/src/blk_probe.ritz). The checks:
#
#   - the kernel left the disk alone: "[blk] service-disk 0000:00:09.0: left
#     for a service", and drives the initramfs's virtio disk alone;
#   - first took it, read the line this script wrote on it and was killed
#     for second, which got it only after the kernel's reset read back
#     ("[quiesce] pid <first> status 0", then "a new owner, its reset
#     checked"), found it stopped and read the same line;
#   - third took it frozen and whole, with no reset, adopted second's queue
#     and read the line through it, and second's mappings of its registers
#     were gone;
#   - fourth took it frozen from third, with a record it had to refuse, reset
#     it itself and read the line;
#   - refused, whose capability covers NICs only, was refused it by class,
#     by address, and with a handle that is no DEVICE capability;
#   - no panic, exception or kernel complaint;
#   - on a second boot, whose virtio disk's DMA does not go through the
#     IOMMU, the kernel gives it to nobody. (An NVMe controller's and an
#     HBA's always does.)
#
# It prints what the swap with no reset, and the one that fell back to a
# reset, kept the disk from serving.
#
#   bash projects/harland/tools/test_blk_assign_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   DISK=nvme ...             an NVMe disk, or ahci a SATA one (service_disk.sh)
#   KEEP_WORK=DIR ...         keep the serial log there
#   COMPILER=ritz1 ...        which OS image (default ritz1_bootstrap)
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
MANIFESTS="$PROJECTS_DIR/harland/svc/test/fixtures/services_blk"

. "$SCRIPT_DIR/service_disk.sh"
# blk_probe.ritz PROBE_SECTOR
PROBE_SECTOR=3

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v qemu-img >/dev/null || setup_error "qemu-img not found (qemu-utils)"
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
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-600}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/svcd.elf" "$INITRAMFS_BIN/netd.elf" \
         "$INITRAMFS_TEST/blk_probe.elf" "$INITRAMFS_TEST/hello.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
QEMU_PID=""
cleanup() {
    [ -n "$QEMU_PID" ] && kill "$QEMU_PID" 2>/dev/null
    [ -n "${KEEP_WORK:-}" ] && { mkdir -p "$KEEP_WORK"; cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; }
    rm -rf "$WORK"
}
trap cleanup EXIT

mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --services "$MANIFESTS" --output "$WORK/initramfs.qcow2" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
printf '%s\n' "service-disk=$DISK_ADDRESS -- mode=services" > "$WORK/esp/harland/cmdline"

line="disk for a service $$-$RANDOM"
truncate -s 16M "$WORK/service.img"
printf '%s\n' "$line" | dd of="$WORK/service.img" bs=512 seek="$PROBE_SECTOR" conv=notrunc status=none
before=$(sha256sum <"$WORK/service.img")

vars=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

# start_qemu SERIAL VIRTIO_OPTION: boot, the service's disk with
# VIRTIO_OPTION when it is a virtio one.
start_qemu() {
    : >"$1"
    service_disk_args service "$2"
    qemu-system-x86_64 -audio none \
        -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
        -smp 4 -m 2G \
        -device intel-iommu,intremap=on,eim=on \
        -display none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -drive "format=raw,file=fat:rw:$WORK/esp" \
        -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
        -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
        "${SERVICE_DISK_ARGS[@]}" \
        -drive "file=$WORK/service.img,format=raw,if=none,id=service" \
        -device virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on \
        -netdev user,id=net0 \
        -serial "file:$1" >"$WORK/qemu.log" 2>&1 &
    QEMU_PID=$!
}
stop_qemu() {
    kill "$QEMU_PID" 2>/dev/null
    wait "$QEMU_PID" 2>/dev/null
    QEMU_PID=""
}

SERIAL="$WORK/serial.log"
echo "=== Boot: mode=services, svcd starting five of blk_probe on a disk of kind $DISK, timeout ${TIMEOUT}s"
start_qemu "$SERIAL" iommu_platform=on

# mode=services never powers off: wait for fourth's verdict and refused's
# exit, for a failure, for QEMU to exit early, or for the boot cap.
waited=0
while kill -0 "$QEMU_PID" 2>/dev/null; do
    grep -aq "\[blk_probe\] FAIL" "$SERIAL" && break
    grep -aq "\[blk_probe\] done" "$SERIAL" && grep -aq "\[svcd\] blk_refused exited" "$SERIAL" \
        && grep -aq "\[svcd\] blk_second exited" "$SERIAL" && break
    grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$SERIAL" && break
    [ "$waited" -ge "$TIMEOUT" ] && { echo "FAIL: no verdict from blk_probe within ${TIMEOUT}s"; break; }
    sleep 1
    waited=$((waited + 1))
done
# Two more seconds, so a quiesce of second's exit would be on the log.
sleep 2
stop_qemu
tr -d '\r' <"$SERIAL" >"$WORK/serial.clean.log"
LOG="$WORK/serial.clean.log"

ok=1
fail() { echo "FAIL: $*"; ok=0; }
has() { grep -aqF -- "$1" "$LOG"; }
# The line number of the first line holding $1, or nothing.
line_of() { grep -anF -- "$1" "$LOG" | head -n 1 | cut -d: -f1; }
# Fail unless the log holds each argument, in this order.
in_order() {
    local at=0 here want
    for want in "$@"; do
        here=$(line_of "$want")
        [ -n "$here" ] || { fail "missing: $want"; return; }
        [ "$here" -gt "$at" ] || { fail "out of order: $want"; return; }
        at=$here
    done
}
owner() { sed -n "s/.*\[blk_probe\] $1: pid \([0-9]*\) owns the disk\$/\1/p" "$LOG" | head -n 1; }

grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG" && fail "kernel exception or panic"
bash "$SCRIPT_DIR/kernel_complaints.sh" "$LOG" || ok=0
has "[blk_probe] FAIL" && fail "$(grep -aF "[blk_probe] FAIL" "$LOG" | head -n 1)"

disk="[device] block 0000:$DISK_ADDRESS"
in_order "[blk] service-disk 0000:$DISK_ADDRESS: left for a service ($DISK_KIND)" "$disk: ready for a service"
driven=$(grep -acE "\[virtio-blk\] Device [0-9]+ initialized" "$LOG")
[ "$driven" -eq 1 ] || fail "the kernel drives $driven virtio disks, not the initramfs alone"

first=$(owner first); second=$(owner second); third=$(owner third); fourth=$(owner fourth)
for role in first second third fourth; do
    [ -n "${!role}" ] || fail "$role never owned the disk"
done
if [ -n "$first" ] && [ -n "$second" ] && [ -n "$third" ] && [ -n "$fourth" ]; then
    # The kernel's lines and the probes' reach the console by different ways:
    # each keeps its own order only.
    in_order "$disk -> pid $first: a new owner, its reset checked" \
        "$disk: owner pid $first told to exit for pid $second" \
        "[quiesce] pid $first status 0" \
        "$disk -> pid $second: a new owner, its reset checked" \
        "$disk: owner pid $second frozen" \
        "$disk -> pid $third: handed over whole from frozen pid $second" \
        "$disk: owner pid $third frozen" \
        "$disk -> pid $fourth: handed over whole from frozen pid $third"
    for role in first second third fourth; do
        in_order "[blk_probe] $role: pid ${!role} owns the disk" "[blk_probe] $role: read '$line'"
    done
    in_order "[blk_probe] third: adopted the disk in " "[blk_probe] third: read '$line'"
    in_order "[blk_probe] fourth: reset the disk in " "[blk_probe] fourth: read '$line'" "[blk_probe] done"
    grep -aqE "\[quiesce\] pid $second( |$)" "$LOG" && fail "second's exit quiesced (reset) the disk it handed on"
fi
has "[blk_probe] former owner's registers: EFAULT" || fail "second still reaches the disk's registers"
has "[blk_probe] former owner's drv_mmio_map: EPERM" || fail "second could map the registers again"
has "[svcd] blk_second exited 0" || fail "second did not exit 0 after the take"

for what in "a disk by class" "a disk by address" "a disk without a device capability"; do
    has "[blk_probe] refused $what: EPERM" || fail "not refused: $what"
done
has "[svcd] blk_refused exited 0" || fail "refused did not exit 0"
[ "$(sha256sum <"$WORK/service.img")" = "$before" ] || fail "the disk's bytes changed"

if [ "$DISK" = virtio ]; then
    echo "=== Boot: the disk's DMA does not go through the IOMMU"
    UNISOLATED="$WORK/unisolated.log"
    start_qemu "$UNISOLATED" iommu_platform=off
    refusal="$disk: its DMA does not go through the IOMMU; no service can take it on this boot"
    waited=0
    while kill -0 "$QEMU_PID" 2>/dev/null && [ "$waited" -lt "$TIMEOUT" ]; do
        grep -aqF -- "$refusal" "$UNISOLATED" && break
        grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!|\[blk_probe\] (FAIL|first)|service-disk.*ready" "$UNISOLATED" && break
        sleep 1
        waited=$((waited + 1))
    done
    stop_qemu
    grep -aqF -- "$refusal" "$UNISOLATED" || fail "missing: $refusal"
    grep -aqF "ready for a service" "$UNISOLATED" && fail "a disk past the IOMMU was made ready for a service"
fi

if [ "$ok" -eq 0 ]; then
    echo "--- serial (svcd, blk_probe, device, quiesce, blk) ---"
    grep -aE "\[(svcd|blk_probe|device|quiesce|init|blk|virtio-blk|msix)\]" "$LOG" | tail -n 80
    echo "--- serial (tail) ---"
    tail -n 40 "$LOG"
    echo "--- qemu ---"
    tail -n 20 "$WORK/qemu.log" 2>/dev/null
    exit 1
fi
echo "PASS: first (pid $first) read the disk the kernel left alone, and was killed while reading"
echo "PASS: second (pid $second) got it after the kernel's reset read back, and read the same line"
echo "PASS: third (pid $third) took it frozen, with no reset, and read the line through its queue"
echo "PASS: fourth (pid $fourth) refused third's record, reset the disk and read the line"
grep -aE "\[blk_probe\] (second|third|fourth): (froze|adopted|reset) " "$LOG"
echo "PASS: second, still running, could reach the disk's registers no more"
[ "$DISK" = virtio ] && echo "PASS: a disk whose DMA goes past the IOMMU is given to nobody"
echo "PASS: a capability on NICs, and a handle that is none, were refused it"
exit 0
