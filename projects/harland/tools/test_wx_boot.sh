#!/bin/bash
# W0: wx boots ntk, the Windows personality's guest kernel, in a VM
# (projects/wx).
#
# wx is init. It loads /bin/ntk.elf, and ntk prints one line at guest ring 0
# through a Write hypercall, leaves exit code 0 and halts. Init is pid 1, so
# its exit powers the machine off. Both programs are the OS image's own.
#
# `vmx` (the default) runs harland's VMX backend under KVM with the host
# CPU, and skips without KVM or VMX. `svm` runs its SVM backend on TCG's
# HARLAND_SVM_CPU (accel.sh).
#
# Usage: tools/test_wx_boot.sh [vmx|svm]
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N seconds the boot may take (default 120; TCG: x4)
#        KEEP_WORK=DIR  copy the serial log there
#        OVMF_CODE=F    OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass; 1 a check or a build failed; 3 a required tool is missing.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

for tool in qemu-system-x86_64 python3 timeout; do
    command -v "$tool" >/dev/null || setup_error "$tool not found"
done
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi

BACKEND="${1:-vmx}"
case "$BACKEND" in
    vmx|svm) ;;
    *) echo "usage: $0 [vmx|svm] (got '$BACKEND')" >&2; exit 2 ;;
esac

. "$SCRIPT_DIR/accel.sh"
if [ "$BACKEND" = vmx ]; then
    accel_vmx
else
    accel_tcg "the guest runs under SVM and this host CPU has none" "$HARLAND_SVM_CPU"
fi
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-120}")

. "$SCRIPT_DIR/os_out.sh"
. "$SCRIPT_DIR/esp_disk.sh"
os_out_build

# The image names a staged file <name>.elf, so /bin/ntk.elf is ntk.elf.elf.
WX_ELF="$INITRAMFS_BIN/wx.elf"
NTK_ELF="$INITRAMFS_BIN/ntk.elf.elf"
for f in "$WX_ELF" "$NTK_ELF"; do
    [ -f "$f" ] || { echo "FAIL: not in the image: $f"; exit 1; }
done

WORK="$(mktemp -d)"
LOG_NAME="wx_boot_$BACKEND.log"
LOG="$WORK/$LOG_NAME"
cleanup() {
    if [ -n "${KEEP_WORK:-}" ] && [ -f "$LOG" ]; then
        mkdir -p "$KEEP_WORK"
        cp "$LOG" "$KEEP_WORK/$LOG_NAME"
    fi
    rm -rf "$WORK"
}
trap cleanup EXIT

BINDIR="$WORK/bindir"
ESP="$WORK/esp"
mkdir -p "$BINDIR" "$ESP/EFI/BOOT" "$ESP/harland"
cp "$WX_ELF" "$BINDIR/wx.elf"
python3 "$SCRIPT_DIR/mkinitramfs.py" --bin-dir "$BINDIR" --init wx \
    --file "$NTK_ELF:/bin/ntk.elf" \
    --output "$ESP/harland/initramfs.tar" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
esp_disk "$ESP" || exit 1

VARS=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        VARS=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

echo "--- boot: wx and ntk on $BACKEND (timeout ${TIMEOUT}s, ${ACCEL_ARGS[*]})"
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 1 -m 2G \
    -display none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    "${ESP_DISK[@]}"
qemu_rc=$?

fail=0
check_failed() { echo "FAIL: $*"; fail=1; }
[ "$qemu_rc" -ne 124 ] || check_failed "timed out after ${TIMEOUT}s"
[ "$qemu_rc" -eq 0 ] || [ "$qemu_rc" -eq 124 ] || check_failed "qemu exited $qemu_rc"
touch "$LOG"
for died in "KERNEL PANIC" "EXCEPTION" "[vm] exit"; do
    ! grep -aqF "$died" "$LOG" || check_failed "the guest or the kernel died: $died"
done
grep -aqF "ntk: running at guest ring 0" "$LOG" || check_failed "ntk's line is not on the console"
grep -aqF "[exit] init exited with code 0" "$LOG" || check_failed "wx did not exit with ntk's code 0"
if [ "$fail" -ne 0 ]; then
    echo "----- serial -----"
    tail -n 80 "$LOG"
    exit 1
fi
echo "PASS: ntk printed its line under wx on $BACKEND and exited 0"
