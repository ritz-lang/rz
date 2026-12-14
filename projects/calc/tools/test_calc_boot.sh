#!/bin/bash
# The calc gate: boot Indium with prismd and the image's /bin/calc as its one
# client (`-- client=/bin/calc`, init's prismd boot). calc prints each number
# its display shows on COM1 (calc.report); once it says `calc: shows 0`,
# tools/calc_keys.py types 12*3 and Enter over QMP, and calc must print
# `calc: shows 36`. Then QEMU is quit; the serial log must hold no kernel
# complaint, and the window size calc was given is printed.
#
# Usage: tools/test_calc_boot.sh
#        CALC_BOOTS=N      boot N times, each checked (default 1)
#        SKIP_BUILD=1      consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N    seconds a boot may take (default 120; TCG: x4)
#        ACCEL=kvm|tcg     the accelerator (default: KVM where it works, else
#                          TCG; harland/tools/accel.sh)
#        KEEP_WORK=DIR     copy each boot's serial log into DIR
#
# Exit: 0 = pass; 1 = a boot or a check failed; 3 = a required tool is
#       missing.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CALC_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$CALC_DIR")"
HARLAND_TOOLS="$PROJECTS_DIR/harland/tools"
BOOTS="${CALC_BOOTS:-1}"
GOP_WIDTH=1600
GOP_HEIGHT=900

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

. "$HARLAND_TOOLS/accel.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-120}")

. "$HARLAND_TOOLS/os_out.sh"
os_out_build

for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" "$INITRAMFS_BIN/prismd.elf" "$INITRAMFS_BIN/calc.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)" || setup_error "mktemp -d failed (is TMPDIR full?)"
keys_pid=""
cleanup() {
    [ -n "$keys_pid" ] && kill "$keys_pid" 2>/dev/null
    rm -rf "$WORK"
}
trap cleanup EXIT
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_TOOLS/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$ESP/harland/initramfs.tar" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
printf '%s\n' "-- client=/bin/calc" > "$ESP/harland/cmdline"

# One boot, its serial log in $WORK/boot-$1, typed at by calc_keys.py, which
# quits QEMU once calc shows 36. Its status is calc_keys.py's.
boot() {
    local dir="$WORK/boot-$1"
    mkdir -p "$dir"
    local vars=()
    if [ -n "$OVMF_VARS" ]; then
        cp "$OVMF_VARS" "$dir/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$dir/vars.fd")
    fi
    python3 "$SCRIPT_DIR/calc_keys.py" --serial "$dir/serial.log" \
        --qmp "$dir/qmp.sock" --timeout "$TIMEOUT" >"$dir/keys.log" 2>&1 &
    keys_pid="$!"
    local qrc=0 krc=0
    timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m 2G \
        -machine q35 -display none -no-reboot -monitor none \
        -device "VGA,edid=on,xres=$GOP_WIDTH,yres=$GOP_HEIGHT" \
        -device "virtio-keyboard-pci,romfile=" -device "virtio-tablet-pci" \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -drive "format=raw,file=fat:rw:$ESP" \
        -qmp "unix:$dir/qmp.sock,server=on,wait=off" \
        -serial "file:$dir/serial.log" >"$dir/qemu.err" 2>&1 || qrc=$?
    wait "$keys_pid" || krc=$?
    keys_pid=""
    [ "$qrc" -eq 124 ] && echo "FAIL: boot $1 timed out after ${TIMEOUT}s"
    return "$krc"
}

# Check boot $1 (calc_keys.py's status $2): 0 when calc showed 36 and the
# kernel did not complain.
check_boot() {
    local n="$1" dir="$WORK/boot-$1" rc="$2"
    local serial="$dir/serial.log"
    echo "----- calc boot $n/$BOOTS -----"
    grep -aE "^calc: |\[init_prismd\]|KERNEL PANIC|EXCEPTION" "$serial" | head -30
    if [ "$rc" -ne 0 ]; then
        echo "FAIL: boot $n: calc did not show 36 for 12*3"
    fi
    bash "$HARLAND_TOOLS/kernel_complaints.sh" "$serial" || rc=1
    if [ -n "${KEEP_WORK:-}" ]; then
        mkdir -p "$KEEP_WORK"
        cp "$serial" "$KEEP_WORK/calc-serial-$n.log" 2>/dev/null
    fi
    if [ "$rc" -ne 0 ]; then
        echo "----- boot $n keys -----"
        cat "$dir/keys.log" 2>/dev/null
        echo "----- boot $n serial log (tail) -----"
        tail -30 "$serial" 2>/dev/null
        echo "----- qemu stderr -----"
        head -20 "$dir/qemu.err" 2>/dev/null
    fi
    return "$rc"
}

failed=0
for n in $(seq 1 "$BOOTS"); do
    krc=0
    boot "$n" || krc=$?
    check_boot "$n" "$krc" || failed=$((failed + 1))
done
if [ "$failed" -ne 0 ]; then
    echo "FAIL: $failed of $BOOTS calc boot(s) failed"
    exit 1
fi
echo "PASS: $BOOTS calc boot(s): /bin/calc on prismd showed 36 for 12*3 and Enter"
