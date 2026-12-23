#!/bin/bash
# V1 guest on either hypervisor backend (POSIX_PERSONALITY.md §3): SVM with
# nested paging under TCG, or VMX with EPT under KVM.
#
# The kernel's boot-test mode runs a one-page guest: it prints through a
# Write hypercall, sleeps on the one-shot timer, halts, tries a hypercall
# the hypercall table refuses, then touches an unmapped guest address. The
# owner is still alive after that last run ends the VM. Before the guest,
# a destroyed VM's capabilities are refused once its slot is reused; after
# it, vm-grant sees a process without HYPERVISOR refused, and vm-exit sees
# a process's exit free the VMs it held. A CPU without SVM
# logs no vm line. The svm backend forces TCG's qemu64 with svm and npt,
# because KVM on an Intel host is the host CPU and that CPU has no SVM. The
# vmx backend needs KVM, since TCG does not implement VMX, and a host CPU
# with VMX (nested, when this host is itself a VM); without them it prints
# SKIP and exits 0.
#
# The tier-1 list does not name vm. Haswell, which that boot uses, would
# fail a required vm line.
#
# Usage: tools/test_vm_boot.sh [svm|vmx]    (default svm)
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N seconds the boot may take (default 600; TCG: x4)
#        KEEP_WORK=DIR  copy the serial log there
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

BACKEND="${1:-svm}"
case "$BACKEND" in
    svm|vmx) ;;
    *) echo "usage: $0 [svm|vmx] (got '$BACKEND')" >&2; exit 2 ;;
esac

. "$SCRIPT_DIR/accel.sh"
if [ "$BACKEND" = svm ]; then
    # KVM would pass -cpu host. An Intel host has no SVM, so the guest would
    # never run and the boot would log nothing about it.
    accel_tcg "the guest runs under SVM and this host CPU has none" "$HARLAND_SVM_CPU"
else
    accel_vmx
fi
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-600}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

for f in "$KERNEL_ELF" "$LOADER_EFI"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
if [ "$BACKEND" = svm ]; then LOG_NAME=vm_boot.log; else LOG_NAME="vm_boot_$BACKEND.log"; fi
LOG="$WORK/$LOG_NAME"
cleanup() {
    if [ -n "${qpid:-}" ] && kill -0 "$qpid" 2>/dev/null; then
        kill "$qpid" 2>/dev/null || true
        wait "$qpid" 2>/dev/null || true
    fi
    if [ -n "${KEEP_WORK:-}" ]; then
        mkdir -p "$KEEP_WORK"
        cp "$LOG" "$KEEP_WORK/${LOG_NAME}" 2>/dev/null || true
    fi
    rm -rf "$WORK"
}
trap cleanup EXIT

python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }

ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
: > "$ESP/harland/boot-test"

VARS=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        VARS=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

echo "--- boot: vm guest on $BACKEND (timeout ${TIMEOUT}s, ${ACCEL_ARGS[*]})"
qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m 2G \
    -display none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "format=raw,file=fat:rw:$ESP" \
    -device virtio-blk-pci,drive=initramfs \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" &
qpid=$!

i=0
while [ "$i" -lt "$TIMEOUT" ]; do
    if ! kill -0 "$qpid" 2>/dev/null; then
        break
    fi
    if [ -f "$LOG" ] && grep -aqF "[boot-test] PASS vm" "$LOG" \
        && grep -aqF "vm-guest" "$LOG" \
        && grep -aqF "vm-woke" "$LOG" \
        && grep -aqF "[vm] owner survived" "$LOG" \
        && grep -aqF "[boot-test] PASS vm-grant" "$LOG" \
        && grep -aqF "[boot-test] PASS vm-exit" "$LOG" \
        && { [ "$BACKEND" != svm ] || { grep -aqF "[boot-test] PASS vm-smp" "$LOG" \
            && grep -aqF "[boot-test] PASS vm-masked" "$LOG" \
            && grep -aqF "[boot-test] PASS vm-hlt-iret" "$LOG" \
            && grep -aqF "[boot-test] PASS vm-smp-intr" "$LOG" \
            && grep -aqF "[boot-test] PASS vm-runner-stop" "$LOG" \
            && grep -aqF "[boot-test] PASS vm-runner-wake" "$LOG" \
            && grep -aqE '\[boot-test\] PASS vm-runner([^-]|$)' "$LOG"; }; }; then
        kill "$qpid" 2>/dev/null || true
        wait "$qpid" 2>/dev/null || true
        qpid=
        break
    fi
    if [ -f "$LOG" ] && { grep -aqF "[boot-test] FAIL vm" "$LOG" || grep -aqF "KERNEL PANIC" "$LOG"; }; then
        # Let the panic line finish, then stop. The VM result is already in the log.
        sleep 1
        kill "$qpid" 2>/dev/null || true
        wait "$qpid" 2>/dev/null || true
        qpid=
        break
    fi
    sleep 1
    i=$((i + 1))
done
if [ -n "${qpid:-}" ] && kill -0 "$qpid" 2>/dev/null; then
    kill "$qpid" 2>/dev/null || true
    wait "$qpid" 2>/dev/null || true
    qpid=
    echo "FAIL: the vm guest did not finish within ${TIMEOUT}s"
    exit 1
fi

rc=0
fail() { echo "FAIL: $*"; rc=1; }
if ! grep -aqF "[boot-test] PASS vm" "$LOG"; then
    fail "no [boot-test] PASS vm"
fi
if ! grep -aqF "vm-guest" "$LOG"; then
    fail "the guest's Write hypercall did not reach the console"
fi
if ! grep -aqF "vm-woke" "$LOG"; then
    fail "the timer did not wake the guest"
fi
if ! grep -aqF "[vm] owner survived" "$LOG"; then
    fail "the owner did not survive the unmapped guest access"
fi
if ! grep -aqF "[boot-test] PASS vm-grant" "$LOG"; then
    fail "VmCreate without HYPERVISOR was not refused with Perm"
fi
if ! grep -aqF "[boot-test] PASS vm-exit" "$LOG"; then
    fail "a process's exit did not free the VMs it held, or its quota did not hold"
fi
if [ "$BACKEND" = svm ] && ! grep -aqF "[boot-test] PASS vm-smp" "$LOG"; then
    fail "two vCPUs on two CPUs did not each arm and take their own timers while a vCPU was allocated"
fi
if [ "$BACKEND" = svm ] && ! grep -aqF "[boot-test] PASS vm-masked" "$LOG"; then
    fail "a vector sent with IF clear reached the guest before its sti, or not as its shadow ended"
fi
if [ "$BACKEND" = svm ] && ! grep -aqF "[boot-test] PASS vm-hlt-iret" "$LOG"; then
    fail "a timer that ended a halt did not return past the hlt"
fi
if [ "$BACKEND" = svm ] && ! grep -aqF "[boot-test] PASS vm-smp-intr" "$LOG"; then
    fail "a kick to the AP did not reach its host handler while its guest ran with IF set, or reached the guest"
fi
if [ "$BACKEND" = svm ] && ! grep -aqF "[boot-test] PASS vm-runner-stop" "$LOG"; then
    fail "a VM freed while its vCPUs ran on runners was refused, or a vCPU outlived it"
fi
if [ "$BACKEND" = svm ] && ! grep -aqF "[boot-test] PASS vm-runner-wake" "$LOG"; then
    fail "an owner's inject did not wake its vCPU from VmIdle, or a look at its VM did not return"
fi
if [ "$BACKEND" = svm ] && ! grep -aqE '\[boot-test\] PASS vm-runner([^-]|$)' "$LOG"; then
    fail "two sibling vCPUs started on runners did not take turns by VmIpi and VmIdle and each halt once"
fi
if grep -aqF "[boot-test] FAIL vm" "$LOG"; then
    fail "a vm boot test failed"
fi
if grep -aqF "KERNEL PANIC" "$LOG"; then
    fail "kernel panic on the serial console"
fi
if [ "$rc" -eq 0 ]; then
    echo "PASS: $BACKEND vm guest printed, woke, the owner survived, and VM caps, grant and exit held"
fi
exit "$rc"
