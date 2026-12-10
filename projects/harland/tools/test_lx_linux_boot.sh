#!/bin/bash
# `linux`: Alpine from a terminal. linuxinit is init and drives /bin/linux
# from /home/harland the way a user would:
#
#   linux uname -a                 the first run makes the Alpine root
#   linux sh -c 'echo hi > ~/x'    then ~/x is read natively, on the host
#   linux                          an interactive ash: ls, uname -m, then a
#                                  sleep that Ctrl-C ends (status 130), exit
#   linux apk add htop             refused: the guest has no network
#
# The image carries Alpine's minirootfs where an Indium image does. Every
# pty transcript is copied to the serial line.
#
# KVM on this host is the host CPU and that CPU has no SVM, so this forces
# TCG's qemu64 with svm and npt. The tier-1 list does not name this boot.
#
# Usage: tools/test_lx_linux_boot.sh
#        SKIP_BUILD=1     consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N   seconds the boot may take (default 600; TCG: x4)
#        KEEP_WORK=DIR    qemu writes the serial log there as it runs
#        MINIROOTFS=F     alpine-minirootfs-*.tar.gz (default: fetched, cached)
#        OVMF_CODE=F      OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass; 1 a check or a build failed; 3 a required tool is missing.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"

export RZ_IMPL="${RZ_IMPL:-rz0}"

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
# qemu64 has SSE2. lx is compiled for x86-64-v2, whose copy loops use
# SSE4.1. Without these flags that instruction shuts the guest down.
# qemu64 does not advertise RDRAND; apk's libcrypto asks getrandom for it.
accel_tcg "the guest runs under SVM and this host CPU has none" "qemu64,+svm,+npt,+ssse3,+sse4.1,+sse4.2,+popcnt,+rdrand"
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-600}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

( cd "$ROOT_DIR" && ./rz build lx --compiler "$OS_COMPILER" ) || { echo "FAIL: lx did not build"; exit 1; }

LX_ELF="$ROOT_DIR/projects/lx/build/debug/lx.elf"
LXK_ELF="$ROOT_DIR/projects/lx/build/debug/lxk.elf"
LINUX_ELF="$ROOT_DIR/projects/lx/build/debug/linux.elf"
INIT_ELF="$ROOT_DIR/projects/lx/build/debug/linuxinit.elf"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$LX_ELF" "$LXK_ELF" "$LINUX_ELF" "$INIT_ELF"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
LOG="$WORK/lx_linux_boot.log"
if [ -n "${KEEP_WORK:-}" ]; then
    mkdir -p "$KEEP_WORK"
    LOG="$KEEP_WORK/lx_linux_boot.log"
fi
cleanup() {
    rm -rf "$WORK"
}
trap cleanup EXIT

ROOTFS="${MINIROOTFS:-}"
if [ -z "$ROOTFS" ]; then
    ROOTFS="$(python3 "$SCRIPT_DIR/alpine_tree.py" minirootfs "$WORK/minirootfs.tar.gz")" || { echo "FAIL: minirootfs fetch failed"; exit 1; }
fi
[ -f "$ROOTFS" ] || { echo "FAIL: no minirootfs at $ROOTFS"; exit 1; }

BINDIR="$WORK/bindir"
mkdir -p "$BINDIR"
cp "$INIT_ELF" "$BINDIR/linuxinit.elf"
cp "$LX_ELF" "$BINDIR/lx.elf"
cp "$LINUX_ELF" "$BINDIR/linux.elf"
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$BINDIR" --init linuxinit \
    --file "$LXK_ELF:/bin/lxk.elf" \
    --file "$ROOTFS:/usr/share/linux/alpine-minirootfs.tar.gz" \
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

echo "--- boot: linux from a terminal (timeout ${TIMEOUT}s, ${ACCEL_ARGS[*]})"
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 1 -m 2G \
    -display none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "format=raw,file=fat:rw:$ESP"
rc=$?

if [ "$rc" -eq 124 ]; then
    echo "FAIL: timed out after ${TIMEOUT}s"
    tail -n 80 "$LOG" 2>/dev/null || true
    exit 1
fi
[ -f "$LOG" ] || { echo "FAIL: no serial log"; exit 1; }

python3 - "$LOG" <<'PY'
import sys
log = open(sys.argv[1], "rb").read()
fail = False
for bad in (b"KERNEL PANIC", b"EXCEPTION", b"[vm] exit"):
    if bad in log:
        print("FAIL: found", bad.decode())
        fail = True
marks = [
    b"linuxinit: start",
    b"linux: making the Alpine root",
    b"Linux ",
    b"linuxinit: uname ok",
    b"linuxinit: note ok",
    b"alpine:~$ ",
    b"x86_64",
    b"status-130",
    b"linuxinit: shell ok",
    b"linux: package fetch failed: htop",
    b"fix: ",
    b"linuxinit: fetch ok",
    b"linuxinit: done",
    b"[exit] init exited with code 0",
]
pos = 0
for mark in marks:
    at = log.find(mark, pos)
    if at < 0:
        print("FAIL: missing", mark.decode())
        fail = True
        break
    pos = at + len(mark)
if fail:
    sys.exit(1)
print("PASS: linux uname, a note in ~ read natively, ash with Ctrl-C, apk fetch refused")
PY
status=$?
if [ "$status" -ne 0 ]; then
    echo "----- serial -----"
    tail -n 200 "$LOG" || true
    exit 1
fi
exit 0
