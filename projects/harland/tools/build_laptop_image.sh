#!/bin/bash
# Build the Harland laptop boot stick (for the Acer A315-24PT).
#
# The image is what `dd` or Etcher writes to a USB stick: a protective MBR,
# a GPT and one FAT32 EFI System Partition holding BOOTX64.EFI at the
# removable-media path, the kernel, the Indium image and the boot command
# line at the \harland\ paths the loader reads. Nothing else is needed on
# the stick: BOOTX64.EFI reads the image into boot memory, so the kernel
# needs no storage driver.
#
# The Indium image is projects/indium's tar, INDIUM_TAR: every staged /bin,
# /src/rz, the toolchain's link inputs in /lib and the desktop's art. The
# stick boots it as the initramfs, with no root= and so no root pool
# (docs/ROOT_POOL.md, D3): the stick is the only disk Harland reads.
# Both modes boot it; LAPTOP_MODE picks only the command line, indium's own:
#   shell  `make shell`'s, `-- mode=shell`: rzsh on the framebuffer console
#          (the default).
#   prism  `make prism`'s, `quiet -- mode=prism`: the v1 Prism desktop,
#          /bin/prism_session (splash, login, wallpaper, tiled terminals), and
#          the loader's boot splash on the ESP at \harland\splash-*.xrgb. The
#          shell stick has no splash: it would hide the loader's stage ladder.
# Editing \harland\cmdline on the stick changes the mode.
#
# The stick keeps the kernel's log, for a machine with no serial port and no
# keyboard: \harland\kernel-log asks the kernel to write it, over the
# \harland\kernel.log reserved here, once the shell is up (or 30 s after init
# starts) and after each USB hotplug (docs/CRASH_EXPORT.md). Read it back with
# `inventory/esp_image.py read IMG harland/kernel.log`, or mount the stick.
#
# It consumes the OS layer projects/indium/tools/build_os.sh stages in
# out/<compiler>/<profile>/; the same files every boot test
# boots, so the rehearsal and CI see what Aaron writes.
#
# Usage: tools/build_laptop_image.sh [OUT.img] [SIZE_MIB]
#        SIZE_MIB              image size (default: fit the files, as
#                              inventory/esp_image.py build does)
#        COMPILER=NAME         compiler whose OS layer to build (default
#                              ritz1_bootstrap; ritz0 only when named)
#        SKIP_BUILD=1          consume an existing out/ tree read-only
#        LAPTOP_MODE=shell|prism  what the stick boots (default shell)
#
# Exit: 0 built (prints the path and size); 1 a build failed;
#       3 a toolchain binary is missing, or LAPTOP_MODE is unknown: a SETUP
#       ERROR.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v python3 >/dev/null || setup_error "python3 not found"
command -v make >/dev/null || setup_error "make not found"

LAPTOP_MODE="${LAPTOP_MODE:-shell}"
case "$LAPTOP_MODE" in
    shell|prism) ;;
    *) setup_error "LAPTOP_MODE must be shell or prism, not '$LAPTOP_MODE'" ;;
esac
INDIUM_DIR="$(dirname "$HARLAND_DIR")/indium"

OUT="${1:-$HARLAND_DIR/build/laptop.img}"
size_args=()
[ -n "${2:-}" ] && size_args=(--size-mib "$2")
INDIUM_BUILD="$HARLAND_DIR/build/laptop-indium"     # not indium's own build/, which `make shell` packs
TAR="$INDIUM_BUILD/indium-initramfs.tar"
CMDLINE="$HARLAND_DIR/build/laptop-$LAPTOP_MODE-cmdline"
SPLASHES="$INDIUM_BUILD/art/boot-splash"
KLOG_MARKER="$HARLAND_DIR/build/laptop-kernel-log"
KLOG_FILE="$HARLAND_DIR/build/laptop-kernel.log"
KLOG_BYTES=49152                # the kernel's whole log ring (klog.ritz RING_BUFFER_SIZE)

# out/<compiler>/<profile>/: the kernel, the loader and the staged /bin ELFs.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

for f in "$LOADER_EFI" "$KERNEL_ELF" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/rzsh.elf" "$INITRAMFS_BIN/ls.elf" "$INITRAMFS_BIN/rz.elf"; do
    [ -f "$f" ] || setup_error "not built: $f"
done
if [ "$LAPTOP_MODE" = prism ]; then
    [ -f "$INITRAMFS_BIN/prism_session.elf" ] || setup_error "not built: $INITRAMFS_BIN/prism_session.elf"
fi

mkdir -p "$(dirname "$OUT")" "$INDIUM_BUILD"

indium_make() { make --no-print-directory -C "$INDIUM_DIR" OS_LAYER="$OUT_DIR" BUILD_DIR="$INDIUM_BUILD" "$@" >&2; }
indium_make "$TAR" || { echo "FAIL: packing the Indium image failed" >&2; exit 1; }
BOOT_LINE=$(make -s --no-print-directory -C "$INDIUM_DIR" "print-$LAPTOP_MODE-cmdline") && [ -n "$BOOT_LINE" ] \
    || { echo "FAIL: indium has no $LAPTOP_MODE boot line" >&2; exit 1; }

esp_splash=()
if [ "$LAPTOP_MODE" = prism ]; then
    indium_make "$SPLASHES/.stamp" || { echo "FAIL: scaling the loader's splash failed" >&2; exit 1; }
    for f in "$SPLASHES"/splash-*.xrgb; do
        [ -f "$f" ] || { echo "FAIL: splash_art.py wrote no splash-*.xrgb" >&2; exit 1; }
        esp_splash+=(--file "harland/$(basename "$f")=$f")
    done
fi

printf '%s\n' "$BOOT_LINE" > "$CMDLINE"
: > "$KLOG_MARKER"
head -c "$KLOG_BYTES" /dev/zero > "$KLOG_FILE"

python3 "$HARLAND_DIR/inventory/esp_image.py" build "$OUT" "${size_args[@]}" \
    --label RITZBOOT --no-readme \
    --efi "$LOADER_EFI" \
    --file "harland/kernel.elf=$KERNEL_ELF" \
    --file "harland/initramfs.tar=$TAR" \
    --file "harland/cmdline=$CMDLINE" \
    --file "harland/kernel-log=$KLOG_MARKER" \
    --file "harland/kernel.log=$KLOG_FILE" \
    "${esp_splash[@]}" \
    || { echo "FAIL: building the stick image failed" >&2; exit 1; }

bytes=$(stat -c %s "$OUT")
echo "laptop-img ($LAPTOP_MODE): $OUT ($bytes bytes, $(( bytes / (1024 * 1024) )) MiB)"
echo "  write it: sudo dd if=$OUT of=/dev/sdX bs=4M conv=fsync status=progress"
