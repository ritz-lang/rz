#!/bin/bash
# Boot Harland under OVMF with no disk but the ESP, two ways, and check
# the loader refuses to load a kernel it can't claim memory for:
#
#   esp   the initramfs is \harland\initramfs.tar on the ESP, beside the
#         kernel; BOOTX64.EFI hands it over in BootInfo.
#   grub  OVMF -> standalone GRUB-EFI -> multiboot2 harland.elf, with the
#         initramfs loaded by `module2 /boot/initramfs.tar`; the kernel finds
#         the multiboot2 module tag (type 3) and unpacks it.
#   reserve  the esp boot's ESP plus \harland\fault-kernel-reserve: the
#         loader first takes a page of the kernel's physical range itself,
#         as firmware might, so its claim on the range fails.
#   big   the esp boot with the kernel's .bss padded 6 MiB, so the image ends
#         past 8 MiB where OVMF keeps ACPI NVS: the loader must place the
#         higher half elsewhere and map it, and the kernel boot to Tier-1.
#
# This is the EC2 Nitro / laptop case: no virtio-blk, so the kernel cannot
# read a raw TAR disk. BOOTX64.EFI reads the TAR with the UEFI file protocol
# into loader memory and passes its base and size in BootInfo (version 2);
# the kernel unpacks it from memory and only falls back to virtio-blk when
# BootInfo carries no initramfs.
#
# The ESP is a FAT32 image (EFI/BOOT/BOOTX64.EFI, harland/kernel.elf,
# harland/initramfs.tar; tools/esp_disk.sh) on q35's AHCI. QEMU gets no
# -drive besides the ESP and the OVMF flash, and no virtio-blk or NVMe
# device.
#
# Passes only if, for each mode run:
#   - esp: the loader logged that it read harland\initramfs.tar (its size in
#     bytes, the same as the file's), and that it reserved the kernel's
#     physical range before copying the kernel there;
#   - grub: the kernel booted over multiboot2;
#   - the kernel loaded the initramfs from boot memory, not from a disk;
#   - init's Tier-1 suite reports ALL TESTS PASSED;
#   - the kernel took no exception and did not panic;
#   - reserve: the loader stopped with a FATAL naming the range it could not
#     reserve, and never jumped to the kernel;
#   - big: the loader logged that it loaded the higher half elsewhere, and the
#     padded kernel reached the same verdict;
#   - all: the esp boot's PMM has within 4 MiB as many free pages as the grub
#     boot's: the loader reports boot-services pages and its freed scratch
#     as usable RAM.
#
# Usage: tools/test_esp_initramfs_boot.sh [esp|grub|reserve|big|all]   (default: all)
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image read-only
#        BOOT_TIMEOUT=N seconds for the boot (default 120; TCG: x4)
#        ACCEL=kvm|tcg  the accelerator (default: KVM where it works, else
#                       TCG; tools/accel.sh)
#        KEEP_WORK=DIR  copy the serial logs (esp-initramfs.log,
#                       grub-initramfs.log, reserve-initramfs.log) into DIR
#        OVMF_CODE=F    OVMF firmware to use (default: search the usual paths)
#
# Exit: 0 = pass; 1 = the boot or a check failed; 2 = bad usage;
#       3 = a required tool is
#       missing: a SETUP ERROR (rz's and ci_local.py's EXIT_SETUP), not a
#       regression.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"

MODE="${1:-all}"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

case "$MODE" in esp|grub|reserve|big|all) ;; *) echo "usage: $0 [esp|grub|reserve|big|all]" >&2; exit 2 ;; esac

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v python3 >/dev/null || setup_error "python3 not found"
if [ "$MODE" = grub ] || [ "$MODE" = all ]; then
    command -v grub-mkstandalone >/dev/null || setup_error "grub-mkstandalone not found"
    [ -d "${GRUB_EFI_DIR:-/usr/lib/grub/x86_64-efi}" ] || setup_error "GRUB x86_64-efi modules not found (grub-efi-amd64-bin)"
fi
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

. "$SCRIPT_DIR/accel.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-120}")

# The initramfs ships every Harland [[bin]] by rule
# (indium/tools/indium_build.py; indium docs/DISTRIBUTION.md section 5).
# The OS image in out/<compiler>/<profile>/, built once per compiler per
# gate by indium/tools/build_os.sh and consumed read-only here.
. "$HARLAND_DIR/tools/os_out.sh"
. "$SCRIPT_DIR/esp_disk.sh"
os_out_build

NEED=("$KERNEL_ELF" "$INITRAMFS_BIN/init.elf")
[ "$MODE" != grub ] && NEED+=("$LOADER_EFI")
for f in "${NEED[@]}"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)" || setup_error "mktemp -d failed (is TMPDIR full?)"
trap '[ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
mkdir -p "$WORK/bin"
TAR="$WORK/initramfs.tar"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$TAR" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
TAR_SIZE=$(stat -c %s "$TAR")

# boot NAME ESP_DIR: boot OVMF from ESP_DIR's image, the only disk (no
# virtio-blk, no NVMe), with serial to $WORK/NAME-initramfs.log, until a
# verdict, a panic, a loader FATAL, QEMU's exit or BOOT_TIMEOUT. Sets
# timed_out.
boot() {
    esp_disk "$2" ide-hd,bus=ide.0 || exit 1
    local vars=()
    if [ -n "$OVMF_VARS" ]; then
        cp "$OVMF_VARS" "$WORK/$1-vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/$1-vars.fd")
    fi
    local serial="$WORK/$1-initramfs.log"
    : > "$serial"
    timeout "$TIMEOUT" qemu-system-x86_64 -audio none -machine q35 "${ACCEL_ARGS[@]}" -smp 4 -m 2G \
        -display none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        "${ESP_DISK[@]}" \
        -serial "file:$serial" >/dev/null 2>&1 &
    local pid=$!
    timed_out=1
    for _ in $(seq 1 "$TIMEOUT"); do
        sleep 1
        grep -aqE "ALL TESTS PASSED|TESTS FAILED|KERNEL PANIC|^FATAL: " "$serial" && { sleep 1; timed_out=0; break; }
        kill -0 "$pid" 2>/dev/null || { timed_out=0; break; }
    done
    kill "$pid" 2>/dev/null
    wait "$pid" 2>/dev/null
    rm -f "$2.img"

    echo "----- $1 boot: initramfs lines -----"
    grep -aE "Boot protocol|initramfs|Initramfs|VirtIO block|KERNEL PANIC" "$serial" | head -20
    echo "-----------------------------------------------"
}

# check NAME: the checks every mode shares. Returns 1 if any failed.
check() {
    local serial="$WORK/$1-initramfs.log" r=0
    if grep -aqE "EXCEPTION|KERNEL PANIC" "$serial"; then
        sed -n '/EXCEPTION/,/CR2/p' "$serial" | head -20
        grep -aA4 "KERNEL PANIC" "$serial" | head -6
        echo "FAIL ($1): kernel panic or exception during boot"
        r=1
    fi
    if grep -aqF "[initramfs] Loading from boot memory ($TAR_SIZE bytes)" "$serial" \
            && grep -aqE "\[initramfs\] Loaded [1-9][0-9]* files from boot memory" "$serial"; then
        echo "PASS ($1): the kernel loaded the initramfs ($TAR_SIZE bytes) from boot memory"
    else
        echo "FAIL ($1): the kernel did not load the initramfs from boot memory"
        r=1
    fi
    if grep -aq "ALL TESTS PASSED" "$serial"; then
        echo "PASS ($1): init Tier-1 suite: ALL TESTS PASSED"
    else
        [ "$timed_out" = 1 ] && echo "FAIL ($1): no verdict within ${TIMEOUT}s (BOOT_TIMEOUT)"
        echo "FAIL ($1): init's Tier-1 suite did not report ALL TESTS PASSED"
        r=1
    fi
    return $r
}

# make_esp DIR: the native ESP: the loader, the kernel and the initramfs.
make_esp() {
    mkdir -p "$1/EFI/BOOT" "$1/harland"
    ln -s "$TAR" "$1/harland/initramfs.tar"
    cp "$LOADER_EFI" "$1/EFI/BOOT/BOOTX64.EFI"
    cp "$KERNEL_ELF" "$1/harland/kernel.elf"
}

# The loader's line for the kernel range it claimed.
RESERVED_RE='Reserved kernel range 0x[0-9A-Fa-f]+-0x[0-9A-Fa-f]+ \([1-9][0-9]* pages\)'

rc=0

if [ "$MODE" = esp ] || [ "$MODE" = all ]; then
    ESP="$WORK/esp"
    make_esp "$ESP"
    boot esp "$ESP"
    check esp || rc=1
    if grep -aqF "Read initramfs: $TAR_SIZE bytes" "$WORK/esp-initramfs.log"; then
        echo "PASS (esp): BOOTX64.EFI read harland\\initramfs.tar ($TAR_SIZE bytes) from the ESP"
    else
        echo "FAIL (esp): BOOTX64.EFI did not log 'Read initramfs: $TAR_SIZE bytes'"
        rc=1
    fi
    if grep -aqE "$RESERVED_RE" "$WORK/esp-initramfs.log"; then
        echo "PASS (esp): BOOTX64.EFI reserved the kernel's physical range: $(grep -aoE "$RESERVED_RE" "$WORK/esp-initramfs.log" | head -1)"
    else
        echo "FAIL (esp): BOOTX64.EFI did not log 'Reserved kernel range ...'"
        rc=1
    fi
fi

if [ "$MODE" = big ] || [ "$MODE" = all ]; then
    ESP="$WORK/esp-big"
    make_esp "$ESP"
    python3 -I "$HARLAND_DIR/tools/pad_kernel_bss.py" "$ESP/harland/kernel.elf" $((6 * 1024 * 1024)) \
        || { echo "FAIL (big): could not pad the kernel's .bss"; exit 1; }
    boot big "$ESP"
    check big || rc=1
    if grep -aqE "loading the higher half elsewhere" "$WORK/big-initramfs.log" \
            && grep -aqE "Higher half 0x[0-9A-Fa-f]+-0x[0-9A-Fa-f]+ \([1-9][0-9]* pages\) loaded at 0x[0-9A-Fa-f]+" "$WORK/big-initramfs.log"; then
        echo "PASS (big): the loader placed the higher half elsewhere: $(grep -aoE "Higher half 0x[0-9A-Fa-f]+-0x[0-9A-Fa-f]+ .* loaded at 0x[0-9A-Fa-f]+" "$WORK/big-initramfs.log" | head -1)"
    else
        echo "FAIL (big): BOOTX64.EFI did not relocate an image past 8 MiB"
        rc=1
    fi
fi

if [ "$MODE" = reserve ] || [ "$MODE" = all ]; then
    ESP="$WORK/esp-reserve"
    make_esp "$ESP"
    : > "$ESP/harland/fault-kernel-reserve"
    boot reserve "$ESP"
    serial="$WORK/reserve-initramfs.log"
    if grep -aqE "^FATAL: cannot reserve the kernel's physical range 0x[0-9A-Fa-f]+-0x[0-9A-Fa-f]+ \([1-9][0-9]* pages\): EFI status 0x" "$serial"; then
        echo "PASS (reserve): BOOTX64.EFI stopped: $(grep -a "^FATAL: cannot reserve" "$serial" | head -1)"
    else
        echo "FAIL (reserve): BOOTX64.EFI did not stop with 'FATAL: cannot reserve the kernel's physical range ...'"
        rc=1
    fi
    if grep -aqE "Jumping to kernel|LOAD segment|$RESERVED_RE" "$serial"; then
        echo "FAIL (reserve): BOOTX64.EFI went on to load the kernel without its range"
        rc=1
    fi
fi

if [ "$MODE" = grub ] || [ "$MODE" = all ]; then
    ESP="$WORK/esp-grub"
    mkdir -p "$ESP/EFI/BOOT"
    # The grub.cfg indium's mkiso.sh writes: the kernel plus the initramfs as
    # a multiboot2 module. A standalone GRUB image loads no video driver by
    # itself; without one it can't honour the framebuffer request.
    cat > "$WORK/grub.cfg" <<'GRUBCFG'
set timeout=0
insmod all_video
menuentry "Harland" { multiboot2 /boot/harland.elf; module2 /boot/initramfs.tar; boot; }
GRUBCFG
    grub-mkstandalone -O x86_64-efi -o "$ESP/EFI/BOOT/BOOTX64.EFI" \
        "boot/grub/grub.cfg=$WORK/grub.cfg" "boot/harland.elf=$KERNEL_ELF" \
        "boot/initramfs.tar=$TAR" || setup_error "grub-mkstandalone failed"
    boot grub "$ESP"
    check grub || rc=1
    if grep -aq "Boot protocol: Multiboot2" "$WORK/grub-initramfs.log"; then
        echo "PASS (grub): GRUB booted the kernel over multiboot2"
    else
        echo "FAIL (grub): the kernel did not boot over multiboot2"
        rc=1
    fi
fi

# free_pages NAME: the PMM's "Free pages:" count in boot NAME's log.
free_pages() {
    grep -aoE "Free pages: +[0-9]+" "$WORK/$1-initramfs.log" | head -1 | grep -oE "[0-9]+$"
}

# Both boots ran on the same 2 GiB guest: the loader must hand the kernel as
# much free RAM as GRUB does, boot-services pages and its own scratch
# included, short only of what it keeps (its image, stack and page tables).
FREE_SLACK_PAGES=1024   # 4 MiB
if [ "$MODE" = all ]; then
    esp_free="$(free_pages esp)"
    grub_free="$(free_pages grub)"
    if [ -z "$esp_free" ] || [ -z "$grub_free" ]; then
        echo "FAIL (esp/grub): no \"Free pages:\" line to compare (esp: ${esp_free:-none}, grub: ${grub_free:-none})"
        rc=1
    elif [ "$esp_free" -lt $(( grub_free - FREE_SLACK_PAGES )) ]; then
        echo "FAIL (esp/grub): the UEFI loader left $esp_free pages free, GRUB $grub_free: $(( (grub_free - esp_free) / 256 )) MiB short (want within $(( FREE_SLACK_PAGES / 256 )) MiB)"
        rc=1
    else
        echo "PASS (esp/grub): free pages: UEFI loader $esp_free, GRUB $grub_free (within $(( FREE_SLACK_PAGES / 256 )) MiB)"
    fi
fi

exit $rc
