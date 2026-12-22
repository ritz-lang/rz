#!/bin/bash
# Out of memory is an error, never a crash: one boot of the dev-box image in
# which the guest's rz builds deckard's Harland binary with four parallel
# steps,
#
#   rz build /home/harland/rz/projects/deckard --bin deckard.harland -j 4
#
# on a guest of GUEST_MEM. Four ritz1 steps hold 260-406 MiB each at their
# peak (406 MiB on main_harland, measured on Linux), so a guest with too
# little free memory for them all runs out. Either outcome passes, as long
# as it is the named one:
#
#   built           rz exits 0
#   out of memory   rz exits non-zero, and the serial log names it: a ritz1
#                   that saw mmap refuse ("error: ritz1: out of memory
#                   compiling <module>"), or a process the kernel ended when
#                   a page it touched found no frame ("[oom] PID n: out of
#                   memory ..."; rz says "<program> ran out of memory
#                   (exit 137) at: compile <module>")
#
# and never a "[fault]" line: a ritz1 that died of a page fault (exit 142)
# on a null from a refused allocation, or on a demand page with no frame,
# fails the test, as do a kernel exception and a boot that does not power
# off.
#
# The image is the one test_selfbuild_boot.sh boots (the OS build's /bin
# and /test, the runtime's link inputs, and /src/rz, every tracked file),
# with a writable copy of the monorepo on the storage disk
# (tools/work_tree.sh);
# \harland\cmdline runs /bin/rz in init's run mode, which prints
# "[init] run /bin/rz exited N" and powers off.
#
# Usage: tools/test_oom_build_boot.sh
#        GUEST_MEM=M     the guest's memory (default 2G); a smaller one
#                        (1536M) drives the build into the out-of-memory
#                        outcome
#        JOBS=N          rz's parallel steps (default 4)
#        SKIP_BUILD=1    consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N  seconds the boot may take (default 900; TCG: x4)
#        KEEP_WORK=DIR   copy the serial log (oom_build.log) into DIR
#        OVMF_CODE=F     OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass; 1 a check or a build failed; 3 a required tool or input is
# missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

PACKAGE=projects/deckard
BIN=deckard.harland
GUEST_MEM="${GUEST_MEM:-2G}"
JOBS="${JOBS:-4}"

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
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-900}")

# shellcheck source=SCRIPTDIR/os_out.sh
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
# shellcheck source=SCRIPTDIR/work_tree.sh
. "$HARLAND_DIR/tools/work_tree.sh"
work_tree_need_goliath2

for f in "$KERNEL_ELF" "$LOADER_EFI"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done
for name in rz ritz1 rllvm rld; do
    [ -f "$INITRAMFS_BIN/$name.elf" ] || { echo "FAIL: not in the packaged image: /bin/$name"; exit 1; }
done
SHIM="$PROJECTS_DIR/ritz/runtime/ritz_start.harland.x86_64.o"
LINK_SCRIPT="$PROJECTS_DIR/ritz/runtime/harland/linker_pie.ld"
[ -f "$SHIM" ] || setup_error "runtime shim not built: $SHIM (build the ritz1 Harland ELF first)"
[ -f "$LINK_SCRIPT" ] || setup_error "linker script not found: $LINK_SCRIPT"

WORK="$(mktemp -d)" || setup_error "mktemp -d failed"
trap '[ -n "${KEEP_WORK:-}" ] && mkdir -p "$KEEP_WORK" && cp "$WORK"/oom_build.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT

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
printf '%s\n' "-- run=/bin/rz build $WORK_TREE/$PACKAGE --bin $BIN -j $JOBS" > "$WORK/cmdline"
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

# kfs keeps /home on virtio-blk device 1; device 0 is the ESP the firmware
# boots.
work_tree_disk "$WORK/src/src.tar" "$WORK/data.img" 1G || exit 1

LOG="$WORK/oom_build.log"
echo "--- boot: rz build $PACKAGE --bin $BIN -j $JOBS on -m $GUEST_MEM (timeout ${TIMEOUT}s)"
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

rc=0
grep -aE "Free pages:" "$LOG" | head -1 | tr -d '\r'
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
oom_lines="$(grep -aE "\[oom\]|out of memory compiling|ran out of memory" "$LOG" | tr -d '\r')"
exit_line="$(grep -aoE "\[init\] run /bin/rz exited -?[0-9]+" "$LOG" | head -1)"
rz_exit="${exit_line##* }"
if [ -z "$exit_line" ]; then
    echo "FAIL: no \"[init] run /bin/rz exited N\" line on the serial console"
    rc=1
elif [ "$rz_exit" = 0 ]; then
    echo "outcome: built ($BIN, -j $JOBS, -m $GUEST_MEM)"
elif [ -n "$oom_lines" ]; then
    echo "outcome: out of memory, named (rz exited $rz_exit):"
    printf '%s\n' "$oom_lines" | head -8 | sed 's/^/  /'
else
    echo "FAIL: rz exited $rz_exit without naming out of memory"
    rc=1
fi
echo "oom build: boot wall ${wall}s ($ACCEL)"
if [ "$rc" -ne 0 ]; then
    echo "----- serial tail -----"
    tail -c 3000 "$LOG" | tr -d '\r'
    echo
    echo "-----------------------"
    exit 1
fi
echo "PASS: rz build -j $JOBS of $BIN on -m $GUEST_MEM ended as named, with no fault ($ACCEL)"
exit 0
