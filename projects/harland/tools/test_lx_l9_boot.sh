#!/bin/bash
# L9: dynamic exec. Stock Alpine ash (dynamic busybox, ld-musl) is the first
# process and runs three dynamic programs in a row, each a fork and an exec
# that loads the image and ld-musl into the child's own address space.
# Without an Open POSIX batch to run (lx_posix.py stages one), it then runs
# forkstorm: as many processes at once as the 512 MiB guest holds, at least
# a thousand, and fork's EAGAIN past them.
#
# l9init is init. The guest's stdin is a pipe with no writer and its stdout
# is a pty. The transcript is the serial line.
#
# The guest runs on harland's SVM backend under TCG, or with LX_BACKEND=vmx
# on its VMX backend under KVM, where timings mean something. The tier-1 list
# does not name this boot.
#
# Usage: tools/test_lx_l9_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image
#        LX_BACKEND=B   svm (the default) or vmx, which needs KVM and VMX
#        BOOT_TIMEOUT=N seconds the boot may take (default 600; TCG: x4)
#        QEMU_MONITOR=P a unix socket for the QEMU monitor, to inspect a hung guest
#        KEEP_WORK=DIR  qemu writes the serial log there as it runs
#        ALPINE_ROOT=D  unpacked Alpine root with busybox and ld-musl
#        ISLAND=1       the guest is root, confined to that root, with the
#                       root's own accounts and /tmp on a disk; its links
#                       must be relative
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
. "$SCRIPT_DIR/esp_disk.sh"
LX_BACKEND="${LX_BACKEND:-svm}"
if [ "$LX_BACKEND" = svm ]; then
    accel_tcg "the guest runs under SVM and this host CPU has none" "$HARLAND_SVM_CPU,+rdrand"
elif [ "$LX_BACKEND" = vmx ]; then
    accel_vmx
else
    setup_error "LX_BACKEND is svm or vmx, not '$LX_BACKEND'"
fi
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-600}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

LX_ELF="$INITRAMFS_BIN/lx.elf"
LXK_ELF="$INITRAMFS_BIN/lxk.elf.elf"
L9_ELF="$INITRAMFS_BIN/l9init.elf"
FORKSTORM_ELF="$ROOT_DIR/projects/lx/guest/forkstorm"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$LX_ELF" "$LXK_ELF" "$L9_ELF" "$FORKSTORM_ELF"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
LOG="$WORK/lx_l9_boot.log"
if [ -n "${KEEP_WORK:-}" ]; then
    mkdir -p "$KEEP_WORK"
    LOG="$KEEP_WORK/lx_l9_boot.log"
fi
cleanup() {
    rm -rf "$WORK"
}
trap cleanup EXIT

if [ -n "${ALPINE_ROOT:-}" ] && [ -f "${ALPINE_ROOT}/bin/busybox" ] && [ -f "${ALPINE_ROOT}/lib/ld-musl-x86_64.so.1" ]; then
    SRC="$ALPINE_ROOT"
else
    SRC="$(python3 "$SCRIPT_DIR/alpine_tree.py" packages "$WORK/alpine" busybox musl)" || { echo "FAIL: alpine fetch failed"; exit 1; }
fi
TREE="$SRC"
# Where the tree goes: l9init confines the guest to /island if there is one.
AT=""
DISKS=(-drive "format=raw,file=fat:rw:$WORK/esp")
if [ -n "${ISLAND:-}" ]; then
    AT=/island
    truncate -s 1G "$WORK/home.img"
fi
for f in bin/busybox lib/ld-musl-x86_64.so.1; do
    [ -f "$TREE/$f" ] || { echo "FAIL: no $f in the Alpine tree"; exit 1; }
done

cat > "$WORK/l9.sh" <<'SH'
set -e
/bin/busybox echo
/bin/busybox echo l9-one
/bin/busybox echo l9-two
if [ -f /suite/run ]; then
    /bin/busybox sh /suite/run
else
    /bin/forkstorm
fi
/bin/busybox uname -s
/bin/busybox echo l9-script-finished
SH

BINDIR="$WORK/bindir"
mkdir -p "$BINDIR"
cp "$L9_ELF" "$BINDIR/l9init.elf"
cp "$LX_ELF" "$BINDIR/lx.elf"
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$BINDIR" --init l9init \
    --file "$LXK_ELF:/bin/lxk.elf" \
    --file "$WORK/l9.sh:$AT/l9.sh" \
    --file "$FORKSTORM_ELF:$AT/bin/forkstorm" \
    --dir "$TREE:$AT/" \
    --output "$ESP/harland/initramfs.tar" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
if [ -n "${ISLAND:-}" ]; then
    # The kernel keeps /home on the second virtio disk.
    esp_disk "$ESP" || exit 1
    DISKS=("${ESP_DISK[@]}" -drive "file=$WORK/home.img,format=raw,if=none,id=home"
           -device "virtio-blk-pci,drive=home,disable-legacy=on")
fi

VARS=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        VARS=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

MONITOR=none
[ -n "${QEMU_MONITOR:-}" ] && MONITOR="unix:$QEMU_MONITOR,server,nowait"
echo "--- boot: dynamic ash runs dynamic programs (timeout ${TIMEOUT}s, ${ACCEL_ARGS[*]})"
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 1 -m 2G \
    -display none -no-reboot -monitor "$MONITOR" -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    "${DISKS[@]}"
rc=$?

if [ "$rc" -eq 124 ]; then
    echo "FAIL: timed out after ${TIMEOUT}s"
    tail -n 80 "$LOG" 2>/dev/null || true
    exit 1
fi
[ -f "$LOG" ] || { echo "FAIL: no serial log"; exit 1; }

FORKSTORM=yes
[ -f "$TREE/suite/run" ] && FORKSTORM=no
python3 - "$LOG" "$FORKSTORM" <<'PY'
import re
import sys
log = open(sys.argv[1], "rb").read()
forkstorm = sys.argv[2] == "yes"
# lx's terminal marks (ESC ] 5465;linux BEL, and ;native) carry no newline,
# so the next line on the serial starts with one: they are not text.
log = re.sub(rb"\x1b\][^\x07\n]*\x07", b"", log)
fail = False
for bad in (b"KERNEL PANIC", b"EXCEPTION", b"[vm] exit"):
    if bad in log:
        print("FAIL: found", bad.decode())
        fail = True
lines = [raw[:-1] if raw.endswith(b"\r") else raw for raw in log.split(b"\n")]
pos = 0
for mark in (b"l9: start", b"l9-one", b"l9-two", b"Linux", b"l9: done"):
    found = next((i for i in range(pos, len(lines)) if lines[i] == mark), -1)
    if found < 0:
        print("FAIL: missing", mark.decode())
        fail = True
        break
    pos = found + 1
if not fail and forkstorm:
    storm = re.search(rb"^forkstorm: (\d+) children, EAGAIN past them, all reaped\r?$", log, re.M)
    if storm is None or int(storm.group(1)) < 1000:
        print("FAIL: forkstorm did not hold a thousand processes at once")
        fail = True
if not fail and log.find(b"[exit] init exited with code 0", log.find(b"l9: done")) < 0:
    print("FAIL: missing [exit] init exited with code 0")
    fail = True
if fail:
    sys.exit(1)
print("PASS: dynamic ash ran three dynamic programs in a row")
PY
status=$?
if [ "$status" -ne 0 ]; then
    echo "----- serial -----"
    tail -n 160 "$LOG" || true
    exit 1
fi
exit 0
