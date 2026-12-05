#!/bin/bash
# Run rperf's four directions and write the evidence under $SCRATCH.
#
# Linux loopback is two fixed-size runs against 127.0.0.1. The Harland
# directions boot a real guest (netd + rperf as /bin/init) the way
# projects/harland/tools/test_tcp_boot.sh does: virtio-net behind the
# IOMMU, OVMF, user-net hostfwd for Linux→Harland, user-net's 10.0.2.2
# gateway for Harland→Linux, and two tap guests on a bridge with vhost
# for Harland→Harland. vhost starts only when the guest programs RX
# before the first DRIVER_OK.
#
#   bash projects/rperf/tools/cross.sh /path/to/scratch
#
# A QEMU or kernel image that cannot start is recorded in
# $SCRATCH/qemu-launch.log and the guest directions stop there.

set -u

SCRATCH="${1:-}"
if [ -z "$SCRATCH" ]; then
    echo "usage: cross.sh SCRATCH" >&2
    exit 2
fi
mkdir -p "$SCRATCH"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/../../.." && pwd)"
HARLAND_DIR="$ROOT_DIR/projects/harland"
RPERF_DIR="$ROOT_DIR/projects/rperf"
LINUX_BIN="${LINUX_BIN:-$RPERF_DIR/build/debug/rperf}"
GUEST_ELF="${GUEST_ELF:-$RPERF_DIR/build/debug/rperf.harland.elf}"
KERNEL_ELF="$HARLAND_DIR/build/debug/harland.elf"
LOADER_EFI="$HARLAND_DIR/build/debug/BOOTX64.EFI"
NETD_ELF="${NETD_ELF:-$HARLAND_DIR/system/build/debug/netd.elf}"
N_LINUX="${N_LINUX:-2097152}"
N_CROSS="${N_CROSS:-1048576}"
BOOT_TIMEOUT="${BOOT_TIMEOUT:-600}"
PORT=5201

fail() { echo "FAIL: $*" >&2; exit 1; }

# The summary line's byte count is `want`, and its rate is bytes*8*1000/ms.
check_summary() {
    local file="$1" want="$2" label="$3"
    python3 - "$file" "$want" "$label" <<'PY' || exit 1
import re, sys
path, want_s, label = sys.argv[1], sys.argv[2], sys.argv[3]
text = open(path, "rb").read().decode("utf-8", "replace")
found = re.findall(r"rperf: (\d+) bytes (\d+)\.(\d{3}) s (\d+) bits/sec", text)
if not found:
    print(f"FAIL: {label} has no summary in {path}", file=sys.stderr)
    sys.exit(1)
b_s, whole_s, frac_s, bits_s = found[-1]
b, whole, frac, bits = int(b_s), int(whole_s), int(frac_s), int(bits_s)
ms = whole * 1000 + frac
want = int(want_s)
if b != want:
    print(f"FAIL: {label} moved {b} bytes, wanted {want}", file=sys.stderr)
    sys.exit(1)
if ms < 1 or bits != b * 8 * 1000 // ms:
    print(f"FAIL: {label} rate {bits} is not {b}*8*1000/{ms}", file=sys.stderr)
    sys.exit(1)
print(f"ok {label}: {b} bytes {whole}.{frac_s} s {bits} bits/sec")
PY
}

linux_loopback() {
    local i="$1"
    local dir="$SCRATCH/linux-loopback-$i"
    mkdir -p "$dir"
    local port=15201
    "$LINUX_BIN" -s -p "$port" >"$dir/server.out" 2>"$dir/server.err" &
    local server=$!
    local n
    for n in $(seq 1 50); do
        if grep -q "rperf: listening" "$dir/server.out"; then
            break
        fi
        if ! kill -0 "$server" 2>/dev/null; then
            fail "linux server exited before listening (run $i)"
        fi
        sleep 0.1
    done
    grep -q "rperf: listening" "$dir/server.out" || fail "linux server did not listen (run $i)"
    "$LINUX_BIN" -c 127.0.0.1 -p "$port" -n "$N_LINUX" >"$dir/client.out" 2>"$dir/client.err"
    local crc=$?
    wait "$server" || fail "linux server failed (run $i)"
    [ "$crc" -eq 0 ] || fail "linux client failed (run $i)"
    check_summary "$dir/server.out" "$N_LINUX" "linux server run $i"
    check_summary "$dir/client.out" "$N_LINUX" "linux client run $i"
}

setup_error() { echo "SETUP ERROR: $*" | tee "$SCRATCH/qemu-launch.log" >&2; exit 1; }

if [ -z "${ACCEL:-}" ]; then
    # shellcheck disable=SC1091
    . "$HARLAND_DIR/tools/accel.sh"
    detect_accel || setup_error "could not choose a QEMU accelerator"
fi
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    OVMF_CODE=""
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "$OVMF_CODE" ] || setup_error "OVMF firmware not found"
fi
command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v qemu-img >/dev/null || setup_error "qemu-img not found"

for f in "$LINUX_BIN" "$GUEST_ELF" "$KERNEL_ELF" "$LOADER_EFI" "$NETD_ELF"; do
    [ -f "$f" ] || setup_error "not built: $f"
done

if [ "${ONLY:-all}" = "all" ]; then
echo "=== linux loopback ==="
linux_loopback 1
linux_loopback 2
fi

# One guest image: /bin/netd and rperf as /bin/init. The command is the
# ESP file harland/cmdline, which PID 1 reads because it is started with
# an empty argv.
make_image() {
    local dest="$1" cmdline="$2"
    mkdir -p "$dest/bin" "$dest/esp/EFI/BOOT" "$dest/esp/harland"
    cp "$NETD_ELF" "$dest/bin/netd.elf"
    cp "$GUEST_ELF" "$dest/bin/rperf.elf"
    python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$dest/bin" --init rperf \
        --output "$dest/initramfs.qcow2" >"$dest/mkinitramfs.log" 2>&1 \
        || setup_error "mkinitramfs failed (see $dest/mkinitramfs.log)"
    cp "$LOADER_EFI" "$dest/esp/EFI/BOOT/BOOTX64.EFI"
    cp "$KERNEL_ELF" "$dest/esp/harland/kernel.elf"
    printf '%s\n' "$cmdline" > "$dest/esp/harland/cmdline"
}

# Launch one guest. exec so the background pid is `timeout`, which
# forwards a signal to qemu. The caller redirects qemu's own stderr.
boot_guest() {
    local dest="$1" serial="$2" nic_args_file="$3"
    echo "qemu-system-x86_64 -accel $ACCEL"
    # shellcheck disable=SC2046
    exec timeout "$BOOT_TIMEOUT" qemu-system-x86_64 -audio none \
        -machine q35,kernel-irqchip=split -accel "$ACCEL" \
        -cpu Haswell-v1 -smp 2 -m 2G \
        -device intel-iommu,intremap=on,eim=on \
        -display none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" \
        -drive "format=raw,file=fat:rw:$dest/esp" \
        -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
        -drive "file=$dest/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
        $(cat "$nic_args_file") \
        -serial "file:$serial"
}

wait_serial() {
    local serial="$1" text="$2" secs="$3"
    local i
    for i in $(seq 1 "$secs"); do
        if grep -aqF "$text" "$serial"; then
            return 0
        fi
        sleep 1
    done
    return 1
}

launch_fail() {
    echo "FAIL: $*" | tee "$SCRATCH/qemu-launch.log" >&2
    exit 1
}

if [ "${ONLY:-all}" = "all" ]; then
echo "=== linux to harland ==="
L2H="$SCRATCH/l2h"
make_image "$L2H" "-- -s -p $PORT"
HPORT=$(python3 -c 'import socket
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])
s.close()')
NICF="$L2H/nic.args"
printf '%s\n' "-netdev user,id=nic0,hostfwd=tcp:127.0.0.1:${HPORT}-:${PORT} -device virtio-net-pci,netdev=nic0,mac=52:54:00:12:34:56,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" > "$NICF"
: > "$L2H/serial.log"
boot_guest "$L2H" "$L2H/serial.log" "$NICF" >"$L2H/qemu.err" 2>&1 &
QPID=$!
if ! wait_serial "$L2H/serial.log" "rperf: listening" 360; then
    if ! kill -0 "$QPID" 2>/dev/null; then
        {
            echo "QEMU exited before the guest listened"
            echo "--- qemu stderr ---"
            cat "$L2H/qemu.err" 2>/dev/null
            echo "--- serial ---"
            cat "$L2H/serial.log" 2>/dev/null
        } > "$SCRATCH/qemu-launch.log"
        wait "$QPID" 2>/dev/null || true
        exit 1
    fi
    kill "$QPID" 2>/dev/null || true
    wait "$QPID" 2>/dev/null || true
    {
        echo "guest booted but never listened"
        echo "--- qemu stderr ---"
        cat "$L2H/qemu.err" 2>/dev/null
        echo "--- serial (tail) ---"
        tail -c 8000 "$L2H/serial.log" 2>/dev/null
    } > "$SCRATCH/cross-l2h.log"
    fail "linux to harland: guest never listened"
fi
"$LINUX_BIN" -c 127.0.0.1 -p "$HPORT" -n "$N_CROSS" >"$L2H/client.out" 2>"$L2H/client.err" || {
    kill "$QPID" 2>/dev/null || true
    wait "$QPID" 2>/dev/null || true
    fail "linux to harland: host client failed"
}
wait "$QPID" || true
{
    echo "=== guest serial ==="
    cat "$L2H/serial.log"
    echo "=== host client ==="
    cat "$L2H/client.out"
    echo "=== host client stderr ==="
    cat "$L2H/client.err"
} > "$SCRATCH/cross-l2h.log"
check_summary "$L2H/serial.log" "$N_CROSS" "harland server"
check_summary "$L2H/client.out" "$N_CROSS" "linux client to harland"
fi

if [ "${ONLY:-all}" = "all" ]; then
echo "=== harland to linux ==="
H2L="$SCRATCH/h2l"
make_image "$H2L" "-- -c 10.0.2.2 -p $PORT -n $N_CROSS"
"$LINUX_BIN" -s -p "$PORT" >"$H2L/server.out" 2>"$H2L/server.err" &
SERVER=$!
for n in $(seq 1 50); do
    grep -q "rperf: listening" "$H2L/server.out" && break
    sleep 0.1
done
grep -q "rperf: listening" "$H2L/server.out" || { kill "$SERVER"; fail "host server did not listen"; }
printf '%s\n' "-netdev user,id=nic0 -device virtio-net-pci,netdev=nic0,mac=52:54:00:12:34:56,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" > "$H2L/nic.args"
: > "$H2L/serial.log"
boot_guest "$H2L" "$H2L/serial.log" "$H2L/nic.args" >"$H2L/qemu.err" 2>&1 &
QPID=$!
if ! wait_serial "$H2L/serial.log" "bits/sec" 360; then
    if ! kill -0 "$QPID" 2>/dev/null; then
        {
            echo "QEMU exited before the guest reported a summary"
            echo "--- qemu stderr ---"
            cat "$H2L/qemu.err" 2>/dev/null
            echo "--- serial ---"
            cat "$H2L/serial.log" 2>/dev/null
        } > "$SCRATCH/qemu-launch.log"
        kill "$SERVER" 2>/dev/null || true
        wait "$QPID" "$SERVER" 2>/dev/null || true
        exit 1
    fi
fi
wait "$QPID" || true
wait "$SERVER" || true
{
    echo "=== guest serial ==="
    cat "$H2L/serial.log"
    echo "=== host server ==="
    cat "$H2L/server.out"
    echo "=== host server stderr ==="
    cat "$H2L/server.err"
} > "$SCRATCH/cross-h2l.log"
check_summary "$H2L/serial.log" "$N_CROSS" "harland client"
check_summary "$H2L/server.out" "$N_CROSS" "linux server from harland"
fi

echo "=== harland to harland ==="
HH="$SCRATCH/hh"
make_image "$HH/server" "-- -s -p $PORT"
# The client image is the same binaries with a different command line.
mkdir -p "$HH/client/bin" "$HH/client/esp/EFI/BOOT" "$HH/client/esp/harland"
cp "$HH/server/initramfs.qcow2" "$HH/client/initramfs.qcow2"
cp "$LOADER_EFI" "$HH/client/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$HH/client/esp/harland/kernel.elf"
printf '%s\n' "-- -c 10.0.2.15 -p $PORT -n $N_CROSS" > "$HH/client/esp/harland/cmdline"
# Tap and vhost between the two guests. DHCP and the gateway stay on
# the bridge, at 10.0.2.15, 10.0.2.16 and 10.0.2.2. vhost-net does not
# start on a dgram socket, and a 4 KiB private-domain leaf makes this
# path slower than dgram; the kernel maps a whole 4 MiB pool as 2 MiB
# leaves. No address translation service and no caching mode.
h2h_down() {
    if [ -n "${HH:-}" ] && [ -f "$HH/dnsmasq.pid" ]; then
        sudo -n kill "$(cat "$HH/dnsmasq.pid")" 2>/dev/null || true
        rm -f "$HH/dnsmasq.pid"
    fi
    sudo -n ip link del rperfbr 2>/dev/null || true
    sudo -n ip link del rperfs 2>/dev/null || true
    sudo -n ip link del rperfc 2>/dev/null || true
}
trap h2h_down EXIT
h2h_down
sudo -n ip tuntap add dev rperfs mode tap user "$(id -un)" || fail "tap rperfs"
sudo -n ip tuntap add dev rperfc mode tap user "$(id -un)" || fail "tap rperfc"
sudo -n ip link add rperfbr type bridge || fail "bridge rperfbr"
sudo -n ip link set rperfs master rperfbr || fail "enslave rperfs"
sudo -n ip link set rperfc master rperfbr || fail "enslave rperfc"
sudo -n ip link set rperfs mtu 65521 || fail "mtu rperfs"
sudo -n ip link set rperfc mtu 65521 || fail "mtu rperfc"
sudo -n ip link set rperfbr mtu 65521 || fail "mtu rperfbr"
sudo -n ip addr add 10.0.2.2/24 dev rperfbr || fail "addr rperfbr"
sudo -n ip link set rperfs up || fail "up rperfs"
sudo -n ip link set rperfc up || fail "up rperfc"
sudo -n ip link set rperfbr up || fail "up rperfbr"
sudo -n sysctl -w net.bridge.bridge-nf-call-iptables=0 >/dev/null 2>&1 || true
sudo -n /usr/sbin/dnsmasq \
    --interface=rperfbr --bind-interfaces --except-interface=lo --port=0 \
    --dhcp-range=10.0.2.15,10.0.2.16,255.255.255.0,1h \
    --dhcp-host=52:54:00:12:34:56,10.0.2.15 \
    --dhcp-host=52:54:00:12:34:57,10.0.2.16 \
    --dhcp-option=option:router,10.0.2.2 \
    --no-resolv --no-hosts \
    --pid-file="$HH/dnsmasq.pid" --dhcp-leasefile="$HH/leases" \
    --log-facility="$HH/dnsmasq.log" || fail "dnsmasq did not start"
echo "topology: vhost-tap" >"$HH/bridge.log"
# host_mtu is the largest IP packet one 32768-byte virtio buffer holds
# (buffer less the virtio-net and Ethernet headers: 32742). User-net
# guests stay at 1500.
printf '%s\n' "-netdev tap,id=nic0,ifname=rperfs,script=no,downscript=no,vhost=on -device virtio-net-pci,netdev=nic0,mac=52:54:00:12:34:56,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on,host_mtu=32742" > "$HH/server/nic.args"
printf '%s\n' "-netdev tap,id=nic0,ifname=rperfc,script=no,downscript=no,vhost=on -device virtio-net-pci,netdev=nic0,mac=52:54:00:12:34:57,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on,host_mtu=32742" > "$HH/client/nic.args"
: > "$HH/server/serial.log"
: > "$HH/client/serial.log"
boot_guest "$HH/server" "$HH/server/serial.log" "$HH/server/nic.args" >"$HH/server/qemu.err" 2>&1 &
QSERVER=$!
if ! wait_serial "$HH/server/serial.log" "rperf: listening" 360; then
    kill "$QSERVER" 2>/dev/null || true
    wait "$QSERVER" 2>/dev/null || true
    if ! grep -aq . "$HH/server/serial.log"; then
        {
            echo "QEMU exited before the server guest produced serial output"
            echo "--- qemu stderr ---"
            cat "$HH/server/qemu.err" 2>/dev/null
        } > "$SCRATCH/qemu-launch.log"
        exit 1
    fi
    {
        echo "server guest never listened"
        echo "--- bridge ---"
        cat "$HH/bridge.log" 2>/dev/null
        echo "--- serial (tail) ---"
        tail -c 8000 "$HH/server/serial.log" 2>/dev/null
        echo "--- qemu stderr ---"
        cat "$HH/server/qemu.err" 2>/dev/null
    } > "$SCRATCH/harland-harland.log"
    fail "harland to harland: server never listened"
fi
boot_guest "$HH/client" "$HH/client/serial.log" "$HH/client/nic.args" >"$HH/client/qemu.err" 2>&1 &
QCLIENT=$!
wait "$QCLIENT" || true
wait "$QSERVER" || true
{
    echo "=== server serial ==="
    cat "$HH/server/serial.log"
    echo "=== client serial ==="
    cat "$HH/client/serial.log"
    echo "=== bridge ==="
    cat "$HH/bridge.log"
} > "$SCRATCH/harland-harland.log"
check_summary "$HH/server/serial.log" "$N_CROSS" "harland server guest"
check_summary "$HH/client/serial.log" "$N_CROSS" "harland client guest"
echo "PASS: four directions"
