#!/bin/bash
# Boot Harland under OVMF with NVMe disks only, no virtio-blk.
#
# Two QEMU NVMe controllers, in this PCI order:
#   harland-root  the initramfs (a TAR in a qcow2), block device 0;
#   harland-data  a 64 MiB raw disk whose sector N holds a known pattern,
#                 block device 1 (persistent storage, tools/pattern_disk.sh).
#
# drivers/nvme resets each controller, sets up its admin queue, identifies
# it and its namespaces, creates one I/O queue pair and registers each
# namespace behind the block interface virtio-blk uses (drivers/virtio/blk),
# after the virtio disks. When a namespace comes up it reads 512-byte
# sectors 1-200 in one call (100 KiB: more than one command moves, so it
# splits, each part through a PRP list) and logs
#   [nvme] <serial> nsid <N>: <sectors> sectors, LBA 1-200 fnv1a=<decimal>, <B>-byte LBAs
#
# NVME_LBA_SIZE=4096 gives both controllers 4 KiB logical
# blocks (QEMU logical_block_size=4096): the driver translates 512-byte
# sectors to native LBAs (the pool writes whole aligned 4 KiB blocks, so
# its writes need no read-modify-write). It must log "4096-byte LBAs", so
# this variant cannot pass on a QEMU that ignored the option. It also sets
# mdts=2 (16 KiB per command), so long transfers split at the controller's
# limit.
#
# It boots four times. The guard boot has no \harland\storage-format
# option and stops once persistent storage reports: harland-data holds data
# that is not a goliath image, so kfs must log
#   kfs: block device 1 holds data that is not a goliath image; not using it
# and write nothing; every sector must still hold the pattern. The main boot
# sets storage-format, so kfs formats harland-data. The damaged boot then
# gets that pool with one byte of each of its four labels flipped and the gap
# before them zeroed, as on a disk that was blank when it was formatted. kfs
# must log
#   kfs: block device 1 holds a goliath pool whose labels are all damaged; not using it
# and write nothing, storage-format or not.
#
# Passes only if:
#   - the guard boot logged that line and left harland-data unchanged;
#   - so did the damaged boot;
#   - harland-data reports 131072 sectors, the FNV-1a of LBAs 1-200 this
#     script wrote (read path: identify, LBA addressing, multi-page reads)
#     and NVME_LBA_SIZE as its LBA size;
#   - the initramfs loaded from harland-root and init's Tier-1 suite reports
#     ALL TESTS PASSED (the fs layer mounted from NVMe, unchanged);
#   - persistent storage came up on harland-data: after the boot it holds a
#     Goliath 2 pool that goliath2 checks clean and lists /var/boots in;
#   - the label gap (sectors 0-127, which a pool never writes) still holds
#     the pattern, and every 4 KiB block the pool wrote changed whole, so no
#     write landed at the wrong LBA or DMA'd past its buffer;
#   - the kernel took no exception;
#   - this ESP has no \harland\net-selftest boot option, so the kernel
#     skipped the pre-init network self-tests and never probed a NIC
#     (a broken driver on real hardware must not keep init from starting).
#
# The fault boot then formats a fresh copy of the pattern disk with
# \harland\fault-nvme set: the driver gives up on the first write just
# before its completion arrives, as on a command whose deadline passed. A
# late completion must never answer a later command. It passes only if:
#   - the driver logged giving up on that write, reset the I/O queue (which
#     dropped the late completion) and retried, and never logged a
#     completion for a command other than the one waiting;
#   - persistent storage still saved a pool that passes the checks above,
#     init's Tier-1 suite passed and the kernel took no exception;
#   - the read of the end of harland-data after the fault, under MSI-X
#     ("[msix] nvme harland-data nsid 1: LBA 130872-131071 fnv1a=H"),
#     returned what the disk holds there after the boot (the pattern: the
#     end label's ring stops short of its last 100 KiB).
#
# Usage: tools/test_nvme_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image read-only
#        BOOT_TIMEOUT=N seconds for each boot (default 120; TCG: x4)
#        ACCEL=kvm|tcg  the accelerator (default: KVM where it works, else
#                       TCG; tools/accel.sh)
#        KEEP_WORK=DIR  copy the serial logs (nvme.log, nvme-guard.log,
#                       nvme-damaged.log, nvme-fault.log) into DIR
#        OVMF_CODE=F    OVMF firmware to use (default: search the usual paths)
#        NVME_LBA_SIZE  512 (default) or 4096: the NVMe logical block size
#
# Exit: 0 = pass; 1 = the boot or a check failed; 3 = a required tool is
#       missing: a SETUP ERROR (rz's and ci_local.py's EXIT_SETUP), not a
#       regression.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
LBA_SIZE="${NVME_LBA_SIZE:-512}"
case "$LBA_SIZE" in
    512) NVME_OPTS=""; LOG_NAME=nvme.log; GUARD_LOG=nvme-guard.log; DAMAGED_LOG=nvme-damaged.log; FAULT_LOG=nvme-fault.log ;;
    4096) NVME_OPTS=",logical_block_size=4096,physical_block_size=4096,mdts=2"; LOG_NAME=nvme-4k.log; GUARD_LOG=nvme-4k-guard.log; DAMAGED_LOG=nvme-4k-damaged.log; FAULT_LOG=nvme-4k-fault.log ;;
    *) echo "FAIL: NVME_LBA_SIZE must be 512 or 4096, not '$LBA_SIZE'"; exit 1 ;;
esac

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }
. "$SCRIPT_DIR/pattern_disk.sh"
DATA_SECTORS=$PATTERN_SECTORS

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v qemu-img >/dev/null || setup_error "qemu-img not found (qemu-utils)"
command -v python3 >/dev/null || setup_error "python3 not found"
pattern_need_goliath2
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

# The OS image in out/<compiler>/<profile>/, built once per compiler per
# gate by indium/tools/build_os.sh and consumed read-only here.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build


for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
trap '[ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
mkdir -p "$WORK/bin" "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"

# The data disk. LBAs 1-200 are what the kernel hashes at probe.
want_fnv=$(pattern_disk_write "$WORK/data.img" 1) || { echo "FAIL: could not write the data disk"; exit 1; }
cp "$WORK/data.img" "$WORK/pattern.img"

vars=()
if [ -n "$OVMF_VARS" ]; then
    cp "$OVMF_VARS" "$WORK/vars.fd"
    vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
fi
# boot <serial log> <stop regex>: boot both disks until the log matches the
# regex, QEMU exits or TIMEOUT passes; timed_out=1 on the last.
boot() {
    : > "$1"
    timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m 2G \
        -display none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
        -drive "format=raw,file=fat:rw:$WORK/esp" \
        -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=root" \
        -device "nvme,serial=harland-root,drive=root$NVME_OPTS" \
        -drive "file=$WORK/data.img,format=raw,if=none,id=data" \
        -device "nvme,serial=harland-data,drive=data$NVME_OPTS" \
        -serial "file:$1" >/dev/null 2>&1 &
    local pid=$!
    timed_out=1
    for _ in $(seq 1 "$TIMEOUT"); do
        sleep 1
        grep -aqE "$2" "$1" && { sleep 1; timed_out=0; break; }
        kill -0 "$pid" 2>/dev/null || { timed_out=0; break; }
    done
    kill "$pid" 2>/dev/null
    wait "$pid" 2>/dev/null
}

rc=0
# The guard boot: no storage-format, so kfs must not touch harland-data.
want_sha=$(sha256sum < "$WORK/data.img")
GUARD="$WORK/$GUARD_LOG"
boot "$GUARD" "Persistent storage \(|KERNEL PANIC"
if grep -aqF "kfs: block device 1 holds data that is not a goliath image; not using it" "$GUARD"; then
    echo "PASS (guard): kfs refused harland-data without storage-format"
else
    grep -aE "kfs:|Persistent storage" "$GUARD" | head -5
    echo "FAIL (guard): kfs did not log that harland-data holds foreign data"
    rc=1
fi
if [ "$(sha256sum < "$WORK/data.img")" = "$want_sha" ]; then
    echo "PASS (guard): harland-data still holds the pattern"
else
    echo "FAIL (guard): the boot without storage-format wrote to harland-data"
    rc=1
fi

# check_storage <serial log>: persistent storage on harland-data
# ($WORK/data.img) after a boot that formatted it, and init's verdict.
check_storage() {
    local serial="$1"
    if grep -aq "\[OK\] Persistent storage" "$serial"; then
        echo "PASS: persistent storage came up on harland-data over NVMe writes"
    else
        grep -aE "kfs:|Persistent storage" "$serial" | head -5
        echo "FAIL: persistent storage did not come up on harland-data"
        rc=1
    fi
    pattern_pool_check "$WORK/data.img" || rc=1
    if grep -aq "ALL TESTS PASSED" "$serial"; then
        echo "PASS: init Tier-1 suite: ALL TESTS PASSED"
    else
        [ "$timed_out" = 1 ] && echo "FAIL: no verdict within ${TIMEOUT}s (BOOT_TIMEOUT)"
        echo "FAIL: init's Tier-1 suite did not report ALL TESTS PASSED"
        rc=1
    fi
}

# check_no_exception <serial log>...: the kernel took no exception.
check_no_exception() {
    if grep -aqE "EXCEPTION|KERNEL PANIC" "$@"; then
        sed -n '/EXCEPTION/,/CR2/p' "$@" | head -20
        echo "FAIL: kernel exception during boot"
        rc=1
    fi
}

# The main boot formats harland-data.
: > "$WORK/esp/harland/storage-format"
SERIAL="$WORK/$LOG_NAME"
boot "$SERIAL" "ALL TESTS PASSED|TESTS FAILED|KERNEL PANIC"

echo "----- nvme boot ($LBA_SIZE-byte LBAs): NVMe lines -----"
grep -aE "\[nvme\]|\[initramfs\] Loaded|Persistent storage" "$SERIAL" | head -20
echo "---------------------------------"

check_no_exception "$GUARD" "$SERIAL"
# This ESP has no \harland\net-selftest marker, so the kernel must skip the
# pre-init network self-tests and leave the NIC (and its driver probes:
# netdev_init tries virtio-net, then the ENA path that panicked on EC2
# Nitro) alone until init is up.
if grep -aqF "[net] Network self-tests skipped" "$SERIAL"; then
    echo "PASS: network self-tests skipped without the boot option"
else
    echo "FAIL: boot did not skip the network self-tests without the boot option"
    rc=1
fi
if grep -aqE "\[net\] Initializing network stack|\[ena\]|\[virtio-net\] Initializing" "$SERIAL"; then
    echo "FAIL: boot initialized the network without the boot option"
    rc=1
fi
want="[nvme] harland-data nsid 1: $DATA_SECTORS sectors, LBA 1-200 fnv1a=$want_fnv, $LBA_SIZE-byte LBAs"
got=$(grep -aoE "\[nvme\] harland-data nsid [0-9]+: [0-9]+ sectors, LBA 1-200 fnv1a=[0-9]+, [0-9]+-byte LBAs" "$SERIAL" | head -1)
if [ "$got" = "$want" ]; then
    echo "PASS: harland-data read back the pattern (fnv1a=$want_fnv, $LBA_SIZE-byte LBAs)"
else
    echo "FAIL: harland-data: want '$want', got '${got:-nothing}'"
    rc=1
fi
# The NVMe Flush command the pool orders its commits with:
# every namespace's announce issues one.
if grep -aqE "\[nvme\] harland-data nsid [0-9]+: .*-byte LBAs, flush ok" "$SERIAL"; then
    echo "PASS: harland-data completed an NVMe Flush"
else
    echo "FAIL: harland-data: no '[nvme] ... flush ok' (the Flush command failed or never ran)"
    rc=1
fi
if grep -aqE "\[initramfs\] Loaded [1-9]" "$SERIAL"; then
    echo "PASS: initramfs loaded from harland-root"
else
    echo "FAIL: the initramfs did not load from harland-root"
    rc=1
fi
check_storage "$SERIAL"

# The damaged boot: storage-format is still set, and must not matter.
pattern_damage_labels "$WORK/data.img" || { echo "FAIL: could not damage the pool's labels"; exit 1; }
want_sha=$(sha256sum < "$WORK/data.img")
DAMAGED="$WORK/$DAMAGED_LOG"
boot "$DAMAGED" "Persistent storage \(|KERNEL PANIC"
check_no_exception "$DAMAGED"
if grep -aqF "kfs: block device 1 holds a goliath pool whose labels are all damaged; not using it" "$DAMAGED"; then
    echo "PASS (damaged): kfs refused the pool whose labels are all damaged"
else
    grep -aE "kfs:|Persistent storage" "$DAMAGED" | head -5
    echo "FAIL (damaged): kfs did not log that harland-data holds a damaged pool"
    rc=1
fi
if [ "$(sha256sum < "$WORK/data.img")" = "$want_sha" ]; then
    echo "PASS (damaged): harland-data is unchanged"
else
    echo "FAIL (damaged): the boot wrote to a pool whose labels are all damaged"
    rc=1
fi

# The fault boot: a fresh pattern disk, formatted with fault-nvme set.
cp "$WORK/pattern.img" "$WORK/data.img"
: > "$WORK/esp/harland/fault-nvme"
FAULT="$WORK/$FAULT_LOG"
boot "$FAULT" "ALL TESTS PASSED|TESTS FAILED|KERNEL PANIC"

echo "----- nvme fault boot ($LBA_SIZE-byte LBAs): NVMe lines -----"
grep -aE "\[nvme\]|Persistent storage" "$FAULT" | head -20
echo "---------------------------------"

check_no_exception "$FAULT"
if grep -aqE "\[nvme\] fault-nvme: gave up on cid [0-9]+" "$FAULT"; then
    echo "PASS (fault): the driver gave up on a write as timed out"
else
    echo "FAIL (fault): no '[nvme] fault-nvme: gave up on cid N' (the fault never fired)"
    rc=1
fi
gave_up=$(grep -aoE "\[nvme\] fault-nvme: gave up on cid [0-9]+" "$FAULT" | head -1 | sed -nE 's/.* ([0-9]+)$/\1/p')
if grep -aqE "\[nvme\] harland-data queue [0-9]+: dropped the completion of cid ${gave_up:-x}, no longer outstanding" "$FAULT"; then
    echo "PASS (fault): the late completion of cid $gave_up was dropped"
else
    echo "FAIL (fault): no '[nvme] harland-data queue Q: dropped the completion of cid ${gave_up:-N}, no longer outstanding'"
    rc=1
fi
if grep -aqE "\[nvme\] harland-data I/O queue [0-9]+: reset after a timeout, retrying" "$FAULT"; then
    echo "PASS (fault): the driver reset the I/O queue and retried the write"
else
    echo "FAIL (fault): no '[nvme] harland-data I/O queue Q: reset after a timeout, retrying'"
    rc=1
fi
if grep -aqE "\[nvme\] completion for cid [0-9]+, expected" "$FAULT"; then
    grep -aE "\[nvme\] completion for cid" "$FAULT" | head -3
    echo "FAIL (fault): a late completion answered a later command"
    rc=1
fi
# The disk's end as it is after the boot: the read must have returned it.
want_tail_fnv=$(pattern_tail_fnv "$WORK/data.img") || want_tail_fnv="unreadable"
want_tail="[msix] nvme harland-data nsid 1: LBA $((DATA_SECTORS - 200))-$((DATA_SECTORS - 1)) fnv1a=$want_tail_fnv"
got=$(grep -aoE "\[msix\] nvme harland-data nsid 1: LBA [0-9]+-[0-9]+ fnv1a=[0-9]+" "$FAULT" | head -1)
if [ "$got" = "$want_tail" ]; then
    echo "PASS (fault): a read after the fault returned what the disk holds (fnv1a=$want_tail_fnv)"
else
    echo "FAIL (fault): want '$want_tail', got '${got:-nothing}'"
    rc=1
fi
check_storage "$FAULT"
exit $rc
