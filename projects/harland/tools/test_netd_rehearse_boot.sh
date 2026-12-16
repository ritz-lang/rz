#!/bin/bash
# Boot Harland in mode=services with a virtio-net NIC: svcd starts netd with
# a control page (control = true) and /test/rehearse_check beside it, from
# projects/harland/svc/test/fixtures/services_rehearse. rehearse_check holds
# a TCP connection through netd to the host's echo fixture, then asks svcd
# through /bin/svc (docs/NETD_LIVE_SWAP.md section 4) to:
#
#   - rehearse /bin/netd with a copy of the live state: svcd copies netd's
#     snapshot over the control page, starts the candidate in a job of its
#     own with no device, and its dry run passes, naming the connection it
#     would adopt;
#   - swap netd to /test/netd_bad_tcb, never rehearsed: refused;
#   - rehearse /test/netd_bad_tcb, whose TCB decoder misreads every
#     connection: its dry run fails, naming the state it cannot read;
#   - swap to it again: refused, its rehearsal failed.
#
# The held connection still echoes afterwards: the rehearsals left the live
# netd alone, and netd was started once.
#
#   bash projects/harland/tools/test_netd_rehearse_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   KEEP_WORK=DIR ...         keep the serial and fixture logs there
#   COMPILER=ritz1 ...        which OS image (default ritz1_bootstrap)
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
MANIFESTS="$PROJECTS_DIR/harland/svc/test/fixtures/services_rehearse"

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
. "$SCRIPT_DIR/accel.sh"
accel_setup
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-600}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/svcd.elf" "$INITRAMFS_BIN/netd.elf" \
         "$INITRAMFS_BIN/svc.elf" "$INITRAMFS_TEST/rehearse_check.elf" \
         "$INITRAMFS_TEST/netd_bad_tcb.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
QEMU_PID=""
FIXTURE_PID=""
cleanup() {
    [ -n "$QEMU_PID" ] && kill "$QEMU_PID" 2>/dev/null
    [ -n "$FIXTURE_PID" ] && kill "$FIXTURE_PID" 2>/dev/null
    [ -n "${KEEP_WORK:-}" ] && { mkdir -p "$KEEP_WORK"; cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; }
    rm -rf "$WORK"
}
trap cleanup EXIT

files=()
for m in "$MANIFESTS"/*.toml; do
    files+=(--file "$m:/etc/services/$(basename "$m")")
done
mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    "${files[@]}" --output "$WORK/initramfs.qcow2" >/dev/null \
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

# The echo fixture: QEMU's user network maps the guest's 10.0.2.2:8089 to
# the host's loopback. One connection, echoed until it closes.
python3 - "$WORK/fixture.log" <<'PY' &
import socket, sys
log_path = sys.argv[1]
def log(line):
    with open(log_path, "a") as f:
        f.write(line + "\n")
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
try:
    s.bind(("127.0.0.1", 8089))
except OSError as e:
    log("bind failed: %s" % e)
    sys.exit(1)
s.listen(4)
log("listening")
conn, _ = s.accept()
log("accepted")
while True:
    data = conn.recv(4096)
    if not data:
        break
    conn.sendall(data)
    log("echoed %d bytes" % len(data))
PY
FIXTURE_PID=$!
for _ in $(seq 1 25); do
    grep -q listening "$WORK/fixture.log" 2>/dev/null && break
    sleep 0.2
done
grep -q listening "$WORK/fixture.log" 2>/dev/null || { echo "FAIL: the echo fixture did not listen"; cat "$WORK/fixture.log" 2>/dev/null; exit 1; }

SERIAL="$WORK/serial.log"
: >"$SERIAL"
echo "=== Boot: mode=services, svcd supervising netd and rehearse_check, timeout ${TIMEOUT}s"
qemu-system-x86_64 -audio none \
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
    -serial "file:$SERIAL" >"$WORK/qemu.log" 2>&1 &
QEMU_PID=$!

# mode=services never powers off: wait for rehearse_check's verdict, for
# QEMU to exit early, or for the boot cap.
waited=0
while kill -0 "$QEMU_PID" 2>/dev/null; do
    grep -aqE "^\[rehearse_check\] (done|FAIL)" "$SERIAL" && break
    grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$SERIAL" && break
    [ "$waited" -ge "$TIMEOUT" ] && { echo "FAIL: no verdict from rehearse_check within ${TIMEOUT}s"; break; }
    sleep 1
    waited=$((waited + 1))
done
# One more second, so the lines svcd writes after the verdict are on the log.
sleep 1
kill "$QEMU_PID" 2>/dev/null
wait "$QEMU_PID" 2>/dev/null
QEMU_PID=""
tr -d '\r' <"$SERIAL" >"$WORK/serial.clean.log"
LOG="$WORK/serial.clean.log"

ok=1
fail() { echo "FAIL: $*"; ok=0; }
has() { grep -aqF -- "$1" "$LOG"; }

grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG" && fail "kernel exception or panic"
bash "$SCRIPT_DIR/kernel_complaints.sh" "$LOG" || ok=0

has "[init] svcd started" || fail "init did not start svcd"
grep -a "^\[rehearse_check\] FAIL" "$LOG" | while read -r line; do echo "FAIL: $line"; done
has "[rehearse_check] FAIL" && ok=0

has "[netd] control page from svcd" || fail "netd did not map svcd's control page"
has "[rehearse_check] holding a connection through netd" || fail "no connection held through netd"
# The candidate of /bin/netd: started with no device, and its dry run of the
# live state passed with the held connection in it.
has "[svcd] rehearsing netd on /bin/netd: pid" || fail "svcd did not start /bin/netd as a candidate"
has "[netd] rehearsal: started with no device" || fail "no candidate started"
grep -aqE "^\[netd\] rehearsal: passed: would adopt [1-9][0-9]* attachments, [0-9]+ listeners, [1-9][0-9]* connections" "$LOG" \
    || fail "the candidate's dry run did not adopt the held connection"
has "[svcd] passed: netd on /bin/netd: the candidate exited 0" || fail "svcd did not record /bin/netd's rehearsal as passed"
has "[rehearse_check] rehearsal of /bin/netd passed" || fail "svc rehearse of /bin/netd did not pass"
# The candidate with a broken TCB decoder: refused before and after its
# failed rehearsal.
has "[svcd] refused: swap of netd to /test/netd_bad_tcb: this binary has not been rehearsed" \
    || fail "svcd did not refuse an unrehearsed swap"
has "[rehearse_check] unrehearsed swap refused" || fail "svc swap of an unrehearsed binary was not refused"
has "[netd] rehearsal: failed: the live state does not restore: unknown TCP state" \
    || fail "the broken decoder's dry run did not fail on the TCB"
has "[svcd] failed: netd on /test/netd_bad_tcb: the candidate exited 30" || fail "svcd did not record the failed rehearsal"
has "[rehearse_check] rehearsal of /test/netd_bad_tcb failed" || fail "svc rehearse of the broken binary did not fail"
has "[svcd] refused: swap of netd to /test/netd_bad_tcb: this binary failed its rehearsal" \
    || fail "svcd did not refuse a swap after a failed rehearsal"
has "[rehearse_check] swap after a failed rehearsal refused" || fail "svc swap after a failed rehearsal was not refused"
# The live netd: never restarted, its connection still served.
has "[rehearse_check] the held connection still echoes" || fail "the held connection broke during the rehearsals"
has "[rehearse_check] done" || fail "rehearse_check did not finish"
started=$(grep -ac "^\[svcd\] started netd pid " "$LOG")
[ "$started" -eq 1 ] || fail "svcd started netd $started time(s), not once"

if [ "$ok" -eq 0 ]; then
    echo "--- serial (svcd, netd, rehearse_check, net, init) ---"
    grep -aE "^\[(svcd|netd|rehearse_check|net|init)\]" "$LOG" | tail -n 80
    echo "--- fixture ---"
    cat "$WORK/fixture.log" 2>/dev/null
    echo "--- serial (tail) ---"
    tail -n 40 "$LOG"
    echo "--- qemu ---"
    tail -n 20 "$WORK/qemu.log" 2>/dev/null
    exit 1
fi
echo "PASS: a rehearsal of /bin/netd dry-ran a copy of the live state with its connection and passed"
echo "PASS: a candidate with a broken TCB decoder failed its dry run, and swaps to it were refused before and after"
echo "PASS: the live netd's held connection echoed after the rehearsals"
exit 0
