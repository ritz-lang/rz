#!/bin/bash
# Boot Harland with valet as /bin/init and serve it to the host through
# QEMU's user-network hostfwd (host 127.0.0.1:<port> -> guest :80). The
# guest is valet's Harland build (projects/valet/src/harland.ritz) on
# /bin/netd's TCP; the host side is plain curl.
#
#   bash projects/harland/tools/test_valet_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the ELFs the last run built
#   KEEP_WORK=DIR ...         keep the serial log and curl output there
#   NIC=virtio|e1000e         one NIC (default: both, in turn)
#   REQUESTS=N                requests in the throughput run (default 500)
#   RPS_PARALLEL=N            their concurrency (default 4)
#
# Checks per NIC:
#   page      GET / is 200 with Server: valet, Content-Type: text/html, a
#             Content-Length equal to the body, and the page's heading
#   head      HEAD / has the same Content-Length and no body
#   404       GET /missing is 404
#   parallel  50 curls at once (xargs -P 50) all get 200 and the same body
#   rps       REQUESTS curls, RPS_PARALLEL at a time, all 200; requests per
#             second is printed as `valet rps <nic> <n>` (a baseline, not a
#             pass mark)
# fail on a KERNEL PANIC or EXCEPTION, or any failed check.
#
# A burst of 50 SYNs is more than netd admits at once (its half-open cap
# and listen backlog, docs/TCP.md section 2): the rest are dropped, and
# slirp retries each on its own backoff (seconds, doubling). So the
# parallel curls get PARALLEL_TIMEOUT to cover several retries, and the
# rps run uses a concurrency netd admits whole, so it measures the
# server rather than slirp's backoff.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
ROOT_DIR="$(cd "$PROJECTS_DIR/.." && pwd)"
GUEST_MAC="52:54:00:12:34:56"
PARALLEL=50
PARALLEL_TIMEOUT=120
REQUESTS="${REQUESTS:-500}"
RPS_PARALLEL="${RPS_PARALLEL:-4}"
PAGE_HEADING="<h1>valet on Harland</h1>"

setup_error() { echo "SETUP ERROR: $*" >&2; exit 3; }
command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v qemu-img >/dev/null || setup_error "qemu-img not found (qemu-utils)"
command -v python3 >/dev/null || setup_error "python3 not found"
command -v curl >/dev/null || setup_error "curl not found"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi
if [ -z "${ACCEL:-}" ]; then
    if [ -r /dev/kvm ] && [ -w /dev/kvm ]; then ACCEL=kvm; else ACCEL=tcg; fi
fi
NIC="${NIC:-both}"

STAGE="$PROJECTS_DIR/indium/tools/indium_build.py"
if [ "${SKIP_BUILD:-0}" != "1" ]; then
    (cd "$ROOT_DIR" && ./rz build harland) || { echo "FAIL: building harland"; exit 1; }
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
QEMU_PID=""
cleanup() {
    [ -n "$QEMU_PID" ] && kill "$QEMU_PID" 2>/dev/null
    [ -n "${KEEP_WORK:-}" ] && cp -r "$WORK"/*.log "$WORK"/out-* "$KEEP_WORK"/ 2>/dev/null
    rm -rf "$WORK"
}
trap cleanup EXIT
mkdir -p "$WORK/bin" "$WORK/test" "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$STAGE" stage --no-build "$WORK/bin" "$WORK/test" || { echo "FAIL: staging failed"; exit 1; }
[ -f "$WORK/bin/valet.elf" ] || { echo "FAIL: valet.elf was not staged in /bin"; exit 1; }
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$WORK/bin" --test-dir "$WORK/test" \
    --init valet --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"

free_port() {
    python3 -I -c 'import socket
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])'
}

# Wait for `pattern` in the serial log while QEMU runs; false on timeout or exit.
wait_serial() {
    local serial="$1" pattern="$2" secs="$3"
    local i
    for ((i = 0; i < secs * 4; i++)); do
        grep -aqF "$pattern" "$serial" && return 0
        kill -0 "$QEMU_PID" 2>/dev/null || return 1
        sleep 0.25
    done
    return 1
}

run_nic() {
    local name="$1" nic_dev="$2"
    local serial="$WORK/$name.log"
    local out="$WORK/out-$name"
    mkdir -p "$out"
    : > "$serial"
    local port
    port=$(free_port)
    local url="http://127.0.0.1:$port"

    echo "=== Boot ($name): valet as /bin/init on $nic_dev, host port $port"
    timeout "${BOOT_TIMEOUT:-600}" qemu-system-x86_64 \
        -machine q35,kernel-irqchip=split -accel "$ACCEL" \
        -cpu Haswell-v1 -smp 2 -m 2G \
        -device intel-iommu,intremap=on,eim=on \
        -display none -no-reboot -monitor none \
        -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" \
        -drive "format=raw,file=fat:rw:$WORK/esp" \
        -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
        -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
        -netdev "user,id=nic0,hostfwd=tcp:127.0.0.1:$port-:80" -device "$nic_dev" \
        -serial "file:$serial" >"$WORK/qemu-$name.log" 2>&1 &
    QEMU_PID=$!

    local ok=1
    fail() { echo "FAIL ($name): $*"; ok=0; }
    if ! wait_serial "$serial" "[valet] listening on port 80" 240; then
        fail "valet did not listen"
    else
        # page: status, headers and body of GET /.
        local code
        code=$(curl -sS --max-time 20 -D "$out/headers" -o "$out/body" -w '%{http_code}' "$url/") || code="curl-error"
        local length
        length=$(tr -d '\r' < "$out/headers" | awk -F': ' 'tolower($1) == "content-length" {print $2}')
        [ "$code" = 200 ] || fail "GET / answered $code"
        grep -aqiF "Server: valet" "$out/headers" || fail "no Server: valet header"
        grep -aqiF "Content-Type: text/html" "$out/headers" || fail "no Content-Type: text/html"
        [ -n "$length" ] && [ "$length" = "$(stat -c %s "$out/body")" ] \
            || fail "Content-Length $length, body $(stat -c %s "$out/body") bytes"
        grep -aqF "$PAGE_HEADING" "$out/body" || fail "the body is not valet's page"

        # head: the same length, no body.
        code=$(curl -sS --max-time 20 -I -o "$out/head" -w '%{http_code}' "$url/") || code="curl-error"
        [ "$code" = 200 ] || fail "HEAD / answered $code"
        tr -d '\r' < "$out/head" | grep -aqi "^content-length: $length\$" || fail "HEAD's Content-Length is not $length"

        # 404 for a path valet has no page for.
        code=$(curl -sS --max-time 20 -o /dev/null -w '%{http_code}' "$url/missing") || code="curl-error"
        [ "$code" = 404 ] || fail "GET /missing answered $code"

        # parallel: 50 at once, every one 200 with the same body.
        local want
        want=$(sha256sum < "$out/body" | awk '{print $1}')
        seq "$PARALLEL" | xargs -P "$PARALLEL" -I{} sh -c \
            'curl -sS --max-time "$4" -o "$1/par-$2" -w "%{http_code}\n" "$3/" || echo curl-error' _ "$out" {} "$url" "$PARALLEL_TIMEOUT" \
            > "$out/parallel-codes" 2>"$out/parallel-err"
        local good
        good=$(grep -c '^200$' "$out/parallel-codes")
        [ "$good" = "$PARALLEL" ] || fail "parallel: $good of $PARALLEL answered 200 ($(sort "$out/parallel-codes" | uniq -c | tr '\n' ' '))"
        local same
        same=$(for f in "$out"/par-*; do sha256sum < "$f" | awk '{print $1}'; done | grep -c "^$want\$")
        [ "$same" = "$PARALLEL" ] || fail "parallel: $same of $PARALLEL bodies match the page"

        # rps: REQUESTS curls, RPS_PARALLEL at a time.
        local t0 t1
        t0=$(date +%s.%N)
        seq "$REQUESTS" | xargs -P "$RPS_PARALLEL" -I{} \
            curl -sS --max-time 60 -o /dev/null -w '%{http_code}\n' "$url/" > "$out/rps-codes" 2>"$out/rps-err"
        t1=$(date +%s.%N)
        good=$(grep -c '^200$' "$out/rps-codes")
        [ "$good" = "$REQUESTS" ] || fail "rps run: $good of $REQUESTS answered 200"
        echo "valet rps $name $(python3 -I -c 'import sys; print(f"{int(sys.argv[1]) / (float(sys.argv[3]) - float(sys.argv[2])):.1f}")' "$REQUESTS" "$t0" "$t1") ($REQUESTS requests, $RPS_PARALLEL at a time, ACCEL=$ACCEL)"
    fi

    kill "$QEMU_PID" 2>/dev/null
    wait "$QEMU_PID" 2>/dev/null
    QEMU_PID=""
    grep -aq "KERNEL PANIC\|EXCEPTION" "$serial" && fail "kernel panic or exception"
    if [ "$ok" = 1 ]; then
        echo "PASS ($name): page, head, 404, $PARALLEL parallel, $REQUESTS in the rps run"
        return 0
    fi
    echo "--- serial (tail, $name) ---"
    tail -n 60 "$serial" 2>/dev/null
    return 1
}

rc=0
if [ "$NIC" = both ] || [ "$NIC" = virtio ]; then
    run_nic virtio "virtio-net-pci,netdev=nic0,mac=$GUEST_MAC,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on" || rc=1
fi
if [ "$NIC" = both ] || [ "$NIC" = e1000e ]; then
    run_nic e1000e "e1000e,netdev=nic0,mac=$GUEST_MAC,romfile=" || rc=1
fi
[ "$rc" -eq 0 ] && echo "PASS: valet served the page, HEAD, 404 and $PARALLEL parallel curls on every boot"
exit "$rc"
