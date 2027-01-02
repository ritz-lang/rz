#!/bin/bash
# Boot Harland in mode=services with a disk left for a service, and replace
# that service again and again while two clients write through it
# (docs/STORAGE_SERVICE.md section 6.2). /test/swap_probe
# (goliathd/src/swap_probe.ritz, which names each role) plays every server
# and client; svcd starts them from svc/test/fixtures/services_swap. The
# checks here: each role's exit status, the kernel's line for each step of
# the name, no reset of a disk handed on, and the clients' writes against
# the last server's counts. A service that owns the NIC is refused a freeze.
#
#   bash projects/harland/tools/test_service_swap_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   KEEP_WORK=DIR ...         keep the serial log there
#   COMPILER=ritz1 ...        which OS image (default ritz1)
#   BOOT_TIMEOUT=N            seconds the boot may take (default 300; TCG: x4)
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
MANIFESTS="$PROJECTS_DIR/harland/svc/test/fixtures/services_swap"

# Where QEMU puts the disk.
DISK_ADDRESS="00:09.0"
DISK_MIB=16
# swap_probe.ritz PROBE_SECTOR
PROBE_SECTOR=3

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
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
         "$INITRAMFS_BIN/svcd.elf" "$INITRAMFS_TEST/swap_probe.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
QEMU_PID=""
cleanup() {
    [ -n "$QEMU_PID" ] && kill "$QEMU_PID" 2>/dev/null
    [ -n "${KEEP_WORK:-}" ] && { mkdir -p "$KEEP_WORK"; cp "$WORK"/service-swap-*.log "$KEEP_WORK"/ 2>/dev/null; }
    rm -rf "$WORK"
}
trap cleanup EXIT

mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --services "$MANIFESTS" --output "$WORK/initramfs.qcow2" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
# services-log=console: the probe's lines are read from the serial log.
printf '%s\n' "service-disk=$DISK_ADDRESS -- mode=services services-log=console" > "$WORK/esp/harland/cmdline"

line="disk for a service $$-$RANDOM"
truncate -s "${DISK_MIB}M" "$WORK/service.img"
printf '%s\n' "$line" | dd of="$WORK/service.img" bs=512 seek="$PROBE_SECTOR" conv=notrunc status=none

vars=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

SERIAL="$WORK/service-swap-serial.log"
echo "=== Boot: mode=services, swap_probe, timeout ${TIMEOUT}s"
: >"$SERIAL"
qemu-system-x86_64 -audio none \
    -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
    -smp 4 -m 2G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -device virtio-blk-pci,drive=service,addr=09.0,disable-legacy=on,iommu_platform=on \
    -drive "file=$WORK/service.img,format=raw,if=none,id=service" \
    -device virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on \
    -netdev user,id=net0 \
    -serial "file:$SERIAL" >"$WORK/qemu.log" 2>&1 &
QEMU_PID=$!

# mode=services never powers off: wait for every role's exit, for a
# failure, for QEMU to exit early, or for the boot cap.
waited=0
while kill -0 "$QEMU_PID" 2>/dev/null; do
    [ "$(grep -acE "\[svcd\] swap_[a-z]+ exited" "$SERIAL")" -ge 10 ] && break
    grep -aqE "\[swap_probe\] FAIL|KERNEL PANIC|!!! EXCEPTION !!!" "$SERIAL" && break
    [ "$waited" -ge "$TIMEOUT" ] && { echo "FAIL: no verdict from swap_probe within ${TIMEOUT}s"; break; }
    sleep 1
    waited=$((waited + 1))
done
kill "$QEMU_PID" 2>/dev/null
wait "$QEMU_PID" 2>/dev/null
QEMU_PID=""
LOG="$WORK/service-swap-serial.clean.log"
tr -d '\r' <"$SERIAL" >"$LOG"

ok=1
fail() { echo "FAIL: $*"; ok=0; }
has() { grep -aqF -- "$1" "$LOG"; }
# The pid that `role` printed with the line it read off the disk.
pid_of() { sed -n "s/.*\[swap_probe\] $1: pid \([0-9]*\) read '$line'\$/\1/p" "$LOG" | head -n 1; }

grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG" && fail "kernel exception or panic"
bash "$SCRIPT_DIR/kernel_complaints.sh" "$LOG" || ok=0
grep -aF "[swap_probe] FAIL" "$LOG" && ok=0
for role in first stranger fourth sixth nic holder opener; do
    has "[svcd] swap_$role exited 0" || fail "$role did not exit 0"
done
# swap_probe.ritz EXIT_MID_SWAP
for role in second third fifth; do
    has "[svcd] swap_$role exited 3" || fail "$role did not die in the middle of its swap"
done
first=$(pid_of first); second=$(pid_of second); third=$(pid_of third); fourth=$(pid_of fourth)
for role in first second third fourth; do
    [ -n "${!role}" ] || fail "$role never read the disk"
done
if [ "$ok" -eq 1 ]; then
    for step in "frozen by pid $first" "thawed by pid $first" "adopted by pid $second" "active in pid $second" \
                "frozen by pid $second" "adopted by pid $third" "adopted by pid $fourth" "active in pid $fourth"; do
        has "[service] test.store $step" || fail "the kernel never logged: $step"
    done
    grep -aqE "\[quiesce\] pid $first( |$)" "$LOG" && fail "first's exit reset the disk it handed on"
    has "[service] test.store active in pid $third" && fail "third activated"
    has "[service] test.nic frozen" && fail "a name whose server owns the NIC froze"
    for client in holder opener; do
        grep -aqE "\[swap_probe\] $client: [0-9]+ writes, each counted once" "$LOG" || fail "$client said nothing"
    done
fi
# The counts the last server had are the ones the clients wrote.
counted=$(sed -n 's/.*\[swap_probe\] done: \([0-9]*\) and \([0-9]*\)$/\1 \2/p' "$LOG")
wrote="$(sed -n 's/.*\[swap_probe\] holder: \([0-9]*\) writes.*/\1/p' "$LOG") $(sed -n 's/.*\[swap_probe\] opener: \([0-9]*\) writes.*/\1/p' "$LOG")"
[ "$counted" = "$wrote" ] || fail "the service counted '$counted', the clients wrote '$wrote'"

if [ "$ok" -eq 0 ]; then
    echo "--- serial (svcd, swap_probe, service, device) ---"
    grep -aE "\[(svcd|swap_probe|service|device|quiesce|init|blk)\]" "$LOG" | tail -n 80
    echo "--- serial (tail) ---"
    tail -n 40 "$LOG"
    echo "--- qemu ---"
    tail -n 20 "$WORK/qemu.log" 2>/dev/null
    exit 1
fi
grep -aE "\[swap_probe\]" "$LOG"
echo "PASS: the service was replaced under load, twice after its owner died, and no client was told"
exit 0
