#!/bin/bash
# The self-host image carries the compiler sources and the guest verifies
# them (AGAST #5233). One boot of the Harland kernel with the OS image plus
# /src/rz (tools/build_selfhost_image.sh) and indium's src_check as /bin/init.
#
# src_check recomputes the sha256 of every file under /src/rz and compares it
# with the MANIFEST.sha256 shipped beside them, then reports:
#
#   [src_check] OK <n> files, <bytes> bytes     every file matches
#   [src_check] FAIL <path>: <why>              the first that does not
#   [src_check] mem free_bytes=<n> total_bytes=<n>
#   [src_check] tmp free_bytes=<n> (RAM-only; no separate quota)
#
# The mem lines are the guest headroom a full build needs: /tmp is the
# RAM-only runtime tree, so its space is the free pages, not a disk quota.
# The boot passes on the OK line, the mem lines, a clean power-off, and no
# kernel exception, panic or fault.
#
# The source tree is staged from this checkout, so the image carries the
# sources and manifest of the commit under test.
#
# KVM (-accel kvm -cpu host) where /dev/kvm opens and QEMU's KVM
# accelerator starts, else TCG, said up front; REQUIRE_KVM=1 makes TCG a
# SKIP (exit 0) instead, for the gate.
#
# Usage: tools/test_selfhost_boot.sh
#        SKIP_BUILD=1    consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N  seconds the boot may take (default 300; TCG: x4)
#        KEEP_WORK=DIR   copy the serial log (selfhost.log) into DIR
#        OVMF_CODE=F     OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass (or the REQUIRE_KVM skip); 1 a check or a build failed; 3 a
# required tool is missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
TIMEOUT="${BOOT_TIMEOUT:-300}"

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

ACCEL=(-cpu Haswell-v1) MODE=TCG
if ( exec 3<>/dev/kvm ) 2>/dev/null \
    && printf 'quit\n' | timeout 60 qemu-system-x86_64 -accel kvm -machine none \
        -display none -nodefaults -monitor stdio >/dev/null 2>&1; then
    ACCEL=(-accel kvm -cpu host) MODE=KVM
    echo "boot: KVM"
else
    if [ "${REQUIRE_KVM:-0}" = 1 ]; then
        echo "SKIP: KVM unavailable (REQUIRE_KVM=1)"
        exit 0
    fi
    TIMEOUT=$((TIMEOUT * 4))
    echo "boot: TCG (KVM unavailable)"
fi

# The OS image in out/<compiler>/<profile>/ (AGAST #5062), built once per
# compiler per gate by indium/tools/build_os.sh and consumed read-only here.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

for f in "$KERNEL_ELF" "$LOADER_EFI"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
trap '[ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT

# Build the image variant: the OS build plus /src/rz and its manifest.
bash "$HARLAND_DIR/tools/build_selfhost_image.sh" "$WORK/initramfs.qcow2" \
    > "$WORK/image.log" 2>&1 || { cat "$WORK/image.log"; echo "FAIL: building the self-host image failed"; exit 1; }
tr -d '\r' < "$WORK/image.log" | sed 's/^/  /'

ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
VARS=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        VARS=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

LOG="$WORK/selfhost.log"
echo "--- boot: src_check (timeout ${TIMEOUT}s)"
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL[@]}" -smp 2 -m 2G \
    -display none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "format=raw,file=fat:rw:$ESP" \
    -device virtio-blk-pci,drive=initramfs \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs"
qrc=$?

rc=0
grep -a '^\[src_check\]' "$LOG" | tr -d '\r'
if [ "$qrc" -eq 124 ]; then
    echo "FAIL: the boot did not power off within ${TIMEOUT}s"
    rc=1
elif [ "$qrc" -ne 0 ]; then
    echo "FAIL: QEMU exited $qrc"
    rc=1
fi
if grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG"; then
    echo "FAIL: kernel exception or panic on the serial console"
    rc=1
fi
if grep -aqF "[fault]" "$LOG"; then
    echo "FAIL: a process faulted: $(grep -aF "[fault]" "$LOG" | head -1 | tr -d '\r')"
    rc=1
fi
if grep -aqF "[src_check] FAIL" "$LOG"; then
    rc=1
fi
grep -aqE '^\[src_check\] OK [0-9]+ files, [0-9]+ bytes' "$LOG" \
    || { echo "FAIL: src_check did not report a matching tree"; rc=1; }
for want in "mem free_bytes=" "tmp free_bytes="; do
    grep -aqF "[src_check] $want" "$LOG" || { echo "FAIL: no \"[src_check] $want\""; rc=1; }
done
if [ "$rc" -ne 0 ]; then
    echo "----- serial tail -----"
    tail -c 4000 "$LOG" | tr -d '\r'
    echo
    echo "-----------------------"
    exit 1
fi
echo "PASS: /src/rz verified against its MANIFEST.sha256 on Harland ($MODE)"
exit 0
