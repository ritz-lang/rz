#!/bin/bash
# /var's background scrub on a real boot: a flipped byte in one copy of a
# block is repaired, one in every copy is reported by path, and a pool whose
# newest state is damaged is served read-only and says so.
#
# /var is a Goliath 2 pool on the second virtio-blk disk, 36 MiB: the size
# whose one chunk keeps two copies of everything, file data too. The host
# damages the disk between boots with `goliath2 locate`, which names each
# copy of a file's inode node and records by its byte on the disk; `goliath2
# check` then says whether the pool is clean. The image is the Indium shell
# image (`-- mode=shell`, rzsh on COM1), and tools/scrub_session.py plays
# each boot:
#
#   write      files are written to /var; the pool checks clean.
#   repair     copy 1 of a file's inode node and copy 1 of its first record
#              are flipped: reads use copy 0, so only the scrub meets them.
#              `scrub-pass=SCRUB_S` makes it run now. The files read as
#              written, /sys/storage counts two repairs, and the pool checks
#              clean after the shutdown.
#   damage     both copies of a record are flipped: the read is EIO, the log
#              and /sys/storage/damage name the file, the rest carries on,
#              and `goliath2 damage` on the host names it too.
#   readonly   both copies of a node of the newest state are flipped: the
#              boot mounts the state before it, read-only.
#
# Usage: tools/test_scrub_boot.sh
#        SKIP_BUILD=1    consume the existing out/<compiler>/<profile>/ image read-only
#        BOOT_TIMEOUT=N  seconds to wait for each prompt (default 300; TCG: x4)
#        ACCEL=kvm|tcg   the accelerator (default: KVM where it works; tools/accel.sh)
#        KEEP_WORK=DIR   write the serial transcripts (<boot>.log) and the
#                        storage disk into DIR
#        OVMF_CODE=F     OVMF firmware (default: search the usual paths)
#
# Exit: 0 = pass; 1 = a check failed or a build failed; 3 = a required tool
#       is missing: a SETUP ERROR, as test_tier1_boot.sh.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
STORAGE_SIZE=36M
# Long enough for the files to be read before the first step, and for the
# first pass's counts to be read before a second ends.
SCRUB_S=20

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
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/rzsh.elf" "$INITRAMFS_TEST/zil_stress.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done
# The host's reader of the pool, built with the OS by build_os.sh.
GOLIATH2="$PROJECTS_DIR/goliath/build/debug/goliath2"
[ -x "$GOLIATH2" ] || setup_error "goliath2 not built: $GOLIATH2 (indium/tools/build_os.sh builds it)"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
# Logs and the disk go straight into KEEP_WORK: a gate's timeout SIGKILLs
# the step, and no trap runs then.
LOGS="$WORK"
if [ -n "${KEEP_WORK:-}" ]; then
    mkdir -p "$KEEP_WORK"
    LOGS="$KEEP_WORK"
fi
DISK="$LOGS/storage.raw"
rm -f "$DISK"
qemu-img create -q -f raw "$DISK" "$STORAGE_SIZE" || { echo "FAIL: qemu-img create failed"; exit 1; }
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }

# esp WORDS: an ESP whose command line is WORDS, then the shell.
esp() {
    local dir="$WORK/esp"
    mkdir -p "$dir/EFI/BOOT" "$dir/harland"
    cp "$LOADER_EFI" "$dir/EFI/BOOT/BOOTX64.EFI"
    cp "$KERNEL_ELF" "$dir/harland/kernel.elf"
    printf '%s\n' "$1 -- mode=shell" > "$dir/harland/cmdline"
}

VARS_SRC=""
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then VARS_SRC="$p"; break; fi
done

# boot PHASE WORDS MOUNTED: one boot of the disk with kernel words WORDS, on
# which scrub_session.py plays PHASE. The boot's "Persistent storage" line
# must match MOUNTED.
boot() {
    local name="$1" log="$LOGS/$1.log" vars=() brc
    esp "$2"
    if [ -n "$VARS_SRC" ]; then
        cp "$VARS_SRC" "$WORK/vars-$name.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars-$name.fd")
    fi
    # A fresh overlay of the initramfs per boot; the storage disk is shared.
    qemu-img create -q -f qcow2 -F qcow2 -b "$WORK/initramfs.qcow2" "$WORK/initramfs-$name.qcow2"
    python3 "$SCRIPT_DIR/scrub_session.py" "$name" "$log" "$TIMEOUT" -- \
        qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m 2G \
        -display none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -drive "format=raw,file=fat:rw:$WORK/esp" \
        -device virtio-blk-pci,drive=initramfs \
        -drive "file=$WORK/initramfs-$name.qcow2,format=qcow2,if=none,id=initramfs" \
        -device virtio-blk-pci,drive=storage \
        -drive "file=$DISK,format=raw,if=none,id=storage" \
        | sed "s/^/  ($name) /"
    brc=${PIPESTATUS[0]}
    [ "$brc" -eq "$EXIT_SETUP" ] && setup_error "QEMU could not be started"
    if grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$log" 2>/dev/null; then
        echo "FAIL ($name): kernel exception or panic on the serial console"
        brc=1
    fi
    if grep -aqF "[fault]" "$log" 2>/dev/null; then
        echo "FAIL ($name): a process faulted: $(grep -aF "[fault]" "$log" | head -1 | tr -d '\r')"
        brc=1
    fi
    bash "$SCRIPT_DIR/kernel_complaints.sh" "$log" || brc=1
    local mounted
    mounted="$(tr -d '\r' < "$log" | grep -aoE '\[(OK|!!)\] Persistent storage.*' | tail -1)"
    if grep -qE "$3" <<<"$mounted"; then
        echo "PASS ($name): $mounted"
    else
        echo "FAIL ($name): the storage line is not /$3/: ${mounted:-none}"
        brc=1
    fi
    if [ "$brc" -ne 0 ]; then
        echo "----- ($name) serial tail -----"
        tail -c 2500 "$log" 2>/dev/null | tr -d '\r'
        echo
        echo "-----------------------"
        exit 1
    fi
}

# check NAME clean|damaged: goliath2 check of the storage disk says so.
check() {
    local out got=clean
    out="$("$GOLIATH2" check "$DISK" 2>&1)" || got=damaged
    if [ "$got" != "$2" ]; then
        echo "$out" | head -30 | sed "s/^/  ($1) /"
        echo "FAIL ($1): goliath2 check finds the storage disk $got, want $2"
        exit 1
    fi
    echo "PASS ($1): goliath2 check finds the storage disk $got"
}

# flip PATH BLOCK COPY: invert a byte of copy COPY of BLOCK (`inode`, or
# `record N`) of the file PATH, past any header the block starts with.
FLIP_AT=40
flip() {
    local at
    at="$("$GOLIATH2" locate "$DISK" "$1" | sed -n "s/^$2 copy $3 device 0 byte //p")"
    [ -n "$at" ] || { echo "FAIL: goliath2 locate names no copy $3 of the $2 of $1"; exit 1; }
    python3 - "$DISK" $((at + FLIP_AT)) <<'PY' || { echo "FAIL: could not flip a byte"; exit 1; }
import sys
with open(sys.argv[1], "r+b") as disk:
    disk.seek(int(sys.argv[2]))
    byte = disk.read(1)[0]
    disk.seek(-1, 1)
    disk.write(bytes([byte ^ 0xFF]))
PY
    echo "      flipped a byte of copy $3 of the $2 of $1, at $((at + FLIP_AT))"
}

started=$SECONDS
boot write "" '^\[OK\]'
check write clean

flip /var/kept inode 1
flip /var/kept "record 0" 1
check "before repair" damaged
boot repair "scrub-pass=$SCRUB_S" '^\[OK\]'
check repair clean

flip /var/lost "record 0" 0
flip /var/lost "record 0" 1
boot damage "" '^\[OK\]'
if ! grep -aqF "kfs: damaged: /var/lost at byte 0" "$LOGS/damage.log"; then
    echo "FAIL (damage): the kernel's log does not name /var/lost"
    exit 1
fi
echo "PASS (damage): the kernel's log names /var/lost"
if ! "$GOLIATH2" damage "$DISK" 2>&1 | grep -qE '/var/lost'; then
    echo "FAIL (damage): goliath2 damage does not name /var/lost"
    exit 1
fi
echo "PASS (damage): goliath2 damage names /var/lost"

# Every commit writes the node of the pool's first items, so the state
# before the newest has another copy of it.
flip /var/boots inode 0
flip /var/boots inode 1
boot readonly "" '^\[!!\] Persistent storage \(read-only'

echo "PASS: the scrub repairs /var, damage is named by path ($((SECONDS - started)) s)"
