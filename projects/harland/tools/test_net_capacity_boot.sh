#!/bin/bash
# Boot Harland with /bin/netd at its capacity: tier1's net_cap_test as
# /bin/init spawns 64 apps, each attached to netd and holding 4 echoed
# streams to tools/tcp_wire.py's echo port (256 connections). The 65th
# attach must be Errno.NFile and the 257th connect NetError.Full.
#
#   bash projects/harland/tools/test_net_capacity_boot.sh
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
APPS=64
CONNS=256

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
trap '[ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$WORK"/*.out "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
mkdir -p "$WORK/bin" "$WORK/test" "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$STAGE" stage --no-build "$WORK/bin" "$WORK/test" || { echo "FAIL: staging failed"; exit 1; }
[ -f "$WORK/test/net_cap_test.elf" ] || { echo "FAIL: net_cap_test.elf was not staged"; exit 1; }
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$WORK/bin" --test-dir "$WORK/test" \
    --init net_cap_test --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"

serial="$WORK/serial.log"
fixture_log="$WORK/fixture.log"
: > "$serial"
read -r QEMU_PORT WIRE_PORT < <(python3 -I -c '
import socket
s = [socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in range(2)]
for x in s: x.bind(("127.0.0.1", 0))
print(*(x.getsockname()[1] for x in s))')
python3 -I "$SCRIPT_DIR/tcp_wire.py" --listen "$WIRE_PORT" --qemu "$QEMU_PORT" \
    --body-out "$WORK/body" --log "$fixture_log" >"$WORK/fixture.out" 2>&1 &
fixture=$!

nic_dev="virtio-net-pci,netdev=nic0,mac=$GUEST_MAC,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on"
echo "=== Boot: netd + net_cap_test ($APPS apps, $CONNS connections)"
timeout "$(accel_timeout "${BOOT_TIMEOUT:-600}")" qemu-system-x86_64 -audio none \
    -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
    -smp 2 -m 2G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -device "$nic_dev" \
    -netdev "dgram,id=nic0,local.type=inet,local.host=127.0.0.1,local.port=$QEMU_PORT,remote.type=inet,remote.host=127.0.0.1,remote.port=$WIRE_PORT" \
    -serial "file:$serial" >"$WORK/qemu.err" 2>&1
qrc=$?
kill "$fixture" 2>/dev/null
wait "$fixture" 2>/dev/null

ok=1
fail() { echo "FAIL: $*"; ok=0; }
grep -aq "KERNEL PANIC\|EXCEPTION" "$serial" && fail "kernel panic or exception"
ready=$(grep -acE '\[net_cap\] app [0-9]+ ready' "$serial")
[ "$ready" -eq "$APPS" ] || fail "$ready of $APPS apps opened their streams"
grep -aqF "[net_cap] $APPS apps hold $CONNS connections" "$serial" || fail "netd never held $CONNS connections"
grep -aqF "[net_cap] attach cap PASS" "$serial" || fail "attach $APPS + 1 was not refused with NFile"
grep -aqF "[net_cap] connection cap PASS" "$serial" || fail "connection $CONNS + 1 was not refused with Full"
grep -aqF "[net_cap] ALL PASSED" "$serial" || fail "the guest did not finish ALL PASSED (qemu exit $qrc)"
connects=$(grep -acF "tcp connect port 7000" "$fixture_log")
[ "$connects" -ge "$CONNS" ] || fail "the fixture saw $connects connections, not $CONNS"

if [ -s "$WORK/qemu.err" ]; then cat "$WORK/qemu.err"; fi
if [ "$ok" = 1 ]; then
    echo "PASS: $APPS apps, $CONNS connections; the next attach is NFile, the next connect Full"
    grep -a "\[net_cap\] [^a]" "$serial"
    exit 0
fi
echo "--- serial (tail) ---"
tail -n 80 "$serial" 2>/dev/null
echo "--- fixture (tail) ---"
tail -n 20 "$fixture_log" 2>/dev/null
exit 1
