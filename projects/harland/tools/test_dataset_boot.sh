#!/bin/bash
# A system update over the root pool's datasets (docs/ROOT_POOL.md, "System
# datasets"), six boots of one root disk and one storage disk.
#
# The Indium image's tree is packed into the dataset `base` of the root pool,
# with two services (svc/test/fixtures/services_dataset): dataset_check
# (tier1/src/dataset_check.ritz), whose manifest grants DATASET, counts the
# boots in /var and plays its part of each, and starts the other, booted_tool.
#
# 1. From `base`. It is refused every call that must be, stages a clone,
#    puts another /bin/true in it and confirms it: the new one runs at once,
#    and svcd still starts the old one for the service whose program it is.
# 2. From the clone, on trial. The new /bin/true runs; svcd reports the
#    boot once its services stayed up.
# 3. From the clone for good. It rolls back, and leaves a clone unconfirmed.
# 4. From `base`, both clones removed. It updates, rolls that back at once,
#    and updates again.
# 5. From the clone on trial, as `run=`: no svcd, so nothing reports it.
# 6. From `base` again by itself, the reason on the console.
#
# Usage: tools/test_dataset_boot.sh
#        SKIP_BUILD=1    consume the existing out/<compiler>/<profile>/ image read-only
#        GUEST_MEM=M     the guest's RAM (default 2G)
#        BOOT_TIMEOUT=N  seconds per boot (default 300; TCG: x4)
#        ACCEL=kvm|tcg   the accelerator (default: KVM where it works; tools/accel.sh)
#        KEEP_WORK=DIR   keep the serial logs there
#        OVMF_CODE=F     OVMF firmware (default: search the usual paths)
#
# Exit: 0 = pass; 1 = a check failed or a build failed; 3 = a required tool
#       is missing: a SETUP ERROR, as test_tier1_boot.sh.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
WORKSPACE_DIR="$(dirname "$PROJECTS_DIR")"

GUEST_MEM="${GUEST_MEM:-2G}"
PROGRAM=/test/dataset_check
GOLIATH2="$PROJECTS_DIR/goliath/build/debug/goliath2"
# Room for the tree and the pool's own metadata; the image is sparse.
ROOT_SIZE=4G
STORAGE_SIZE=1G

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v qemu-img >/dev/null || setup_error "qemu-img not found (qemu-utils)"
command -v python3 >/dev/null || setup_error "python3 not found"
command -v sha256sum >/dev/null || setup_error "sha256sum not found"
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
if [ "${SKIP_BUILD:-0}" != 1 ]; then
    (cd "$WORKSPACE_DIR" && ./rz build goliath >/dev/null) || { echo "FAIL: ./rz build goliath failed"; exit 1; }
fi

for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" "$INITRAMFS_BIN/svcd.elf" "$INITRAMFS_BIN/rzsh.elf" \
         "$INITRAMFS_TEST/dataset_check.elf" "$GOLIATH2"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)" || setup_error "mktemp -d failed"
QEMU_PID=""
cleanup() {
    [ -n "$QEMU_PID" ] && kill "$QEMU_PID" 2>/dev/null
    [ -n "${KEEP_WORK:-}" ] && { mkdir -p "$KEEP_WORK"; cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; }
    rm -rf "$WORK"
}
trap cleanup EXIT

python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --services "$HARLAND_DIR/svc/test/fixtures/services_dataset" \
    --output "$WORK/system.tar" >/dev/null || { echo "FAIL: mkinitramfs (the system tree) failed"; exit 1; }
POOL_ID="$(sha256sum "$WORK/system.tar" | cut -c1-32)"
"$GOLIATH2" pack "$WORK/root.goliath" --size "$ROOT_SIZE" --pool-id "$POOL_ID" --dataset base \
    "$WORK/system.tar" >/dev/null || { echo "FAIL: goliath2 pack failed"; exit 1; }
qemu-img create -q -f raw "$WORK/storage.raw" "$STORAGE_SIZE" || { echo "FAIL: qemu-img create failed"; exit 1; }
# The initramfs: the rescue shell only, which no boot here comes to.
python3 - "$INITRAMFS_BIN/rzsh.elf" "$WORK/rescue.tar" <<'EOF' || { echo "FAIL: the rescue initramfs failed"; exit 1; }
import sys, tarfile
shell, out = sys.argv[1], sys.argv[2]
with tarfile.open(out, "w", format=tarfile.USTAR_FORMAT) as tar:
    for d in ("./boot", "./boot/bin", "./boot/etc"):
        info = tarfile.TarInfo(d)
        info.type = tarfile.DIRTYPE
        info.mode = 0o755
        tar.addfile(info)
    tar.add(shell, arcname="./boot/bin/sh")
EOF
qemu-img convert -q -f raw -O qcow2 "$WORK/rescue.tar" "$WORK/rescue.qcow2" \
    || { echo "FAIL: qemu-img convert failed"; exit 1; }

ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
VARS=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        VARS=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

rc=0
fail() { echo "FAIL: boot $BOOT: $*"; rc=1; }

# has TEXT: the boot's console says TEXT.
has() { grep -aqF -- "$1" "$LOG"; }

# boot N ARGS UNTIL...: boot N with init's ARGS, stopped once its console has
# said every UNTIL, or dataset_check failed. mode=services never powers off.
boot() {
    local n="$1" args="$2" waited=0 text said
    shift 2
    BOOT="$n"
    LOG="$WORK/dataset_boot$n.log"
    : >"$LOG"
    printf '%s\n' "root=$POOL_ID -- $args" > "$ESP/harland/cmdline"
    echo "--- boot $n: $args (timeout ${TIMEOUT}s)"
    qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m "$GUEST_MEM" \
        -display none -vga none -no-reboot -monitor none -serial "file:$LOG" \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
        -drive "format=raw,file=fat:rw:$ESP" \
        -device virtio-blk-pci,drive=initramfs \
        -drive "file=$WORK/rescue.qcow2,format=qcow2,if=none,id=initramfs" \
        -device virtio-blk-pci,drive=root \
        -drive "file=$WORK/root.goliath,format=raw,if=none,id=root" \
        -device virtio-blk-pci,drive=storage \
        -drive "file=$WORK/storage.raw,format=raw,if=none,id=storage" >"$WORK/qemu$n.log" 2>&1 &
    QEMU_PID=$!
    while kill -0 "$QEMU_PID" 2>/dev/null; do
        said=1
        for text in "$@"; do has "$text" || said=0; done
        [ "$said" = 1 ] && break
        grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!|dataset: .* FAIL" "$LOG" && break
        [ "$waited" -ge "$TIMEOUT" ] && break
        sleep 1
        waited=$((waited + 1))
    done
    sleep 1
    kill "$QEMU_PID" 2>/dev/null
    wait "$QEMU_PID" 2>/dev/null
    QEMU_PID=""

    grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG" && fail "kernel exception or panic"
    has "[fault]" && fail "a process faulted"
    bash "$SCRIPT_DIR/kernel_complaints.sh" "$LOG" || rc=1
    has "[OK] Root pool (block device 1, read-only)" || fail "the root pool did not mount"
    for text in "$@"; do has "$text" || fail "no \"$text\""; done
    grep -a "^dataset: .*FAIL" "$LOG" | tr -d '\r'
    if [ "$rc" -ne 0 ]; then
        echo "----- serial tail (boot $n) -----"
        tail -c 3000 "$LOG" | tr -d '\r'
        exit 1
    fi
    grep -aE "^\[root\]" "$LOG" | tr -d '\r'
    echo "PASS: boot $n"
}

# The kernel logs a report only when it ends a trial (boot 2): a report
# from a boot that is no trial changes nothing and prints nothing.
UP="reported that the system came up"

boot 1 "mode=services" "dataset: boot 1 PASS"
grep -aqF "[root] system dataset base" "$LOG" || fail "the system did not run from base"
[ "$(grep -ac "dataset: outsider PASS" "$LOG")" -ge 3 ] || fail "the outsider was not checked each time"

boot 2 "mode=services" "dataset: boot 2 PASS" "$UP" \
    "[root] system dataset next, on trial: the next boot falls back unless this one reports success"

boot 3 "mode=services" "dataset: boot 3 PASS" "[root] system dataset next"
has "on trial" && fail "the reported boot is still on trial"
has "$UP" && fail "a boot that is no trial logged a report"

boot 4 "mode=services" "dataset: boot 4 PASS" "[root] system dataset base" \
    "[root] removed 2 clone(s) no boot runs from"

boot 5 "run=$PROGRAM" "dataset: boot 5 PASS" "[root] system dataset next, on trial"

boot 6 "mode=services" "dataset: boot 6 PASS" \
    "[root] system dataset base, the fallback: next never reported a successful boot"

[ "$rc" -eq 0 ] || exit 1
echo "PASS: a confirmed update runs at once and boots, a rollback goes back, and an unreported boot falls back by itself ($ACCEL)"
exit 0
