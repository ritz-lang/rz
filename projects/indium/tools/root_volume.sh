# shellcheck shell=bash
# root_volume.sh: a boot volume whose system tree is a root pool, as the
# Makefile makes for `make shell` and `make prism`
# (projects/harland/docs/ROOT_POOL.md). Sourced after harland's
# tools/os_out.sh, which names the kernel, the loader and the staged ELFs.
#
# A volume is a directory DIR, the ESP's files, and beside it DIR.goliath,
# the root pool its command line names. DIR.img is the ESP as the disk
# image print-shell-qemu's and print-fde-qemu's machines boot; they attach
# DIR.goliath too. A script with a machine of its own attaches the pool with
# ROOT_DRIVE.
#
# Each function prints a FAIL line and returns 1 when it can't.

ROOT_POOL_PY="$PROJECTS_DIR/indium/tools/root_pool.py"
# The host tool that packs a pool, built with the OS by build_os.sh.
ROOT_GOLIATH2="$PROJECTS_DIR/goliath/build/debug/goliath2"

# root_volume DIR WORDS TREE.tar [DATASET]: DIR and DIR.goliath, whose tree is
# TREE.tar's, booted with the command line WORDS. In a DATASET of the pool the
# system can be updated.
root_volume() {
    [ -x "$ROOT_GOLIATH2" ] || { echo "FAIL: not built: $ROOT_GOLIATH2 (indium/tools/build_os.sh builds it)" >&2; return 1; }
    mkdir -p "$1/EFI/BOOT" "$1/harland" \
        && cp "$LOADER_EFI" "$1/EFI/BOOT/BOOTX64.EFI" \
        && cp "$KERNEL_ELF" "$1/harland/kernel.elf" \
        && python3 "$ROOT_POOL_PY" pack --goliath2 "$ROOT_GOLIATH2" ${4:+--dataset "$4"} "$3" "$1.goliath" >/dev/null \
        && python3 "$ROOT_POOL_PY" rescue --shell "$INITRAMFS_BIN/rzsh.elf" "$1/harland/initramfs.tar" >/dev/null \
        && root_volume_cmdline "$1" "$2" \
        || { echo "FAIL: building the boot volume $1 failed" >&2; return 1; }
}

# root_volume_cmdline DIR WORDS: DIR boots with WORDS from now on.
root_volume_cmdline() {
    local line
    line="$(python3 "$ROOT_POOL_PY" cmdline "$1.goliath" "$2")" || return 1
    printf '%s\n' "$line" > "$1/harland/cmdline"
}

# root_volume_image DIR: DIR.img, DIR as a FAT32 disk image.
root_volume_image() {
    python3 "$PROJECTS_DIR/harland/inventory/esp_image.py" build "$1.img" --no-readme --label HARLAND --dir "$1" >/dev/null \
        || { echo "FAIL: building the boot volume $1.img failed" >&2; return 1; }
}

# root_volume_drive DIR: ROOT_DRIVE, the QEMU words that attach DIR.goliath.
# The kernel finds the pool by its id, so where among the disks they go does
# not matter.
root_volume_drive() {
    # shellcheck disable=SC2034 # the caller's
    ROOT_DRIVE=(
        -drive "file=$1.goliath,format=raw,if=none,id=root,readonly=on"
        -device "virtio-blk-pci,drive=root"
    )
}

# root_volume_booted LOG: the guest whose serial log is LOG ran its system
# from its root pool.
root_volume_booted() {
    grep -aqF "[OK] Root pool (" "$1" && return 0
    echo "FAIL: the guest did not mount its root pool: $(grep -aF "Root pool" "$1" | tr -d '\r' | tail -n 1)" >&2
    return 1
}
