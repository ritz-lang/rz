#!/bin/bash
# Boot Harland in mode=services with services svcd starts on demand and a
# client that connects to them (docs/SUPERVISOR.md section 18; the manifests
# are projects/harland/svc/test/fixtures/services_demand). The checks:
#
#   - a service on demand is not started at boot, nor by a connect without
#     the capability for its name;
#   - the first connect starts it and is answered; it runs on while the
#     client stays;
#   - after its idle_ms without a client it is drained and stopped, and the
#     next connect starts it again; connects timed around the stop are all
#     answered, as are those made while `svc restart` drains, ends and
#     starts it;
#   - two services that exit while svcd waits for a third to drain are each
#     restarted;
#   - a client waits no longer than its patience, and a service that only
#     crashes is given up after the crash budget, its clients turned away.
#
#   bash projects/harland/tools/test_service_demand_boot.sh
#   SKIP_BUILD=1 bash ...     reuse the OS image the last build made
#   KEEP_WORK=DIR ...         keep the serial log there
#   COMPILER=ritz1 ...        which OS image (default ritz1)
#
# Exit: 0 = every check passed; 1 = a check failed; 3 = a required tool is
# missing (a SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECTS_DIR="$(cd "$HARLAND_DIR/.." && pwd)"
MANIFESTS="$HARLAND_DIR/svc/test/fixtures/services_demand"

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
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build
for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf" \
         "$INITRAMFS_BIN/svcd.elf" "$INITRAMFS_BIN/svc.elf" "$INITRAMFS_BIN/svclog.elf" \
         "$INITRAMFS_TEST/demand_probe.elf" "$INITRAMFS_TEST/demand_check.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
QEMU_PID=""
cleanup() {
    [ -n "$QEMU_PID" ] && kill "$QEMU_PID" 2>/dev/null
    [ -n "${KEEP_WORK:-}" ] && { mkdir -p "$KEEP_WORK"; cp "$WORK"/*.log "$KEEP_WORK"/ 2>/dev/null; }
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
: >"$SERIAL"
echo "=== Boot: mode=services, services started on demand"
qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m 2G \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -serial "file:$SERIAL" >"$WORK/qemu.log" 2>&1 &
QEMU_PID=$!

# mode=services never powers off: wait for the client's verdict, for QEMU to
# exit early, or for the boot cap.
waited=0
while kill -0 "$QEMU_PID" 2>/dev/null; do
    grep -aqE "^\[demand_check\] (done|FAILED)" "$SERIAL" && break
    grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$SERIAL" && break
    [ "$waited" -ge "$TIMEOUT" ] && { echo "FAIL: no verdict from the client within ${TIMEOUT}s"; break; }
    sleep 1
    waited=$((waited + 1))
done
# The other programs' last lines are still on their way to the console.
sleep 2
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
has "[demand_check] done" || fail "the client's checks did not pass"

# Each program's lines reach the console through a collector of their own, so
# they keep their order among themselves only: what two programs did is
# compared by the times in their lines.
starts() { grep -acE "^\[svcd\] started $1 pid " "$LOG"; }
first=$(sed -n 's/^\[svcd\] \(demand_echo is wanted\|started demand_echo\).*/\1/p' "$LOG" | head -n 1)
[ "$first" = "demand_echo is wanted" ] || fail "demand_echo was started before a client connected"
[ "$(starts demand_echo)" -ge 2 ] || fail "demand_echo was not started again after its idle stop"
[ "$(starts demand_secret)" -eq 0 ] || fail "a connect without the capability started demand_secret"
[ "$(starts demand_crash)" -eq 6 ] || fail "demand_crash ran $(starts demand_crash) time(s), not six: five restarts and the crash that fails it"
has "[svcd] demand_crash failed: too many crashes in ten minutes" || fail "demand_crash was not failed past the crash budget"
has "[svcd] demand_echo had no client for 1000 ms" || fail "svcd did not stop demand_echo for being idle"
has "[demand_probe] test.demand drained with 0 client(s)" || fail "demand_echo was not drained before its stop"
has "[demand_check] every connect during a restart was answered" || fail "no restart was made under its clients"
# Only an idle stop waits for its clients to leave: a restart does not.
restart_ms=$(sed -n 's/^\[demand_check\] restarting at \([0-9]*\) ms/\1/p' "$LOG")
[ -n "$restart_ms" ] || fail "the client did not say when it restarted demand_echo"
for at in $(sed -n 's/^\[demand_probe\] test.demand drained with [1-9][0-9]* client(s) at \([0-9]*\) ms/\1/p' "$LOG"); do
    [ "$at" -ge "${restart_ms:-0}" ] || fail "demand_echo was stopped with a client, at $at ms"
done
drained_ms=$(sed -n 's/^\[demand_probe\] test.slow drained with .* at \([0-9]*\) ms/\1/p' "$LOG" | head -n 1)
for twin in twin_a twin_b; do
    at=$(sed -n "s/^\[demand_probe\] $twin crashing at \([0-9]*\) ms/\1/p" "$LOG")
    [ -n "$at" ] && [ "$at" -lt "${drained_ms:-0}" ] || fail "$twin did not exit during demand_slow's drain"
    has "[demand_probe] $twin steady" || fail "$twin, which exited while svcd was busy, was not restarted"
done
has "[svcd] demand_echo hung" && fail "demand_echo was ended for its health"

if [ "$ok" -eq 0 ]; then
    echo "--- serial (svcd, demand_probe, demand_check, init) ---"
    grep -aE "^\[(svcd|demand_probe|demand_check|init)\]|^svc:" "$LOG" | tail -n 80
    echo "--- serial (tail) ---"
    tail -n 40 "$LOG"
    exit 1
fi
echo "PASS: a service on demand started at its first connect, not at boot, and ran while it had a client"
echo "PASS: idle, it was drained and stopped; the next connect started it again, and none was lost around the stop"
echo "PASS: two services that exited while svcd waited for a third to drain were both restarted"
echo "PASS: a connect without the capability started nothing; a service that only crashes was given up and its clients turned away"
exit 0
