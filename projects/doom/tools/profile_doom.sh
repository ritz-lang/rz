#!/bin/bash
# Profile DOOM's frame loop on Harland with the in-OS profiler
# (projects/harland/docs/PROFILING.md), and render each profile with rprof.
#
# Each profile is one boot whose command line is
# `-- run=/bin/prof /test/doom_frame`: indium's init runs it as the boot's
# one job, /bin/prof samples doom_frame and drains the samples onto COM1,
# and the host reads the serial log with rprof against the image's
# doom_frame.elf. doom_frame (src/doom_frame.ritz) walks E1M1 on a script
# for 20 s, each frame a tic, the 320x200 view drawn and presented on the
# GOP frame, which this boot sets to 1600x900 as `make prism` does, and
# prints the fps and the per-frame split.
#
# Usage: tools/profile_doom.sh [OUT_DIR]
#        OUT_DIR       where each run's serial log, rprof report and
#                      callgrind file go (default: out/profile-doom)
#        ACCELS="kvm tcg"      the accelerators to profile under; kvm is
#                              skipped, said up front, where QEMU can't start
#                              under it
#        SKIP_BUILD=1  consume the existing out/<compiler>/<profile>/ image
#                      read-only
#        BOOT_TIMEOUT=N  seconds a boot may take (default 240; TCG: x4)
#
# rprof is a host tool: build the rdb package first (`./rz build rdb`).
#
# Exit: 0 every profile rendered; 1 a boot or a render failed; 3 a required
# tool is missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DOOM_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$DOOM_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
HARLAND_TOOLS="$PROJECTS_DIR/harland/tools"
WAD="$DOOM_DIR/test/fixtures/e1m1.wad"
RPROF="$PROJECTS_DIR/rdb/build/debug/rprof"
OUT="${1:-$ROOT_DIR/out/profile-doom}"
GOP_WIDTH=1600
GOP_HEIGHT=900

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v qemu-img >/dev/null || setup_error "qemu-img not found (qemu-utils)"
command -v python3 >/dev/null || setup_error "python3 not found"
if [ -z "${OVMF_CODE:-}" ]; then
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
fi
[ -f "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
[ -f "$WAD" ] || setup_error "the map is missing: $WAD"

. "$HARLAND_TOOLS/os_out.sh"
os_out_build

[ -x "$RPROF" ] || { echo "FAIL: not built: $RPROF (./rz build rdb)"; exit 1; }
TARGET_ELF="$INITRAMFS_TEST/doom_frame.elf"
[ -f "$TARGET_ELF" ] || { echo "FAIL: not in the packaged image: /test/doom_frame"; exit 1; }
[ -f "$INITRAMFS_BIN/prof.elf" ] || { echo "FAIL: not in the packaged image: /bin/prof"; exit 1; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$OUT"
python3 "$HARLAND_TOOLS/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --file "$WAD:/share/doom/e1m1.wad" \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }

# Boot once with `-- run=/bin/prof /test/doom_frame` under the accelerator
# already set up, and render the profile into $OUT/doom-$ACCEL.*.
profile_one() {
    local name="doom-$ACCEL" esp="$WORK/esp-$ACCEL"
    local log="$OUT/$name.log"
    mkdir -p "$esp/EFI/BOOT" "$esp/harland"
    cp "$LOADER_EFI" "$esp/EFI/BOOT/BOOTX64.EFI"
    cp "$KERNEL_ELF" "$esp/harland/kernel.elf"
    printf '%s\n' "-- run=/bin/prof /test/doom_frame" > "$esp/harland/cmdline"
    local vars=()
    for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
        if [ -f "$p" ]; then
            cp "$p" "$WORK/vars-$name.fd"
            vars=(-drive "if=pflash,format=raw,file=$WORK/vars-$name.fd")
            break
        fi
    done
    qemu-img create -q -f qcow2 -b "$WORK/initramfs.qcow2" -F qcow2 "$WORK/initramfs-$name.qcow2"
    echo "--- $name: prof /test/doom_frame (timeout ${TIMEOUT}s)"
    timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 2 -m 2G \
        -display none -no-reboot -monitor none -serial "file:$log" \
        -device "VGA,edid=on,xres=$GOP_WIDTH,yres=$GOP_HEIGHT" \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -drive "format=raw,file=fat:rw:$esp" \
        -device virtio-blk-pci,drive=initramfs \
        -drive "file=$WORK/initramfs-$name.qcow2,format=qcow2,if=none,id=initramfs"
    local qrc=$?
    if [ "$qrc" -ne 0 ]; then
        echo "FAIL: $name: QEMU exited $qrc (124: no power-off in ${TIMEOUT}s)"
        tail -c 2000 "$log" | tr -d '\r'
        return 1
    fi
    grep -aF "[doom_frame] " "$log" | tr -d '\r'
    grep -aqF "[init] run /bin/prof exited 0" "$log" \
        || { echo "FAIL: $name: /bin/prof did not exit 0"; tail -c 2000 "$log" | tr -d '\r'; return 1; }
    "$RPROF" --callgrind "$OUT/$name.callgrind" "$TARGET_ELF" "$log" > "$OUT/$name.rprof" 2>&1 \
        || { echo "FAIL: $name: rprof found no whole profile"; cat "$OUT/$name.rprof"; return 1; }
    cat "$OUT/$name.rprof"
}

. "$HARLAND_TOOLS/accel.sh"
rc=0
for accel in ${ACCELS:-kvm tcg}; do
    if [ "$accel" = kvm ]; then
        unset ACCEL
        accel_setup
        if [ "$ACCEL" != kvm ]; then
            echo "--- skipping the KVM profile: QEMU can't start under KVM here"
            continue
        fi
    else
        accel_tcg "profiling DOOM under emulation as well as KVM"
    fi
    TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-240}")
    profile_one || rc=1
done
[ "$rc" -eq 0 ] && echo "profiles in $OUT"
exit "$rc"
