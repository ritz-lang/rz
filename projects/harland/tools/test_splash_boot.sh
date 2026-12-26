#!/bin/bash
# Boot harland with the loader's splash on the boot volume and `quiet`, and
# compare QMP screendumps with the screen the splash must make
# (tools/splash_screen.py). Two boots, under OVMF with std VGA:
#
#   splash   the ESP holds a test splash in every SPLASH_FILES size
#            (boot_abi/src/splash.ritz) and `quiet -- mode=shell` in
#            harland/cmdline (the kernel's word before `--`, init's after).
#            A screendump taken before the kernel logs that it is starting
#            init must show the splash, centred and letterboxed, exactly; so
#            must one taken after rzsh's prompt is on COM1, and every one in
#            between: the kernel's console drew nothing over it.
#   panic    the same volume plus panic-test: the quiet console still draws
#            the panic screen (tools/fbcon_screen.py reads it).
#
# The console boot without `quiet` or a splash is tools/test_fbcon_boot.sh's.
#
# Usage: tools/test_splash_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image read-only
#        BOOT_TIMEOUT=N  seconds each boot may take (default 300; TCG: x4)
#        KEEP_WORK=DIR   copy each boot's shots log and serial log into DIR
#        OVMF_CODE=F     OVMF firmware to use (default: search the usual paths)
#
# Exit: 0 = pass; 1 = a check failed or a build failed; 3 = a required tool
#       is missing: a SETUP ERROR, as test_tier1_boot.sh.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v qemu-img >/dev/null || setup_error "qemu-img not found (qemu-utils)"
command -v python3 >/dev/null || setup_error "python3 not found"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi

. "$SCRIPT_DIR/accel.sh"
. "$SCRIPT_DIR/rzsh_prompt.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/rzsh.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
trap '[ -n "${KEEP_WORK:-}" ] && mkdir -p "$KEEP_WORK" && for b in splash panic; do cp "$WORK/$b/shots.txt" "$KEEP_WORK/splash-$b-shots.txt" 2>/dev/null; cp "$WORK/$b/screens.txt" "$KEEP_WORK/splash-$b-screens.txt" 2>/dev/null; cp "$WORK/$b/serial.log" "$KEEP_WORK/splash-$b-serial.log" 2>/dev/null; cp "$WORK/$b/not-splash.ppm" "$KEEP_WORK/splash-$b-not-splash.ppm" 2>/dev/null; done; rm -rf "$WORK"' EXIT
mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
# No /test fixtures: init's shell mode starts /test/hello_gfx when it is there,
# and a program that maps the frame owns its pixels; the console is the one
# that must keep its hands off the splash.
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
python3 "$SCRIPT_DIR/splash_screen.py" pattern "$WORK/esp/harland" || { echo "FAIL: writing the test splash"; exit 1; }
printf '%s\n' "quiet -- mode=shell" > "$WORK/esp/harland/cmdline"

# QEMU for one boot in $1, COM1 to its serial.log; the watcher's own
# arguments come first.
qemu_argv() {
    local dir="$1"
    local vars=()
    for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
        if [ -f "$p" ]; then
            cp "$p" "$dir/vars.fd"
            vars=(-drive "if=pflash,format=raw,file=$dir/vars.fd")
            break
        fi
    done
    QEMU_ARGV=(qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 1 -m 2G
        -serial "file:$dir/serial.log" -display none -vga std -no-reboot -monitor none
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}"
        -drive "format=raw,file=fat:rw:$WORK/esp"
        -device virtio-blk-pci,drive=initramfs
        -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs,snapshot=on")
}

verdict() {
    local name="$1" rc="$2" what="$3"
    [ "$rc" -eq "$EXIT_SETUP" ] && setup_error "QEMU could not be started"
    if [ "$rc" -eq 0 ]; then
        echo "PASS: $name boot ($what)"
    else
        echo "----- $name: serial tail -----"
        tail -n 20 "$WORK/$name/serial.log" 2>/dev/null
        echo "------------------------------"
    fi
    return "$rc"
}

rc=0
mkdir -p "$WORK/splash"
qemu_argv "$WORK/splash"
python3 "$SCRIPT_DIR/splash_screen.py" watch --qmp "$WORK/splash/qmp.sock" --shots "$WORK/splash" \
    --serial "$WORK/splash/serial.log" --splash "$WORK/esp/harland" \
    --init '\[init\] Starting init process' --after '(?m)^'"$RZSH_PROMPT"' ' \
    --timeout "$TIMEOUT" -- "${QEMU_ARGV[@]}"
verdict splash $? "the splash before init and after rzsh's prompt" || rc=1

touch "$WORK/esp/harland/panic-test"
mkdir -p "$WORK/panic"
qemu_argv "$WORK/panic"
python3 "$SCRIPT_DIR/fbcon_screen.py" watch --qmp "$WORK/panic/qmp.sock" --shots "$WORK/panic" \
    --timeout "$TIMEOUT" \
    --expect '\*\*\* KERNEL PANIC \*\*\*  Harland has stopped\.' \
    --expect 'Vector: 6 \(Invalid Opcode\)' \
    --expect '--- recent kernel log ---[\s\S]*Console: framebuffer text console on, quiet' \
    -- "${QEMU_ARGV[@]}"
verdict panic $? "a quiet console still draws the panic screen" || rc=1

[ "$rc" -eq 0 ] && echo "PASS: the loader's splash stays up under quiet"
exit "$rc"
