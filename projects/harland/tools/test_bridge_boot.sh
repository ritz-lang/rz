#!/bin/bash
# Boot Harland with tier1's bridge_test as /bin/init: two native ports on
# netd's lx0 bridge, on QEMU's user network. The script's checks:
#
#   - the ports reach each other by address (ping both ways, TCP);
#   - both reach the host through NAT (ping 10.0.2.2; port A's TCP to
#     tools/bridge_host.py's echo server);
#   - a published port (`-p 8080:80`) delivers a host connection to port A:
#     bridge_host.py connects through QEMU's hostfwd and gets A's answer;
#   - a port has no right to publish.
#
#   bash projects/harland/tools/test_bridge_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the ELFs the last run built
#   KEEP_WORK=DIR ...         keep the serial and fixture logs there
#
# fail on a KERNEL PANIC or EXCEPTION, or any missing line.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
ROOT_DIR="$(cd "$PROJECTS_DIR/.." && pwd)"
GUEST_MAC="52:54:00:12:34:56"

setup_error() { echo "SETUP ERROR: $*" >&2; exit 3; }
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

STAGE="$PROJECTS_DIR/indium/tools/indium_build.py"
if [ "${SKIP_BUILD:-0}" != "1" ]; then
    (cd "$ROOT_DIR" && ./rz build harland) || { echo "FAIL: building harland"; exit 1; }
    (cd "$ROOT_DIR" && ./rz build projects/harland/tier1) || { echo "FAIL: building tier1"; exit 1; }
    python3 "$STAGE" stage --build-only
    brc=$?
    [ "$brc" -eq 3 ] && { echo "SETUP ERROR: a toolchain binary is missing" >&2; exit 3; }
    [ "$brc" -eq 0 ] || { echo "FAIL: building the initramfs packages failed"; exit 1; }
fi
KERNEL_ELF="$HARLAND_DIR/build/debug/harland.elf"
LOADER_EFI="$HARLAND_DIR/build/debug/BOOTX64.EFI"
for f in "$KERNEL_ELF" "$LOADER_EFI"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
trap '[ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; [ -n "${QEMU_PID:-}" ] && kill "$QEMU_PID" 2>/dev/null; [ -n "${HOST_PID:-}" ] && kill "$HOST_PID" 2>/dev/null; rm -rf "$WORK"' EXIT
mkdir -p "$WORK/bin" "$WORK/test" "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$STAGE" stage --no-build "$WORK/bin" "$WORK/test" || { echo "FAIL: staging failed"; exit 1; }
[ -f "$WORK/test/bridge_test.elf" ] || { echo "FAIL: bridge_test.elf was not staged"; exit 1; }
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$WORK/bin" --test-dir "$WORK/test" \
    --init bridge_test --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"

serial="$WORK/serial.log"
host_log="$WORK/host.log"
: > "$serial"
: > "$host_log"
FORWARD=$(python3 -I -c 'import socket
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])')

nic_dev="virtio-net-pci,netdev=nic0,mac=$GUEST_MAC,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on"
echo "=== Boot: netd + bridge_test (host port $FORWARD -> lease:8080 -> 10.88.0.2:80)"
timeout "$(accel_timeout "${BOOT_TIMEOUT:-600}")" qemu-system-x86_64 -audio none \
    -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
    -smp 2 -m 2G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -netdev "user,id=nic0,hostfwd=tcp:127.0.0.1:$FORWARD-:8080" -device "$nic_dev" \
    -serial "file:$serial" >"$WORK/qemu.log" 2>&1 &
QEMU_PID=$!
python3 -I "$SCRIPT_DIR/bridge_host.py" --forward "$FORWARD" --log "$host_log" >"$WORK/host-out.log" 2>&1 &
HOST_PID=$!

# Until the guest's verdict, a panic, or QEMU's exit.
while kill -0 "$QEMU_PID" 2>/dev/null; do
    grep -aqE "\[lx0\] ALL PASSED|\[lx0\] .*FAIL|KERNEL PANIC|EXCEPTION" "$serial" && break
    sleep 0.5
done
sleep 1
kill "$QEMU_PID" "$HOST_PID" 2>/dev/null
wait "$QEMU_PID" "$HOST_PID" 2>/dev/null

ok=1
fail() { echo "FAIL: $*"; ok=0; }
need() { grep -aqF "[lx0] $1 PASS" "$serial" || fail "$2"; }
grep -aq "KERNEL PANIC\|EXCEPTION" "$serial" && fail "kernel panic or exception"
need "a port 10.88.0.2" "port A did not get 10.88.0.2"
need "b port" "port B did not become a port"
need "host publishes 8080 to a" "the host session could not publish 8080 to port A"
need "b pings a" "port B's ping did not reach port A"
need "a pings b" "port A's ping did not reach port B"
need "b talks tcp to a" "port B's TCP exchange with port A failed"
need "b pings the host through NAT" "port B's ping did not reach the host through NAT"
need "a pings the host through NAT" "port A's ping did not reach the host through NAT"
need "a reaches the host through NAT" "port A's TCP did not reach the host's echo server through NAT"
need "published port delivered a host connection" "port A never saw the published connection"
need "a port cannot publish" "port B's publish was not refused for want of the right"
grep -aqF "[lx0] ALL PASSED" "$serial" || fail "the guest did not finish ALL PASSED"
grep -aqF "publish answered" "$host_log" || fail "the host's connection to the published port got no answer from port A"
grep -aqE "echo connection from .* echoed [1-9]" "$host_log" || fail "the host's echo server saw no NAT traffic"

if [ "$ok" = 1 ]; then
    echo "PASS: two lx0 ports reach each other and the host through NAT; -p delivers; a port cannot publish"
    grep -a "\[lx0\]" "$serial"
    exit 0
fi
echo "--- serial (tail) ---"
tail -n 80 "$serial" 2>/dev/null
echo "--- host (tail) ---"
tail -n 20 "$host_log" 2>/dev/null
echo "--- qemu ---"
cat "$WORK/qemu.log" 2>/dev/null
exit 1
