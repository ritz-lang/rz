#!/bin/bash
# Boot harland with a NIC and \harland\net-selftest + \harland\crash-export:
# the kernel brings the stack up, then raises a #UD so the panic path
# exports its crash ring off the machine (docs/CRASH_EXPORT.md).
#
# The guest's NIC is alone on a QEMU -netdev dgram port; tools/
# crash_export_wire.py is its DHCP server and ARP peer, and the receiver
# for the broadcast UDP chunks the kernel sends. The boot passes when the
# reassembled ring carries the panic banner and the halt line, and its last
# lines are the same bytes the serial log wrote.
#
#   bash projects/harland/tools/test_crash_export_boot.sh
#   SKIP_BUILD=1      reuse build/debug's kernel and loader
#   BOOT_TIMEOUT=N    seconds QEMU may run (default 180; TCG: x4)
#   KEEP_WORK=DIR     copy the serial, export and fixture logs there
#
# Exit: 0 = pass; 1 = a check failed; 3 = a required tool is missing.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
GUEST_MAC="52:54:00:12:34:56"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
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
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-180}")

if [ "${SKIP_BUILD:-0}" != "1" ]; then
    (cd "$ROOT_DIR" && ./rz build harland) || { echo "FAIL: building harland"; exit 1; }
fi
KERNEL_ELF="$HARLAND_DIR/build/debug/harland.elf"
LOADER_EFI="$HARLAND_DIR/build/debug/BOOTX64.EFI"
for f in "$KERNEL_ELF" "$LOADER_EFI"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)" || setup_error "mktemp -d failed"
trap '[ -n "${KEEP_WORK:-}" ] && cp "$WORK"/serial.log "$WORK"/export.bin "$WORK"/fixture.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
: > "$WORK/esp/harland/net-selftest"
: > "$WORK/esp/harland/crash-export"

# The kernel panics before userspace runs, but initramfs_load refuses to
# continue with no root filesystem: a one-file TAR on the ESP is enough.
python3 -I - "$WORK/esp/harland/initramfs.tar" <<'PY'
import io, sys, tarfile
with tarfile.open(sys.argv[1], "w", format=tarfile.USTAR_FORMAT) as t:
    data = b"crash-export boot test root\n"
    entry = tarfile.TarInfo("crash-export-root")
    entry.size = len(data)
    entry.mode = 0o644
    t.addfile(entry, io.BytesIO(data))
PY

vars=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

read -r QEMU_PORT WIRE_PORT < <(python3 -I -c '
import socket
s = [socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in range(2)]
for x in s: x.bind(("127.0.0.1", 0))
print(*(x.getsockname()[1] for x in s))')

SERIAL="$WORK/serial.log"
EXPORT="$WORK/export.bin"
FIXTURE_LOG="$WORK/fixture.log"
: > "$SERIAL"

python3 -I "$SCRIPT_DIR/crash_export_wire.py" --listen "$WIRE_PORT" --qemu "$QEMU_PORT" \
    --out "$EXPORT" --log "$FIXTURE_LOG" >"$WORK/fixture.out" 2>&1 &
FIXTURE=$!

qemu-system-x86_64 -audio none -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" \
    -smp 1 -m 2G \
    -display none -no-reboot -monitor none \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -netdev "dgram,id=nic0,local.type=inet,local.host=127.0.0.1,local.port=$QEMU_PORT,remote.type=inet,remote.host=127.0.0.1,remote.port=$WIRE_PORT" \
    -device "virtio-net-pci,netdev=nic0,mac=$GUEST_MAC,romfile=,disable-legacy=on" \
    -serial "file:$SERIAL" >"$WORK/qemu.err" 2>&1 &
QPID=$!

# The export is sent after the kernel logs the halt, so a complete export
# and that line on serial is the whole signal. Kill both, bounded.
deadline=$((SECONDS + TIMEOUT))
while [ "$SECONDS" -lt "$deadline" ]; do
    if [ -s "$EXPORT" ] && grep -aq "System halted." "$SERIAL"; then
        break
    fi
    if ! kill -0 "$QPID" 2>/dev/null; then
        break
    fi
    sleep 0.2
done
sleep 0.5
kill "$QPID" 2>/dev/null
wait "$QPID" 2>/dev/null
kill "$FIXTURE" 2>/dev/null
wait "$FIXTURE" 2>/dev/null

if [ -s "$WORK/qemu.err" ]; then
    cat "$WORK/qemu.err"
fi

python3 -I - "$SERIAL" "$EXPORT" <<'PY'
import sys

serial_path, export_path = sys.argv[1], sys.argv[2]
serial = open(serial_path, "rb").read().decode("utf-8", "replace")
try:
    export_bytes = open(export_path, "rb").read()
except FileNotFoundError:
    export_bytes = b""
export = export_bytes.decode("utf-8", "replace")

failures = []


def need(cond, msg):
    if not cond:
        failures.append(msg)


need("=== Initializing Network Stack ===" in serial, "the kernel never ran the network self-test")
need("Network configured!" in serial, "the guest never got a lease (DHCP/ARP fixture)")
need("*** KERNEL PANIC ***" in serial, "no kernel panic banner on serial")
need("System halted." in serial, "the serial log did not reach the halt")
need(len(export_bytes) > 0, "the receiver assembled no crash-ring export")
need("*** KERNEL PANIC ***" in export, "the export has no panic banner")
need("System halted." in export, "the export does not end at the halt")
need("[crash-export] raising #UD with the ring to export" in export,
     "the export lacks the crash-export trigger line")
need("!!! EXCEPTION !!!" in export, "the export lacks the exception report")

# The trigger installed a marker key (postinit.ritz): the panic wipes it
# before its report, and no form of it reaches serial or the export.
WIPED = "[fde] block keys wiped before panic: one installed"
need(WIPED in serial, "serial has no key wipe on the panic path")
need(WIPED in export, "the export has no key wipe line")
need(WIPED in export and export.find(WIPED) < export.find("!!! EXCEPTION !!!"),
     "the keys were not wiped before the panic report")
marker = bytes(range(0xC0, 0xE0))
for name, data in (("serial", open(serial_path, "rb").read()), ("export", export_bytes)):
    need(marker[:8] not in data, "the %s holds the marker key's bytes" % name)
    need(marker[:8].hex().encode() not in data.lower(), "the %s holds the marker key in hex" % name)

lines = [line for line in export.splitlines() if line.strip()]
tail = lines[-12:]
missing = [line for line in tail if line not in serial]
need(not missing, "exported tail lines the serial log never wrote: %r" % missing[:2])
need(tail and tail[-1].endswith("System halted."),
     "the export's newest line is not the halt line")

if failures:
    print("FAIL: crash-ring export")
    for f in failures:
        print("  - " + f)
    print("--- export tail ---")
    print("\n".join(lines[-20:]))
    sys.exit(1)

print(f"PASS: crash-ring export ({len(export_bytes)} bytes, {len(lines)} lines) reached the receiver")
print("  last exported line: " + tail[-1])
PY
rc=$?

if [ "$rc" -ne 0 ]; then
    echo "--- serial (tail) ---"
    tail -n 60 "$SERIAL" 2>/dev/null
    echo "--- fixture ---"
    cat "$FIXTURE_LOG" 2>/dev/null
fi
exit "$rc"
