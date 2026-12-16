#!/bin/bash
# The inside of test_queue_boot.sh, run as root of a rootless runc
# container's user and network namespaces: a two-queue tap with the
# host's end at 10.0.3.1, udhcpd leasing the guest 10.0.3.15, QEMU on the
# tap with virtio-net multiqueue and RSS, and, once both rperf servers are
# up, the host's rperf measuring each in turn: UDP request/response to the
# stack server (5202) while the queue server holds its pair, then to the
# queue server (5201). Each client's empty datagram ends its server.
#
#   queue_rig.sh WORK TIMEOUT RPERF SECONDS SIZE
#
# WORK holds esp/, initramfs.qcow2 and vars.fd (when the firmware has
# one) and receives serial.log, qemu.log, client-5201.log and
# client-5202.log. RPERF is the Linux rperf. Exit: 0 when both clients ran
# and both servers reported, 1 otherwise.

set -u
WORK="$1"
TIMEOUT="$2"
RPERF="$3"
SECONDS_EACH="$4"
SIZE="$5"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/../../harland" && pwd)"
TAP=rzmq0
HOST_IP=10.0.3.1
GUEST_IP=10.0.3.15

ip link set lo up
ip tuntap add dev "$TAP" mode tap multi_queue || { echo "rig: no multiqueue tap"; exit 1; }
ip addr add "$HOST_IP/24" dev "$TAP"
ip link set "$TAP" up

cat >"$WORK/udhcpd.conf" <<EOF
start $GUEST_IP
end $GUEST_IP
interface $TAP
lease_file $WORK/udhcpd.leases
pidfile $WORK/udhcpd.pid
opt subnet 255.255.255.0
opt router $HOST_IP
opt lease 86400
EOF
: >"$WORK/udhcpd.leases"
busybox udhcpd -f "$WORK/udhcpd.conf" >"$WORK/udhcpd.log" 2>&1 &
DHCPD=$!

. "$HARLAND_DIR/tools/accel.sh"
accel_setup
vars=()
[ -f "$WORK/vars.fd" ] && vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
SERIAL="$WORK/serial.log"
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
    -netdev "tap,id=net0,ifname=$TAP,script=no,downscript=no,queues=2,vhost=off" \
    -device "virtio-net-pci,netdev=net0,mq=on,rss=on,vectors=6,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" \
    -serial "file:$SERIAL" >"$WORK/qemu.log" 2>&1 &
QEMU=$!

# Both servers up: the queue server says so once it holds the pair, the
# stack server once it is bound.
measure() {
    "$RPERF" -c "$GUEST_IP" -p "$1" --rr udp --size "$SIZE" --duration "$SECONDS_EACH" \
        >"$WORK/client-$1.log" 2>&1
}
rc=1
waited=0
while kill -0 "$QEMU" 2>/dev/null && [ "$waited" -lt "$TIMEOUT" ]; do
    grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$SERIAL" && break
    if grep -aq "rperf: queue pair 1 serving udp port 5201" "$SERIAL" \
        && grep -aq "rperf: listening" "$SERIAL"; then
        measure 5202
        measure 5201
        for _ in $(seq 1 30); do
            grep -aq "rperf: queue served" "$SERIAL" \
                && grep -aq "rperf: rr server udp count" "$SERIAL" && rc=0 && break
            sleep 1
        done
        break
    fi
    sleep 1
    waited=$((waited + 1))
done
[ "$waited" -ge "$TIMEOUT" ] && echo "rig: the servers were not up within ${TIMEOUT}s" >"$WORK/rig.log"
kill "$QEMU" "$DHCPD" 2>/dev/null
wait "$QEMU" 2>/dev/null
exit "$rc"
