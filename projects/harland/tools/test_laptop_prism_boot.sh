#!/bin/bash
# Rehearse the Acer laptop's Prism stick: build the image
# tools/build_laptop_image.sh writes with LAPTOP_MODE=prism, boot that exact
# file on the machine tools/test_laptop_boot.sh rehearses the Acer with, and
# log in to the desktop.
#
# The machine is test_laptop_boot.sh's (q35 with no PS/2, 8 vCPUs, AMD-Vi,
# an EPYC-Rome CPU, the stick as USB mass storage on one qemu-xhci and a
# usb-kbd, the only keyboard, on another, no serial port, no NIC), shown on the std
# VGA at the Acer panel's 1920x1080: Harland has no driver for its Radeon, so
# the session draws on the frame the firmware's GOP set up.
#
# indium's tools/prism_session.py reads the screen over QMP and types over
# QMP send-key, on its laptop scenario (`watch --laptop`); the boot passes
# only if the splash covers the screen, the login asks for harland's
# password, the password opens the empty desktop, Alt+Enter opens one
# terminal tile on the wallpaper, and `echo hi` there prints hi.
#
# Usage: tools/test_laptop_prism_boot.sh
#        SKIP_BUILD=1   consume an existing out/ OS layer read-only
#        LAPTOP_IMG=F   image to build and boot (default build/laptop-prism.img)
#        SKIP_IMAGE_BUILD=1  boot LAPTOP_IMG as it is
#        BOOT_TIMEOUT=N seconds the boot may take (default 300; TCG: x4)
#        KEEP_WORK=DIR  copy the screens into DIR
#        OVMF_CODE=F    OVMF firmware (default: search the usual paths)
#        CPU=MODEL      QEMU CPU model (default EPYC-Rome)
#
# Exit: 0 = pass; 1 = the boot or a check failed; 3 = a required tool is
#       missing: a SETUP ERROR.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
INDIUM_DIR="$(dirname "$HARLAND_DIR")/indium"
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

# TCG always, as test_laptop_boot.sh: the rehearsal is of the Acer's Zen 2.
. "$SCRIPT_DIR/accel.sh"
accel_tcg "the Acer's $CPU CPU; KVM gives the host's" "$CPU"
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

iommu=()
if qemu-system-x86_64 -device help 2>/dev/null | grep -q '"amd-iommu"'; then
    iommu=(-device amd-iommu,intremap=on,xtsup=on)
else
    echo "NOTE: this QEMU has no amd-iommu; the Acer's IOMMU is not rehearsed" >&2
fi

IMAGE="${LAPTOP_IMG:-$HARLAND_DIR/build/laptop-prism.img}"
[ "${SKIP_IMAGE_BUILD:-0}" = 1 ] || LAPTOP_MODE=prism bash "$HARLAND_DIR/tools/build_laptop_image.sh" "$IMAGE" \
    || { echo "FAIL: building the Prism laptop image failed"; exit 1; }
[ -f "$IMAGE" ] || setup_error "no image at $IMAGE (run LAPTOP_MODE=prism tools/build_laptop_image.sh)"

WORK="$(mktemp -d)" || setup_error "mktemp -d failed (is TMPDIR full?)"
trap '[ -n "${KEEP_WORK:-}" ] && { mkdir -p "$KEEP_WORK"; cp -r "$WORK"/shots/. "$KEEP_WORK"/ 2>/dev/null; }; rm -rf "$WORK"' EXIT

vars=()
if [ -n "$OVMF_VARS" ]; then
    cp "$OVMF_VARS" "$WORK/vars.fd"
    vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
fi

# The IOMMU first: it must exist before the PCI devices it remaps.
python3 "$INDIUM_DIR/tools/prism_session.py" watch --laptop \
    --qmp "$WORK/qmp.sock" --shots "$WORK/shots" --timeout "$TIMEOUT" -- \
    qemu-system-x86_64 -audio none \
        -machine q35,i8042=off "${ACCEL_ARGS[@]}" -smp 8 -m 4G -nic none \
        "${iommu[@]}" \
        -display none -device VGA,edid=on,xres=1920,yres=1080 \
        -serial none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -device qemu-xhci,id=xhci0 \
        -drive if=none,id=stick,format=raw,file="$IMAGE",cache=writethrough \
        -device usb-storage,bus=xhci0.0,drive=stick,removable=on \
        -device qemu-xhci,id=xhci1 \
        -device usb-kbd,bus=xhci1.0
rc=$?
[ "$rc" -eq "$EXIT_SETUP" ] && setup_error "QEMU could not be started"
[ "$rc" -eq 0 ] || { echo "FAIL: the Prism laptop stick did not reach the desktop's terminal"; exit "$rc"; }
echo "PASS: the Prism laptop stick booted to the desktop on the GOP; the USB keyboard logged in and ran echo hi"
