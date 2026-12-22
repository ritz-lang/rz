#!/bin/bash
# Build the Harland laptop boot stick (for the Acer A315-24PT).
#
# The image is what `dd` or Etcher writes to a USB stick: a protective MBR,
# a GPT and one FAT32 EFI System Partition holding BOOTX64.EFI at the
# removable-media path, the kernel, the initramfs (every staged /bin) and the
# boot command line at the \harland\ paths the loader reads. Nothing else
# is needed on the stick: BOOTX64.EFI reads the initramfs into boot memory,
# so the kernel needs no storage driver.
#
# LAPTOP_MODE picks what /bin/init starts:
#   shell  `-- mode=shell`: rzsh on the framebuffer console (the default).
#   prism  `-- mode=prism-session`: the v1 Prism desktop, /bin/prism_session
#          (splash, login, wallpaper, tiled terminals). The initramfs also
#          carries the session's art at /usr/share/indium (the splash decoded
#          by indium's prism_art.py, and the wallpaper), and the ESP the
#          loader's boot splash at \harland\splash-*.xrgb (splash_art.py),
#          as `make -C projects/indium prism-image` lays them out.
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

LAPTOP_MODE="${LAPTOP_MODE:-shell}"
case "$LAPTOP_MODE" in
    shell) BOOT_LINE="-- mode=shell" ;;
    prism) BOOT_LINE="-- mode=prism-session" ;;
    *) setup_error "LAPTOP_MODE must be shell or prism, not '$LAPTOP_MODE'" ;;
esac
INDIUM_DIR="$(dirname "$HARLAND_DIR")/indium"

OUT="${1:-$HARLAND_DIR/build/laptop.img}"
size_args=()
[ -n "${2:-}" ] && size_args=(--size-mib "$2")
TAR="$HARLAND_DIR/build/laptop-$LAPTOP_MODE-initramfs.tar"
CMDLINE="$HARLAND_DIR/build/laptop-$LAPTOP_MODE-cmdline"
ART="$HARLAND_DIR/build/laptop-art"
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

mkdir -p "$(dirname "$OUT")" "$(dirname "$TAR")"

# The Prism stick's art: the session's splash and wallpaper in the
# initramfs, the loader's splash sizes on the ESP.
art_files=()
esp_art=()
if [ "$LAPTOP_MODE" = prism ]; then
    rm -rf "$ART"
    mkdir -p "$ART/boot-splash"
    python3 "$INDIUM_DIR/tools/prism_art.py" xrgb "$INDIUM_DIR/assets/indium.png" "$ART/indium.xrgb" >/dev/null \
        || { echo "FAIL: decoding the session's splash failed" >&2; exit 1; }
    python3 "$INDIUM_DIR/tools/splash_art.py" "$INDIUM_DIR/assets/indium.png" "$ART/boot-splash" >/dev/null \
        || { echo "FAIL: scaling the loader's splash failed" >&2; exit 1; }
    art_files=(--file "$ART/indium.xrgb:/usr/share/indium/indium.xrgb"
               --file "$INDIUM_DIR/assets/indium-wallpaper.png:/usr/share/indium/indium-wallpaper.png")
    for f in "$ART"/boot-splash/splash-*.xrgb; do
        [ -f "$f" ] || { echo "FAIL: splash_art.py wrote no splash-*.xrgb" >&2; exit 1; }
        esp_art+=(--file "harland/$(basename "$f")=$f")
    done
fi

python3 "$HARLAND_DIR/tools/mkinitramfs.py" \
    --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    "${art_files[@]}" --output "$TAR" >/dev/null \
    || { echo "FAIL: building the initramfs failed" >&2; exit 1; }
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
    "${esp_art[@]}" \
    || { echo "FAIL: building the stick image failed" >&2; exit 1; }

bytes=$(stat -c %s "$OUT")
echo "laptop-img ($LAPTOP_MODE): $OUT ($bytes bytes, $(( bytes / (1024 * 1024) )) MiB)"
echo "  write it: sudo dd if=$OUT of=/dev/sdX bs=4M conv=fsync status=progress"
