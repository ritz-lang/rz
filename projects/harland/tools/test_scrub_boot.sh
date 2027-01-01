#!/bin/bash
# /var's background scrub on a real boot: a flipped byte in one copy of a
# block is repaired, one in every copy is reported by path, a tree node bad in
# every copy is rewritten from memory or its files named, and a pool whose
# newest state is damaged is served read-only and says so.
#
# /var is a Goliath 2 pool on the second virtio-blk disk, 36 MiB: the size
# whose one chunk keeps two copies of everything, file data too. The host
# damages the disk where `goliath2 locate` names each copy of a file's inode
# node and records by its byte: between boots, or for a node bad in every
# copy, which a mount would refuse, while the guest runs. `goliath2 check`
# then says whether the pool is clean. The image is the Indium shell
# image (`-- mode=shell`, rzsh on COM1), and tools/scrub_session.py plays
# each boot:
#
#   write      files are written to /var; the pool checks clean.
#   repair     copy 1 of a file's inode node and copy 1 of its first record
#              are flipped: reads use copy 0, so only the scrub meets them.
#              `scrub-pass=SCRUB_S` makes it run now. The files read as
#              written, /sys/storage counts two repairs, and the pool checks
#              clean after the shutdown.
#   memory     both copies of the inode node of a file that was read are
#              flipped under the running guest: the scrub mends both, the
#              first of them from memory, and the pool checks clean after the
#              shutdown.
#   damage     both copies of a record are flipped: the read is EIO, the log
#              and /sys/storage/damage name the file, the rest carries on,
#              and `goliath2 damage` on the host names it too.
#   readonly   both copies of a node of the newest state are flipped: the
#              boot mounts the state before it, read-only.
#
# Two more boots, of a disk of their own, need a node that is not in memory.
# The mount reads every node, so the tree is made larger than the 256 nodes a
# guest of UNLOADED_MEM keeps, and the kernel sheds the first of them:
#
#   fill       2000 small files are written.
#   unloaded   both copies of the inode node of a file nothing read are
#              flipped under the running guest: the scrub counts them lost,
#              the log and /sys/storage/damage name the file, and a file of
#              another node reads.
#
# Usage: tools/test_scrub_boot.sh
#        SKIP_BUILD=1    consume the existing out/<compiler>/<profile>/ image read-only
#        BOOT_TIMEOUT=N  seconds to wait for each prompt (default 300; TCG: x4)
#        ACCEL=kvm|tcg   the accelerator (default: KVM where it works; tools/accel.sh)
#        KEEP_WORK=DIR   write the serial transcripts (<boot>.log) and the
#                        36 MiB storage disk into DIR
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
# Large enough for 256 MiB chunks, so the one that keeps two copies of each
# node has room for all of them. The file is sparse.
UNLOADED_SIZE=1100M
UNLOADED_MEM=256M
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

# new_disk FILE SIZE: a blank storage disk, the one the functions below use.
new_disk() {
    DISK="$1"
    rm -f "$DISK"
    qemu-img create -q -f raw "$DISK" "$2" || { echo "FAIL: qemu-img create failed"; exit 1; }
}

# No svcstore: the services' logs stay in RAM. Writing them to /var rewrites the
# node a byte was flipped in, and the scrub then has nothing to repair there.
cp -r "$INITRAMFS_BIN" "$WORK/bin" && rm "$WORK/bin/svcstore.elf" \
    || { echo "FAIL: could not stage the image's programs"; exit 1; }
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$WORK/bin" --test-dir "$INITRAMFS_TEST" \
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

# boot PHASE WORDS MOUNTED [BYTE...]: one boot of the disk with kernel words
# WORDS and MEM (default 2G) of memory, on which scrub_session.py plays PHASE,
# flipping each BYTE of the disk while the guest runs. The boot's "Persistent
# storage" line must match MOUNTED.
boot() {
    local name="$1" log="$LOGS/$1.log" vars=() live=() brc
    [ $# -gt 3 ] && live=("$DISK" "${@:4}")
    esp "$2"
    if [ -n "$VARS_SRC" ]; then
        cp "$VARS_SRC" "$WORK/vars-$name.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars-$name.fd")
    fi
    # A fresh overlay of the initramfs per boot; the storage disk is shared.
    qemu-img create -q -f qcow2 -F qcow2 -b "$WORK/initramfs.qcow2" "$WORK/initramfs-$name.qcow2"
    python3 "$SCRIPT_DIR/scrub_session.py" "$name" "$log" "$TIMEOUT" "${live[@]}" -- \
        qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m "${MEM:-2G}" \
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

# place PATH BLOCK COPY: sets AT to a byte of copy COPY of BLOCK (`inode`, or
# `record N`) of the file PATH, past any header the block starts with.
FLIP_AT=40
place() {
    AT="$("$GOLIATH2" locate "$DISK" "$1" | sed -n "s/^$2 copy $3 device 0 byte //p")"
    [ -n "$AT" ] || { echo "FAIL: goliath2 locate names no copy $3 of the $2 of $1"; exit 1; }
    AT=$((AT + FLIP_AT))
}

# flip PATH BLOCK COPY: invert that byte.
flip() {
    place "$@"
    python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import scrub_session
scrub_session.flip_bytes(sys.argv[2], [int(sys.argv[3])])' "$SCRIPT_DIR" "$DISK" "$AT" \
        || { echo "FAIL: could not flip a byte"; exit 1; }
    echo "      flipped a byte of copy $3 of the $2 of $1, at $AT"
}

# boot_flipping PHASE PATH: boot PHASE, which flips a byte of both copies of
# the inode node of PATH.
boot_flipping() {
    local first
    place "$2" inode 0
    first=$AT
    place "$2" inode 1
    boot "$1" "scrub-pass=$SCRUB_S" '^\[OK\]' "$first" "$AT"
}

# logged PHASE TEXT: the kernel's log of PHASE's boot has TEXT.
logged() {
    if ! grep -aqF "$2" "$LOGS/$1.log"; then
        echo "FAIL ($1): the kernel's log does not say: $2"
        exit 1
    fi
    echo "PASS ($1): the kernel's log says: $2"
}

started=$SECONDS
new_disk "$LOGS/storage.raw" "$STORAGE_SIZE"
boot write "" '^\[OK\]'
check write clean

flip /var/kept inode 1
flip /var/kept "record 0" 1
check "before repair" damaged
boot repair "scrub-pass=$SCRUB_S" '^\[OK\]'
check repair clean

boot_flipping memory /var/kept
check memory clean

flip /var/lost "record 0" 0
flip /var/lost "record 0" 1
boot damage "" '^\[OK\]'
logged damage "kfs: damaged: /var/lost at byte 0"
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

new_disk "$WORK/unloaded.raw" "$UNLOADED_SIZE"
boot fill "" '^\[OK\]'
MEM="$UNLOADED_MEM" boot_flipping unloaded /var/zil/f20
logged unloaded "kfs: damaged: /var/zil/f20: no copy of a block it needs is good"

echo "PASS: the scrub repairs /var, from memory too, and damage is named by path ($((SECONDS - started)) s)"
