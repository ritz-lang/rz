#!/bin/bash
# The system tree off a root pool (docs/ROOT_POOL.md), three boots.
#
# The Indium image's tree (/bin, /lib, /share, /src, /test, /etc) is packed
# with `goliath2 pack` into a pool whose id is the first 32 hex digits of the
# tree's sha256. The initramfs holds only the rescue set, /boot/bin/sh (rzsh),
# so every program the boot runs comes off the root pool's disk.
#
# 1. The root boot. Disks: the initramfs (virtio 0), the root pool (virtio 1)
#    and a blank storage disk (virtio 2, counted as storage device 1 over the
#    non-root disks). The cmdline `root=ID -- run=/test/root_pool_check`:
#    init, loaded from the pool, runs root_pool_check
#    (tier1/src/root_pool_check.ritz), which reads every /bin program whole,
#    checks /bin, /share, /src and /etc refuse writes with EROFS and /etc was
#    seeded.
# 2. The spawn race. The same machine, `run=/test/spawn_race_test`
#    (tier1/src/spawn_race_test.ritz): processes spawn copies of a program off
#    /var at once, and each child must get its own arguments and environment.
#    It runs here because the storage disk is large and not throttled: spawns
#    overlap in its reads often enough to catch a mix-up on every boot.
# 3. The rescue boot. The first boot's cmdline with the root disk left out: the
#    kernel says `[!!] Root pool` and loads /boot/bin/sh as PID 1. The boot
#    is stopped once that shell is loaded.
#
# Usage: tools/test_root_pool_boot.sh
#        SKIP_BUILD=1    consume the existing out/<compiler>/<profile>/ image read-only
#        GUEST_MEM=M     the guest's RAM (default 2G)
#        BOOT_TIMEOUT=N  seconds per boot (default 600; TCG: x4)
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
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-600}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
if [ "${SKIP_BUILD:-0}" != 1 ]; then
    (cd "$WORKSPACE_DIR" && ./rz build goliath >/dev/null) || { echo "FAIL: ./rz build goliath failed"; exit 1; }
fi

for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" "$INITRAMFS_BIN/rzsh.elf" \
         "$INITRAMFS_TEST/root_pool_check.elf" "$INITRAMFS_TEST/spawn_race_test.elf" "$GOLIATH2"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)" || setup_error "mktemp -d failed"
trap '[ -n "${KEEP_WORK:-}" ] && mkdir -p "$KEEP_WORK" && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT

# The system tree, packed into the root pool.
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/system.tar" >/dev/null || { echo "FAIL: mkinitramfs (the system tree) failed"; exit 1; }
POOL_ID="$(sha256sum "$WORK/system.tar" | cut -c1-32)"
"$GOLIATH2" pack "$WORK/root.goliath" --size "$ROOT_SIZE" --pool-id "$POOL_ID" "$WORK/system.tar" >/dev/null \
    || { echo "FAIL: goliath2 pack failed"; exit 1; }

# The initramfs: the rescue set only.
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

# boot LOG DISK_ARGS...: one QEMU boot of at most TIMEOUT seconds, the
# serial console in LOG.
boot() {
    local log="$1"
    shift
    timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m "$GUEST_MEM" \
        -display none -vga none -no-reboot -monitor none -serial "file:$log" \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
        -drive "format=raw,file=fat:rw:$ESP" \
        -device virtio-blk-pci,drive=initramfs \
        -drive "file=$WORK/rescue.qcow2,format=qcow2,if=none,id=initramfs" \
        "$@"
}

# kernel_clean LOG: no panic, exception, fault or kernel complaint.
kernel_clean() {
    local log="$1" ok=0
    if grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$log"; then
        echo "FAIL: kernel exception or panic on the serial console"
        ok=1
    fi
    if grep -aqF "[fault]" "$log"; then
        echo "FAIL: a process faulted: $(grep -aF "[fault]" "$log" | head -1 | tr -d '\r')"
        ok=1
    fi
    bash "$SCRIPT_DIR/kernel_complaints.sh" "$log" || ok=1
    return "$ok"
}

# serial_tail LOG: the end of a failed boot's console.
serial_tail() {
    echo "----- serial tail ($(basename "$1")) -----"
    tail -c 3000 "$1" | tr -d '\r'
    echo
    echo "-----------------------"
}

rc=0

# root_run NAME PROGRAM VERDICT: boot off the root pool, with a blank storage
# disk, and run PROGRAM, which prints a line starting "VERDICT PASS".
root_run() {
    local log="$WORK/$1.log" program="$2" verdict="$3" ok=0 qrc mounted storage said exit_line
    printf '%s\n' "root=$POOL_ID -- run=$program" > "$ESP/harland/cmdline"
    rm -f "$WORK/storage.raw"
    qemu-img create -q -f raw "$WORK/storage.raw" "$STORAGE_SIZE" || { echo "FAIL: qemu-img create failed"; return 1; }
    boot "$log" \
        -device virtio-blk-pci,drive=root \
        -drive "file=$WORK/root.goliath,format=raw,if=none,id=root,readonly=on" \
        -device virtio-blk-pci,drive=storage \
        -drive "file=$WORK/storage.raw,format=raw,if=none,id=storage"
    qrc=$?
    if [ "$qrc" -eq 124 ]; then
        echo "FAIL: the boot did not power off within ${TIMEOUT}s"
        ok=1
    elif [ "$qrc" -ne 0 ]; then
        echo "FAIL: QEMU exited $qrc"
        ok=1
    fi
    kernel_clean "$log" || ok=1
    mounted="$(grep -aoE '\[(OK|!!)\] Root pool[^[:cntrl:]]*' "$log" | tail -1)"
    case "$mounted" in
        "[OK] Root pool (block device 1, read-only)") echo "PASS: $mounted" ;;
        *) echo "FAIL: the root pool did not mount on block device 1: ${mounted:-no Root pool line}"; ok=1 ;;
    esac
    storage="$(grep -aoE '\[(OK|!!)\] Persistent storage[^[:cntrl:]]*' "$log" | tail -1)"
    case "$storage" in
        "[OK]"*) echo "PASS: storage beside the root pool: $storage" ;;
        *) echo "FAIL: storage did not mount: ${storage:-no Persistent storage line}"; ok=1 ;;
    esac
    said="$(tr -d '\r' < "$log" | grep -aF -e "$verdict PASS" -e "$verdict FAIL" | tail -1)"
    case "$said" in
        *"$verdict PASS"*) echo "PASS: $said" ;;
        *) echo "FAIL: ${said:-no \"$verdict\" verdict on the serial console}"; ok=1 ;;
    esac
    exit_line="$(grep -aoE "\[init\] run $program exited -?[0-9]+" "$log" | head -1)"
    if [ "${exit_line##* }" != 0 ]; then
        echo "FAIL: ${exit_line:-no \"[init] run $program exited N\" line}"
        ok=1
    fi
    [ "$ok" -eq 0 ] || serial_tail "$log"
    return "$ok"
}

# 1. The root boot.
echo "--- boot 1: root=$POOL_ID, the tree on the root pool (timeout ${TIMEOUT}s)"
root_run root_pool /test/root_pool_check "root_pool:" || rc=1

# 2. The spawn race.
echo "--- boot 2: spawns that overlap in a pool read (timeout ${TIMEOUT}s)"
root_run spawn_race /test/spawn_race_test "[spawn_race_test]" || rc=1

# 3. The rescue boot: no root disk. The shell waits on the console, so the
#    boot is stopped once it is loaded.
LOG="$WORK/rescue.log"
printf '%s\n' "root=$POOL_ID -- run=/test/root_pool_check" > "$ESP/harland/cmdline"
echo "--- boot 3: root=$POOL_ID with no disk holding it (timeout ${TIMEOUT}s)"
: > "$LOG"
boot "$LOG" &
qpid=$!
waited=0
while [ "$waited" -lt "$TIMEOUT" ] && kill -0 "$qpid" 2>/dev/null; do
    grep -aqF "[init] Loaded at entry" "$LOG" && break
    sleep 1
    waited=$((waited + 1))
done
sleep 2
kill "$qpid" 2>/dev/null
wait "$qpid" 2>/dev/null
boot2=0
kernel_clean "$LOG" || boot2=1
if grep -aqF "[!!] Root pool $POOL_ID: no disk holds it; PID 1 is the rescue shell" "$LOG"; then
    echo "PASS: the missing root pool is reported"
else
    echo "FAIL: no \"[!!] Root pool\" line for the missing disk"
    boot2=1
fi
if grep -aqF "[init] Loading /boot/bin/sh from filesystem" "$LOG" && grep -aqF "[init] Loaded at entry" "$LOG"; then
    echo "PASS: PID 1 is the rescue shell, /boot/bin/sh"
else
    echo "FAIL: the rescue shell was not loaded as PID 1"
    boot2=1
fi
[ "$boot2" -eq 0 ] || { serial_tail "$LOG"; rc=1; }

if [ "$rc" -ne 0 ]; then
    exit 1
fi
echo "PASS: the system tree boots off the root pool, overlapping spawns keep their own arguments, and the rescue shell boots without it ($ACCEL)"
exit 0
