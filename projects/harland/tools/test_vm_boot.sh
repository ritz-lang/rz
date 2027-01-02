#!/bin/bash
# V1 guest on harland's VMX or SVM backend (POSIX_PERSONALITY.md §3), under KVM.
#
# The kernel's boot-test mode runs a one-page guest: it prints through a
# Write hypercall, sleeps on the one-shot timer, halts, tries a hypercall
# the hypercall table refuses, then touches an unmapped guest address. The
# owner is still alive after that last run ends the VM. Before the guest,
# a destroyed VM's capabilities are refused once its slot is reused; after
# it, vm-grant sees a process without HYPERVISOR refused, and vm-exit sees
# a process's exit free the VMs it held. Then vm-rdtscp runs a guest that
# executes RDTSCP when its CPUID reports it: on a host CPU with RDTSCP it
# must run it, not take #UD, as Go's runtime.cputicks does on a spin. Then
# vm-contain runs a guest per instruction that would reach the host (MSRs,
# ports, VMSAVE, XSETBV and the rest) and sees the host unchanged after each,
# then guests that would keep the CPU: a spin with interrupts off, and an #AC
# and a #DB that their own delivery raises again. A host CPU has to loop on
# them, and BOOT_TIMEOUT is the watchdog of one that harland loses to one.
# TCG can abort on the #DB guest, so there, and only there, harland skips it.
#
# LX_BACKEND picks the backend (accel.sh): vmx (the default) and svm-kvm need
# KVM and that host CPU, nested when this host is itself a VM, and print SKIP
# and exit 0 without them. The multi-CPU guests, which only SVM runs, are
# judged by the lx suite's boot (tools/boot_suite.sh lx, suite_checks.py).
#
# Usage: tools/test_vm_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image
#        LX_BACKEND=B   vmx (the default), svm-kvm or svm (TCG)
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

. "$SCRIPT_DIR/accel.sh"
LX_BACKEND="${LX_BACKEND:-vmx}"
accel_lx "$LX_BACKEND"
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-600}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

for f in "$KERNEL_ELF" "$LOADER_EFI"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
LOG_NAME="vm_boot_$LX_BACKEND.log"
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

echo "--- boot: vm guest on $LX_BACKEND (timeout ${TIMEOUT}s, ${ACCEL_ARGS[*]})"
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
        && grep -aqF "[boot-test] PASS vm-rdtscp" "$LOG" \
        && grep -aqF "[boot-test] PASS vm-contain" "$LOG"; then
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
    echo "FAIL: the vm guest did not finish within ${TIMEOUT}s: $(grep -aF '[vm-contain]' "$LOG" | tail -n 1)"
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
if ! grep -aqF "[boot-test] PASS vm-rdtscp" "$LOG"; then
    fail "the guest could not run the RDTSCP its CPUID reports: $(grep -aF -m1 '[vm-smp]' "$LOG")"
fi
if ! grep -aqF "[boot-test] PASS vm-contain" "$LOG"; then
    fail "a guest kernel reached the host:
$(grep -aF '[vm-contain]' "$LOG")"
fi
grep -aF "[vm-contain] wbinvd: not intercepted" "$LOG" | sed 's/^/NOTE: /'
# A host CPU raises both exceptions, and loops on the #AC on either backend. On
# VMX the #DB comes once: an exit drops the guest's breakpoints.
LOOPS=("#AC loop")
[ "$LX_BACKEND" = svm-kvm ] && LOOPS+=("#DB loop")
if [ "$ACCEL" = kvm ]; then
    for loop in "${LOOPS[@]}"; do
        grep -aqF "[vm-contain] $loop: exits" "$LOG" || fail "the $loop guest did not loop on this CPU"
    done
    if grep -aqF "did not raise the exception" "$LOG"; then
        fail "a loop guest's exception was not raised: $(grep -aF 'did not raise' "$LOG")"
    fi
    if grep -aqF "[vm-contain] #DB loop: skipped" "$LOG"; then
        fail "the #DB loop guest was skipped on a host CPU"
    fi
elif ! grep -aqF "[vm-contain] #DB loop: skipped" "$LOG"; then
    fail "the #DB loop guest, which can abort QEMU's TCG, was not skipped"
fi
# -cpu host gives the guest the host's RDTSCP, so a CPUID that hides it is a
# regression too, not a pass.
if [ "$ACCEL" = kvm ] && grep -qw rdtscp /proc/cpuinfo \
    && ! grep -aqF "[vm-rdtscp] the guest ran the RDTSCP its CPUID reports" "$LOG"; then
    fail "the host CPU has RDTSCP but the guest did not run it: $(grep -aF -m1 '[vm-rdtscp]' "$LOG")"
fi
if grep -aqF "[boot-test] FAIL vm" "$LOG"; then
    fail "a vm boot test failed"
fi
if grep -aqF "KERNEL PANIC" "$LOG"; then
    fail "kernel panic on the serial console"
fi
if [ "$rc" -eq 0 ]; then
    echo "PASS: the $LX_BACKEND guest printed, woke, the owner survived, VM caps, grant and exit held, RDTSCP ran, and a guest kernel stayed inside its VM"
fi
exit "$rc"
