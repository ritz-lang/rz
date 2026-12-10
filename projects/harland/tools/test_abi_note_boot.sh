#!/bin/bash
# A3: spawn accepts a native ELF and refuses a foreign one.
#
# note_check is init. It runs /test/hello (exit 0), then /test/hello-musl
# and /test/note-v2, each of which must come back as -256. The musl binary
# is the stock static hello. note-v2 is that same native hello with the
# note's version word set to 2.
#
# The tier-1 list does not name this boot. The kernel and every spawned
# ELF are rebuilt: a stale link has no note, and init itself would be refused.
#
# Usage: tools/test_abi_note_boot.sh
#        BOOT_TIMEOUT=N seconds the boot may take (default 600; TCG: x4)
#        KEEP_WORK=DIR  copy the serial log there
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
# KVM would pass -cpu host. This machine has no SVM.
accel_tcg "the guest runs under SVM and this host CPU has none" "qemu64,+svm,+npt"
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-600}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

TIER1="$ROOT_DIR/projects/harland/tier1/build/debug"
NOTE_CHECK="$TIER1/note_check.elf"
HELLO="$TIER1/hello.elf"
MUSL="$ROOT_DIR/projects/lx/guest/hello-musl"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$NOTE_CHECK" "$HELLO" "$MUSL"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
LOG="$WORK/abi_note_boot.log"
cleanup() {
    if [ -n "${qpid:-}" ] && kill -0 "$qpid" 2>/dev/null; then
        kill "$qpid" 2>/dev/null || true
        wait "$qpid" 2>/dev/null || true
    fi
    if [ -n "${KEEP_WORK:-}" ]; then
        mkdir -p "$KEEP_WORK"
        cp "$LOG" "$KEEP_WORK/abi_note_boot.log" 2>/dev/null || true
    fi
    rm -rf "$WORK"
}
trap cleanup EXIT

python3 - "$HELLO" "$WORK/note-v2.elf" <<'PY'
import struct
import sys

src, dest = sys.argv[1], sys.argv[2]
data = bytearray(open(src, "rb").read())
phoff, = struct.unpack_from("<Q", data, 32)
phentsize, phnum = struct.unpack_from("<HH", data, 54)
PT_NOTE = 4
found = False
for i in range(phnum):
    at = phoff + i * phentsize
    p_type, _, p_offset, _, _, p_filesz, _, _ = struct.unpack_from("<IIQQQQQQ", data, at)
    if p_type != PT_NOTE:
        continue
    cursor = p_offset
    end = p_offset + p_filesz
    while end - cursor >= 12:
        namesz, descsz, ntype = struct.unpack_from("<III", data, cursor)
        name_at = cursor + 12
        name_pad = (namesz + 3) & ~3
        desc_at = name_at + name_pad
        desc_pad = (descsz + 3) & ~3
        step = 12 + name_pad + desc_pad
        if name_pad < namesz or desc_at + descsz > end or cursor + step > end:
            break
        if (namesz == 8 and ntype == 1 and descsz >= 4
                and data[name_at:name_at + 8] == b"Harland\x00"):
            struct.pack_into("<I", data, desc_at, 2)
            found = True
        cursor += step
if not found:
    raise SystemExit("hello has no version-1 Harland note to rewrite")
open(dest, "wb").write(data)
PY

BINDIR="$WORK/bindir"
mkdir -p "$BINDIR"
cp "$NOTE_CHECK" "$BINDIR/note_check.elf"
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$BINDIR" --init note_check \
    --file "$HELLO:/test/hello" \
    --file "$MUSL:/test/hello-musl" \
    --file "$WORK/note-v2.elf:/test/note-v2" \
    --output "$ESP/harland/initramfs.tar" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"

VARS=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        VARS=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

echo "--- boot: abi note (timeout ${TIMEOUT}s, ${ACCEL_ARGS[*]})"
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 1 -m 2G \
    -display none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "format=raw,file=fat:rw:$ESP" &
qpid=$!
# A halt without ACPI S5 leaves QEMU up until the timeout. Stop once the
# serial log shows init's exit or a panic.
while kill -0 "$qpid" 2>/dev/null; do
    if [ -f "$LOG" ] && grep -aqE 'KERNEL PANIC|EXCEPTION|\[exit\] init exited|System halted' "$LOG"; then
        sleep 1
        kill "$qpid" 2>/dev/null || true
        break
    fi
    sleep 2
done
wait "$qpid"
rc=$?
qpid=""

if [ "$rc" -eq 124 ]; then
    echo "FAIL: timed out after ${TIMEOUT}s"
    exit 1
fi

if [ ! -f "$LOG" ]; then
    echo "FAIL: no serial log"
    exit 1
fi

python3 - "$LOG" <<'PY'
import sys
log = open(sys.argv[1], "rb").read()
fail = False
for bad in (b"KERNEL PANIC", b"EXCEPTION", b"[vm] exit", b"hello\n", b"note: native", b"note: musl", b"note: version"):
    if bad in log:
        print("FAIL: found", bad.decode())
        fail = True
marks = [b"Hello, Harland!\n", b"note: done\n", b"[exit] init exited with code 0"]
pos = 0
for mark in marks:
    at = log.find(mark, pos)
    if at < 0:
        print("FAIL: missing", mark.decode())
        fail = True
        break
    pos = at + len(mark)
if fail:
    sys.exit(1)
print("PASS: native hello, musl NotNative, wrong-version NotNative, init exit 0")
PY
status=$?
if [ "$status" -ne 0 ]; then
    echo "----- serial -----"
    tail -n 80 "$LOG" || true
    exit 1
fi
exit 0
