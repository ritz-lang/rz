#!/bin/bash
# The richtext gate: boot Indium with prismd and the editor as its one
# client (`-- client=/test/richtext_boot FIXTURE /tmp/note.md`, init's
# prismd boot). richtext_boot copies the fixture to /tmp, opens the editor on
# the copy and says it is ready; tools/richtext_keys.py then types over QMP
# an edit that bolds, italicises and underlines a word each, makes a block a
# level-2 heading, continues a bulleted list, undoes one edit, saves with
# Ctrl+S and closes with Escape. When
# the editor closes, richtext_boot prints the saved file to the serial log,
# which must equal test/fixtures/boot_note.expected.md byte for byte, and
# the client and prismd must both exit 0.
#
# Usage: tools/test_richtext_boot.sh
#        RICHTEXT_BOOTS=N  boot N times, each checked (default 1)
#        SKIP_BUILD=1      consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N    seconds a boot may take (default 120; TCG: x4)
#        ACCEL=kvm|tcg     the accelerator (default: KVM where it works, else
#                          TCG; harland/tools/accel.sh)
#        KEEP_WORK=DIR     copy each boot's serial log into DIR
#
# Exit: 0 = pass; 1 = a boot or a check failed; 3 = a required tool is
#       missing.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RICHTEXT_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$RICHTEXT_DIR")"
HARLAND_TOOLS="$PROJECTS_DIR/harland/tools"
BOOTS="${RICHTEXT_BOOTS:-1}"
GOP_WIDTH=1600
GOP_HEIGHT=900
FIXTURE="$RICHTEXT_DIR/test/fixtures/boot_note.md"
EXPECTED="$RICHTEXT_DIR/test/fixtures/boot_note.expected.md"
FIXTURE_PATH=/test/richtext/note.md
COPY_PATH=/tmp/note.md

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

. "$HARLAND_TOOLS/accel.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-120}")

. "$HARLAND_TOOLS/os_out.sh"
os_out_build

for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" "$INITRAMFS_BIN/prismd.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done
[ -f "$INITRAMFS_TEST/richtext_boot.elf" ] || [ -n "$(find "$INITRAMFS_TEST" -name 'richtext_boot*' -print -quit)" ] \
    || { echo "FAIL: not built: richtext_boot in $INITRAMFS_TEST"; exit 1; }

WORK="$(mktemp -d)" || setup_error "mktemp -d failed (is TMPDIR full?)"
keys_pid=""
cleanup() {
    [ -n "$keys_pid" ] && kill "$keys_pid" 2>/dev/null
    rm -rf "$WORK"
}
trap cleanup EXIT
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_TOOLS/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --file "$FIXTURE:$FIXTURE_PATH" --output "$ESP/harland/initramfs.tar" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
printf '%s\n' "-- client=/test/richtext_boot $FIXTURE_PATH $COPY_PATH" > "$ESP/harland/cmdline"

# One boot, its serial log in $WORK/boot-$1, typed at by richtext_keys.py.
# Its status is QEMU's.
boot() {
    local dir="$WORK/boot-$1"
    mkdir -p "$dir"
    local vars=()
    if [ -n "$OVMF_VARS" ]; then
        cp "$OVMF_VARS" "$dir/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$dir/vars.fd")
    fi
    python3 "$SCRIPT_DIR/richtext_keys.py" type --serial "$dir/serial.log" \
        --qmp "$dir/qmp.sock" --timeout "$TIMEOUT" >"$dir/keys.log" 2>&1 &
    keys_pid="$!"
    local rc=0
    timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m 2G \
        -machine q35 -display none -no-reboot -monitor none \
        -device "VGA,edid=on,xres=$GOP_WIDTH,yres=$GOP_HEIGHT" \
        -device "virtio-keyboard-pci,romfile=" -device "virtio-tablet-pci" \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -drive "format=raw,file=fat:rw:$ESP" \
        -qmp "unix:$dir/qmp.sock,server=on,wait=off" \
        -serial "file:$dir/serial.log" >"$dir/qemu.err" 2>&1 || rc=$?
    wait "$keys_pid" || echo "richtext_keys exited $?" >>"$dir/keys.log"
    keys_pid=""
    return "$rc"
}

# Check boot $1 (QEMU's status $2): 0 when the saved file is the expected one.
check_boot() {
    local n="$1" dir="$WORK/boot-$1" rc=0 qrc="$2"
    local serial="$dir/serial.log"
    echo "----- richtext boot $n/$BOOTS -----"
    grep -aE "richtext|\[init_prismd\]|KERNEL PANIC|EXCEPTION" "$serial" | head -30
    if [ "$qrc" -eq 124 ]; then
        echo "FAIL: boot $n timed out after ${TIMEOUT}s"
        rc=1
    fi
    if grep -aqE "EXCEPTION|KERNEL PANIC" "$serial"; then
        echo "FAIL: kernel panic or exception during boot $n"
        rc=1
    fi
    for marker in "richtext_boot: ready" "[init_prismd] client exited 0" "[init_prismd] prismd exited 0"; do
        if ! grep -aqF "$marker" "$serial"; then
            echo "FAIL: boot $n did not report '$marker'"
            rc=1
        fi
    done
    if python3 "$SCRIPT_DIR/richtext_keys.py" saved --serial "$serial" >"$dir/saved.md"; then
        if ! cmp -s "$dir/saved.md" "$EXPECTED"; then
            echo "FAIL: boot $n saved a file that is not $EXPECTED:"
            diff "$EXPECTED" "$dir/saved.md" | head -20
            rc=1
        fi
    else
        echo "FAIL: boot $n printed no saved file"
        rc=1
    fi
    if [ -n "${KEEP_WORK:-}" ]; then
        mkdir -p "$KEEP_WORK"
        cp "$serial" "$KEEP_WORK/richtext-serial-$n.log" 2>/dev/null
    fi
    if [ "$rc" -ne 0 ]; then
        echo "----- boot $n keys -----"
        cat "$dir/keys.log" 2>/dev/null
        echo "----- boot $n serial log (tail) -----"
        tail -30 "$serial" 2>/dev/null
        echo "----- qemu stderr -----"
        head -20 "$dir/qemu.err" 2>/dev/null
    fi
    return "$rc"
}

failed=0
for n in $(seq 1 "$BOOTS"); do
    qrc=0
    boot "$n" || qrc=$?
    check_boot "$n" "$qrc" || failed=$((failed + 1))
done
if [ "$failed" -ne 0 ]; then
    echo "FAIL: $failed of $BOOTS richtext boot(s) failed"
    exit 1
fi
echo "PASS: $BOOTS richtext boot(s): styled, headed, listed, undid and saved the expected Markdown"
