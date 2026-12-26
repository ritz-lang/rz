#!/bin/bash
# Boot harland with no serial port and read its framebuffer console: the Acer
# laptop has no UART, so the kernel log, rzsh and the panic
# screen must reach the screen, and a missing COM1 must not hang the boot.
#
# QEMU gets `-serial none` (no 16550 at 0x3F8: its ports read 0xFF, as on
# the Acer), `-display none` and std VGA under OVMF (a GOP framebuffer).
# tools/fbcon_screen.py takes a QMP screendump every second and decodes the
# console's text with the kernel's own font table. Two boots:
#
#   console  init's shell mode (`-- mode=shell`). The screen must show rzsh's
#            prompt (`/> `), and then CPU 0 must go idle (HLT=1): rzsh is
#            blocked in read(0), and must not spin on LSR's floating
#            data-ready bit, feeding 0xFF into the line discipline.
#            Then it types `ls --color /`: the directories must be drawn in
#            the palette's bright blue (`01;34`, bold blue), the SGR colours
#            read back from the screendump. No panic on screen.
#   panic    the same disk plus \harland\panic-test: the kernel raises #UD
#            once the console is up. The screen must show the KERNEL PANIC
#            banner, the exception ("Invalid Opcode"), the register dump and
#            the recent-log tail, drawn with interrupts off. That tail is
#            where the boot banner, the "No COM1" line and the console's own
#            start line are checked: the panic screen stays up, while on the
#            console boot hello_gfx clears them and the log scrolls them
#            away within a second, too soon for a screendump poll under KVM.
#
# Usage: tools/test_fbcon_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image read-only
#        BOOT_TIMEOUT=N  seconds each boot may take (default 300; TCG: x4)
#        KEEP_WORK=DIR   copy each boot's screens (fbcon-*.txt) into DIR
#        OVMF_CODE=F     OVMF firmware to use (default: search the usual paths)
#
# Exit: 0 = pass; 1 = a check failed or a build failed; 3 = a required tool
#       is missing: a SETUP ERROR, as test_tier1_boot.sh.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"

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

# The OS image in out/<compiler>/<profile>/, built once per
# compiler per gate by indium/tools/build_os.sh and consumed read-only here.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/rzsh.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
trap '[ -n "${KEEP_WORK:-}" ] && mkdir -p "$KEEP_WORK" && for b in console panic; do cp "$WORK/$b/screens.txt" "$KEEP_WORK/fbcon-$b.txt" 2>/dev/null; done; rm -rf "$WORK"' EXIT
mkdir -p "$WORK/bin" "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
printf '%s\n' "-- mode=shell" > "$WORK/esp/harland/cmdline"

# One boot: name, then fbcon_screen.py watch's checks. Each boot gets its
# own OVMF vars and a snapshot of the disk.
boot() {
    local name="$1"; shift
    local dir="$WORK/$name"
    mkdir -p "$dir"
    local vars=()
    for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
        if [ -f "$p" ]; then
            cp "$p" "$dir/vars.fd"
            vars=(-drive "if=pflash,format=raw,file=$dir/vars.fd")
            break
        fi
    done
    python3 "$SCRIPT_DIR/fbcon_screen.py" watch --qmp "$dir/qmp.sock" --shots "$dir" \
        --timeout "$TIMEOUT" "$@" -- \
        qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 1 -m 2G \
        -serial none -display none -vga std -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -drive "format=raw,file=fat:rw:$WORK/esp" \
        -device virtio-blk-pci,drive=initramfs \
        -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs,snapshot=on"
    local rc=$?
    [ "$rc" -eq "$EXIT_SETUP" ] && setup_error "QEMU could not be started"
    if [ "$rc" -ne 0 ]; then
        echo "----- $name: last screen -----"
        cat "$dir/screen.txt" 2>/dev/null
        echo "------------------------------"
    else
        echo "PASS: $name boot (no COM1, framebuffer console)"
    fi
    return "$rc"
}

rc=0
boot console \
    --expect '(?m)^'"$RZSH_PROMPT" \
    --idle-after '(?m)^'"$RZSH_PROMPT" \
    --send '(?m)^'"$RZSH_PROMPT"'$' 'l s spc minus minus c o l o r spc slash ret' \
    --expect-ink '\bbin\b' 3B8EEA \
    --absent 'KERNEL PANIC|!!! EXCEPTION !!!' || rc=1

# The log lines are matched after the tail's heading, so only the panic
# screen's copy of them counts.
TAIL='--- recent kernel log ---[\s\S]*'
touch "$WORK/esp/harland/panic-test"
boot panic \
    --expect "${TAIL}Harland [0-9]+\\.[0-9]+\\.[0-9]+" \
    --expect "${TAIL}No COM1 \\(serial probe\\)" \
    --expect "${TAIL}Console: framebuffer text console on" \
    --expect '\*\*\* KERNEL PANIC \*\*\*  Harland has stopped\.' \
    --expect 'Vector: 6 \(Invalid Opcode\)' \
    --expect 'RIP: ' \
    --expect '\[panic-test\] raising #UD' || rc=1

[ "$rc" -eq 0 ] && echo "PASS: harland's framebuffer console with no COM1"
exit "$rc"
