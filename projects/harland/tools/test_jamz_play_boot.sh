#!/bin/bash
# Boot Harland under OVMF with ICH9 HD Audio and QEMU's hda-output codec
# (tools/hda_qemu.sh) and play an MP3 with jamz: jamz_play_boot, as /init,
# plays /test/jamz/song.mp3 through jamz's player loop (the code behind
# `jamz FILE`) on the output stream, then powers off. The wav audiodev
# captures it. Passes when the serial log shows the file played, QEMU's
# codec never dropped its buffer, and tools/wav_continuity.py finds the
# file's decode in the wav: every frame, once and in order, each sample
# within one step of FFmpeg's decode of it (the audio package's reference,
# which its decoder is held to).
#
# Usage: tools/test_jamz_play_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N seconds for the boot (default 120; TCG: x4)
#        ACCEL=kvm|tcg  the accelerator (default: KVM where it works, else
#                       TCG; tools/accel.sh)
#        KEEP_WORK=DIR  copy the serial log and the wav into DIR
#
# Exit: 0 = pass; 1 = the boot or a check failed; 3 = a required tool is
#       missing.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
FIXTURES="$(dirname "$HARLAND_DIR")/audio/test/fixtures"
SONG="$FIXTURES/l3_48k_320.mp3"
# FFmpeg's decode of SONG, 48 kHz s16le stereo: no resampling stands between
# it and the capture.
REFERENCE="$FIXTURES/l3_48k_320.s16"
MAX_DIFF=1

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

. "$SCRIPT_DIR/accel.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-120}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_TEST/jamz_play_boot.elf" "$SONG" "$REFERENCE"; do
    [ -f "$f" ] || { echo "FAIL: missing: $f"; exit 1; }
done

WORK="$(mktemp -d)" || setup_error "mktemp -d failed (is TMPDIR full?)"
trap '[ -n "${KEEP_WORK:-}" ] && { cp "$WORK/jamz.log" "$WORK/out.wav" "$WORK/trace.log" "$KEEP_WORK"/ 2>/dev/null; }; rm -rf "$WORK"' EXIT
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --file "$SONG:/test/jamz/song.mp3" \
    --init jamz_play_boot --output "$ESP/harland/initramfs.tar" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"

vars=()
if [ -n "$OVMF_VARS" ]; then
    cp "$OVMF_VARS" "$WORK/vars.fd"
    vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
fi

mapfile -t hda_devices < <(bash "$SCRIPT_DIR/hda_qemu.sh" a)
[ "${#hda_devices[@]}" -gt 0 ] || setup_error "tools/hda_qemu.sh printed no devices"

SERIAL="$WORK/jamz.log"
WAV="$WORK/out.wav"
TRACE="$WORK/trace.log"
: > "$SERIAL"
: > "$TRACE"
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 1 -m 2G \
    -machine q35 -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$ESP" \
    -audiodev "wav,id=a,path=$WAV,out.frequency=48000" \
    "${hda_devices[@]}" \
    -trace hda_audio_overrun -D "$TRACE" \
    -serial "file:$SERIAL" >"$WORK/qemu.err" 2>&1
qrc=$?

echo "----- jamz play boot -----"
grep -aE "jamz:|\[1/1\]|\[hda\]|HDA \(|KERNEL PANIC|EXCEPTION|poweroff" "$SERIAL" | head -40
echo "--------------------------"

rc=0
if [ "$qrc" -eq 124 ]; then
    echo "FAIL: boot timed out after ${TIMEOUT}s"
    rc=1
fi
if grep -aqE "EXCEPTION|KERNEL PANIC" "$SERIAL"; then
    echo "FAIL: kernel panic or exception during boot"
    rc=1
fi
if grep -aq "\[1/1\] song  0:00" "$SERIAL"; then
    echo "PASS: jamz named the track it played"
else
    echo "FAIL: no status line for the track"
    rc=1
fi
if grep -aq "jamz: played /test/jamz/song.mp3" "$SERIAL"; then
    echo "PASS: jamz played the file to its end"
else
    echo "FAIL: jamz did not report the file played"
    grep -a "jamz: play failed" "$SERIAL"
    rc=1
fi
overruns=$(grep -c hda_audio_overrun "$TRACE")
if [ "$overruns" -ne 0 ]; then
    echo "FAIL: QEMU's codec dropped its buffer $overruns times"
    rc=1
fi

python3 "$SCRIPT_DIR/wav_continuity.py" match "$WAV" --reference "$REFERENCE" --max-diff "$MAX_DIFF" || rc=1
if [ "$rc" -eq 0 ]; then
    echo "PASS: jamz play boot"
else
    echo "----- qemu stderr -----"
    head -40 "$WORK/qemu.err" 2>/dev/null
    echo "-----------------------"
fi
exit "$rc"
