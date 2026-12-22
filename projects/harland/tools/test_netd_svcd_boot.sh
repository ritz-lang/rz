#!/bin/bash
# Boot Harland in mode=services with a virtio-net NIC: svcd starts netd
# from its manifest (projects/harland/svc/test/fixtures/services_net), holding
# the DEVICE capability it claims the NIC with, and /test/netd_check beside
# it, holding KILL on the jobs svcd starts services in. netd_check pings
# QEMU's gateway (10.0.2.2) through netd, kills netd, and pings again
# through the netd svcd restarts. The machine also has a virtio GPU,
# keyboard, tablet and disk, all probed before the NIC, so the NIC's MMIO
# windows are the last ones recorded. The checks:
#
#   - the kernel brought up the GPU, both input devices and the disk, and
#     had a window record for every device;
#   - svcd started netd twice, with two different pids, and logged the
#     restart;
#   - netd_check killed the first netd and both its pings were answered;
#   - each netd configured its lease;
#   - the kernel did not restart netd itself: svcd owns it;
#   - no panic, exception or kernel complaint.
#
# With NIC=igb the NIC is QEMU's 82576 (`-device igb`) and netd runs on its
# physical function, so the pings are tier 1 traffic on the PF
# (docs/NETWORK_FASTPATH.md section 5). The igb checks besides:
#
#   - the kernel probed the 82576, enabled 2 VFs on its SR-IOV capability
#     and put each in a DMA domain of its own with an MSI-X vector of its
#     own;
#   - netd brought the PF up and gave both VFs distinct MACs, neither the
#     PF's, read back from the switch's RAR entries, once per netd start.
#
#   bash projects/harland/tools/test_netd_svcd_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   KEEP_WORK=DIR ...         keep the serial log there
#   COMPILER=ritz1 ...        which OS image (default ritz1_bootstrap)
#   NIC=igb ...               the 82576 with SR-IOV instead of a virtio-net
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
MANIFESTS="$PROJECTS_DIR/harland/svc/test/fixtures/services_net"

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
NIC="${NIC:-virtio}"
case "$NIC" in
    virtio) nic_args=(-device virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on) ;;
    igb)    nic_args=(-device igb,netdev=net0,romfile=) ;;
    *)      setup_error "NIC must be virtio or igb, not $NIC" ;;
esac

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/svcd.elf" "$INITRAMFS_BIN/netd.elf" \
         "$INITRAMFS_TEST/netd_check.elf" "$INITRAMFS_TEST/hello.elf"; do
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

mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --services "$MANIFESTS" --output "$WORK/initramfs.qcow2" >/dev/null \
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
echo "=== Boot: mode=services, svcd supervising netd and netd_check on a $NIC NIC, timeout ${TIMEOUT}s"
qemu-system-x86_64 -audio none \
    -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
    -smp 4 -m 2G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -vga none -device virtio-gpu-pci \
    -device virtio-keyboard-pci,romfile= \
    -device virtio-tablet-pci \
    "${nic_args[@]}" \
    -netdev user,id=net0 \
    -serial "file:$SERIAL" >"$WORK/qemu.log" 2>&1 &
QEMU_PID=$!

# mode=services never powers off: wait for netd_check's verdict, for QEMU
# to exit early, or for the boot cap.
waited=0
while kill -0 "$QEMU_PID" 2>/dev/null; do
    grep -aqE "^\[netd_check\] (done|FAIL)" "$SERIAL" && break
    grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$SERIAL" && break
    [ "$waited" -ge "$TIMEOUT" ] && { echo "FAIL: no verdict from netd_check within ${TIMEOUT}s"; break; }
    sleep 1
    waited=$((waited + 1))
done
# One more second, so the lines svcd writes after the verdict are on the log.
sleep 1
kill "$QEMU_PID" 2>/dev/null
wait "$QEMU_PID" 2>/dev/null
QEMU_PID=""
tr -d '\r' <"$SERIAL" >"$WORK/serial.clean.log"
LOG="$WORK/serial.clean.log"

ok=1
fail() { echo "FAIL: $*"; ok=0; }
has() { grep -aqF -- "$1" "$LOG"; }

grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG" && fail "kernel exception or panic"
bash "$SCRIPT_DIR/kernel_complaints.sh" "$LOG" || ok=0

has "[OK] VirtIO GPU" || fail "the kernel did not bring up the virtio GPU"
inputs=$(grep -ac "\[virtio-input\] transport: modern (MMIO)" "$LOG")
[ "$inputs" -eq 2 ] || fail "the kernel brought up $inputs virtio input device(s), not the keyboard and the tablet"
has "[OK] VirtIO block device" || fail "the kernel did not bring up the virtio disk"
has "[virtio] ERROR: window table full" && fail "a virtio device got no MMIO window record"

has "[init] svcd started" || fail "init did not start svcd"
grep -a "^\[netd_check\] FAIL" "$LOG" | while read -r line; do echo "FAIL: $line"; done
has "[netd_check] FAIL" && ok=0

# Each netd start: "[svcd] started netd pid P job J".
mapfile -t pids < <(sed -n 's/^\[svcd\] started netd pid \([0-9]*\) .*/\1/p' "$LOG")
if [ "${#pids[@]}" -lt 2 ]; then
    fail "svcd started netd ${#pids[@]} time(s), not twice"
else
    [ "${pids[0]}" != "${pids[1]}" ] || fail "the restarted netd has the first one's pid (${pids[0]})"
fi
has "[netd_check] ping 10.0.2.2 ok (netd pid" || fail "no echo reply through the first netd"
has "[netd_check] killed netd pid" || fail "netd_check did not kill netd"
has "[svcd] restarting netd" || fail "svcd did not restart netd"
has "[netd_check] ping 10.0.2.2 ok after restart (netd pid" || fail "no echo reply through the restarted netd"
has "[netd_check] done" || fail "netd_check did not finish"
configured=$(grep -ac "^\[netd\] configured " "$LOG")
[ "$configured" -ge 2 ] || fail "netd configured a lease $configured time(s), not once per start"
has "[net] netd restart" && fail "the kernel restarted netd, which svcd owns"

# igb_checks: the 82576's SR-IOV lines, the kernel's and netd's.
igb_checks() {
    grep -aqE "\[igb\] Probing 8086:10C9 at " "$LOG" || fail "the kernel did not probe the 82576"
    has "[igb] SR-IOV: 2 of " || fail "the kernel did not enable 2 VFs"
    mapfile -t doms < <(sed -n 's/.*\[igb\] VF [01] at [^:]*:[^:]*: DMA domain \([0-9]*\), MSI-X vector \([0-9]*\).*/\1 \2/p' "$LOG")
    if [ "${#doms[@]}" -ne 2 ]; then
        fail "the kernel logged ${#doms[@]} VF domains, not 2"
    else
        [ "${doms[0]% *}" != "${doms[1]% *}" ] || fail "both VFs are in DMA domain ${doms[0]% *}"
        [ "${doms[0]#* }" != "${doms[1]#* }" ] || fail "both VFs have MSI-X vector ${doms[0]#* }"
    fi
    ups=$(grep -ac "^\[igb\] up: MAC published, 31 RX buffers posted" "$LOG")
    [ "$ups" -ge 2 ] || fail "netd brought the PF up $ups time(s), not once per start"
    mac0=$(sed -n 's/^\[igb\] VF 0: MAC \([0-9a-f:]*\),.*/\1/p' "$LOG" | head -1)
    mac1=$(sed -n 's/^\[igb\] VF 1: MAC \([0-9a-f:]*\),.*/\1/p' "$LOG" | head -1)
    [ -n "$mac0" ] && [ -n "$mac1" ] || fail "netd did not give both VFs a MAC"
    [ "$mac0" != "$mac1" ] || fail "both VFs have MAC $mac0"
    for m in "$mac0" "$mac1"; do
        [ "$m" != "52:54:00:12:34:56" ] || fail "a VF has the PF's MAC"
    done
    vfs_up=$(grep -ac "^\[igb\] 2 VFs up" "$LOG")
    [ "$vfs_up" -ge 2 ] || fail "netd set the VFs up $vfs_up time(s), not once per start"
    has "[igb] VF 0 refused" && fail "netd's VF 0 settings were refused"
    has "[igb] VF 1 refused" && fail "netd's VF 1 settings were refused"
}
[ "$NIC" = igb ] && igb_checks

if [ "$ok" -eq 0 ]; then
    echo "--- serial (svcd, netd, netd_check, net, init) ---"
    grep -aE "^\[(svcd|netd|netd_check|net|init|igb)\]" "$LOG" | tail -n 80
    echo "--- serial (tail) ---"
    tail -n 40 "$LOG"
    echo "--- qemu ---"
    tail -n 20 "$WORK/qemu.log" 2>/dev/null
    exit 1
fi
echo "PASS: svcd started netd from its manifest and netd's ping reached 10.0.2.2"
echo "PASS: netd killed through KILL on its job came back under svcd, not the kernel, and served again"
[ "$NIC" = igb ] && echo "PASS: the 82576's PF carried the pings; 2 VFs in DMA domains of their own got distinct MACs ($mac0, $mac1)"
exit 0
