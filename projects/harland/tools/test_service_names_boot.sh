#!/bin/bash
# Boot Harland in mode=services with two builds of a service that serve one
# name, test.echo, and three clients of it (the kernel's service registry,
# docs/SUPERVISOR.md section 6; the manifests are
# projects/harland/svc/test/fixtures/services_names). The checks:
#
#   - one build serves the name and the other stands by;
#   - with a client connected, `svc handover` moves the name: the next
#     connect reaches the other build, and the old channel still answers;
#   - the new server's exit frees the name and leaves the old channel alone;
#   - serving, connecting and handing over are refused without the
#     capability, and `svc` without one, or without the swap right, is too.
#
#   bash projects/harland/tools/test_service_names_boot.sh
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
MANIFESTS="$HARLAND_DIR/svc/test/fixtures/services_names"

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
         "$INITRAMFS_BIN/svcd.elf" "$INITRAMFS_BIN/svc.elf" \
         "$INITRAMFS_TEST/name_echo_a.elf" "$INITRAMFS_TEST/name_echo_b.elf" \
         "$INITRAMFS_TEST/name_check.elf"; do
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
echo "=== Boot: mode=services, two builds serving test.echo"
qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 4 -m 2G \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-blk-pci,drive=initramfs \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -serial "file:$SERIAL" >"$WORK/qemu.log" 2>&1 &
QEMU_PID=$!

# mode=services never powers off: wait for each client's verdict, for QEMU to
# exit early, or for the boot cap.
waited=0
while kill -0 "$QEMU_PID" 2>/dev/null; do
    [ "$(grep -acE "^\[name_check\] (client|guest|stranger): (done|FAILED)" "$SERIAL")" -ge 3 ] && break
    grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$SERIAL" && break
    [ "$waited" -ge "$TIMEOUT" ] && { echo "FAIL: no verdict from every client within ${TIMEOUT}s"; break; }
    sleep 1
    waited=$((waited + 1))
done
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
for role in client guest stranger; do
    has "[name_check] $role: done" || fail "the $role's checks did not pass"
done
has "[name_check] LEAK" && fail "a service used a name it holds no capability for"

[ "$(grep -acE "^\[name_echo\] [ab] serves" "$LOG")" -eq 1 ] || fail "not exactly one build served the name at first"
[ "$(grep -acE "^\[name_echo\] [ab] stands by" "$LOG")" -eq 1 ] || fail "not exactly one build stood by"
grep -aqE "^\[name_check\] handed over from (a to b|b to a)$" "$LOG" || fail "no handover between the builds"
has "[svcd] passed: test.echo handed over to its standby" || fail "svcd did not make the handover"
has "[svcd] refused: the caller has no right to ask svcd" || fail "svcd did not refuse the guest"
has "svc: refused: no right to connect to svcd.admin" || fail "the stranger's svc was not refused by the kernel"

if [ "$ok" -eq 0 ]; then
    echo "--- serial (svcd, name_echo, name_check, svc, init) ---"
    grep -aE "^\[(svcd|name_echo|name_check|init)\]|^svc:" "$LOG" | tail -n 60
    echo "--- serial (tail) ---"
    tail -n 40 "$LOG"
    exit 1
fi
echo "PASS: svc handover moved test.echo to its standby; the old channel still answered"
echo "PASS: the new server's exit freed the name"
echo "PASS: serving, connecting and svc were refused without the capability, and svc without the swap right"
exit 0
