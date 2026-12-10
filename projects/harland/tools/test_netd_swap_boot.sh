#!/bin/bash
# Boot Harland with virtio-net and the \harland\netd-restart marker, and a
# command line that also says netd-swap. Before init, pid 1 spawns
# /bin/netd_swap, waits until that process has parked in a TCP read, and
# kills netd. The parked read must return "network service gone" instead of
# hanging, and grab must then fetch once netd is back.
#
# The host listens on 127.0.0.1:8088. QEMU's user network maps the guest's
# 10.0.2.2 to that loopback. The first accept is held open (the parked
# read); the second is grab's HTTP GET.
#
#   bash projects/harland/tools/test_netd_swap_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   KEEP_WORK=DIR ...         keep the serial and fixture logs there
#   COMPILER=ritz1 ...        which OS image (default ritz1_bootstrap)
#
# Exit: 0 = the parked read named the error and grab fetched; 1 = a check
# failed; 3 = a required tool is missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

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
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-600}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/netd.elf" \
         "$INITRAMFS_BIN/netd_swap.elf" "$INITRAMFS_BIN/grab.elf" \
         "$INITRAMFS_TEST/hello.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
echo "work: $WORK"
FIXTURE_PID=""
cleanup() {
    [ -n "$FIXTURE_PID" ] && kill "$FIXTURE_PID" 2>/dev/null
    [ -n "${KEEP_WORK:-}" ] && { mkdir -p "$KEEP_WORK"; cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; }
    rm -rf "$WORK"
}
trap cleanup EXIT
mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/initramfs.qcow2" >/dev/null \
    || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
# The restart test (the marker) and the probe (the word). hello is pid 1 so
# the machine powers off once the test has logged its result.
: > "$WORK/esp/harland/netd-restart"
printf '%s\n' "netd-swap init=/test/hello" > "$WORK/esp/harland/cmdline"

vars=()
if [ -n "$OVMF_VARS" ]; then
    cp "$OVMF_VARS" "$WORK/vars.fd"
    vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
fi

# Hold the probe's connection. Answer grab's GET with a short body.
python3 - "$WORK/fixture.log" <<'PY' &
import socket, sys
log_path = sys.argv[1]
def log(line):
    with open(log_path, "a") as f:
        f.write(line + "\n")
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
try:
    s.bind(("127.0.0.1", 8088))
except OSError as e:
    log("bind failed: %s" % e)
    sys.exit(1)
s.listen(8)
log("listening")
held, _ = s.accept()
log("held the parked connection")
conn, _ = s.accept()
log("accepted grab")
data = b""
while b"\r\n\r\n" not in data and len(data) < 8192:
    chunk = conn.recv(1024)
    if not chunk:
        break
    data += chunk
body = b"fetched\n"
resp = (b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(body)) + body
conn.sendall(resp)
conn.close()
log("answered grab")
held.recv(1)
PY
FIXTURE_PID=$!
for _ in 1 2 3 4 5 6 7 8 9 10; do
    grep -q listening "$WORK/fixture.log" 2>/dev/null && break
    if ! kill -0 "$FIXTURE_PID" 2>/dev/null; then
        echo "FAIL: the fixture exited"
        cat "$WORK/fixture.log" 2>/dev/null
        exit 1
    fi
    sleep 0.2
done
grep -q listening "$WORK/fixture.log" || { echo "FAIL: the fixture did not listen"; cat "$WORK/fixture.log"; exit 1; }

SERIAL="$WORK/serial.log"
: > "$SERIAL"
echo "=== Boot: netd-swap, parked read then grab, timeout ${TIMEOUT}s"
timeout "$TIMEOUT" qemu-system-x86_64 -audio none \
    -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
    -smp 4 -m 2G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -device virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,rx_queue_size=1024,iommu_platform=on \
    -netdev user,id=net0 \
    -serial "file:$SERIAL" >"$WORK/qemu.err" 2>&1
rc=$?

ok=1
fail() { echo "FAIL: $*"; ok=0; }
grep -aq "KERNEL PANIC\|EXCEPTION" "$SERIAL" && fail "kernel panic or exception"
grep -aqF "[netd-swap] FAIL" "$SERIAL" && fail "the probe reported FAIL"
grep -aqF "[net-restart] FAIL" "$SERIAL" && fail "the restart test reported FAIL"
grep -aqF "[netd-swap] parked read" "$SERIAL" || fail "the probe never parked on its read"
grep -aqF "[netd-swap] network service gone" "$SERIAL" || fail "the parked read did not return network service gone"
grep -aqF "[netd-swap] grab ok" "$SERIAL" || fail "grab did not fetch after netd returned"
grep -aqF "[net-restart] swap probe passed" "$SERIAL" || fail "the kernel did not reap a passing probe"
if [ "$rc" -eq 124 ]; then
    fail "QEMU timed out"
elif [ "$rc" -eq 3 ]; then
    setup_error "QEMU could not be started"
fi
if [ "$ok" -ne 1 ]; then
    echo "--- serial (tail) ---"
    tail -n 120 "$SERIAL" 2>/dev/null
    echo "--- fixture ---"
    cat "$WORK/fixture.log" 2>/dev/null
    echo "--- qemu ---"
    tail -n 40 "$WORK/qemu.err" 2>/dev/null
    exit 1
fi
echo "PASS: a parked read returned network service gone and grab fetched after netd returned"
exit 0
