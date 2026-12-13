#!/bin/bash
# Build the Harland laptop boot stick (for the Acer A315-24PT first boot).
#
# The image is what `dd` or Etcher writes to a USB stick: a protective MBR,
# a GPT and one FAT32 EFI System Partition holding BOOTX64.EFI at the
# removable-media path, the kernel, the initramfs (rzsh, ls, rz) and the
# boot command line at the \harland\ paths the loader reads. The command
# line, `-- mode=shell`, has /bin/init start rzsh on the console. Nothing
# else is needed on the stick: BOOTX64.EFI reads the initramfs into boot
# memory, so the kernel needs no storage driver.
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
#
# Exit: 0 built (prints the path and size); 1 a build failed;
#       3 a toolchain binary is missing: a SETUP ERROR.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v python3 >/dev/null || setup_error "python3 not found"

OUT="${1:-$HARLAND_DIR/build/laptop.img}"
size_args=()
[ -n "${2:-}" ] && size_args=(--size-mib "$2")
TAR="$HARLAND_DIR/build/laptop-initramfs.tar"
CMDLINE="$HARLAND_DIR/build/laptop-cmdline"

# out/<compiler>/<profile>/: the kernel, the loader and the staged /bin ELFs.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

for f in "$LOADER_EFI" "$KERNEL_ELF" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/rzsh.elf" "$INITRAMFS_BIN/ls.elf" "$INITRAMFS_BIN/rz.elf"; do
    [ -f "$f" ] || setup_error "not built: $f"
done

mkdir -p "$(dirname "$OUT")" "$(dirname "$TAR")"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" \
    --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$TAR" >/dev/null \
    || { echo "FAIL: building the initramfs failed" >&2; exit 1; }
printf '%s\n' "-- mode=shell" > "$CMDLINE"

python3 "$HARLAND_DIR/inventory/esp_image.py" build "$OUT" "${size_args[@]}" \
    --label RITZBOOT --no-readme \
    --efi "$LOADER_EFI" \
    --file "harland/kernel.elf=$KERNEL_ELF" \
    --file "harland/initramfs.tar=$TAR" \
    --file "harland/cmdline=$CMDLINE" \
    || { echo "FAIL: building the stick image failed" >&2; exit 1; }

bytes=$(stat -c %s "$OUT")
echo "laptop-img: $OUT ($bytes bytes, $(( bytes / (1024 * 1024) )) MiB)"
echo "  write it: sudo dd if=$OUT of=/dev/sdX bs=4M conv=fsync status=progress"
