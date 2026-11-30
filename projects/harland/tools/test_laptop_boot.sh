#!/bin/bash
# Rehearse the Acer laptop boot (AGAST #5294, for #4870): boot the exact
# laptop stick image, built by tools/build_laptop_image.sh, the way the
# Acer will be booted, and type into rzsh.
#
# The machine matches projects/harland/docs/hardware/acer-aspire-a315-24pt/
# as closely as QEMU allows:
#   -machine q35, 8 vCPUs (the Acer's 8 threads), amd-iommu with interrupt
#   remapping and x2APIC GA mode (its AMD-Vi, IVRS), an EPYC-Rome CPU (Zen 2,
#   the Mendocino core), a qemu-xhci + usb-kbd as the only keyboard
#   (i8042 off: the bar is a USB keyboard), the stick on a second qemu-xhci
#   as USB mass storage (the Acer has three xHCI functions and no SATA), and
#   `-serial none` (the Acer has no UART: the framebuffer is the console).
#
# The image is the one Aaron writes with dd/Etcher, not a vvfat directory:
# a raw GPT image with the loader, the kernel and the shell initramfs on its
# ESP. tools/fbcon_screen.py reads the framebuffer over QMP and types over
# QMP send-key; the boot passes only if:
#   - the kernel's banner, its "No COM1" probe and the framebuffer console
#     line are on screen;
#   - a keyboard is ready on the second controller (the one the test puts it
#     on), the kernel read 8 CPUs from the MADT and timed on the PIT, and
#     AMD-Vi remaps IRQs;
#   - rzsh's prompt appears, and `ls /` lists bin, `echo hi` prints hi;
#   - no KERNEL PANIC or EXCEPTION is on screen.
#
# Usage: tools/test_laptop_boot.sh
#        SKIP_BUILD=1   consume an existing out/ OS layer read-only
#        LAPTOP_IMG=F   image to build and boot (default build/laptop.img)
#        BOOT_TIMEOUT=N seconds the boot may take (default 300)
#        KEEP_WORK=DIR  copy the screens into DIR
#        OVMF_CODE=F    OVMF firmware (default: search the usual paths)
#        CPU=MODEL      QEMU CPU model (default EPYC-Rome)
#
# Exit: 0 = pass; 1 = the boot or a check failed; 3 = a required tool is
#       missing: a SETUP ERROR.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
TIMEOUT="${BOOT_TIMEOUT:-300}"
CPU="${CPU:-EPYC-Rome}"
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
qemu-system-x86_64 -device help 2>/dev/null | grep -q '"qemu-xhci"' || setup_error "this QEMU has no qemu-xhci device"
qemu-system-x86_64 -device help 2>/dev/null | grep -q '"usb-kbd"' || setup_error "this QEMU has no usb-kbd device"

# The Acer's AMD-Vi. Older QEMU builds lack the model; rehearse without it
# then, and don't demand the kernel's AMD-Vi line.
iommu=()
iommu_expect=()
if qemu-system-x86_64 -device help 2>/dev/null | grep -q '"amd-iommu"'; then
    iommu=(-device amd-iommu,intremap=on,xtsup=on)
    iommu_expect=(--expect 'Interrupt remapping: AMD-Vi on')
else
    echo "NOTE: this QEMU has no amd-iommu; the Acer's IOMMU is not rehearsed" >&2
fi

IMAGE="${LAPTOP_IMG:-$HARLAND_DIR/build/laptop.img}"
[ "${SKIP_IMAGE_BUILD:-0}" = 1 ] || bash "$HARLAND_DIR/tools/build_laptop_image.sh" "$IMAGE" \
    || { echo "FAIL: building the laptop image failed"; exit 1; }
[ -f "$IMAGE" ] || setup_error "no image at $IMAGE (run tools/build_laptop_image.sh)"

WORK="$(mktemp -d)" || setup_error "mktemp -d failed (is TMPDIR full?)"
trap '[ -n "${KEEP_WORK:-}" ] && { mkdir -p "$KEEP_WORK"; cp "$WORK"/*.txt "$KEEP_WORK"/ 2>/dev/null; }; rm -rf "$WORK"' EXIT

vars=()
if [ -n "$OVMF_VARS" ]; then
    cp "$OVMF_VARS" "$WORK/vars.fd"
    vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
fi

# The IOMMU first: it must exist before the PCI devices it remaps (as
# tools/test_irq_dest_boot.sh's amdvi boot does).
python3 "$SCRIPT_DIR/fbcon_screen.py" watch --qmp "$WORK/qmp.sock" --shots "$WORK" \
    --timeout "$TIMEOUT" \
    --expect 'Hello from Harland!' \
    --expect 'No COM1 \(serial probe\)' \
    --expect 'Console: framebuffer text console on' \
    --expect '\[tsc\] [0-9]+\.[0-9]+ MHz' \
    --expect 'CPUs found: 8' \
    "${iommu_expect[@]}" \
    --expect '\[usb\] hc1 slot 1: keyboard ready' \
    --expect '(?m)^rzsh>$' \
    --send '(?m)^rzsh>$' 'l s spc slash ret' \
    --send '(?s)rzsh> ls /\n.*\bbin\b.*\nrzsh>' 'e c h o spc h i ret' \
    --expect '(?m)^rzsh> echo hi\nhi$' \
    --absent 'KERNEL PANIC|!!! EXCEPTION !!!' -- \
    qemu-system-x86_64 \
        -machine q35,i8042=off -cpu "$CPU" -smp 8 -m 4G \
        "${iommu[@]}" \
        -display none -vga std -serial none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -device qemu-xhci,id=xhci0 \
        -drive if=none,id=stick,format=raw,file="$IMAGE" \
        -device usb-storage,bus=xhci0.0,drive=stick,removable=on \
        -device qemu-xhci,id=xhci1 \
        -device usb-kbd,bus=xhci1.0
rc=$?
[ "$rc" -eq "$EXIT_SETUP" ] && setup_error "QEMU could not be started"
if [ "$rc" -ne 0 ]; then
    echo "----- laptop boot: last screen -----"
    cat "$WORK/screen.txt" 2>/dev/null
    echo "------------------------------------"
else
    echo "PASS: the laptop stick booted to rzsh on the framebuffer; ls / and echo hi ran"
fi
exit "$rc"
