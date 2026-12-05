#!/bin/bash
# Boot harland from a USB stick with \harland\crash-usb: the kernel hands
# the frame seat to /bin/netd, then raises a #UD, and the panic writes its
# crash ring over \harland\crash.log on the stick (docs/CRASH_EXPORT.md
# "The boot stick").
#
# The stick is the image projects/indium/tools/mkuefi.py builds for real
# sticks (FAT32, \harland\crash.log reserved), on QEMU's usb-storage behind
# a qemu-xhci; OVMF boots it as removable media. The machine translates DMA
# (q35, intel-iommu) so the virtio-net goes to netd and the seat handoff
# runs: after it the kernel's network stack is released, and the network
# export (test_crash_export_boot.sh) has nothing to send. The boot passes
# when:
#   - the kernel found the crash file on the stick and handed the seat to
#     netd before the panic;
#   - the panic banner and the halt reached serial; and
#   - \harland\crash.log, read back from the image, holds the panic banner,
#     the [crash-usb] trigger line and the halt as its newest line, and its
#     last 12 lines each appear in the serial log, byte for byte.
#
#   bash projects/harland/tools/test_crash_usb_boot.sh
#   SKIP_BUILD=1      consume the existing out/<compiler>/<profile>/ image read-only
#   BOOT_TIMEOUT=N    seconds QEMU may run (default 180; TCG: x4)
#   ACCEL=kvm|tcg     QEMU accelerator (default: kvm when QEMU can start under it)
#   KEEP_WORK=DIR     copy the serial log and the crash file there
#
# Exit: 0 = pass; 1 = a check failed; 3 = a required tool is missing.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v python3 >/dev/null || setup_error "python3 not found"
command -v mcopy >/dev/null || setup_error "mcopy not found (install mtools)"
[ -x /usr/sbin/mkfs.vfat ] || [ -x /sbin/mkfs.vfat ] || command -v mkfs.vfat >/dev/null \
    || setup_error "mkfs.vfat not found (install dosfstools)"
qemu-system-x86_64 -device help 2>/dev/null | grep -q '"usb-storage"' \
    || setup_error "this QEMU has no usb-storage device"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi

. "$SCRIPT_DIR/accel.sh"
# OVMF fails to load BOOTX64.EFI from a usb-storage ESP about 1 boot in 3
# under KVM, never under TCG (AGAST #5746).
accel_tcg "OVMF loses the usb-storage boot entry under KVM (AGAST #5746)"
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-180}")

# The OS image: /bin/netd, which takes the seat, is in its initramfs.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

WORK="$(mktemp -d)" || setup_error "mktemp -d failed"
trap '[ -n "${KEEP_WORK:-}" ] && cp "$WORK"/serial.log "$WORK"/crash.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
export MTOOLS_SKIP_CHECK=1

python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
: > "$WORK/startup.nsh"
UEFI_TRACE=0 python3 "$PROJECTS_DIR/indium/tools/mkuefi.py" "$WORK/stick.img" "$LOADER_EFI" "$KERNEL_ELF" \
    "$WORK/startup.nsh" >/dev/null || { echo "FAIL: mkuefi.py failed"; exit 1; }
: > "$WORK/crash-usb"
mcopy -i "$WORK/stick.img" "$WORK/crash-usb" ::/harland/crash-usb || { echo "FAIL: marking the stick"; exit 1; }

vars=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

SERIAL="$WORK/serial.log"
: > "$SERIAL"

qemu-system-x86_64 -audio none -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" -smp 4 -m 2G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -device qemu-xhci,id=xhci \
    -drive "if=none,id=stick,format=raw,file=$WORK/stick.img" \
    -device usb-storage,bus=xhci.0,drive=stick,removable=on \
    -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -netdev user,id=net0 \
    -device virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,iommu_platform=on \
    -serial "file:$SERIAL" >"$WORK/qemu.err" 2>&1 &
QPID=$!

# The crash file is written after the kernel logs the halt; give the write
# its moment once the halt is on serial, then stop QEMU so the image is
# closed before it is read.
deadline=$((SECONDS + TIMEOUT))
while [ "$SECONDS" -lt "$deadline" ]; do
    grep -aq "System halted." "$SERIAL" && break
    kill -0 "$QPID" 2>/dev/null || break
    sleep 0.5
done
sleep 3
kill "$QPID" 2>/dev/null
wait "$QPID" 2>/dev/null

if [ -s "$WORK/qemu.err" ]; then
    cat "$WORK/qemu.err"
fi

mcopy -n -i "$WORK/stick.img" ::/harland/crash.log "$WORK/crash.log" 2>/dev/null || : > "$WORK/crash.log"

python3 -I - "$SERIAL" "$WORK/crash.log" <<'PY'
import sys

serial = open(sys.argv[1], "rb").read().decode("utf-8", "replace")
raw = open(sys.argv[2], "rb").read()
# The kernel fills the file with the newest ring bytes and zeros the rest.
export = raw.rstrip(b"\0").decode("utf-8", "replace")

failures = []


def need(cond, msg):
    if not cond:
        failures.append(msg)


need("crash file \\harland\\crash.log ready" in serial,
     "the kernel never found \\harland\\crash.log on the stick")
need("[net] seat -> netd pid" in serial, "the kernel never handed the frame seat to netd")
need("[crash-usb] raising #UD after the seat handoff" in serial, "the crash-usb trigger never ran")
seat_at = serial.find("[net] seat -> netd pid")
need(0 <= seat_at < serial.find("*** KERNEL PANIC ***"), "the panic was not after the seat handoff")
need("*** KERNEL PANIC ***" in serial, "no kernel panic banner on serial")
need("System halted." in serial, "the serial log did not reach the halt")
need(len(raw) > 0, "no \\harland\\crash.log on the image")
need(len(export) > 0, "\\harland\\crash.log is still all zeros: the panic wrote nothing")
need("*** KERNEL PANIC ***" in export, "the crash file has no panic banner")
need("[crash-usb] raising #UD after the seat handoff" in export,
     "the crash file lacks the crash-usb trigger line")
need("!!! EXCEPTION !!!" in export, "the crash file lacks the exception report")

lines = [line for line in export.splitlines() if line.strip()]
tail = lines[-12:]
missing = [line for line in tail if line not in serial]
need(not missing, "crash-file tail lines the serial log never wrote: %r" % missing[:2])
need(bool(tail) and tail[-1].endswith("System halted."),
     "the crash file's newest line is not the halt line")

if failures:
    print("FAIL: crash ring on the boot stick")
    for f in failures:
        print("  - " + f)
    print("--- crash file tail ---")
    print("\n".join(lines[-20:]))
    sys.exit(1)

print(f"PASS: crash ring on the boot stick ({len(export)} of {len(raw)} bytes, {len(lines)} lines)")
print("  last line: " + tail[-1])
PY
rc=$?

if [ "$rc" -ne 0 ]; then
    echo "--- serial (tail) ---"
    tail -n 60 "$SERIAL" 2>/dev/null
fi
exit "$rc"
