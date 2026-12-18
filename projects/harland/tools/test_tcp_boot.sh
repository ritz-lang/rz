#!/bin/bash
# Boot Harland with /bin/netd owning a NIC behind the IOMMU and a host
# fixture that is the guest's DHCP server, ARP peer and TCP peer. Runs
# tier1's tcp_test as /bin/init: it drives libnet's TcpStream against
# tools/tcp_wire.py and prints a PASS line per check (docs/TCP.md).
#
#   bash projects/harland/tools/test_tcp_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the ELFs the last run built
#   KEEP_WORK=DIR ...         keep the serial and fixture logs there
#   NIC=virtio|e1000e         one NIC (default: both, in turn)
#   SERVE_MODE=clients|flood|both
#                             the passive-open checks (default: both)
#   BULK_LOSS=P BULK_CORRUPT=P BULK_DUP=P BULK_REORDER=P BULK_REORDER_MS=MS
#   BULK_DELAY_MS=MS BULK_JITTER_MS=MS BULK_SEED=N
#                             the bulk port's faults in tools/lossy_proxy.py
#                             (P a probability per frame; defaults below)
#
# The guest's NIC talks to tools/lossy_proxy.py, which passes every frame
# to the fixture and back; only the bulk port's TCP frames meet faults.
#
# First, without booting: tools/check_hot_path.py finds no indirect call on
# netd's packet path.
#
# Checks per NIC:
#   echo     1 MiB written and read back, byte for byte
#   http     a 200 GET of the fixture; the guest's hex body sha256s to the
#            fixture's own body file
#   reset    a peer RST is NetError.Reset
#   refused  a closed port is NetError.Refused
#   timeout  an off-link peer gives up with NetError.TimedOut
#   bulk     16 MiB up and 16 MiB down through the lossy proxy, every byte
#            checked at both ends; the fixture logs each direction's rate
#   <check> table, after echo, http, reset, refused and timeout: netd's table
#            holds no connection still in use (TIME_WAIT aside)
#
# Passive open, tier1's tcp_serve_test as /bin/init:
#   clients  20 real host clients reach a guest echo server through QEMU's
#            user-network hostfwd; each round-trips 64 KiB and checks it.
#   flood    the dgram fixture sends 1000 raw SYNs from distinct ports,
#            abandons the half-opens with RSTs, then makes a normal
#            connect and echoes it. The guest stays responsive throughout.
#   Both end with a DONE sentinel; the guest then checks netd's connection
#   table is empty before it prints PASS and powers off.
# fail on a KERNEL PANIC or EXCEPTION, or any missing line.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
ROOT_DIR="$(cd "$PROJECTS_DIR/.." && pwd)"
GUEST_MAC="52:54:00:12:34:56"
SERVE_PORT=7004                 # tcp_serve_test listens here
BULK_PORT=7004                  # the fixture's bulk service; the proxy faults it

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
. "$SCRIPT_DIR/accel.sh"
accel_setup
NIC="${NIC:-both}"
SERVE_MODE="${SERVE_MODE:-both}"
BULK_LOSS="${BULK_LOSS:-0.005}"
BULK_CORRUPT="${BULK_CORRUPT:-0.002}"
BULK_DUP="${BULK_DUP:-0.005}"
BULK_REORDER="${BULK_REORDER:-0.005}"
BULK_REORDER_MS="${BULK_REORDER_MS:-5}"
BULK_DELAY_MS="${BULK_DELAY_MS:-1}"
BULK_JITTER_MS="${BULK_JITTER_MS:-0}"
BULK_SEED="${BULK_SEED:-5152}"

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

# netd's packet path makes no indirect call (docs/NETWORK_FASTPATH.md
# section 2): its IR, followed from every NetSvc pass.
python3 "$HARLAND_DIR/tools/check_hot_path.py" || { echo "FAIL: netd's packet path reaches an indirect call, or its IR did not build"; exit 1; }

WORK="$(mktemp -d)"
trap '[ -n "${KEEP_WORK:-}" ] && cp "$WORK"/*.log "$WORK"/*.out "$WORK"/body-* "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
mkdir -p "$WORK/bin" "$WORK/test" "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$STAGE" stage --no-build "$WORK/bin" "$WORK/test" || { echo "FAIL: staging failed"; exit 1; }
[ -f "$WORK/test/tcp_test.elf" ] || { echo "FAIL: tcp_test.elf was not staged"; exit 1; }
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$WORK/bin" --test-dir "$WORK/test" \
    --init tcp_test --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$WORK/bin" --test-dir "$WORK/test" \
    --init tcp_serve_test --output "$WORK/initramfs-serve.qcow2" >/dev/null || { echo "FAIL: mkinitramfs (serve) failed"; exit 1; }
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

    local proxy_log="$WORK/proxy-$name.log"
    read -r QEMU_PORT PROXY_QEMU_SIDE PROXY_WIRE_SIDE WIRE_PORT < <(python3 -I -c '
import socket
s = [socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in range(4)]
for x in s: x.bind(("127.0.0.1", 0))
print(*(x.getsockname()[1] for x in s))')

    python3 -I "$SCRIPT_DIR/tcp_wire.py" --listen "$WIRE_PORT" --qemu "$PROXY_WIRE_SIDE" \
        --body-out "$body" --log "$fixture_log" >"$WORK/fixture-$name.out" 2>&1 &
    local fixture=$!
    python3 -I "$SCRIPT_DIR/lossy_proxy.py" \
        --qemu-side "$PROXY_QEMU_SIDE" --qemu "$QEMU_PORT" \
        --wire-side "$PROXY_WIRE_SIDE" --wire "$WIRE_PORT" \
        --tcp-port "$BULK_PORT" --seed "$BULK_SEED" --loss "$BULK_LOSS" \
        --corrupt "$BULK_CORRUPT" --dup "$BULK_DUP" --reorder "$BULK_REORDER" \
        --reorder-ms "$BULK_REORDER_MS" --delay-ms "$BULK_DELAY_MS" \
        --jitter-ms "$BULK_JITTER_MS" --log "$proxy_log" >"$WORK/proxy-$name.out" 2>&1 &
    local proxy=$!

    echo "=== Boot ($name): netd + tcp_test on $nic_dev"
    timeout "$(accel_timeout "${BOOT_TIMEOUT:-900}")" qemu-system-x86_64 -audio none \
        -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
        -smp 2 -m 2G \
        -device intel-iommu,intremap=on,eim=on \
        -display none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" \
        -drive "format=raw,file=fat:rw:$WORK/esp" \
        -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
        -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
        -device "$nic_dev" \
        -netdev "dgram,id=nic0,local.type=inet,local.host=127.0.0.1,local.port=$QEMU_PORT,remote.type=inet,remote.host=127.0.0.1,remote.port=$PROXY_QEMU_SIDE" \
        -serial "file:$serial" >"$WORK/qemu-$name.err" 2>&1
    local qrc=$?
    kill "$fixture" "$proxy" 2>/dev/null
    wait "$fixture" "$proxy" 2>/dev/null

    local ok=1
    fail() { echo "FAIL ($name): $*"; ok=0; }
    grep -aq "KERNEL PANIC\|EXCEPTION" "$serial" && fail "kernel panic or exception"
    for check in echo bulk http reset refused timeout \
        "echo table" "http table" "reset table" "refused table" "timeout table"; do
        grep -aqF "[tcp_test] $check PASS" "$serial" || fail "guest did not report $check PASS"
    done
    grep -aqF "[tcp_test] ALL PASSED" "$serial" || fail "the guest did not finish ALL PASSED (qemu exit $qrc)"
    grep -aqF "DHCP ACK" "$fixture_log" || fail "the fixture saw no DHCP request"
    grep -aqF "tcp connect port 7000" "$fixture_log" || fail "no echo connection"
    grep -aqF "echo done 1048576 bytes" "$fixture_log" || fail "the echo did not complete 1 MiB"
    grep -aqE "http served [0-9]+ bytes" "$fixture_log" || fail "no HTTP response"
    grep -aqF "rst mid-stream" "$fixture_log" || fail "no mid-stream RST"
    grep -aqF "refused port 7003" "$fixture_log" || fail "no refused port"
    grep -aqE "bulk up 16777216 bytes in [0-9]+ ms .* ok" "$fixture_log" || fail "the fixture did not get 16 MiB up intact"
    grep -aqE "bulk down 16777216 bytes in [0-9]+ ms" "$fixture_log" || fail "the fixture did not see 16 MiB down acknowledged"
    grep -aqF "[lossy-proxy] frames" "$proxy_log" || fail "the lossy proxy logged no counters"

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
        echo "PASS ($name): echo, bulk, http sha256, reset, refused, timeout, table empty after each close"
        grep -a "\[tcp_test\]" "$serial"
        grep -a "bulk up\|bulk down" "$fixture_log"
        cat "$proxy_log"
        return 0
    fi
    echo "--- serial (tail, $name) ---"
    tail -n 80 "$serial" 2>/dev/null
    echo "--- fixture ($name) ---"
    cat "$fixture_log" 2>/dev/null
    echo "--- proxy ($name) ---"
    cat "$proxy_log" "$WORK/proxy-$name.out" 2>/dev/null
    return 1
}

# The passive-open boot: tier1's tcp_serve_test as /bin/init listens on
# SERVE_PORT and echoes every accepted stream. In `clients` mode twenty
# real host clients reach it through QEMU's user-network hostfwd; in
# `flood` mode the dgram fixture sends 1000 raw SYNs first, then one
# normal connect. Both finish with a DONE sentinel, after which the guest
# checks netd's connection table is empty and powers off.
run_serve_nic() {
    local name="$1" nic_dev="$2" mode="$3"
    local tag="$name/$mode"
    local serial="$WORK/serve-$name-$mode.log"
    local fixture_log="$WORK/serve-fixture-$name-$mode.log"
    local body="$WORK/serve-body-$name-$mode"
    : > "$serial"
    local netargs=()
    local tool_pid=""
    local trc=0
    if [ "$mode" = clients ]; then
        local hport
        hport=$(python3 -I -c 'import socket
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])')
        # The hostfwd accepts connects before the guest listens, and a SYN
        # that beats the listener is answered with a RST: wait for it.
        python3 -I "$SCRIPT_DIR/tcp_clients.py" --port "$hport" \
            --ready-log "$serial" --ready-line "[tcp_serve_test] listening" \
            >"$fixture_log" 2>&1 &
        tool_pid=$!
        netargs=(-netdev "user,id=nic0,hostfwd=tcp:127.0.0.1:$hport-:$SERVE_PORT" -device "$nic_dev")
    else
        read -r QEMU_PORT WIRE_PORT < <(python3 -I -c '
import socket
s = [socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in range(2)]
for x in s: x.bind(("127.0.0.1", 0))
print(*(x.getsockname()[1] for x in s))')
        python3 -I "$SCRIPT_DIR/tcp_wire.py" --mode flood --listen "$WIRE_PORT" --qemu "$QEMU_PORT" \
            --body-out "$body" --log "$fixture_log" >"$WORK/serve-fixture-$name-$mode.out" 2>&1 &
        tool_pid=$!
        netargs=(-netdev "dgram,id=nic0,local.type=inet,local.host=127.0.0.1,local.port=$QEMU_PORT,remote.type=inet,remote.host=127.0.0.1,remote.port=$WIRE_PORT" -device "$nic_dev")
    fi

    echo "=== Boot ($tag): tcp_serve_test on $nic_dev"
    timeout "$(accel_timeout "${BOOT_TIMEOUT:-300}")" qemu-system-x86_64 -audio none \
        -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
        -smp 2 -m 2G \
        -device intel-iommu,intremap=on,eim=on \
        -display none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" \
        -drive "format=raw,file=fat:rw:$WORK/esp" \
        -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
        -drive "file=$WORK/initramfs-serve.qcow2,format=qcow2,if=none,id=initramfs" \
        "${netargs[@]}" \
        -serial "file:$serial" >"$WORK/qemu-serve-$name-$mode.err" 2>&1
    local qrc=$?
    if [ "$mode" = clients ]; then
        # The sentinel is the last thing the tool does, so it is done or
        # within a second of done when the guest powers off.
        local i
        for i in 1 2 3 4 5; do
            kill -0 "$tool_pid" 2>/dev/null || break
            sleep 1
        done
        kill "$tool_pid" 2>/dev/null
        wait "$tool_pid" 2>/dev/null || trc=$?
    else
        kill "$tool_pid" 2>/dev/null
        wait "$tool_pid" 2>/dev/null
    fi

    local ok=1
    fail() { echo "FAIL ($tag): $*"; ok=0; }
    grep -aq "KERNEL PANIC\|EXCEPTION" "$serial" && fail "kernel panic or exception"
    grep -aqF "[tcp_serve_test] listening" "$serial" || fail "the guest did not listen"
    grep -aqF "[tcp_serve_test] table empty PASS" "$serial" || fail "the table was not empty"
    grep -aqF "[tcp_serve_test] serve PASS" "$serial" || fail "the guest did not report serve PASS"
    grep -aqF "[tcp_serve_test] ALL PASSED" "$serial" || fail "the guest did not finish ALL PASSED (qemu exit $qrc)"
    if [ "$mode" = clients ]; then
        [ "$trc" -eq 0 ] || fail "tcp_clients.py exited $trc"
        grep -aqF "[tcp-clients] 20/20 ok" "$fixture_log" || fail "not all 20 clients verified"
        grep -aqF "[tcp-clients] sentinel ok" "$fixture_log" || fail "no sentinel"
        grep -aqF "[tcp_serve_test] drops_no_listener 0" "$serial" || fail "netd refused a client's SYN before the listener existed"
    else
        grep -aqF "syn flood sent 1000" "$fixture_log" || fail "the flood was not sent"
        grep -aqF "flood normal connect ok" "$fixture_log" || fail "the post-flood connect did not verify"
        grep -aqF "flood sentinel ok" "$fixture_log" || fail "no flood sentinel"
    fi
    if [ -s "$WORK/qemu-serve-$name-$mode.err" ]; then cat "$WORK/qemu-serve-$name-$mode.err"; fi
    if [ "$ok" = 1 ]; then
        echo "PASS ($tag): passive accept, echo, table empty"
        grep -a "\[tcp_serve_test\]" "$serial"
        return 0
    fi
    echo "--- serial (tail, $tag) ---"
    tail -n 100 "$serial" 2>/dev/null
    echo "--- fixture ($tag) ---"
    cat "$fixture_log" 2>/dev/null
    return 1
}

rc=0
if [ "$NIC" = both ] || [ "$NIC" = virtio ]; then
    run_nic virtio "virtio-net-pci,netdev=nic0,mac=$GUEST_MAC,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" || rc=1
    if [ "$SERVE_MODE" = both ] || [ "$SERVE_MODE" = clients ]; then
        run_serve_nic virtio "virtio-net-pci,netdev=nic0,mac=$GUEST_MAC,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" clients || rc=1
    fi
    if [ "$SERVE_MODE" = both ] || [ "$SERVE_MODE" = flood ]; then
        run_serve_nic virtio "virtio-net-pci,netdev=nic0,mac=$GUEST_MAC,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" flood || rc=1
    fi
fi
if [ "$NIC" = both ] || [ "$NIC" = e1000e ]; then
    run_nic e1000e "e1000e,netdev=nic0,mac=$GUEST_MAC,romfile=" || rc=1
    if [ "$SERVE_MODE" = both ] || [ "$SERVE_MODE" = clients ]; then
        run_serve_nic e1000e "e1000e,netdev=nic0,mac=$GUEST_MAC,romfile=" clients || rc=1
    fi
    if [ "$SERVE_MODE" = both ] || [ "$SERVE_MODE" = flood ]; then
        run_serve_nic e1000e "e1000e,netdev=nic0,mac=$GUEST_MAC,romfile=" flood || rc=1
    fi
fi
[ "$rc" -eq 0 ] && echo "PASS: TCP echo, bulk, HTTP, reset, refused, timeout, passive accept and SYN flood on every boot"
exit "$rc"
