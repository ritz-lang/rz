#!/bin/bash
# The vidz gate: boot Indium with prismd and vidz as its one client
# (`-- client=/bin/vidz /test/vidz/clip.avi`, init's prismd boot) and play
# tools/vidz_clip.py's five-second clip: 125 stamped MJPEG frames at 25 fps
# over 48 kHz stereo PCM whose right channel numbers every sample. The HD
# Audio output (harland/tools/hda_qemu.sh) is captured to a wav; vidz logs
# each frame it shows with the stream's play position and the frame's pixel
# checksum. vidz_clip.py check then requires that
#
#   - every frame shown carries the checksum of the frame its number names,
#   - the frames on screen at 1, 2 and 3 s of the captured audio are the
#     frames due then, within one frame, or further behind only in a stall
#     (the screen moves on within 100 ms of the next frame's time), and
#   - every frame went up within 40 ms of the audio the capture played at
#     that moment, but for host stalls: a frame up to 100 ms late, at most
#     three in a row (vidz_clip.py's SYNC_TOLERANCE_MS and the stall rule),
#
# and the serial log must show vidz played to the end, prismd stopped, and
# the stream never ran dry. VIDZ_BOOTS boots are each checked in full.
#
# Usage: tools/test_vidz_boot.sh
#        VIDZ_BOOTS=N   boot N times (default 1; the ticket's bar is 5)
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N seconds a boot may take (default 120; TCG: x4)
#        ACCEL=kvm|tcg  the accelerator (default: KVM where it works, else
#                       TCG; harland/tools/accel.sh)
#        KEEP_WORK=DIR  copy each boot's serial log and wav into DIR
#
# Exit: 0 = pass; 1 = a boot or a check failed; 3 = a required tool is
#       missing.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VIDZ_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$VIDZ_DIR")"
HARLAND_TOOLS="$PROJECTS_DIR/harland/tools"
BOOTS="${VIDZ_BOOTS:-1}"
GOP_WIDTH=1600
GOP_HEIGHT=900
CLIP_PATH=/test/vidz/clip.avi

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v python3 >/dev/null || setup_error "python3 not found"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi
OVMF_VARS=""
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then OVMF_VARS="$p"; break; fi
done
qemu-system-x86_64 -device help 2>/dev/null | grep -q 'ich9-intel-hda' || setup_error "this QEMU has no ich9-intel-hda device"

. "$HARLAND_TOOLS/accel.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-120}")

. "$HARLAND_TOOLS/os_out.sh"
os_out_build

for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" "$INITRAMFS_BIN/prismd.elf" \
         "$INITRAMFS_BIN/vidz.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)" || setup_error "mktemp -d failed (is TMPDIR full?)"
trap 'rm -rf "$WORK"' EXIT
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$SCRIPT_DIR/vidz_clip.py" make "$WORK/clip.avi" || { echo "FAIL: the clip was not written"; exit 1; }
python3 "$HARLAND_TOOLS/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --file "$WORK/clip.avi:$CLIP_PATH" --output "$ESP/harland/initramfs.tar" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
printf '%s\n' "-- client=/bin/vidz $CLIP_PATH" > "$ESP/harland/cmdline"

mapfile -t hda_devices < <(bash "$HARLAND_TOOLS/hda_qemu.sh" a)
[ "${#hda_devices[@]}" -gt 0 ] || setup_error "harland/tools/hda_qemu.sh printed no devices"

# One boot, its serial log and capture in $WORK/boot-$1. Its status is QEMU's.
boot() {
    local dir="$WORK/boot-$1"
    mkdir -p "$dir"
    local vars=()
    if [ -n "$OVMF_VARS" ]; then
        cp "$OVMF_VARS" "$dir/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$dir/vars.fd")
    fi
    timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m 2G \
        -machine q35 -display none -no-reboot -monitor none \
        -device "VGA,edid=on,xres=$GOP_WIDTH,yres=$GOP_HEIGHT" \
        -device "virtio-keyboard-pci,romfile=" -device "virtio-tablet-pci" \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -drive "format=raw,file=fat:rw:$ESP" \
        -audiodev "wav,id=a,path=$dir/out.wav,out.frequency=48000" \
        "${hda_devices[@]}" \
        -serial "file:$dir/serial.log" >"$dir/qemu.err" 2>&1
}

# Check boot $1: 0 when it played the clip in sync.
check_boot() {
    local n="$1" dir="$WORK/boot-$1" rc=0 qrc="$2"
    local serial="$dir/serial.log"
    echo "----- vidz boot $n/$BOOTS -----"
    grep -aE "vidz: (playing|done|drop|no |usage)|\[init_prismd\]|KERNEL PANIC|EXCEPTION" "$serial" | head -30
    if [ "$qrc" -eq 124 ]; then
        echo "FAIL: boot $n timed out after ${TIMEOUT}s"
        rc=1
    fi
    if grep -aqE "EXCEPTION|KERNEL PANIC" "$serial"; then
        echo "FAIL: kernel panic or exception during boot $n"
        rc=1
    fi
    for marker in "vidz: playing $CLIP_PATH, 160x120" "vidz: done, " \
                  "[init_prismd] client exited 0" "[init_prismd] prismd exited 0"; do
        if ! grep -aqF "$marker" "$serial"; then
            echo "FAIL: boot $n did not report '$marker'"
            rc=1
        fi
    done
    if [ "$rc" -eq 0 ]; then
        python3 "$SCRIPT_DIR/vidz_clip.py" check "$serial" "$dir/out.wav" || rc=1
    fi
    if [ -n "${KEEP_WORK:-}" ]; then
        mkdir -p "$KEEP_WORK"
        cp "$serial" "$KEEP_WORK/serial-$n.log" 2>/dev/null
        cp "$dir/out.wav" "$KEEP_WORK/out-$n.wav" 2>/dev/null
    fi
    if [ "$rc" -ne 0 ]; then
        echo "----- boot $n serial log (tail) -----"
        tail -30 "$serial" 2>/dev/null
        echo "----- qemu stderr -----"
        head -20 "$dir/qemu.err" 2>/dev/null
    fi
    rm -f "$dir/out.wav" "$dir/vars.fd"
    return "$rc"
}

failed=0
passed=0
for ((n = 1; n <= BOOTS; n++)); do
    qrc=0
    boot "$n" || qrc=$?
    if check_boot "$n" "$qrc"; then
        passed=$((passed + 1))
    else
        failed=1
    fi
done
if [ "$failed" -eq 0 ]; then
    echo "PASS: vidz played the clip on Prism in sync, $passed/$BOOTS boots"
else
    echo "FAIL: vidz: $passed/$BOOTS boots passed"
fi
exit "$failed"
