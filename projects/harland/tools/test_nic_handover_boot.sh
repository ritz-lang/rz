#!/bin/bash
# Boot Harland in mode=services with a virtio-net NIC behind the IOMMU:
# svcd starts /test/nic_handover twice from the manifests in
# projects/harland/svc/test/fixtures/services_handover, each holding the NIC's
# DEVICE capability. `give` takes the NIC from the kernel's first netd,
# brings it up, receives the gateway's ARP answer, freezes the device and
# records its RX ring's avail and used idx in /tmp; `take` then takes the
# frozen device whole and reads the ring and device_status itself. The
# checks:
#
#   - the kernel logged, in order: give's fresh assignment ("a new owner,
#     its reset checked"), give frozen, and the whole handover to take
#     ("handed over whole from frozen pid <give>, N DMA runs, no reset");
#   - take read give's RX indexes at the same address and DRIVER_OK in
#     device_status ("kept ... not reset"), and give exited after it;
#   - give's exit did not quiesce (reset) the device: no "[quiesce] pid
#     <give>" line;
#   - no panic, exception or kernel complaint.
#
#   bash projects/harland/tools/test_nic_handover_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   KEEP_WORK=DIR ...         keep the serial log there
#   COMPILER=ritz1 ...        which OS image (default ritz1_bootstrap)
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
MANIFESTS="$PROJECTS_DIR/harland/svc/test/fixtures/services_handover"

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
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-600}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/svcd.elf" "$INITRAMFS_BIN/netd.elf" \
         "$INITRAMFS_TEST/nic_handover.elf" "$INITRAMFS_TEST/hello.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
QEMU_PID=""
cleanup() {
    [ -n "$QEMU_PID" ] && kill "$QEMU_PID" 2>/dev/null
    [ -n "${KEEP_WORK:-}" ] && { mkdir -p "$KEEP_WORK"; cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; }
    rm -rf "$WORK"
}
trap cleanup EXIT

files=()
for m in "$MANIFESTS"/*.toml; do
    files+=(--file "$m:/etc/services/$(basename "$m")")
done
mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    "${files[@]}" --output "$WORK/initramfs.qcow2" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
printf '%s\n' "-- mode=services" > "$WORK/esp/harland/cmdline"

vars=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

SERIAL="$WORK/serial.log"
: >"$SERIAL"
echo "=== Boot: mode=services, svcd starting nic_give and nic_take, timeout ${TIMEOUT}s"
qemu-system-x86_64 -audio none \
    -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
    -smp 4 -m 2G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -device virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on \
    -netdev user,id=net0 \
    -serial "file:$SERIAL" >"$WORK/qemu.log" 2>&1 &
QEMU_PID=$!

# mode=services never powers off: wait for take's verdict (and give's exit
# after it), for QEMU to exit early, or for the boot cap.
waited=0
while kill -0 "$QEMU_PID" 2>/dev/null; do
    grep -aq "^\[nic_handover\] FAIL" "$SERIAL" && break
    grep -aq "^\[nic_handover\] done" "$SERIAL" && grep -aq "^\[svcd\] nic_give exited" "$SERIAL" && break
    grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$SERIAL" && break
    [ "$waited" -ge "$TIMEOUT" ] && { echo "FAIL: no verdict from nic_handover within ${TIMEOUT}s"; break; }
    sleep 1
    waited=$((waited + 1))
done
# Two more seconds, so a quiesce of give's exit would be on the log.
sleep 2
kill "$QEMU_PID" 2>/dev/null
wait "$QEMU_PID" 2>/dev/null
QEMU_PID=""
tr -d '\r' <"$SERIAL" >"$WORK/serial.clean.log"
LOG="$WORK/serial.clean.log"

ok=1
fail() { echo "FAIL: $*"; ok=0; }
has() { grep -aqF -- "$1" "$LOG"; }
# The line number of the first line holding $1, or nothing.
line_of() { grep -anF -- "$1" "$LOG" | head -n 1 | cut -d: -f1; }

grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG" && fail "kernel exception or panic"
bash "$SCRIPT_DIR/kernel_complaints.sh" "$LOG" || ok=0

has "[init] svcd started" || fail "init did not start svcd"
grep -a "^\[nic_handover\] FAIL" "$LOG" | while read -r line; do echo "FAIL: $line"; done
has "[nic_handover] FAIL" && ok=0

give=$(sed -n 's/^\[nic_handover\] give: pid \([0-9]*\) owns the NIC$/\1/p' "$LOG" | head -n 1)
take=$(sed -n 's/^\[nic_handover\] take: pid \([0-9]*\) owns the NIC$/\1/p' "$LOG" | head -n 1)
[ -n "$give" ] || fail "give never owned the NIC"
[ -n "$take" ] || fail "take never owned the NIC"
if [ -n "$give" ] && [ -n "$take" ]; then
    [ "$give" != "$take" ] || fail "give and take have one pid ($give)"
    fresh=$(line_of "[device] nic -> pid $give: a new owner, its reset checked")
    frozen=$(line_of "[device] nic: owner pid $give frozen")
    whole=$(grep -anE "\[device\] nic -> pid $take: handed over whole from frozen pid $give, [0-9]+ DMA runs, no reset$" "$LOG" | head -n 1 | cut -d: -f1)
    [ -n "$fresh" ] || fail "the kernel did not assign the NIC fresh to give (pid $give)"
    [ -n "$frozen" ] || fail "the kernel did not log give (pid $give) frozen"
    [ -n "$whole" ] || fail "the kernel did not hand the NIC whole from give (pid $give) to take (pid $take)"
    if [ -n "$fresh" ] && [ -n "$frozen" ] && [ -n "$whole" ]; then
        [ "$fresh" -lt "$frozen" ] && [ "$frozen" -lt "$whole" ] \
            || fail "the [device] lines are out of order: fresh $fresh, frozen $frozen, whole $whole"
    fi
    runs=$(sed -n "s/.*\[device\] nic -> pid $take: handed over whole from frozen pid $give, \([0-9]*\) DMA runs, no reset$/\1/p" "$LOG" | head -n 1)
    [ -n "$runs" ] && [ "$runs" -gt 0 ] || fail "the handover moved no DMA runs"
    grep -aqE "\[quiesce\] pid $give( |$)" "$LOG" && fail "give's exit quiesced (reset) the device it handed on"
fi

gave=$(sed -n 's/^\[nic_handover\] give: rx avail \([0-9]*\) used \([0-9]*\), frozen$/\1 \2/p' "$LOG" | head -n 1)
kept=$(sed -n 's/^\[nic_handover\] take: rx avail \([0-9]*\) used \([0-9]*\) kept, device_status [0-9]*, not reset$/\1 \2/p' "$LOG" | head -n 1)
[ -n "$gave" ] || fail "give did not freeze the NIC"
[ -n "$kept" ] || fail "take did not find the ring kept and the device not reset"
[ -n "$gave" ] && [ "$gave" != "$kept" ] && fail "give froze rx '$gave', take read '$kept'"
[ -n "$gave" ] && [ "${gave#* }" = "0" ] && fail "give froze the ring before any frame was received"
has "[nic_handover] give: taken, exiting" || fail "give did not see the take"
has "[svcd] nic_give exited 0" || fail "give did not exit 0 after the take"
has "[nic_handover] done" || fail "take did not finish"

if [ "$ok" -eq 0 ]; then
    echo "--- serial (svcd, nic_handover, device, quiesce, init) ---"
    grep -aE "^\[(svcd|nic_handover|device|quiesce|init|netd|net)\]" "$LOG" | tail -n 80
    echo "--- serial (tail) ---"
    tail -n 40 "$LOG"
    echo "--- qemu ---"
    tail -n 20 "$WORK/qemu.log" 2>/dev/null
    exit 1
fi
echo "PASS: give (pid $give) took the NIC from the kernel's netd, received a frame and froze it at rx avail/used $gave"
echo "PASS: take (pid $take) took it whole ($runs DMA runs): the same RX indexes at the same address, DRIVER_OK, no reset"
echo "PASS: give's exit after the handover did not reset the device"
exit 0
