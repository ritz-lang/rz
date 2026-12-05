#!/bin/bash
# Boot Harland under OVMF with ICH9 HD Audio and QEMU's hda-output codec.
# Jamz, as /init, plays a 1 kHz tone for 200 ms. The wav audiodev captures
# it. Passes when the serial log shows Jamz and the stream, the wav's
# spectral peak is 1 kHz, and its duration is within 10% of 200 ms.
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
PLAY_MS=200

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

for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/jamz.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)" || setup_error "mktemp -d failed (is TMPDIR full?)"
trap '[ -n "${KEEP_WORK:-}" ] && { cp "$WORK/hda.log" "$WORK/out.wav" "$KEEP_WORK"/ 2>/dev/null; }; rm -rf "$WORK"' EXIT
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --init jamz --output "$ESP/harland/initramfs.tar" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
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

msi_opt=""
stream_line='\[hda\] stream ran, MSI'
if [ "$MODE" = poll ]; then
    msi_opt=",msi=off"
    stream_line='\[hda\] stream ran, polled'
fi

SERIAL="$WORK/hda.log"
WAV="$WORK/out.wav"
: > "$SERIAL"
# QEMU's default timer fills an 8 KiB codec ring ahead of the wav and drops
# whatever the voice has not written when the stream stops. Compat mode
# writes each chunk as the codec pulls it, so the captured duration stays
# within 10% of the tone.
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 1 -m 2G \
    -machine q35 -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$ESP" \
    -audiodev "wav,id=a,path=$WAV,out.frequency=48000" \
    -device "ich9-intel-hda,id=hda${msi_opt}" \
    -device hda-output,audiodev=a,bus=hda.0,use-timer=off \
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
if grep -aq "jamz: 1000 Hz ${PLAY_MS} ms" "$SERIAL"; then
    echo "PASS: Jamz started a 1000 Hz ${PLAY_MS} ms tone"
else
    echo "FAIL: Jamz did not print its tone line"
    rc=1
fi
if grep -aqE "$stream_line" "$SERIAL"; then
    echo "PASS: the output stream ran ($MODE)"
else
    echo "FAIL: the stream-ran line is missing ($MODE)"
    rc=1
fi

python3 - "$WAV" "$PLAY_MS" <<'PY'
import math, struct, sys
path, expect_ms = sys.argv[1], float(sys.argv[2])
try:
    data = open(path, "rb").read()
except OSError as e:
    print(f"FAIL: no wav ({e})")
    sys.exit(1)
if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
    print(f"FAIL: {path} is not a wav ({len(data)} bytes)")
    sys.exit(1)
off = 12
fmt = None
pcm = None
while off + 8 <= len(data):
    cid = data[off:off + 4]
    size = struct.unpack_from("<I", data, off + 4)[0]
    body = data[off + 8:off + 8 + size]
    if cid == b"fmt " and len(body) >= 16:
        fmt = struct.unpack_from("<HHIIHH", body, 0)
    elif cid == b"data":
        pcm = body
    off += 8 + size + (size & 1)
if fmt is None or pcm is None:
    print("FAIL: wav has no fmt or data chunk")
    sys.exit(1)
audio_fmt, channels, rate, _byte_rate, align, bits = fmt
if audio_fmt != 1 or bits != 16 or channels < 1 or align != channels * 2 or rate == 0:
    print(f"FAIL: wav format {audio_fmt} {channels}ch {bits}-bit {rate} Hz")
    sys.exit(1)
frames = len(pcm) // align
duration = frames / rate
samples = []
for i in range(frames):
    sample = struct.unpack_from("<h", pcm, i * align)[0]
    samples.append(sample / 32768.0)
def mag(freq):
    n = len(samples)
    if n == 0:
        return 0.0
    w = 2.0 * math.pi * freq / rate
    coeff = 2.0 * math.cos(w)
    s1 = 0.0
    s2 = 0.0
    for x in samples:
        s0 = x + coeff * s1 - s2
        s2 = s1
        s1 = s0
    return s1 * s1 + s2 * s2 - coeff * s1 * s2
peak_f = 0
peak_m = -1.0
f = 50
while f <= 4000:
    m = mag(f)
    if m > peak_m:
        peak_m = m
        peak_f = f
    f += 1
want = expect_ms / 1000.0
lo = want * 0.9
hi = want * 1.1
print(f"wav: {frames} frames, {rate} Hz, {duration:.4f} s, peak {peak_f} Hz")
ok = True
if not (lo <= duration <= hi):
    print(f"FAIL: duration {duration:.4f}s is outside {lo:.4f}..{hi:.4f}")
    ok = False
if abs(peak_f - 1000) > 5:
    print(f"FAIL: spectral peak {peak_f} Hz is not 1 kHz")
    ok = False
if not ok:
    sys.exit(1)
print("PASS: peak is 1 kHz and the duration is within 10% of the tone")
PY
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
