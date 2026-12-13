#!/bin/bash
# L1: lx boots a static musl hello in a long-mode guest (POSIX_PERSONALITY.md §4).
#
# lx is init. It loads lxk and /test/hello-musl, drops to ring 3, and the
# hello's unknown syscall, write and exit come back as hypercalls. Init is
# pid 1, so exit 0 powers the machine off.
#
# `svm` (the default) runs harland's SVM backend on TCG's HARLAND_SVM_CPU
# (accel.sh), since a KVM host CPU here has no SVM. `vmx` runs its VMX
# backend under KVM with the host CPU, and skips without KVM or VMX. The
# tier-1 list does not name this boot.
#
# Usage: tools/test_lx_boot.sh [svm|vmx]   (default svm; vmx needs KVM on a VMX host)
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N seconds the boot may take (default 300; TCG: x4)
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
command -v python3 >/dev/null || setup_error "python3 not found"
command -v timeout >/dev/null || setup_error "timeout not found"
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
    # KVM would pass -cpu host, and an Intel host has no SVM.
    accel_tcg "the guest runs under SVM and this host CPU has none" "$HARLAND_SVM_CPU"
else
    accel_vmx
fi
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

# The private init image is this tree's lx, even when the OS image was reused.
( cd "$ROOT_DIR" && ./rz build lx --compiler "$OS_COMPILER" ) || { echo "FAIL: lx did not build"; exit 1; }

LX_ELF="$ROOT_DIR/projects/lx/build/debug/lx.elf"
LXK_ELF="$ROOT_DIR/projects/lx/build/debug/lxk.elf"
HELLO="$ROOT_DIR/projects/lx/guest/hello-musl"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$LX_ELF" "$LXK_ELF" "$HELLO"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
LOG="$WORK/lx_boot.log"
cleanup() {
    if [ -n "${qpid:-}" ] && kill -0 "$qpid" 2>/dev/null; then
        kill "$qpid" 2>/dev/null || true
        wait "$qpid" 2>/dev/null || true
    fi
    if [ -n "${KEEP_WORK:-}" ]; then
        mkdir -p "$KEEP_WORK"
        cp "$LOG" "$KEEP_WORK/lx_boot.log" 2>/dev/null || true
    fi
    rm -rf "$WORK"
}
trap cleanup EXIT

BINDIR="$WORK/bindir"
mkdir -p "$BINDIR"
cp "$LX_ELF" "$BINDIR/lx.elf"
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$BINDIR" --init lx \
    --file "$HELLO:/test/hello-musl" \
    --file "$LXK_ELF:/bin/lxk.elf" \
    --output "$ESP/harland/initramfs.tar" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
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

echo "--- boot: lx musl hello (timeout ${TIMEOUT}s, ${ACCEL_ARGS[*]})"
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 1 -m 2G \
    -display none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "format=raw,file=fat:rw:$ESP"
rc=$?

if [ "$rc" -eq 124 ]; then
    echo "FAIL: timed out after ${TIMEOUT}s"
    exit 1
fi

fail=0
if [ ! -f "$LOG" ]; then
    echo "FAIL: no serial log"
    exit 1
fi
if grep -aqF "KERNEL PANIC" "$LOG" || grep -aqF "EXCEPTION" "$LOG" || grep -aqF "[vm] exit" "$LOG"; then
    echo "FAIL: the guest or the kernel died"
    fail=1
fi
grep -aqF "hello" "$LOG" || { echo "FAIL: no hello"; fail=1; }
grep -aqF "enosys 999" "$LOG" || { echo "FAIL: no enosys 999"; fail=1; }
grep -aqF "[exit] init exited with code 0" "$LOG" || { echo "FAIL: init did not exit 0"; fail=1; }
if [ "$fail" -ne 0 ]; then
    echo "----- serial -----"
    tail -n 80 "$LOG" || true
    exit 1
fi
echo "PASS: hello, enosys 999, init exit 0"
exit 0
