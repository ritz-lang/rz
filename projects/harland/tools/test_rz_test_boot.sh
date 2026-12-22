#!/bin/bash
# `rz test` on Harland: one boot of the dev-box image in which init runs the
# guest's own rz on one package's tests, built from the monorepo with the image's
# ritz1 -> rllvm -> rld and run in the guest.
#
#   tools/test_rz_test_boot.sh PACKAGE [PATTERN...] [-k EXPR]
#
# PACKAGE is a directory of the monorepo (projects/ssh); the rest is rz test's
# own: the test files PATTERN names and the tests EXPR selects. With no
# arguments it runs `projects/ssh test_connection`.
#
# The image is the dev box's, as test_selfbuild_boot.sh assembles it: /bin
# and /test from out/<compiler>/<profile>, the runtime's link inputs in /lib,
# and the monorepo at /src/rz (projects/indium/tools/src_layer.py), which is
# read-only. The guest builds in a copy of it on its storage disk, at
# /home/harland/rz (tools/work_tree.sh).
# \harland\cmdline is `-- run=/bin/rz test /home/harland/rz/PACKAGE PATTERN...`, so
# init starts rz, prints "[init] run /bin/rz exited N" and powers off.
#
# The boot passes when rz exits 0, the machine powers off, and no kernel
# exception, panic or fault is on the serial console. The guest's test
# output, rz's per-file lines included, is printed after the boot.
#
# KVM where QEMU can start under it (tools/accel.sh), else TCG at four
# times the cap; REQUIRE_KVM=1 makes TCG a SKIP (exit 0) instead.
#
# Environment:
#        SKIP_BUILD=1    consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N  seconds the boot may take (default 600; TCG: x4)
#        KEEP_WORK=DIR   copy the serial log (rz_test.log) into DIR
#        OVMF_CODE=F     OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass (or the REQUIRE_KVM skip); 1 a check or a build failed; 3 a
# required tool or input is missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

if [ "$#" -eq 0 ]; then
    set -- projects/ssh test_connection
fi
PACKAGE="$1"
shift
[ -f "$ROOT_DIR/$PACKAGE/ritz.toml" ] || { echo "usage: $0 PACKAGE [PATTERN...] [-k EXPR]" >&2; exit 2; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v python3 >/dev/null || setup_error "python3 not found"
command -v git >/dev/null || setup_error "git not found (src_layer.py lists the tracked files)"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi

# shellcheck source=SCRIPTDIR/accel.sh
. "$SCRIPT_DIR/accel.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-600}")
# As test_selfbuild_boot.sh: the dev box's memory, for rz's parallel ritz1
# steps.
GUEST_MEM=2G

# shellcheck source=SCRIPTDIR/os_out.sh
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
# shellcheck source=SCRIPTDIR/work_tree.sh
. "$HARLAND_DIR/tools/work_tree.sh"
work_tree_need_goliath2
RZ_ARGS="test $WORK_TREE/$PACKAGE${*:+ $*}"

for name in rz ritz1 rllvm rld; do
    [ -f "$INITRAMFS_BIN/$name.elf" ] || { echo "FAIL: not in the packaged image: /bin/$name"; exit 1; }
done
SHIM="$PROJECTS_DIR/ritz/runtime/ritz_start.harland.x86_64.o"
LINK_SCRIPT="$PROJECTS_DIR/ritz/runtime/harland/linker_pie.ld"
[ -f "$SHIM" ] || setup_error "runtime shim not built: $SHIM (build the ritz1 Harland ELF first)"
[ -f "$LINK_SCRIPT" ] || setup_error "linker script not found: $LINK_SCRIPT"

WORK="$(mktemp -d)" || setup_error "mktemp -d failed"
trap '[ -n "${KEEP_WORK:-}" ] && mkdir -p "$KEEP_WORK" && cp "$WORK"/rz_test.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT

python3 "$PROJECTS_DIR/indium/tools/src_layer.py" stage --root "$ROOT_DIR" --out "$WORK/src" \
    > "$WORK/src.log" 2>&1
src_rc=$?
if [ "$src_rc" -ne 0 ]; then
    cat "$WORK/src.log"
    [ "$src_rc" -eq "$EXIT_SETUP" ] && setup_error "src_layer.py could not stage /src/rz"
    echo "FAIL: staging /src/rz failed"
    exit 1
fi

python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --file "$SHIM:/lib/ritz_start.o" \
    --file "$LINK_SCRIPT:/lib/linker_pie.ld" \
    --layer "$WORK/src/src.tar" \
    --output "$WORK/initramfs.tar" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
printf '%s\n' "-- run=/bin/rz $RZ_ARGS" > "$WORK/cmdline"
python3 "$HARLAND_DIR/inventory/esp_image.py" build "$WORK/esp.img" --no-readme --label HARLAND \
    --file "EFI/BOOT/BOOTX64.EFI=$LOADER_EFI" \
    --file "harland/kernel.elf=$KERNEL_ELF" \
    --file "harland/initramfs.tar=$WORK/initramfs.tar" \
    --file "harland/cmdline=$WORK/cmdline" >/dev/null || { echo "FAIL: building the ESP image failed"; exit 1; }
rm -f "$WORK/initramfs.tar"
VARS=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        VARS=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done
# kfs keeps /var and /home on virtio-blk device 1, as test_selfbuild_boot.sh
# lays the disks out; device 0 is the ESP the firmware boots.
work_tree_disk "$WORK/src/src.tar" "$WORK/data.img" 1G || exit 1

LOG="$WORK/rz_test.log"
echo "--- boot: rz $RZ_ARGS (timeout ${TIMEOUT}s)"
started=$(date +%s)
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m "$GUEST_MEM" \
    -display none -vga none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "file=$WORK/esp.img,format=raw,if=none,id=esp" \
    -device virtio-blk-pci,drive=esp,disable-legacy=on,bootindex=0 \
    -drive "file=$WORK/data.img,format=raw,if=none,id=data" \
    -device virtio-blk-pci,drive=data,disable-legacy=on
qrc=$?
wall=$(( $(date +%s) - started ))

echo "----- the guest's rz test -----"
sed -n '/\[init\] run \/bin\/rz/,$p' "$LOG" | tr -d '\r' | grep -av "^\[\(kfs\|exit\|sched\|smp\)\]"
echo "-------------------------------"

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
grep -aqF "[init] run /bin/rz exited 0" "$LOG" \
    || { echo "FAIL: init's run mode did not report rz's exit 0"; rc=1; }
echo "rz test: boot wall ${wall}s ($ACCEL)"
if [ "$rc" -ne 0 ]; then
    echo "----- serial tail -----"
    tail -c 3000 "$LOG" | tr -d '\r'
    echo
    echo "-----------------------"
    exit 1
fi
echo "PASS: the guest ran rz $RZ_ARGS ($ACCEL)"
exit 0
