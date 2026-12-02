#!/bin/bash
# Boot Harland with /bin/netd owning a virtio-net behind the IOMMU, and a
# host fixture on the wire that is the guest's DHCP server (option 42 names
# an NTP server) and its SNTP server. Checks that netd steps
# CLOCK_REALTIME to the fixture's known time (AGAST #5288).
#
#   bash projects/harland/tools/test_ntp_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the ELFs the last run built
#   KEEP_WORK=DIR ...         keep the serial and fixture logs there
#
# The fixture (tools/ntp_wire.py) answers the guest's DHCP, ARP and SNTP
# over a QEMU -netdev dgram port, so no slirp (which has no NTP) is in the
# path. The guest time is 2030-01-01T00:00:00Z; netd's "[netd] wall clock
# set 1893456000" line is the pass condition, and init's Tier-1 suite must
# still report ALL TESTS PASSED.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
ROOT_DIR="$(cd "$PROJECTS_DIR/.." && pwd)"
OWNED_TIME=1893456000

setup_error() { echo "SETUP ERROR: $*" >&2; exit 3; }
command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v python3 >/dev/null || setup_error "python3 not found"
if [ -z "${OVMF_CODE:-}" ]; then
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
fi
[ -f "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
OVMF_VARS=""
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then OVMF_VARS="$p"; break; fi
done
if [ -z "${ACCEL:-}" ]; then
    if [ -r /dev/kvm ] && [ -w /dev/kvm ]; then ACCEL=kvm; else ACCEL=tcg; fi
fi

STAGE="$PROJECTS_DIR/indium/tools/indium_build.py"
if [ "${SKIP_BUILD:-0}" != "1" ]; then
    (cd "$ROOT_DIR" && ./rz build harland) || { echo "FAIL: building harland"; exit 1; }
    python3 "$STAGE" stage --build-only
    brc=$?
    [ "$brc" -eq 3 ] && { echo "SETUP ERROR: building the initramfs packages: a toolchain binary is missing" >&2; exit 3; }
    [ "$brc" -eq 0 ] || { echo "FAIL: building the initramfs packages failed"; exit 1; }
fi
KERNEL_ELF="$HARLAND_DIR/build/debug/harland.elf"
LOADER_EFI="$HARLAND_DIR/build/debug/BOOTX64.EFI"
for f in "$KERNEL_ELF" "$LOADER_EFI"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
trap '[ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
mkdir -p "$WORK/bin" "$WORK/test" "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$STAGE" stage --no-build "$WORK/bin" "$WORK/test" || { echo "FAIL: staging the initramfs packages failed"; exit 1; }
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$WORK/bin" --test-dir "$WORK/test" \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"

read -r QEMU_PORT WIRE_PORT < <(python3 -I -c '
import socket
s = [socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in range(2)]
for x in s: x.bind(("127.0.0.1", 0))
print(*(x.getsockname()[1] for x in s))')

SERIAL="$WORK/serial.log"
FIXTURE_LOG="$WORK/fixture.log"
: > "$SERIAL"
python3 -I "$SCRIPT_DIR/ntp_wire.py" --listen "$WIRE_PORT" --qemu "$QEMU_PORT" \
    --time "$OWNED_TIME" --log "$FIXTURE_LOG" >"$WORK/fixture.out" 2>&1 &
FIXTURE=$!
trap 'kill $FIXTURE 2>/dev/null; [ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT

GUEST_MAC="52:54:00:12:34:56"
vars=()
if [ -n "$OVMF_VARS" ]; then
    cp "$OVMF_VARS" "$WORK/vars.fd"
    vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
fi

echo "=== Booting netd with the SNTP fixture (time $OWNED_TIME) ==="
timeout "${BOOT_TIMEOUT:-300}" qemu-system-x86_64 -machine q35,kernel-irqchip=split -accel "$ACCEL" \
    -cpu Haswell-v1 -smp 2 -m 2G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -device "virtio-net-pci,netdev=nic0,mac=$GUEST_MAC,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" \
    -netdev "dgram,id=nic0,local.type=inet,local.host=127.0.0.1,local.port=$QEMU_PORT,remote.type=inet,remote.host=127.0.0.1,remote.port=$WIRE_PORT" \
    -serial "file:$SERIAL" >"$WORK/qemu.err" 2>&1
qrc=$?
kill "$FIXTURE" 2>/dev/null

fail() {
    echo "FAIL: $*"
    echo "--- serial (tail) ---"
    tail -n 60 "$SERIAL" 2>/dev/null
    echo "--- fixture ---"
    cat "$FIXTURE_LOG" 2>/dev/null
    exit 1
}

grep -aq "KERNEL PANIC\|EXCEPTION" "$SERIAL" && fail "kernel panic or exception"
grep -aqF "wall clock set $OWNED_TIME" "$SERIAL" \
    || fail "netd did not set the wall clock to $OWNED_TIME (qemu exit $qrc)"
grep -aqE "ALL TESTS PASSED" "$SERIAL" || fail "init's Tier-1 suite did not pass"
grep -aqF "SNTP reply $OWNED_TIME" "$FIXTURE_LOG" || fail "the fixture answered no SNTP query"
grep -aqF "DHCP ACK" "$FIXTURE_LOG" || fail "the fixture answered no DHCP request"

echo "--- netd and the fixture ---"
grep -a "wall clock set\|\[ntp-wire\]" "$SERIAL" "$FIXTURE_LOG" 2>/dev/null
echo "PASS: netd set the wall clock from SNTP; init's suite passed"
exit 0
