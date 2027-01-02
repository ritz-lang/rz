# shellcheck shell=bash
# esp_disk.sh: a boot volume directory as the FAT32 disk QEMU boots.
#
# Sourced by the boot scripts whose ESP holds harland/initramfs.tar, or that
# boot one ESP many times. OVMF reads a few hundred MB from this image on
# virtio-blk in a second or two; from QEMU's `fat:` directory, or over IDE, it
# takes up to a minute. And a `fat:rw:` directory keeps the loader's
# \harland-boot.log from boot to boot: some 17 boots in, the loader deletes
# and recreates the full log, and QEMU aborts (block/vvfat.c, commit_one_file).

ESP_IMAGE_PY="$(cd "$(dirname "${BASH_SOURCE[0]}")/../inventory" && pwd)/esp_image.py"

# esp_disk DIR [DEVICE]: build DIR.img, a GPT disk whose one partition is an
# ESP holding DIR's files (links followed), and set ESP_DISK to the QEMU words
# that boot it as DEVICE (default virtio-blk-pci). The guest's writes are
# discarded; call it again after changing DIR. Prints a FAIL line and returns
# 1 when the image can't be built.
#
# The kernel numbers disks in the order their devices are given, and keeps its
# storage on the second: put ESP_DISK before any other disk.
esp_disk() {
    python3 "$ESP_IMAGE_PY" build "$1.img" --no-readme --label HARLAND --dir "$1" >/dev/null \
        || { echo "FAIL: building the boot disk $1.img failed" >&2; return 1; }
    # shellcheck disable=SC2034 # the caller's
    ESP_DISK=(
        -drive "file=$1.img,format=raw,if=none,id=esp,snapshot=on"
        -device "${2:-virtio-blk-pci},drive=esp,bootindex=0"
    )
}
