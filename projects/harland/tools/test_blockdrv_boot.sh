#!/bin/bash
# Boot Harland in mode=services with a second disk behind the IOMMU
# that `service-disk=` leaves for a service, and let svcd start
# /test/blkprobe on it (blockdrv/src/blkprobe.ritz, from the manifest in
# svc/test/fixtures/services_blkprobe). The checks:
#
#   - blkprobe wrote and read the disk's first 64 MiB, in records and in 4
#     KiB blocks, in order and scattered, at depth 1 and at depth 8, and
#     every sector read back as it was written;
#   - a megabyte went through the BlockDevice a Goliath pool runs on;
#   - one sector the disk cannot read failed, and none of the reads in flight
#     with it;
#   - the disk's interrupt ended a sleep;
#   - the disk image on the host holds what the last pass wrote;
#   - no panic, exception or kernel complaint.
#
# It prints blkprobe's lines, each pass's rate and latency.
#
#   bash projects/harland/tools/test_blockdrv_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   DISK=nvme ...             an NVMe disk, or ahci a SATA one (service_disk.sh)
#   KEEP_WORK=DIR ...         keep the serial log there
#   COMPILER=ritz1 ...        which OS image (default ritz1)
#   WORK_DIR=DIR ...          where the disk image goes (default `mktemp -d`'s
#                             directory): a tmpfs takes the host's disk out of
#                             the rates
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
MANIFESTS="$PROJECTS_DIR/harland/svc/test/fixtures/services_blkprobe"

. "$SCRIPT_DIR/service_disk.sh"
DISK_MIB=128
# Past what blkprobe writes; blkprobe.toml names it.
BAD_SECTOR=200000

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
         "$INITRAMFS_TEST/blkprobe.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d ${WORK_DIR:+-p "$WORK_DIR"})"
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

truncate -s "${DISK_MIB}M" "$WORK/service.img"

vars=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

SERIAL="$WORK/serial.log"
service_disk_args service iommu_platform=on
echo "=== Boot: mode=services, svcd starting blkprobe on a disk of kind $DISK, timeout ${TIMEOUT}s"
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
    "${SERVICE_DISK_ARGS[@]}" \
    -drive "driver=blkdebug,image.driver=file,image.filename=$WORK/service.img,inject-error.0.event=none,inject-error.0.iotype=read,inject-error.0.sector=$BAD_SECTOR,if=none,id=service" \
    -device virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on \
    -netdev user,id=net0 \
    -serial "file:$SERIAL" >"$WORK/qemu.log" 2>&1 &
QEMU_PID=$!

# mode=services never powers off: wait for svcd to report blkprobe's exit,
# for a failure, for QEMU to exit early, or for the boot cap.
waited=0
while kill -0 "$QEMU_PID" 2>/dev/null; do
    grep -aqE "\[svcd\] blkprobe exited|KERNEL PANIC|!!! EXCEPTION !!!" "$SERIAL" && break
    [ "$waited" -ge "$TIMEOUT" ] && { echo "FAIL: no verdict from blkprobe within ${TIMEOUT}s"; break; }
    sleep 1
    waited=$((waited + 1))
done
kill "$QEMU_PID" 2>/dev/null
wait "$QEMU_PID" 2>/dev/null
QEMU_PID=""
LOG="$WORK/serial.clean.log"
tr -d '\r' <"$SERIAL" >"$LOG"

ok=1
fail() { echo "FAIL: $*"; ok=0; }
has() { grep -aqF -- "$1" "$LOG"; }

grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG" && fail "kernel exception or panic"
bash "$SCRIPT_DIR/kernel_complaints.sh" "$LOG" || ok=0
has "[blkprobe] FAIL" && fail "$(grep -aF "[blkprobe] FAIL" "$LOG" | head -n 1)"
has "[blkprobe] $((DISK_MIB * 2048)) sectors, depth $DISK_DEPTH" || fail "the disk's size or depth is not as expected"
has "[blkprobe] block device: 1 MiB written, flushed and read back" || fail "no transfer through the BlockDevice"
has "[blkprobe] sector $BAD_SECTOR failed, and none of the reads beside it" || fail "no bad sector told from its neighbours"
grep -aqE "\[blkprobe\] parked reads: [1-9][0-9]* sleeps ended by the disk" "$LOG" || fail "the disk ended no sleep"
for depth in 1 8; do
    for pass in "sequential write: 512 of 131072" "sequential read: 512 of 131072" \
                "random write: 16384 of 4096" "random read: 16384 of 4096"; do
        has "[blkprobe] depth $depth $pass bytes, " || fail "no pass: depth $depth $pass"
    done
done
has "[blkprobe] done" || fail "blkprobe did not finish"
has "[svcd] blkprobe exited 0" || fail "blkprobe did not exit 0"

# The host's view: every sector of the region holds its own number, twice
# (blockdrv/src/blk_workload.ritz stamp), and the last pass's mark, the same
# in all of them; past the region nothing was written.
python3 - "$WORK/service.img" <<'PY' || fail "the disk image does not hold what blkprobe wrote"
import struct, sys
image = open(sys.argv[1], "rb").read()
region = 64 << 20
marks = set()
for sector in range(region // 512):
    data = image[sector * 512:(sector + 1) * 512]
    number, mark = struct.unpack_from("<QQ", data, 0)
    tail, = struct.unpack_from("<Q", data, 504)
    if number != sector or tail != sector ^ mark:
        sys.exit(f"sector {sector} holds {number}, mark {mark}, tail {tail}")
    marks.add(mark)
if len(marks) != 1:
    sys.exit(f"{len(marks)} marks")
if any(image[region:]):
    sys.exit("a sector past the region was written")
PY

if [ "$ok" -eq 0 ]; then
    echo "--- serial (svcd, blkprobe, device, blk) ---"
    grep -aE "\[(svcd|blkprobe|device|quiesce|init|blk|virtio-blk|msix)\]" "$LOG" | tail -n 60
    echo "--- serial (tail) ---"
    tail -n 40 "$LOG"
    echo "--- qemu ---"
    tail -n 20 "$WORK/qemu.log" 2>/dev/null
    exit 1
fi
grep -aF "[blkprobe]" "$LOG"
echo "PASS: blkprobe wrote and read a disk of its own ($DISK) at depth 1 and 8, and the image holds what it wrote"
exit 0
