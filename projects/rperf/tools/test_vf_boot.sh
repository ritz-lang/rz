#!/bin/bash
# Tier 3 on QEMU (harland docs/NETWORK_FASTPATH.md section 2): two rperf
# UDP servers, each on an SR-IOV virtual function of its own with its own
# stack, MAC and DHCP address, both reachable from the host at once.
#
# Boots mode=services with QEMU's 82576 (`-device igb`) on user networking.
# The kernel enables two VFs, each in a DMA domain of its own. svcd starts
# netd, which drives the physical function, and rperf_vf0 and rperf_vf1
# (`-s --rr udp --vf -p 5201`, each holding VF with ASSIGN). Each asks netd
# for a VF; netd has the kernel grant it one (VfGrant) and gives it its MAC
# in the switch; the server brings the VF's queue pair up, links the stack
# into itself and takes a DHCP lease. The host adds a slirp forward to each
# server's address once it is logged (QEMU's monitor), then the Linux rperf
# measures UDP request/response against each in turn. The checks:
#
#   - the kernel granted VF 0 and VF 1, to two processes, and netd gave
#     each a MAC;
#   - the two servers' DHCP addresses differ from each other and from
#     netd's own;
#   - each client finished its run, and the servers answered exactly the
#     requests the clients counted;
#   - no request went through netd. It could have in two ways, and each is a
#     count that must be zero, however many requests the host's load let
#     through. Addressed to netd: on the wire (QEMU's capture of the NIC's
#     netdev, vf_wire.py) every frame of a server's traffic carries its
#     VF's MAC. Copied to netd by the NIC's switch: netd's count of frames
#     for another host's MAC (/sys/net/eth0/rx_otherhost, read by the server
#     before it listens and after its client's stop) does not move;
#   - no panic, exception or kernel complaint.
#
#   bash projects/rperf/tools/test_vf_boot.sh
#   SKIP_BUILD=1 bash ...     consume the existing out/<compiler>/<profile>/ image
#   KEEP_WORK=DIR ...         keep the serial, client and QEMU logs and the capture there
#   RPERF_SECONDS=N ...       each client's run (default 3)
#   RPERF_SIZE=N ...          the request and response size (default 64)
#   OS_PROFILE=release ...    the release image and Linux rperf (matrix.py)
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RPERF_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$RPERF_DIR")"
HARLAND_DIR="$PROJECTS_DIR/harland"
MANIFESTS="$SCRIPT_DIR/fixtures/services_vf"
RPERF_SECONDS="${RPERF_SECONDS:-3}"
RPERF_SIZE="${RPERF_SIZE:-64}"
SERVER_PORT=5201

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

for tool in qemu-system-x86_64 qemu-img python3; do
    command -v "$tool" >/dev/null || setup_error "$tool not found"
done
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi
. "$HARLAND_DIR/tools/accel.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
# The host end is the Linux build, built with the rest by `./rz build --all`
# (or `./rz build rperf`), not by this script.
HOST_RPERF="$RPERF_DIR/build/$OS_PROFILE/rperf"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" "$INITRAMFS_BIN/svcd.elf" \
         "$INITRAMFS_BIN/netd.elf" "$INITRAMFS_BIN/rperf.elf" "$HOST_RPERF"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
QEMU_PID=""
cleanup() {
    [ -n "$QEMU_PID" ] && kill "$QEMU_PID" 2>/dev/null
    [ -n "${KEEP_WORK:-}" ] && { mkdir -p "$KEEP_WORK"; cp "$WORK"/*.log "$WORK"/wire.pcap "$KEEP_WORK"/ 2>/dev/null; }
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
MONITOR="$WORK/monitor.sock"
: >"$SERIAL"
echo "=== Boot: mode=services, two rperf servers each on a VF of its own, ${RPERF_SECONDS}s of UDP rr each"
qemu-system-x86_64 -audio none \
    -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
    -smp 4 -m 2G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot \
    -monitor "unix:$MONITOR,server,nowait" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -device igb,netdev=net0,romfile= \
    -netdev user,id=net0 \
    -object "filter-dump,id=wire,netdev=net0,file=$WORK/wire.pcap,maxlen=128" \
    -serial "file:$SERIAL" >"$WORK/qemu.log" 2>&1 &
QEMU_PID=$!

LOG="$WORK/serial.clean.log"
# LOG from the ready line of the netd svcd started. The kernel's netd serves
# until that one takes the NIC, and a VF it granted goes with it: a server
# that got one so early is started again, and only its second start counts.
SERVED="$WORK/served.log"
clean_log() {
    tr -d '\r' <"$SERIAL" >"$LOG"
    awk '/\[netd\] the NIC is assigned to this process$/ { owned = 1; on = 0; n = 0 }
         owned && /\[netd\] ready: / { on = 1; n = 0 }
         on { line[n++] = $0 }
         END { for (i = 0; i < n; i++) print line[i] }' "$LOG" >"$SERVED"
}
# The servers' addresses, in the order they were logged.
addresses() { clean_log; sed -n 's/^rperf: VF [0-9]* up, MAC [0-9a-f:]*, address \([0-9.]*\)$/\1/p' "$SERVED"; }
listening() { clean_log; grep -ac "^rperf: listening $SERVER_PORT$" "$SERVED"; }

# Both servers leased and listening, QEMU gone, a panic, or the cap.
waited=0
while kill -0 "$QEMU_PID" 2>/dev/null; do
    [ "$(addresses | wc -l)" -ge 2 ] && [ "$(listening)" -ge 2 ] && break
    grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$SERIAL" && break
    [ "$waited" -ge "$TIMEOUT" ] && break
    sleep 1
    waited=$((waited + 1))
done

# One HMP command on QEMU's monitor; its reply on stdout.
monitor() {
    python3 -I - "$MONITOR" "$1" <<'EOF'
import socket, sys, time
s = socket.socket(socket.AF_UNIX)
s.connect(sys.argv[1])
s.settimeout(2)
def drain():
    out = b""
    try:
        while True:
            chunk = s.recv(4096)
            if not chunk:
                break
            out += chunk
    except socket.timeout:
        pass
    return out
drain()
s.sendall(sys.argv[2].encode() + b"\n")
time.sleep(0.3)
sys.stdout.write(drain().decode(errors="replace"))
EOF
}

# A free UDP port on the host's loopback.
free_port() {
    python3 -I -c 'import socket; s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'
}

i=0
for addr in $(addresses | head -n 2); do
    port=$(free_port)
    monitor "hostfwd_add net0 udp:127.0.0.1:$port-$addr:$SERVER_PORT" >"$WORK/monitor-$i.log"
    echo "=== host -> $addr:$SERVER_PORT through 127.0.0.1:$port"
    timeout "$((RPERF_SECONDS + 60))" "$HOST_RPERF" -c 127.0.0.1 -p "$port" --rr udp \
        --size "$RPERF_SIZE" --duration "$RPERF_SECONDS" >"$WORK/client-$i.log" 2>&1
    i=$((i + 1))
done

# Both servers' reports after their clients' stops.
settle=0
while kill -0 "$QEMU_PID" 2>/dev/null && [ "$settle" -lt 30 ]; do
    clean_log
    [ "$(grep -ac '^rperf: netd frames during the run: ' "$SERVED")" -ge 2 ] && break
    sleep 1
    settle=$((settle + 1))
done
kill "$QEMU_PID" 2>/dev/null
wait "$QEMU_PID" 2>/dev/null
QEMU_PID=""
clean_log

ok=1
fail() { echo "FAIL: $*"; ok=0; }

grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG" && fail "kernel exception or panic"
bash "$HARLAND_DIR/tools/kernel_complaints.sh" "$LOG" || ok=0

for vf in 0 1; do
    grep -aqE "^(\[ *[0-9.]+\] )?\[vf\] pid [0-9]+ -> pid [0-9]+: VF $vf," "$SERVED" \
        || fail "the kernel did not grant VF $vf"
    grep -aqE "^\[netd\] vf: VF $vf to pid [0-9]+, MAC " "$SERVED" || fail "netd did not give VF $vf a MAC"
done
pids=$(sed -n 's/^\[netd\] vf: VF [0-9]* to pid \([0-9]*\),.*/\1/p' "$SERVED" | sort -u | wc -l)
[ "$pids" -eq 2 ] || fail "the VFs did not go to two processes ($pids)"

mapfile -t addrs < <(addresses)
netd_addr=$(sed -n 's/^\[netd\] configured \([0-9.]*\)$/\1/p' "$SERVED" | tail -n 1)
if [ "${#addrs[@]}" -ne 2 ]; then
    fail "${#addrs[@]} VF servers took a lease, not 2"
else
    [ "${addrs[0]}" != "${addrs[1]}" ] || fail "both VF servers leased ${addrs[0]}"
    for a in "${addrs[@]}"; do
        [ "$a" != "$netd_addr" ] || fail "a VF server leased netd's own address $a"
    done
fi

# A client's count: its report's `count N`, or empty without a report.
counted() { sed -n 's/^rperf: rr udp size [0-9]* count \([0-9]*\) .*/\1/p' "$WORK/client-$1.log" 2>/dev/null | tail -n 1; }
client_counts=""
for c in 0 1; do
    n=$(counted "$c")
    [ -n "$n" ] || fail "client $c did not report: $(tail -n 3 "$WORK/client-$c.log" 2>/dev/null)"
    client_counts="$client_counts ${n:-none}"
done
server_counts=$(sed -n 's/^rperf: rr server udp count \([0-9]*\)$/\1/p' "$SERVED" | sort -n | tr '\n' ' ')
want_counts=$(printf '%s\n' $client_counts | sort -n | tr '\n' ' ')
[ "$server_counts" = "$want_counts" ] \
    || fail "the servers answered [${server_counts% }], their clients counted [${want_counts% }]"

# The frames netd's stack got for a MAC not its own while each server ran.
otherhost=$(sed -n 's/^rperf: netd frames during the run: .*, otherhost \([0-9-]*\)$/\1/p' "$SERVED")
[ "$(grep -c . <<<"$otherhost")" -eq 2 ] || fail "the servers did not both read netd's counters"
for n in $otherhost; do
    [ "$n" -eq 0 ] || fail "netd received $n frames for another host's MAC while a VF server ran"
done

# Each VF's MAC, its server's address and what that server answered: client
# N measured the Nth address logged.
vfs=()
while read -r mac addr; do
    n=$(counted "${#vfs[@]}")
    vfs+=("$mac,$addr,${n:-0}")
done < <(sed -n 's/^rperf: VF [0-9]* up, MAC \([0-9a-f:]*\), address \([0-9.]*\)$/\1 \2/p' "$SERVED")
python3 -I "$SCRIPT_DIR/vf_wire.py" "$WORK/wire.pcap" "$SERVER_PORT" "${vfs[@]}" || ok=0

if [ "$ok" -eq 0 ]; then
    echo "--- serial (svcd, netd, vf, igb, rperf) ---"
    grep -aE "^\[(svcd|netd|vf|igb|init)\]|^rperf|\[vf\]|\[igb\]" "$LOG" | tail -n 80
    echo "--- serial (tail) ---"
    tail -n 40 "$LOG"
    echo "--- clients, qemu ---"
    cat "$WORK"/client-*.log 2>/dev/null | tail -n 30
    tail -n 20 "$WORK/qemu.log" 2>/dev/null
    exit 1
fi
grep -ah "^rperf: rr udp" "$WORK"/client-*.log
echo "PASS: two rperf servers, each on its own VF with its own stack, leased ${addrs[0]} and ${addrs[1]} (netd ${netd_addr:-none})"
echo "PASS: they answered every request of their clients ($want_counts); netd's frames meanwhile: $(sed -n 's/^rperf: netd frames during the run: //p' "$SERVED" | tr '\n' ';')"
exit 0
