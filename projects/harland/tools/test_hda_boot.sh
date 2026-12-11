#!/bin/bash
# Boot Harland under OVMF with ICH9 HD Audio and QEMU's hda-output codec,
# the devices tools/hda_qemu.sh gives every machine. jamz_boot, as /init,
# streams ten seconds of the marked tone (the 1 kHz sine on the left, each
# frame's index on the right) in 100 ms writes and drains the stream. The
# wav audiodev captures it. Passes when the serial log shows the stream ran
# with no underrun, and tools/wav_continuity.py finds every one of the
# 480000 frames in the wav, once and in order, and the left channel a
# continuous tone. A stream that stopped before the codec played out its
# buffer loses the last frames, and the count fails.
#
# QEMU's codec trace (hda_audio_adjust, hda_audio_overrun) is kept: an
# overrun is a dropped codec buffer and fails the test. With use-timer=off
# the codec has no buffer of its own and logs neither.
#
# msi (default): the controller's MSI vector. poll: msi=off and the
# \harland\hda-poll marker, so the BSP tick completes the stream.
#
# Usage: tools/test_hda_boot.sh [msi|poll]
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N seconds for the boot (default 120; TCG: x4)
#        ACCEL=kvm|tcg  the accelerator (default: KVM where it works, else
#                       TCG; tools/accel.sh)
#        KEEP_WORK=DIR  copy the serial log and the wav into DIR
#
# Exit: 0 = pass; 1 = the boot or a check failed; 3 = a required tool is
#       missing.

set -u

MODE="${1:-msi}"
case "$MODE" in
    msi|poll) ;;
    *) echo "usage: $0 [msi|poll]" >&2; exit 2 ;;
esac

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PLAY_MS=10000
STREAM_FRAMES=480000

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

for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_TEST/jamz_boot.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)" || setup_error "mktemp -d failed (is TMPDIR full?)"
trap '[ -n "${KEEP_WORK:-}" ] && { cp "$WORK/hda.log" "$WORK/out.wav" "$WORK/trace.log" "$KEEP_WORK"/ 2>/dev/null; }; rm -rf "$WORK"' EXIT
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --init jamz_boot --output "$ESP/harland/initramfs.tar" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
if [ "$MODE" = poll ]; then
    : > "$ESP/harland/hda-poll"
fi

vars=()
if [ -n "$OVMF_VARS" ]; then
    cp "$OVMF_VARS" "$WORK/vars.fd"
    vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
fi

controller_opts=""
stream_line='\[hda\] stream ran, MSI'
if [ "$MODE" = poll ]; then
    controller_opts="msi=off"
    stream_line='\[hda\] stream ran, polled'
fi
mapfile -t hda_devices < <(bash "$SCRIPT_DIR/hda_qemu.sh" a "$controller_opts")
[ "${#hda_devices[@]}" -gt 0 ] || setup_error "tools/hda_qemu.sh printed no devices"

SERIAL="$WORK/hda.log"
WAV="$WORK/out.wav"
: > "$SERIAL"
TRACE="$WORK/trace.log"
: > "$TRACE"
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 1 -m 2G \
    -machine q35 -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$ESP" \
    -audiodev "wav,id=a,path=$WAV,out.frequency=48000" \
    "${hda_devices[@]}" \
    -trace hda_audio_adjust -trace hda_audio_overrun -D "$TRACE" \
    -serial "file:$SERIAL" >"$WORK/qemu.err" 2>&1
qrc=$?

echo "----- hda boot ($MODE): jamz and stream -----"
grep -aE "jamz:|\[hda\]|HDA \(|KERNEL PANIC|EXCEPTION|poweroff" "$SERIAL" | head -40
echo "---------------------------------------------"

rc=0
if [ "$qrc" -eq 124 ]; then
    echo "FAIL: boot timed out after ${TIMEOUT}s"
    rc=1
fi
if grep -aqE "EXCEPTION|KERNEL PANIC" "$SERIAL"; then
    echo "FAIL: kernel panic or exception during boot"
    rc=1
fi
if grep -aq "jamz: 1000 Hz ${PLAY_MS} ms marked" "$SERIAL"; then
    echo "PASS: jamz_boot started the ${PLAY_MS} ms marked tone"
else
    echo "FAIL: jamz_boot did not print its tone line"
    rc=1
fi
if grep -aqE "jamz: .*(failed|does not fit)" "$SERIAL"; then
    echo "FAIL: jamz_boot reported a failure"
    rc=1
fi
if grep -aqE "jamz: queued [0-9]+ frames, 0 underruns" "$SERIAL"; then
    echo "PASS: the stream never ran dry"
else
    echo "FAIL: no underrun-free status line"
    rc=1
fi
overruns=$(grep -c hda_audio_overrun "$TRACE")
adjusts=$(grep -o "pos -\?[0-9]*" "$TRACE" | awk '{print $2}' | sort -n | sed -n '1p;$p' | tr '\n' ' ')
echo "codec trace: $(grep -c hda_audio_adjust "$TRACE") adjusts (pos ${adjusts:-none}), $overruns overruns"
if [ "$overruns" -ne 0 ]; then
    echo "FAIL: QEMU's codec dropped its buffer $overruns times"
    rc=1
fi
if grep -aqE "$stream_line" "$SERIAL"; then
    echo "PASS: the output stream ran ($MODE)"
else
    echo "FAIL: the stream-ran line is missing ($MODE)"
    rc=1
fi

python3 "$SCRIPT_DIR/wav_continuity.py" ramp "$WAV" --frames "$STREAM_FRAMES" --tolerance 0 \
    && python3 "$SCRIPT_DIR/wav_continuity.py" tone "$WAV"
wav_rc=$?
if [ "$wav_rc" -ne 0 ]; then
    rc=1
fi
if [ "$rc" -eq 0 ]; then
    echo "PASS: HDA $MODE boot"
else
    echo "----- qemu stderr -----"
    cat "$WORK/qemu.err" 2>/dev/null | head -40
    echo "-----------------------"
fi
exit "$rc"
