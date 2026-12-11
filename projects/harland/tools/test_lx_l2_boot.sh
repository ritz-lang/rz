#!/bin/bash
# L2: lx boots a static musl busybox and runs ls, cat, wc, and sh -c.
#
# lx is init. /test/busybox selects the command path; hello stays the path
# when that file is absent. Each command is its own guest. Init is pid 1,
# so exit 0 powers the machine off.
#
# KVM on this host is the host CPU and that CPU has no SVM, so this forces
# TCG on HARLAND_SVM_CPU (accel.sh). The tier-1 list does not name lx.
#
# Usage: tools/test_lx_l2_boot.sh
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

. "$SCRIPT_DIR/accel.sh"
# KVM would pass -cpu host. This machine has no SVM.
accel_tcg "the guest runs under SVM and this host CPU has none" "$HARLAND_SVM_CPU"
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-600}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

# The private init image is this tree's lx, even when the OS image was reused.
( cd "$ROOT_DIR" && ./rz build lx --compiler "$OS_COMPILER" ) || { echo "FAIL: lx did not build"; exit 1; }

LX_ELF="$ROOT_DIR/projects/lx/build/debug/lx.elf"
LXK_ELF="$ROOT_DIR/projects/lx/build/debug/lxk.elf"
BUSYBOX="$ROOT_DIR/projects/lx/guest/busybox-musl"
MSG="$ROOT_DIR/projects/lx/guest/msg"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$LX_ELF" "$LXK_ELF" "$BUSYBOX" "$MSG"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
LOG="$WORK/lx_l2_boot.log"
cleanup() {
    if [ -n "${qpid:-}" ] && kill -0 "$qpid" 2>/dev/null; then
        kill "$qpid" 2>/dev/null || true
        wait "$qpid" 2>/dev/null || true
    fi
    if [ -n "${KEEP_WORK:-}" ]; then
        mkdir -p "$KEEP_WORK"
        cp "$LOG" "$KEEP_WORK/lx_l2_boot.log" 2>/dev/null || true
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
    --file "$BUSYBOX:/test/busybox" \
    --file "$MSG:/test/msg" \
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

echo "--- boot: lx busybox (timeout ${TIMEOUT}s, ${ACCEL_ARGS[*]})"
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 1 -m 2G \
    -display none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "format=raw,file=fat:rw:$ESP"
rc=$?

if [ "$rc" -eq 124 ]; then
    echo "FAIL: timed out after ${TIMEOUT}s"
    exit 1
fi

if [ ! -f "$LOG" ]; then
    echo "FAIL: no serial log"
    exit 1
fi

python3 - "$LOG" <<'PY'
import re
import sys
log = open(sys.argv[1], "rb").read()
fail = False
# "lx: guest halted" follows lxk's report of a guest fault (`ud <rip>`).
for bad in (b"KERNEL PANIC", b"EXCEPTION", b"[vm] exit", b"lx: guest halted"):
    if bad in log:
        print("FAIL: found", bad.decode())
        fail = True
# Ordered markers. ls lists msg and busybox one per line, or in columns when
# the console answers as a tty. "a" and "b" are whole lines between cat's
# alpha and the missing-file error, so a stray letter earlier in the boot does
# not count. One marker: the newline between the lines is shared, so
# searching for "\na\n" and then "\nb\n" misses the second.
marks = [rb"\nmsg\s+busybox\n", rb"alpha\n", rb"/test/msg", rb"\na\nb\n", rb"can't open",
         rb"No such file", rb"Pid:", rb"lx: done", rb"\[exit\] init exited with code 0"]
pos = 0
for mark in marks:
    found = re.compile(mark).search(log, pos)
    if found is None:
        print("FAIL: missing", mark.decode())
        fail = True
        break
    pos = found.end()
if fail:
    sys.exit(1)
print("PASS: ls, cat, wc, sh -c, missing path, proc, init exit 0")
PY
status=$?
if [ "$status" -ne 0 ]; then
    echo "----- serial -----"
    tail -n 120 "$LOG" || true
    exit 1
fi
exit 0
