#!/bin/bash
# The jamz-window gate: boot Indium with prismd and jamz-window as its one
# client (`-- client=/bin/jamz-window /test/jamz/one.wav /test/jamz/two.flac`,
# init's prismd boot) and play that WAV + FLAC playlist from the window. The
# HD Audio output (harland/tools/hda_qemu.sh) is captured to a wav, and
# tools/jamz_window.py drive types as a user would: Ctrl+D two seconds into
# the first track, which prints the window's accessibility tree on serial,
# and Escape once the playlist has ended and played out, which closes it.
# Each boot passes when
#
#   - the capture holds the playlist: each track's PCM resampled to 48 kHz
#     by harland/tools/jamz_reference.py and the two concatenated, every
#     frame once and in order, sample for sample (J6's tolerance), so a gap,
#     a repeat or a dry ring at the join fails it; QEMU's codec never
#     dropped its buffer;
#   - the serial log shows `jamz: play 0 one`, `jamz: play 1 two` and
#     `jamz: end` in that order, the client exiting 0 and prismd stopping
#     with 0;
#   - the tree shows the title `one`, the clock past 0:00, a lit seek
#     segment and a lit visualiser bar (jamz_window.py tree).
#
# Usage: tools/test_jamz_window_boot.sh
#        JAMZ_WINDOW_BOOTS=N  boot N times (default 1; the ticket's bar is 5)
#        SKIP_BUILD=1         consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N       seconds a boot may take (default 120; TCG: x4)
#        ACCEL=kvm|tcg        the accelerator (default: KVM where it works,
#                             else TCG; harland/tools/accel.sh)
#        KEEP_WORK=DIR        copy each boot's serial log, wav and drive log
#                             into DIR, as jamz-window-<n>.{log,wav,drive.log}
#
# Exit: 0 = pass; 1 = a boot or a check failed; 3 = a required tool is
#       missing.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JAMZ_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$JAMZ_DIR")"
HARLAND_TOOLS="$PROJECTS_DIR/harland/tools"
FIXTURES="$PROJECTS_DIR/audio/test/fixtures"
BOOTS="${JAMZ_WINDOW_BOOTS:-1}"
GOP_WIDTH=1600
GOP_HEIGHT=900
# Five seconds of track 0, so Ctrl+D lands inside it with the clock past 0:00.
ONE_FRAMES=$((44100 * 5))
ONE_PATH=/test/jamz/one.wav
TWO_PATH=/test/jamz/two.flac
TITLES=(one two)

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
         "$INITRAMFS_BIN/jamz-window.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)" || setup_error "mktemp -d failed (is TMPDIR full?)"
trap 'rm -rf "$WORK"' EXIT

python3 "$HARLAND_TOOLS/jamz_reference.py" signal "$WORK/one.wav" --rate 44100 --frames "$ONE_FRAMES" \
    || { echo "FAIL: jamz_reference.py signal failed"; exit 1; }
# The FLAC's source PCM: the encode is lossless.
REFERENCE="$WORK/reference.s16"
python3 "$HARLAND_TOOLS/jamz_reference.py" resample "$REFERENCE" "$WORK/one.wav" "$FIXTURES/flac_l5_stereo16.wav" \
    || { echo "FAIL: jamz_reference.py resample failed"; exit 1; }

ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_TOOLS/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --file "$WORK/one.wav:$ONE_PATH" --file "$FIXTURES/flac_l5_stereo16.flac:$TWO_PATH" \
    --output "$ESP/harland/initramfs.tar" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
printf '%s\n' "-- client=/bin/jamz-window $ONE_PATH $TWO_PATH" > "$ESP/harland/cmdline"

mapfile -t hda_devices < <(bash "$HARLAND_TOOLS/hda_qemu.sh" a)
[ "${#hda_devices[@]}" -gt 0 ] || setup_error "harland/tools/hda_qemu.sh printed no devices"

# One boot, driven, its serial log, capture and trace in $WORK/boot-$1. Its
# status is the driver's: QEMU's, 124 on a timeout, 3 when QEMU or QMP
# would not start.
boot() {
    local dir="$WORK/boot-$1"
    mkdir -p "$dir"
    local vars=()
    if [ -n "$OVMF_VARS" ]; then
        cp "$OVMF_VARS" "$dir/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$dir/vars.fd")
    fi
    : > "$dir/serial.log"
    : > "$dir/trace.log"
    python3 "$SCRIPT_DIR/jamz_window.py" drive --qmp "$dir/qmp.sock" --serial "$dir/serial.log" \
        --timeout "$TIMEOUT" -- \
        qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m 2G \
        -machine q35 -display none -no-reboot -monitor none \
        -device "VGA,edid=on,xres=$GOP_WIDTH,yres=$GOP_HEIGHT" \
        -device "virtio-keyboard-pci,romfile=" -device "virtio-tablet-pci" \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -drive "format=raw,file=fat:rw:$ESP" \
        -audiodev "wav,id=a,path=$dir/out.wav,out.frequency=48000" \
        "${hda_devices[@]}" \
        -trace hda_audio_overrun -D "$dir/trace.log" \
        -serial "file:$dir/serial.log" >"$dir/drive.log" 2>"$dir/qemu.err"
}

# The line numbers of `jamz: play 0 one`, `jamz: play 1 two` and `jamz: end`
# in serial log $1, in that order; fails when one is missing or out of order.
in_order() {
    local serial="$1" last=0 n line
    local want=("jamz: play 0 ${TITLES[0]}" "jamz: play 1 ${TITLES[1]}" "jamz: end")
    for line in "${want[@]}"; do
        n=$(grep -naxF "$line" "$serial" | head -1 | cut -d: -f1)
        if [ -z "$n" ]; then
            echo "FAIL: no '$line'"
            return 1
        fi
        if [ "$n" -le "$last" ]; then
            echo "FAIL: '$line' came out of order"
            return 1
        fi
        last="$n"
    done
    echo "PASS: jamz played track 0, then track 1, then ended"
}

# Check boot $1 whose driver exited $2: 0 when it played the playlist from
# the window.
check_boot() {
    local n="$1" qrc="$2" dir="$WORK/boot-$1" rc=0
    local serial="$dir/serial.log"
    echo "----- jamz-window boot $n/$BOOTS -----"
    cat "$dir/drive.log"
    grep -aE "jamz: |jamz-window: |\[init_prismd\]|KERNEL PANIC|EXCEPTION" "$serial" | head -30
    if [ "$qrc" -eq 124 ]; then
        echo "FAIL: boot $n timed out after ${TIMEOUT}s"
        rc=1
    elif [ "$qrc" -eq "$EXIT_SETUP" ]; then
        echo "FAIL: boot $n: QEMU or its QMP socket did not start"
        rc=1
    fi
    if grep -aqE "EXCEPTION|KERNEL PANIC" "$serial"; then
        echo "FAIL: kernel panic or exception during boot $n"
        rc=1
    fi
    in_order "$serial" || rc=1
    for marker in "[init_prismd] client exited 0" "[init_prismd] prismd exited 0"; do
        if ! grep -aqF "$marker" "$serial"; then
            echo "FAIL: boot $n did not report '$marker'"
            rc=1
        fi
    done
    local overruns
    overruns=$(grep -c hda_audio_overrun "$dir/trace.log")
    if [ "$overruns" -ne 0 ]; then
        echo "FAIL: QEMU's codec dropped its buffer $overruns times"
        rc=1
    fi
    python3 "$SCRIPT_DIR/jamz_window.py" tree "$serial" --title "${TITLES[0]}" || rc=1
    python3 "$HARLAND_TOOLS/wav_continuity.py" match "$dir/out.wav" --reference "$REFERENCE" --max-diff 0 || rc=1
    if [ -n "${KEEP_WORK:-}" ]; then
        mkdir -p "$KEEP_WORK"
        cp "$serial" "$KEEP_WORK/jamz-window-$n.log" 2>/dev/null
        cp "$dir/out.wav" "$KEEP_WORK/jamz-window-$n.wav" 2>/dev/null
        cp "$dir/drive.log" "$KEEP_WORK/jamz-window-$n.drive.log" 2>/dev/null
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
    echo "PASS: jamz-window played the playlist on Prism, $passed/$BOOTS boots"
else
    echo "FAIL: jamz-window: $passed/$BOOTS boots passed"
fi
exit "$failed"
