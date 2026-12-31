#!/bin/bash
# Boot Harland with its NIC driven as a simulated radio (docs/WIFI.md "The
# simulated radio") and scan for an access point from rzsh.
#
# The boot word wifi-sim has netd drive a virtio-net as a radio: an Ethernet
# frame with ethertype 0x88B5 carries one 802.11 frame. QEMU's dgram netdev
# puts it on a loopback UDP port, where tools/wifi_ap.py announces six
# networks and, on the same channels, frames that describe none.
# tools/wifi_session.py types `wifi status`, `wifi scan` and the rest; what
# it checks is in its header. This script then checks what the access point
# heard: a probe request on 2.4 GHz channels 1 to 11, on no other channel,
# and no Ethernet frame that is not radio traffic (a probe, or the radio's
# word that it listens to a channel), so nothing was sent on a link that is
# down.
#
#   bash projects/harland/tools/test_wifi_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   KEEP_WORK=DIR ...         keep the serial and access point logs there
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v qemu-img >/dev/null || setup_error "qemu-img not found (qemu-utils)"
command -v python3 >/dev/null || setup_error "python3 not found"
qemu-system-x86_64 -netdev help 2>/dev/null | grep -qx dgram \
    || setup_error "this QEMU has no dgram netdev (QEMU 7.2 or later)"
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
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
for f in "$INITRAMFS_BIN/init.elf" "$INITRAMFS_BIN/rzsh.elf" "$INITRAMFS_BIN/wifid.elf" \
         "$INITRAMFS_BIN/wifi.elf" "$INITRAMFS_TEST/wifi_refused.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
AP_PID=""
cleanup() {
    [ -n "$AP_PID" ] && kill "$AP_PID" 2>/dev/null
    [ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null
    rm -rf "$WORK"
}
trap cleanup EXIT
mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/initramfs.qcow2" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
printf '%s\n' "wifi-sim -- mode=shell services-log=console" > "$WORK/esp/harland/cmdline"

vars=()
if [ -n "$OVMF_VARS" ]; then
    cp "$OVMF_VARS" "$WORK/vars.fd"
    vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
fi

# A UDP port free on the loopback.
free_port() {
    python3 -I -c 'import socket
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])'
}
listen=$(free_port) || { echo "FAIL: no free port"; exit 1; }
guest=$(free_port) || { echo "FAIL: no free port"; exit 1; }

serial="$WORK/serial.log"
ap_log="$WORK/ap.log"
: > "$serial"
# NETWORKS in wifi_session.py is this list as `wifi scan` prints it.
python3 "$SCRIPT_DIR/wifi_ap.py" --listen "$listen" --guest "$guest" --log "$ap_log" --malformed \
    'harland-lab,2.4/6,wpa2,-42' \
    'cafe,5/36,open,-60' \
    'asked-for,2.4/11,wpa3,-55,quiet' \
    'both ways,5/149,wpa2/wpa3,-70' \
    '\x1b[31mred,2.4/1,wpa,-80' \
    ',2.4/13,enterprise,-65' &
AP_PID=$!
for _ in $(seq 1 100); do
    grep -qs "^ap: 6 networks" "$ap_log" && break
    kill -0 "$AP_PID" 2>/dev/null || break
    sleep 0.1
done
grep -qs "^ap: 6 networks" "$ap_log" || { echo "FAIL: the access point did not start"; exit 1; }

echo "=== Boot (wifi-sim): wifi scan against wifi_ap.py ($listen <-> $guest)"
timeout "$((TIMEOUT * 2))" python3 "$SCRIPT_DIR/wifi_session.py" "$serial" "$ap_log" "$TIMEOUT" -- \
    qemu-system-x86_64 -audio none -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
    -smp 4 -m 2G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -device "virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" \
    -netdev "dgram,id=net0,local.type=inet,local.host=127.0.0.1,local.port=$guest,remote.type=inet,remote.host=127.0.0.1,remote.port=$listen"
drc=$?
[ "$drc" -eq 3 ] && setup_error "QEMU could not be started"

rc=0
[ "$drc" -eq 0 ] || rc=1
if grep -aq "KERNEL PANIC\|EXCEPTION" "$serial"; then
    echo "FAIL: the kernel panicked"; rc=1
fi
bash "$SCRIPT_DIR/kernel_complaints.sh" "$serial" || rc=1
for channel in $(seq 1 11); do
    grep -q "^ap: probe request on 2\.4/$channel from " "$ap_log" \
        || { echo "FAIL: no probe request on 2.4 GHz channel $channel"; rc=1; }
done
# Regulations let a station that knows no country only listen elsewhere. The
# blank frame is the kernel's DMA fault probe, sent before netd starts.
grep -q "^session: Harland has the NIC" "$ap_log" \
    || { echo "FAIL: the session did not mark when Harland took the NIC"; rc=1; }
if sed '1,/^session: Harland has the NIC/d' "$ap_log" | grep -v "^ap: blank frame, 52 bytes$" \
        | grep -vE "^ap: (probe request on 2\.4/([1-9]|1[01]) from |listens on (2\.4|5)/[0-9]+ for )"; then
    echo "FAIL: the guest sent the frames above, which are not probes it may send"; rc=1
fi

if [ "$rc" -ne 0 ]; then
    echo "--- serial (tail) ---"
    tail -n 100 "$serial"
    echo "--- access point (tail) ---"
    tail -n 40 "$ap_log"
    exit 1
fi
echo "PASS: wifi scan lists the access point's networks with the link down"
