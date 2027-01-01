#!/bin/bash
# Rehearse the Acer laptop boot: boot the exact
# laptop stick image, built by tools/build_laptop_image.sh, the way the
# Acer will be booted, and type into rzsh.
#
# The machine matches projects/harland/docs/hardware/acer-aspire-a315-24pt/
# as closely as QEMU allows:
#   -machine q35, 8 vCPUs (the Acer's 8 threads), amd-iommu with interrupt
#   remapping and x2APIC GA mode (its AMD-Vi, IVRS), an EPYC-Rome CPU (Zen 2,
#   the Mendocino core), a qemu-xhci + usb-kbd as the only keyboard
#   (i8042 off: the bar is a USB keyboard), the stick on a second qemu-xhci
#   as USB mass storage (the Acer has three xHCI functions and no SATA),
#   `-serial none` (the Acer has no UART: the framebuffer is the console), and
#   no NIC and no storage disk: Harland drives neither of the Acer's radios,
#   and leaves the Ubuntu on its NVMe alone.
#
# The image is the one Aaron writes with dd/Etcher, not a vvfat directory:
# a raw GPT image with the loader, the kernel and the Indium image on its
# ESP. tools/fbcon_screen.py reads the framebuffer over QMP and types over
# QMP send-key; the boot passes only if:
#   - rzsh's prompt appears, `ls /src/rz` lists the monorepo and `echo hi`
#     prints hi;
#   - `svc logs` says netd found no NIC, and svcd let it stay stopped;
#   - the log the kernel saved to \harland\kernel.log on the stick (the
#     screen scrolls faster than it can be read back) has the banner, the
#     "No COM1" probe and the framebuffer console line; 8 CPUs from the MADT,
#     a TSC rate and AMD-Vi remapping IRQs; and a keyboard ready on the second
#     controller (the one the test puts it on);
#   - no KERNEL PANIC or EXCEPTION is on screen;
#   - the loader's \harland-boot.log on the stick holds the full boot ladder,
#     and a second, deliberately-failed boot (a \harland\fault-kernel-reserve
#     marker) leaves a log naming the reserve step and nothing past it
#     (the Acer shows no console, so the stick is the record).
#
# The stick is written with cache=writethrough: the framebuffer harness kills
# QEMU, so the loader's flushed log must already be in the host image when it
# is read back with inventory/esp_image.py.
#
# Usage: tools/test_laptop_boot.sh
#        SKIP_BUILD=1   consume an existing out/ OS layer read-only
#        LAPTOP_IMG=F   image to build and boot (default build/laptop.img)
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

# TCG always: the rehearsal is of the Acer's Zen 2 CPU, and KVM can only
# give the host's own.
. "$SCRIPT_DIR/accel.sh"
. "$SCRIPT_DIR/rzsh_prompt.sh"
accel_tcg "the Acer's $CPU CPU; KVM gives the host's" "$CPU"
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

# The Acer's AMD-Vi. Older QEMU builds lack the model; rehearse without it
# then, and don't demand the kernel's AMD-Vi line.
iommu=()
iommu_expect=()
if qemu-system-x86_64 -device help 2>/dev/null | grep -q '"amd-iommu"'; then
    iommu=(-device amd-iommu,intremap=on,xtsup=on)
    iommu_expect=('Interrupt remapping: AMD-Vi on')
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

# ---------------------------------------------------------------------------
# \harland-boot.log on the stick: the Acer shows no console, so
# the loader mirrors its ladder and fatal codes onto the boot ESP.
# ---------------------------------------------------------------------------

# read_boot_log IMG: the loader's log from an image's ESP, to stdout.
read_boot_log() {
    python3 "$HARLAND_DIR/inventory/esp_image.py" read "$1" harland-boot.log
}

# check_good_boot_log IMG: a boot that reached rzsh left the whole ladder.
check_good_boot_log() {
    local log="$WORK/good-boot.log" r=0 line
    if ! read_boot_log "$1" > "$log" 2>/dev/null; then
        echo "FAIL: the good boot left no \\harland-boot.log on the ESP"
        return 1
    fi
    grep -qF '=== harland loader boot @' "$log" \
        || { echo "FAIL: the good boot log has no per-boot header"; r=1; }
    for line in 'loader start' 'GOP ready' 'kernel.elf and initramfs read' \
                'kernel ELF loaded' 'page tables ready' 'boot info ready' \
                'exiting boot services'; do
        grep -qF "[stage] $line" "$log" \
            || { echo "FAIL: the good boot log is missing '$line'"; r=1; }
    done
    [ "$r" = 0 ] && echo "PASS: the good boot left the full loader ladder in \\harland-boot.log"
    return "$r"
}

# check_kernel_log IMG: the boot's own lines, in the log the kernel saved.
check_kernel_log() {
    local log="$WORK/kernel-log.txt" r=0 line
    python3 "$HARLAND_DIR/inventory/esp_image.py" read "$1" harland/kernel.log | tr -d '\0' > "$log"
    for line in 'Harland [0-9]+\.[0-9]+\.[0-9]+' 'No COM1 \(serial probe\)' \
                'Console: framebuffer text console on' '\[tsc\] [0-9]+\.[0-9]+ MHz' \
                'CPUs found: 8' "${iommu_expect[@]}" '\[usb\] hc1 slot 1: keyboard ready'; do
        grep -qE "$line" "$log" || { echo "FAIL: \\harland\\kernel.log has no line matching '$line'"; r=1; }
    done
    [ "$r" = 0 ] && echo "PASS: \\harland\\kernel.log has the kernel's lines, up to the keyboard"
    return "$r"
}

# check_failed_boot: $WORK/fail.img, a copy of the stick made before it booted,
# stops at the reserve step once it has \harland\fault-kernel-reserve. Its log must name that step, with the EFI status,
# and nothing past it.
check_failed_boot() {
    local img="$WORK/fail.img" serial="$WORK/fail-serial.log" log="$WORK/fail-boot.log" r=0
    : > "$WORK/empty"
    python3 "$HARLAND_DIR/inventory/esp_image.py" put "$img" harland/fault-kernel-reserve "$WORK/empty" \
        || { echo "FAIL: cannot add the fault marker to the failing image"; return 1; }

    local fvars=()
    if [ -n "$OVMF_VARS" ]; then
        cp "$OVMF_VARS" "$WORK/fail-vars.fd"
        fvars=(-drive "if=pflash,format=raw,file=$WORK/fail-vars.fd")
    fi
    : > "$serial"
    # The serial log is only the test's stop signal (watch for the loader's
    # FATAL); the evidence is the file it leaves on the stick.
    timeout "$TIMEOUT" qemu-system-x86_64 -audio none \
        -machine q35,i8042=off "${ACCEL_ARGS[@]}" -smp 8 -m 4G -nic none \
        "${iommu[@]}" \
        -display none -vga std -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${fvars[@]}" \
        -device qemu-xhci,id=xhci0 \
        -drive if=none,id=stick,format=raw,file="$img",cache=writethrough \
        -device usb-storage,bus=xhci0.0,drive=stick,removable=on \
        -serial "file:$serial" >/dev/null 2>&1 &
    local pid=$! seen=0
    for _ in $(seq 1 "$TIMEOUT"); do
        sleep 1
        if grep -aqE "cannot reserve the kernel's physical range" "$serial"; then
            sleep 1; seen=1; break
        fi
        kill -0 "$pid" 2>/dev/null || break
    done
    kill "$pid" 2>/dev/null
    wait "$pid" 2>/dev/null
    if [ "$seen" -ne 1 ]; then
        echo "FAIL: the failing boot never reached the reserve step within ${TIMEOUT}s"
        tail -20 "$serial" 2>/dev/null
        return 1
    fi
    if ! read_boot_log "$img" > "$log" 2>/dev/null; then
        echo "FAIL: the failing boot left no \\harland-boot.log on the ESP"
        return 1
    fi
    [ -n "${KEEP_WORK:-}" ] && cp "$log" "$KEEP_WORK/fail-boot.log" 2>/dev/null
    grep -qF '[stage] loader start' "$log" \
        || { echo "FAIL: the failing log has no ladder"; r=1; }
    grep -qF "cannot reserve the kernel's physical range" "$log" \
        || { echo "FAIL: the failing log does not name the reserve step"; r=1; }
    grep -qE 'EFI status 0x' "$log" \
        || { echo "FAIL: the failing log has no EFI status code"; r=1; }
    if grep -qF '[stage] page tables ready' "$log" || grep -qF '[stage] exiting boot services' "$log"; then
        echo "FAIL: the failing log went past the reserve step"
        r=1
    fi
    [ "$r" = 0 ] && echo "PASS: the failed boot left \\harland-boot.log naming the reserve step"
    return "$r"
}

# Before the good boot writes its log to the stick.
cp "$IMAGE" "$WORK/fail.img" || setup_error "cannot copy $IMAGE"

# The IOMMU first: it must exist before the PCI devices it remaps (as
# tools/test_irq_dest_boot.sh's amdvi boot does).
python3 "$SCRIPT_DIR/fbcon_screen.py" watch --qmp "$WORK/qmp.sock" --shots "$WORK" \
    --timeout "$TIMEOUT" --poll 0.35 \
    --send '(?m)^'"$RZSH_PROMPT"'$' 'l s spc slash s r c slash r z ret' \
    --send '(?sm)^'"$RZSH_PROMPT"' ls /src/rz\n.*\bprojects\b.*\n'"$RZSH_PROMPT" 's v c spc l o g s spc n e t d ret' \
    --send '(?s)\[netd\] no NIC on this machine: nothing to drive.*\n'"$RZSH_PROMPT" 's v c spc l o g s spc s v c d ret' \
    --send '(?s)netd exited 0; not restarted.*\n'"$RZSH_PROMPT" 'e c h o spc h i ret' \
    --expect '\[netd\] no NIC on this machine: nothing to drive' \
    --expect '(?m)^'"$RZSH_PROMPT"' echo hi\nhi$' \
    --absent 'KERNEL PANIC|!!! EXCEPTION !!!' -- \
    qemu-system-x86_64 -audio none \
        -machine q35,i8042=off "${ACCEL_ARGS[@]}" -smp 8 -m 4G -nic none \
        "${iommu[@]}" \
        -display none -vga std -serial none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -device qemu-xhci,id=xhci0 \
        -drive if=none,id=stick,format=raw,file="$IMAGE",cache=writethrough \
        -device usb-storage,bus=xhci0.0,drive=stick,removable=on \
        -device qemu-xhci,id=xhci1 \
        -device usb-kbd,bus=xhci1.0
rc=$?
[ "$rc" -eq "$EXIT_SETUP" ] && setup_error "QEMU could not be started"
if [ "$rc" -ne 0 ]; then
    echo "----- laptop boot: last screen -----"
    cat "$WORK/screen.txt" 2>/dev/null
    echo "------------------------------------"
    exit "$rc"
fi
echo "PASS: the laptop stick booted to rzsh on the framebuffer; ls /src/rz and echo hi ran, with no NIC"

status=0
check_good_boot_log "$IMAGE" || status=1
check_kernel_log "$IMAGE" || status=1
check_failed_boot || status=1
[ "$status" = 0 ] && echo "PASS: \\harland-boot.log records the good boot and the failed one"
exit "$status"
