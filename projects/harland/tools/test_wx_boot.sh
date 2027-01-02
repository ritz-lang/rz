#!/bin/bash
# wx runs a Windows program under ntk, the Windows personality's guest kernel,
# up to ntdll's LdrInitializeThunk (projects/wx).
#
# init runs `/bin/wx /test/hello.exe one two`. ntk loads hello.exe and
# /lib/wx/ntdll.dll, makes the process and enters LdrInitializeThunk at guest
# ring 3. The ntdll.dll is wx's fixture startup.dll, which checks the TEB, the
# PEB, the CONTEXT, KUSER_SHARED_DATA and the syscalls from there, and ends the
# process with 0 or the number of the check that failed (startup.c). ntk names
# each syscall it does not have, once.
#
# `vmx` (the default) runs harland's VMX backend under KVM with the host
# CPU, and skips without KVM or VMX. `svm` runs its SVM backend on TCG's
# HARLAND_SVM_CPU (accel.sh), `svm-kvm` on a host CPU with SVM.
#
# Usage: tools/test_wx_boot.sh [vmx|svm|svm-kvm]
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N seconds the boot may take (default 120; TCG: x4)
#        KEEP_WORK=DIR  copy the serial log there
#        NTDLL=F        boot with F as ntdll.dll, such as our Wine's own, built
#                       by projects/wx/wine/build.sh. Until ntk has what it
#                       calls it fails on its own, so the boot passes once a
#                       syscall is named and wx has ended.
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

BACKEND="${1:-${LX_BACKEND:-vmx}}"
case "$BACKEND" in
    vmx|svm|svm-kvm) ;;
    *) echo "usage: $0 [vmx|svm|svm-kvm] (got '$BACKEND')" >&2; exit 2 ;;
esac

. "$SCRIPT_DIR/accel.sh"
accel_lx "$BACKEND"
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-120}")

. "$SCRIPT_DIR/os_out.sh"
. "$SCRIPT_DIR/esp_disk.sh"
os_out_build

# The image names a staged file <name>.elf, so /bin/ntk.elf is ntk.elf.elf.
WX_ELF="$INITRAMFS_BIN/wx.elf"
NTK_ELF="$INITRAMFS_BIN/ntk.elf.elf"
INIT_ELF="$INITRAMFS_BIN/init.elf"
PE_DIR="$PROJECTS_DIR/wx/test/fixtures/pe"
STARTUP_DLL="$PE_DIR/startup.dll"
NTDLL="${NTDLL:-$STARTUP_DLL}"
for f in "$INIT_ELF" "$WX_ELF" "$NTK_ELF" "$PE_DIR/hello.exe" "$NTDLL"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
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
cp "$INIT_ELF" "$WX_ELF" "$BINDIR/"
python3 "$SCRIPT_DIR/mkinitramfs.py" --bin-dir "$BINDIR" \
    --file "$NTK_ELF:/bin/ntk.elf" --file "$NTDLL:/lib/wx/ntdll.dll" \
    --file "$PE_DIR/hello.exe:/test/hello.exe" \
    --output "$ESP/harland/initramfs.tar" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
printf '%s\n' '-- run=/bin/wx /test/hello.exe one two' > "$ESP/harland/cmdline"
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
if [ "$NTDLL" = "$STARTUP_DLL" ]; then
    ! grep -aqF "ntk: the program stopped on exception" "$LOG" || check_failed "the program faulted"
    for line in "NtOpenKey is not implemented" "NtUserGetThreadState is not implemented" \
                "0x1ffe is no Windows syscall"; do
        times=$(grep -acF "ntk: $line" "$LOG")
        [ "$times" -eq 1 ] || check_failed "'ntk: $line' is on the console $times times, not once"
    done
    grep -aqF "[init] run /bin/wx exited 0" "$LOG" \
        || check_failed "startup.dll did not end with 0: $(grep -aoE "run /bin/wx exited [0-9]+" "$LOG")"
else
    grep -aqE "ntk: Nt[A-Za-z0-9]+ is not implemented" "$LOG" || check_failed "no syscall is named"
    grep -aqF "[init] run /bin/wx exited" "$LOG" || check_failed "the program did not end"
fi
if [ "$fail" -ne 0 ]; then
    echo "----- serial -----"
    tail -n 80 "$LOG"
    exit 1
fi
echo "PASS: ntk entered LdrInitializeThunk under wx on $BACKEND"
grep -aoE "ntk: .* (is not implemented|is no Windows syscall)" "$LOG"
