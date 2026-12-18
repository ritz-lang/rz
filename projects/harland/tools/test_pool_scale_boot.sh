#!/bin/bash
# /var and /home are bounded by the disk, not by RAM (docs/PERSISTENT_TREE.md):
# on a guest of GUEST_MEM (2G) the persistent tree takes more MiB of files
# than the guest has RAM and reads every byte back; the shipped image
# refuses a write with EROFS; /tmp refuses a file past its cap with ENOSPC.
# SCALE_MIB (3072) is what the checker asks for; a Goliath 2 pool holds
# less than its disk (labels, the metadata's second copy), so it writes
# what fits, and the boot passes only when that is more than GUEST_MEM.
#
# One boot of the Indium image (the initramfs on the first virtio-blk disk)
# with a blank raw storage disk of STORAGE_SIZE on the second, which the
# kernel formats as a pool. The ESP's harland/cmdline is
# `-- run=/test/pool_scale_check SCALE_MIB FILE_MIB`: init runs it, prints
# `[init] run ... exited N` and powers off. pool_scale_check
# (tier1/src/pool_scale_check.ritz) writes the files under /home/scale a MiB
# per write, reads them back and checks each byte, then tries /bin and /tmp.
# Before this design the whole persistent tree lived in kernel heap, so the
# boot ran out of memory long before SCALE_MIB.
#
# Usage: tools/test_pool_scale_boot.sh
#        SCALE_MIB=N     MiB to write under /home (default 3072)
#        FILE_MIB=N      MiB per file (default 512)
#        GUEST_MEM=M     the guest's RAM (default 2G)
#        STORAGE_SIZE=S  the storage disk (default 4G)
#        SKIP_BUILD=1    consume the existing out/<compiler>/<profile>/ image read-only
#        BOOT_TIMEOUT=N  seconds for the whole boot (default 1800; TCG: x4)
#        ACCEL=kvm|tcg   the accelerator (default: KVM where it works; tools/accel.sh)
#        KEEP_WORK=DIR   keep the serial log there
#        OVMF_CODE=F     OVMF firmware (default: search the usual paths)
#
# Exit: 0 = pass; 1 = a check failed or a build failed; 3 = a required tool
#       is missing: a SETUP ERROR, as test_tier1_boot.sh.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"

SCALE_MIB="${SCALE_MIB:-3072}"
FILE_MIB="${FILE_MIB:-512}"
GUEST_MEM="${GUEST_MEM:-2G}"
STORAGE_SIZE="${STORAGE_SIZE:-4G}"
PROGRAM=/test/pool_scale_check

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
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-1800}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" "$INITRAMFS_TEST/pool_scale_check.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)" || setup_error "mktemp -d failed"
trap '[ -n "${KEEP_WORK:-}" ] && mkdir -p "$KEEP_WORK" && cp "$WORK"/pool_scale.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT

qemu-img create -q -f raw "$WORK/storage.raw" "$STORAGE_SIZE" || { echo "FAIL: qemu-img create failed"; exit 1; }
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
printf '%s\n' "-- run=$PROGRAM $SCALE_MIB $FILE_MIB" > "$ESP/harland/cmdline"
VARS=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        VARS=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

LOG="$WORK/pool_scale.log"
echo "--- boot: $SCALE_MIB MiB under /home on -m $GUEST_MEM, storage $STORAGE_SIZE (timeout ${TIMEOUT}s)"
started=$(date +%s)
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m "$GUEST_MEM" \
    -display none -vga none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "format=raw,file=fat:rw:$ESP" \
    -device virtio-blk-pci,drive=initramfs \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -device virtio-blk-pci,drive=storage \
    -drive "file=$WORK/storage.raw,format=raw,if=none,id=storage"
qrc=$?
wall=$(( $(date +%s) - started ))

rc=0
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
bash "$SCRIPT_DIR/kernel_complaints.sh" "$LOG" || rc=1
mounted="$(grep -aoE '\[(OK|!!)\] Persistent storage[^\r]*' "$LOG" | tail -1)"
if printf '%s' "$mounted" | grep -q '^\[OK\]'; then
    echo "PASS: the pool mounted: $mounted"
else
    echo "FAIL: the pool did not mount: ${mounted:-no Persistent storage line}"
    rc=1
fi
verdict="$(grep -aoE 'pool_scale: (PASS|FAIL)[^\r]*' "$LOG" | tail -1)"
exit_line="$(grep -aoE "\[init\] run $PROGRAM exited -?[0-9]+" "$LOG" | head -1)"
case "$verdict" in
    "pool_scale: PASS"*) echo "PASS: ${verdict#pool_scale: PASS }" ;;
    *) echo "FAIL: ${verdict:-no pool_scale verdict on the serial console}"; rc=1 ;;
esac
# More than the guest's RAM, or the run proves nothing about memory.
ram_mib="$(python3 -c 'import sys; v=sys.argv[1].upper(); n=float(v[:-1]); print(int(n*1024 if v.endswith("G") else n))' "$GUEST_MEM")"
written="$(printf '%s' "$verdict" | grep -oE 'PASS [0-9]+ MiB' | grep -oE '[0-9]+')"
if [ -n "$written" ] && [ "$written" -le "$ram_mib" ]; then
    echo "FAIL: $written MiB under /home is not more than the guest's $ram_mib MiB of RAM"
    rc=1
fi
if [ "${exit_line##* }" != 0 ]; then
    echo "FAIL: ${exit_line:-no \"[init] run $PROGRAM exited N\" line}"
    rc=1
fi
echo "pool scale: $SCALE_MIB MiB on -m $GUEST_MEM, boot wall ${wall}s ($ACCEL)"
if [ "$rc" -ne 0 ]; then
    echo "----- serial tail -----"
    tail -c 3000 "$LOG" | tr -d '\r'
    echo
    echo "-----------------------"
    exit 1
fi
echo "PASS: the persistent tree holds more than RAM ($ACCEL)"
exit 0
