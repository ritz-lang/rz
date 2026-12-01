#!/bin/bash
# Boot Harland with /bin/netd owning a NIC behind the IOMMU and a host
# fixture that is the guest's DHCP server, ARP peer and TCP peer. Runs
# indium's tcp_test as /bin/init: it drives libnet's TcpStream against
# tools/tcp_wire.py and prints a PASS line per check (docs/TCP.md).
#
#   bash projects/harland/tools/test_tcp_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the ELFs the last run built
#   KEEP_WORK=DIR ...         keep the serial and fixture logs there
#   NIC=virtio|e1000e         one NIC (default: both, in turn)
#
# Checks per NIC:
#   echo     1 MiB written and read back, byte for byte
#   http     a 200 GET of the fixture; the guest's hex body sha256s to the
#            fixture's own body file
#   reset    a peer RST is NetError.Reset
#   refused  a closed port is NetError.Refused
#   timeout  an off-link peer gives up with NetError.TimedOut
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
OVMF_VARS=""
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then OVMF_VARS="$p"; break; fi
done
if [ -z "${ACCEL:-}" ]; then
    if [ -r /dev/kvm ] && [ -w /dev/kvm ]; then ACCEL=kvm; else ACCEL=tcg; fi
fi
NIC="${NIC:-both}"

STAGE="$PROJECTS_DIR/indium/tools/stage_initramfs.sh"
if [ "${SKIP_BUILD:-0}" != "1" ]; then
    (cd "$ROOT_DIR" && ./rz build harland) || { echo "FAIL: building harland"; exit 1; }
    (cd "$ROOT_DIR" && ./rz build projects/indium) || { echo "FAIL: building indium"; exit 1; }
    bash "$STAGE" --build-only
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
trap '[ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$WORK"/body-* "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
mkdir -p "$WORK/bin" "$WORK/test" "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
bash "$STAGE" --no-build "$WORK/bin" "$WORK/test" || { echo "FAIL: staging failed"; exit 1; }
[ -f "$WORK/test/tcp_test.elf" ] || { echo "FAIL: tcp_test.elf was not staged"; exit 1; }
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$WORK/bin" --test-dir "$WORK/test" \
    --init tcp_test --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"

# sha256 of the hex body line the guest printed, or empty.
body_sha256() {
    local line="$1"
    local hex
    hex=$(printf '%s\n' "$line" | awk '{print $NF}')
    python3 -I -c 'import binascii, hashlib, sys
print(hashlib.sha256(binascii.unhexlify(sys.argv[1])).hexdigest())' "$hex"
}

run_nic() {
    local name="$1" nic_dev="$2"
    local serial="$WORK/$name.log"
    local fixture_log="$WORK/fixture-$name.log"
    local body="$WORK/body-$name"
    : > "$serial"

    read -r QEMU_PORT WIRE_PORT < <(python3 -I -c '
import socket
s = [socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in range(2)]
for x in s: x.bind(("127.0.0.1", 0))
print(*(x.getsockname()[1] for x in s))')

    python3 -I "$SCRIPT_DIR/tcp_wire.py" --listen "$WIRE_PORT" --qemu "$QEMU_PORT" \
        --body-out "$body" --log "$fixture_log" >"$WORK/fixture-$name.out" 2>&1 &
    local fixture=$!

    echo "=== Boot ($name): netd + tcp_test on $nic_dev"
    timeout "${BOOT_TIMEOUT:-300}" qemu-system-x86_64 \
        -machine q35,kernel-irqchip=split -accel "$ACCEL" \
        -cpu Haswell-v1 -smp 2 -m 2G \
        -device intel-iommu,intremap=on,eim=on \
        -display none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" \
        -drive "format=raw,file=fat:rw:$WORK/esp" \
        -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
        -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
        -device "$nic_dev" \
        -netdev "dgram,id=nic0,local.type=inet,local.host=127.0.0.1,local.port=$QEMU_PORT,remote.type=inet,remote.host=127.0.0.1,remote.port=$WIRE_PORT" \
        -serial "file:$serial" >"$WORK/qemu-$name.err" 2>&1
    local qrc=$?
    kill "$fixture" 2>/dev/null
    wait "$fixture" 2>/dev/null

    local ok=1
    fail() { echo "FAIL ($name): $*"; ok=0; }
    grep -aq "KERNEL PANIC\|EXCEPTION" "$serial" && fail "kernel panic or exception"
    for check in echo http reset refused timeout; do
        grep -aqF "[tcp_test] $check PASS" "$serial" || fail "guest did not report $check PASS"
    done
    grep -aqF "[tcp_test] ALL PASSED" "$serial" || fail "the guest did not finish ALL PASSED (qemu exit $qrc)"
    grep -aqF "DHCP ACK" "$fixture_log" || fail "the fixture saw no DHCP request"
    grep -aqF "tcp connect port 7000" "$fixture_log" || fail "no echo connection"
    grep -aqF "echo done 1048576 bytes" "$fixture_log" || fail "the echo did not complete 1 MiB"
    grep -aqE "http served [0-9]+ bytes" "$fixture_log" || fail "no HTTP response"
    grep -aqF "rst mid-stream" "$fixture_log" || fail "no mid-stream RST"
    grep -aqF "refused port 7003" "$fixture_log" || fail "no refused port"

    # The HTTP body is sha256'd on the wire against the fixture's own file.
    local line
    line=$(grep -aoE '\[tcp_test\] http body [0-9]+ [0-9a-f]+' "$serial" | tail -1)
    if [ -z "$line" ]; then
        fail "the guest printed no HTTP body"
    else
        local n hex want got
        n=$(printf '%s\n' "$line" | awk '{print $4}')
        hex=$(printf '%s\n' "$line" | awk '{print $5}')
        want=$(sha256sum "$body" | awk '{print $1}')
        got=$(body_sha256 "$line") || got=""
        if [ "$n" != "$(stat -c %s "$body")" ]; then
            fail "HTTP body length $n, fixture $(stat -c %s "$body")"
        fi
        if [ "$got" != "$want" ]; then
            fail "HTTP body sha256 $got, fixture $want"
        fi
    fi

    if [ -s "$WORK/qemu-$name.err" ]; then cat "$WORK/qemu-$name.err"; fi
    if [ "$ok" = 1 ]; then
        echo "PASS ($name): echo, http sha256, reset, refused, timeout"
        grep -a "\[tcp_test\]" "$serial"
        return 0
    fi
    echo "--- serial (tail, $name) ---"
    tail -n 80 "$serial" 2>/dev/null
    echo "--- fixture ($name) ---"
    cat "$fixture_log" 2>/dev/null
    return 1
}

rc=0
if [ "$NIC" = both ] || [ "$NIC" = virtio ]; then
    run_nic virtio "virtio-net-pci,netdev=nic0,mac=$GUEST_MAC,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" || rc=1
fi
if [ "$NIC" = both ] || [ "$NIC" = e1000e ]; then
    run_nic e1000e "e1000e,netdev=nic0,mac=$GUEST_MAC,romfile=" || rc=1
fi
[ "$rc" -eq 0 ] && echo "PASS: TCP echo, HTTP, reset, refused and timeout on every boot"
exit "$rc"
