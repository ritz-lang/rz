#!/bin/bash
# Boot Harland in mode=services with a virtio-net NIC behind the IOMMU:
# svcd starts /test/exchange_handover four times from the manifests in
# projects/harland/svc/test/fixtures/services_exchange
# (docs/NETD_LIVE_SWAP.md section 3, the exchange handover). `serve` takes
# the NIC from the kernel's first netd, so NetAttach reaches it, takes the
# client's exchange and freezes; `client` stays parked in one ShmWait on
# its exchange throughout; `full` fills its capability table and calls
# DeviceAssign, which must move nothing; `take` then takes the NIC whole,
# and with it the exchange, and wakes the client through it. The checks:
#
#   - full's DeviceAssign was refused (ENOSPC) and the kernel logged that
#     nothing moved, before the whole handover to take;
#   - the kernel logged the handover whole from frozen serve to take and
#     one exchange handed over with it, DATA latched for take;
#   - take found the client's exchange in its address page with serve's
#     mark in it; the client woke on take's DATA, not PEER_CLOSE, and saw no
#     PEER_CLOSE after serve exited 0;
#   - serve's exit did not quiesce (reset) the device;
#   - no panic, exception or kernel complaint.
#
#   bash projects/harland/tools/test_exchange_handover_boot.sh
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
MANIFESTS="$PROJECTS_DIR/harland/svc/test/fixtures/services_exchange"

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
         "$INITRAMFS_TEST/exchange_handover.elf" "$INITRAMFS_TEST/hello.elf"; do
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
echo "=== Boot: mode=services, svcd starting xh_serve, xh_client, xh_full and xh_take, timeout ${TIMEOUT}s"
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

# mode=services never powers off: wait for the client's verdict (it comes
# after serve's exit), for a FAIL, for QEMU to exit early, or for the boot
# cap.
waited=0
while kill -0 "$QEMU_PID" 2>/dev/null; do
    grep -aq "^\[exchange_handover\] FAIL" "$SERIAL" && break
    grep -aq "^\[exchange_handover\] client: done" "$SERIAL" && grep -aq "^\[svcd\] xh_serve exited" "$SERIAL" && break
    grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$SERIAL" && break
    [ "$waited" -ge "$TIMEOUT" ] && { echo "FAIL: no verdict from exchange_handover within ${TIMEOUT}s"; break; }
    sleep 1
    waited=$((waited + 1))
done
# Two more seconds, so a quiesce of serve's exit would be on the log.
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
# The pid in the first "[exchange_handover] <role>: pid N ..." line.
pid_of() { sed -n "s/^\[exchange_handover\] $1: pid \([0-9]*\) .*$/\1/p" "$LOG" | head -n 1; }

grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG" && fail "kernel exception or panic"
bash "$SCRIPT_DIR/kernel_complaints.sh" "$LOG" || ok=0

has "[init] svcd started" || fail "init did not start svcd"
grep -a "^\[exchange_handover\] FAIL" "$LOG" | while read -r line; do echo "FAIL: $line"; done
has "[exchange_handover] FAIL" && ok=0

serve=$(pid_of serve)
client=$(pid_of client)
full=$(pid_of full)
take=$(pid_of take)
[ -n "$serve" ] || fail "serve never owned the NIC"
[ -n "$client" ] || fail "the client never attached"
[ -n "$full" ] || fail "full never filled its table"
[ -n "$take" ] || fail "take never owned the NIC"
if [ -n "$serve" ] && [ -n "$full" ] && [ -n "$take" ]; then
    refused=$(line_of "[device] nic: not handed over to pid $full: no room for 1 exchanges of pid $serve; nothing moved")
    whole=$(grep -anE "\[device\] nic -> pid $take: handed over whole from frozen pid $serve, [0-9]+ DMA runs, no reset$" "$LOG" | head -n 1 | cut -d: -f1)
    moved=$(line_of "[device] nic: 1 exchanges handed over from pid $serve to pid $take")
    [ -n "$refused" ] || fail "the kernel did not refuse full (pid $full) with nothing moved"
    [ -n "$whole" ] || fail "the kernel did not hand the NIC whole from serve (pid $serve) to take (pid $take)"
    [ -n "$moved" ] || fail "the kernel did not hand serve's exchange to take"
    if [ -n "$refused" ] && [ -n "$whole" ]; then
        [ "$refused" -lt "$whole" ] || fail "full's refusal (line $refused) is not before take's handover (line $whole)"
    fi
    grep -aqE "\[device\] nic -> pid $full:" "$LOG" && fail "full (pid $full) was given the NIC"
    grep -aqE "\[quiesce\] pid $serve( |$)" "$LOG" && fail "serve's exit quiesced (reset) the device it handed on"
fi

has "[exchange_handover] full: device_assign refused: ENOSPC" || fail "full's device_assign was not refused with ENOSPC"
has "[svcd] xh_full exited 0" || fail "full did not exit 0"
[ -n "$client" ] && { has "[exchange_handover] take: pid $client's exchange handed over, serve's mark kept" \
    || fail "take did not find the client's exchange with serve's mark"; }
has "[exchange_handover] client: woken by take, both marks in place" || fail "the client was not woken through the handed-over exchange"
has "[exchange_handover] serve: taken, exiting" || fail "serve did not see the take"
has "[svcd] xh_serve exited 0" || fail "serve did not exit 0 after the take"
has "[exchange_handover] client: no PEER_CLOSE after serve's exit" || fail "the client saw PEER_CLOSE after serve's exit"
has "[exchange_handover] client: done" || fail "the client did not finish"

if [ "$ok" -eq 0 ]; then
    echo "--- serial (svcd, exchange_handover, device, quiesce, init) ---"
    grep -aE "^\[(svcd|exchange_handover|device|quiesce|init|netd|net)\]" "$LOG" | tail -n 80
    echo "--- serial (tail) ---"
    tail -n 40 "$LOG"
    echo "--- qemu ---"
    tail -n 20 "$WORK/qemu.log" 2>/dev/null
    exit 1
fi
echo "PASS: full (pid $full), its table full, was refused and nothing moved"
echo "PASS: take (pid $take) took the NIC whole from serve (pid $serve) and the client's exchange with it"
echo "PASS: the client (pid $client) stayed parked across both, woke on take's DATA and saw no PEER_CLOSE"
exit 0
