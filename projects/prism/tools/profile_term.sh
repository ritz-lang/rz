#!/bin/bash
# Profile the Prism terminal's throughput and key-to-echo on Harland with the
# in-OS profiler (projects/harland/docs/PROFILING.md), and render each
# profile with rprof. docs/PROFILE_TERM.md has the method and findings.
#
# Each profile is one boot whose command line is
# `-- run=/bin/prof /test/term_frame MODE`: indium's init runs it as the
# boot's one job, /bin/prof samples term_frame and drains the samples onto
# COM1, and the host reads the serial log with rprof against the image's
# term_frame.elf. term_frame feeds the terminal's parser, grid and renderer
# (src/term_frame.ritz) for RUN_MS of wall time per mode:
#
#   cat     1 MiB of text lines, painted once per 64 KiB
#   ls      1 MiB of short path lines, as `ls -R /` prints them
#   scroll  one line at the bottom of a full screen and a paint after each
#   key     a key typed into a real /bin/rzsh on a pty and the frame that
#           shows its echo, then rubbed out
#   v2cat, v2scroll  cat and scroll on the v2 path: TermApp's paint into the
#           pane's buffer and prismd's composite of it over a wallpaper
#
# Usage: tools/profile_term.sh [OUT_DIR]
#        OUT_DIR       where each run's serial log, rprof report and
#                      callgrind file go (default: out/profile-term)
#        MODES="cat ls scroll key v2cat v2scroll"  the term_frame modes to
#                      profile
#        ACCELS="tcg kvm"      the accelerators to profile under; kvm is
#                              skipped, said up front, where QEMU can't start
#                              under it
#        SKIP_BUILD=1  consume the existing out/<compiler>/<profile>/ image
#                      read-only
#        BOOT_TIMEOUT=N  seconds a boot may take (default 180; TCG: x4)
#
# rprof is a host tool: build the rdb package first (`./rz build rdb`).
#
# Exit: 0 every profile rendered; 1 a boot or a render failed; 3 a required
# tool is missing (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PRISM_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$PRISM_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
HARLAND_TOOLS="$PROJECTS_DIR/harland/tools"
RPROF="$PROJECTS_DIR/rdb/build/debug/rprof"
OUT="${1:-$ROOT_DIR/out/profile-term}"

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

. "$HARLAND_TOOLS/os_out.sh"
os_out_build

[ -x "$RPROF" ] || { echo "FAIL: not built: $RPROF (./rz build rdb)"; exit 1; }
TARGET_ELF="$INITRAMFS_TEST/term_frame.elf"
[ -f "$TARGET_ELF" ] || { echo "FAIL: not in the packaged image: /test/term_frame"; exit 1; }
[ -f "$INITRAMFS_BIN/prof.elf" ] || { echo "FAIL: not in the packaged image: /bin/prof"; exit 1; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$OUT"
python3 "$HARLAND_TOOLS/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }

# Boot once with `-- run=/bin/prof /test/term_frame $1` under the
# accelerator already set up, and render the profile into $OUT/$1-$ACCEL.*.
profile_one() {
    local mode="$1" name="$1-$ACCEL" esp="$WORK/esp-$1-$ACCEL"
    local log="$OUT/$name.log"
    mkdir -p "$esp/EFI/BOOT" "$esp/harland"
    cp "$LOADER_EFI" "$esp/EFI/BOOT/BOOTX64.EFI"
    cp "$KERNEL_ELF" "$esp/harland/kernel.elf"
    printf '%s\n' "-- run=/bin/prof /test/term_frame $mode" > "$esp/harland/cmdline"
    local vars=()
    for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
        if [ -f "$p" ]; then
            cp "$p" "$WORK/vars-$name.fd"
            vars=(-drive "if=pflash,format=raw,file=$WORK/vars-$name.fd")
            break
        fi
    done
    qemu-img create -q -f qcow2 -b "$WORK/initramfs.qcow2" -F qcow2 "$WORK/initramfs-$name.qcow2"
    echo "--- $name: prof /test/term_frame $mode (timeout ${TIMEOUT}s)"
    timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 2 -m 2G \
        -display none -no-reboot -monitor none -serial "file:$log" \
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
    grep -aF "[term_frame] " "$log" | tr -d '\r'
    grep -aqF "[init] run /bin/prof exited 0" "$log" \
        || { echo "FAIL: $name: /bin/prof did not exit 0"; tail -c 2000 "$log" | tr -d '\r'; return 1; }
    "$RPROF" --callgrind "$OUT/$name.callgrind" "$TARGET_ELF" "$log" > "$OUT/$name.rprof" 2>&1 \
        || { echo "FAIL: $name: rprof found no whole profile"; cat "$OUT/$name.rprof"; return 1; }
    cat "$OUT/$name.rprof"
}

. "$HARLAND_TOOLS/accel.sh"
rc=0
for accel in ${ACCELS:-tcg kvm}; do
    if [ "$accel" = kvm ]; then
        unset ACCEL
        accel_setup
        if [ "$ACCEL" != kvm ]; then
            echo "--- skipping the KVM profiles: QEMU can't start under KVM here"
            continue
        fi
    else
        accel_tcg "profiling under emulation, TCG time is wall-clock emulation"
    fi
    TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-180}")
    for mode in ${MODES:-cat ls scroll key v2cat v2scroll}; do
        profile_one "$mode" || rc=1
    done
done
[ "$rc" -eq 0 ] && echo "profiles in $OUT"
exit "$rc"
