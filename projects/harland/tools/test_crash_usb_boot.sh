#!/bin/bash
# Boot harland from a USB stick with \harland\crash-usb: the kernel hands
# the frame seat to /bin/netd, then raises a #UD, and the panic writes its
# crash ring over \harland\crash.log on the stick (docs/CRASH_EXPORT.md
# "The boot stick").
#
# The stick is the image projects/indium/tools/mkuefi.py builds for real
# sticks (FAT32, \harland\crash.log reserved), on QEMU's usb-storage behind
# a qemu-xhci; OVMF boots it as removable media. The machine translates DMA
# (q35, intel-iommu) so the virtio-net goes to netd and the seat handoff
# runs: after it the kernel's network stack is released, and the network
# export (test_crash_export_boot.sh) has nothing to send. The boot passes
# when:
#   - the kernel found the crash file on the stick and handed the seat to
#     netd before the panic;
#   - the panic banner and the halt reached serial; and
#   - \harland\crash.log, read back from the image, holds the panic banner,
#     the [crash-usb] trigger line and the halt as its newest line, and its
#     last 12 lines each appear in the serial log, byte for byte.
#
# A failure says which half broke: the stick's bring-up (with the last thing
# the driver logged) or the panic's write.
#
# STICK names the stick:
#   sound  (default) answers every command.
#   stalls answers a READ (10) of the kernel's search for crash.log too late
#          (QEMU's read throttling, over QMP): the driver must give it up,
#          reset the stick, find the file and write it.
#   stalls-late  answers the search for crash.log, then a READ (10) of the
#          search for kernel.log too late: the panic meets that command in
#          flight and must reset the stick itself.
#
#   bash projects/harland/tools/test_crash_usb_boot.sh
#   STICK=MODEL       sound, stalls or stalls-late (above)
#   SKIP_BUILD=1      consume the existing out/<compiler>/<profile>/ image read-only
#   BOOT_TIMEOUT=N    seconds QEMU may run (default 180; TCG: x4)
#   ACCEL=kvm|tcg     QEMU accelerator (default: kvm when QEMU can start under it)
#   KEEP_WORK=DIR     copy the serial log and the crash file there
#
# Exit: 0 = pass; 1 = a check failed; 3 = a required tool is missing.

set -u

STICK="${STICK:-sound}"
# How long the panic may take to write the file once the halt is on serial:
# a command it has to give up on and the stick's reset come first.
WRITE_TIMEOUT=30
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

case "$STICK" in
    sound|stalls|stalls-late) ;;
    *) setup_error "STICK=$STICK: sound, stalls or stalls-late" ;;
esac
command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v python3 >/dev/null || setup_error "python3 not found"
command -v mcopy >/dev/null || setup_error "mcopy not found (install mtools)"
[ -x /usr/sbin/mkfs.vfat ] || [ -x /sbin/mkfs.vfat ] || command -v mkfs.vfat >/dev/null \
    || setup_error "mkfs.vfat not found (install dosfstools)"
qemu-system-x86_64 -device help 2>/dev/null | grep -q '"usb-storage"' \
    || setup_error "this QEMU has no usb-storage device"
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

# The OS image: /bin/netd, which takes the seat, is in its initramfs.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

WORK="$(mktemp -d)" || setup_error "mktemp -d failed"
trap '[ -n "${KEEP_WORK:-}" ] && cp "$WORK"/serial.log "$WORK"/crash.log "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
export MTOOLS_SKIP_CHECK=1

python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
: > "$WORK/startup.nsh"
UEFI_TRACE=0 python3 "$PROJECTS_DIR/indium/tools/mkuefi.py" "$WORK/stick.img" "$LOADER_EFI" "$KERNEL_ELF" \
    "$WORK/startup.nsh" >/dev/null || { echo "FAIL: mkuefi.py failed"; exit 1; }
: > "$WORK/crash-usb"
mcopy -i "$WORK/stick.img" "$WORK/crash-usb" ::/harland/crash-usb || { echo "FAIL: marking the stick"; exit 1; }

vars=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

SERIAL="$WORK/serial.log"
: > "$SERIAL"

qemu-system-x86_64 -audio none -machine q35,kernel-irqchip=split "${ACCEL_ARGS[@]}" -smp 4 -m 2G \
    -device intel-iommu,intremap=on,eim=on \
    -display none -no-reboot -monitor none \
    -qmp "unix:$WORK/qmp.sock,server=on,wait=off" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -device qemu-xhci,id=xhci \
    -drive "if=none,id=stick,format=raw,file=$WORK/stick.img" \
    -device usb-storage,bus=xhci.0,drive=stick,removable=on \
    -device virtio-blk-pci,drive=initramfs,disable-legacy=on \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -netdev user,id=net0 \
    -device virtio-net-pci,netdev=net0,romfile=,disable-legacy=on,iommu_platform=on \
    -serial "file:$SERIAL" >"$WORK/qemu.err" 2>&1 &
QPID=$!

deadline=$((SECONDS + TIMEOUT))

# Wait for the line $1 on serial, while QEMU runs and the boot has time.
wait_serial() {
    while [ "$SECONDS" -lt "$deadline" ]; do
        grep -aqF "$1" "$SERIAL" && return 0
        kill -0 "$QPID" 2>/dev/null || return 1
        sleep 0.1
    done
    return 1
}

# Logged seconds before the stick is brought up.
OPTION_LINE='Boot option \harland\crash-usb'

# Limit the stick's reads to $1 bytes a second once it has read about $2
# bytes; 0 0 lifts the limit.
throttle_reads() {
    python3 -I - "$WORK/qmp.sock" "$1" "$2" <<'PY'
import json
import socket
import sys

limits = dict.fromkeys(("bps", "bps_wr", "iops", "iops_rd", "iops_wr"), 0)
throttle = {"execute": "block_set_io_throttle",
            "arguments": {"device": "stick", "bps_rd": int(sys.argv[2]), "bps_rd_max": int(sys.argv[3]), **limits}}
with socket.socket(socket.AF_UNIX) as s:
    s.connect(sys.argv[1])
    replies = s.makefile("r")
    replies.readline()
    for command in ({"execute": "qmp_capabilities"}, throttle):
        s.sendall(json.dumps(command).encode() + b"\n")
        while True:
            reply = json.loads(replies.readline())
            if "error" in reply:
                sys.exit(f"QMP {command['execute']}: {reply['error']}")
            if "return" in reply:
                break
PY
}

# A sector then takes 7 s: past the driver's 5 s deadline, and short enough
# that QEMU, which waits for the read when the stick is reset, is soon back.
STALL_BPS=70
# The sectors read to find crash.log: the boot sector, the FAT and two
# directories.
SEARCH_BYTES=$((4 * 512))
case "$STICK" in
    stalls)
        wait_serial "$OPTION_LINE" && throttle_reads "$STALL_BPS" 0
        wait_serial "READ (10): no CSW in time"
        throttle_reads 0 0
        ;;
    stalls-late) wait_serial "$OPTION_LINE" && throttle_reads "$STALL_BPS" "$SEARCH_BYTES" ;;
esac

read_crash_log() {
    mcopy -n -o -i "$WORK/stick.img" ::/harland/crash.log "$WORK/crash.log" 2>/dev/null || : > "$WORK/crash.log"
}

# The file is written after the halt is logged, and nothing on serial says
# so: read it until it holds the halt line, its last.
if wait_serial "System halted."; then
    written_by=$((SECONDS + WRITE_TIMEOUT))
    while [ "$SECONDS" -lt "$written_by" ]; do
        read_crash_log
        grep -aq "System halted." "$WORK/crash.log" && break
        sleep 0.5
    done
fi
kill "$QPID" 2>/dev/null
wait "$QPID" 2>/dev/null

if [ -s "$WORK/qemu.err" ]; then
    cat "$WORK/qemu.err"
fi

read_crash_log

python3 -I - "$SERIAL" "$WORK/crash.log" "$STICK" <<'PY'
import sys

serial = open(sys.argv[1], "rb").read().decode("utf-8", "replace")
raw = open(sys.argv[2], "rb").read()
# The kernel fills the file with the newest ring bytes and zeros the rest.
export = raw.rstrip(b"\0").decode("utf-8", "replace")

failures = []


def need(cond, msg):
    if not cond:
        failures.append(msg)


ready = "crash file \\harland\\crash.log ready" in serial
last_usb = next((line for line in reversed(serial.splitlines()) if "[usb]" in line), "none")
need(ready, "stick bring-up: \\harland\\crash.log was never found; the driver's last line: " + last_usb)
if sys.argv[3] == "stalls":
    need("READ (10): no CSW in time" in serial, "the stalled READ (10) was never given up")
if sys.argv[3] == "stalls-late":
    need("kernel.log: not there" not in serial, "the search for kernel.log was not stalled")
    need("no CSW in time" not in serial, "the panic waited for the driver to give the search up")
need("[net] seat -> netd pid" in serial, "the kernel never handed the frame seat to netd")
need("[crash-usb] raising #UD after the seat handoff" in serial, "the crash-usb trigger never ran")
seat_at = serial.find("[net] seat -> netd pid")
need(0 <= seat_at < serial.find("*** KERNEL PANIC ***"), "the panic was not after the seat handoff")
need("*** KERNEL PANIC ***" in serial, "no kernel panic banner on serial")
need("System halted." in serial, "the serial log did not reach the halt")
need(len(raw) > 0, "no \\harland\\crash.log on the image")
need(len(export) > 0 or not ready,
     "panic write: the file was found, and is still all zeros; the driver's last line: " + last_usb)
need("*** KERNEL PANIC ***" in export, "the crash file has no panic banner")
need("[crash-usb] raising #UD after the seat handoff" in export,
     "the crash file lacks the crash-usb trigger line")
need("!!! EXCEPTION !!!" in export, "the crash file lacks the exception report")

lines = [line for line in export.splitlines() if line.strip()]
tail = lines[-12:]
missing = [line for line in tail if line not in serial]
need(not missing, "crash-file tail lines the serial log never wrote: %r" % missing[:2])
need(bool(tail) and tail[-1].endswith("System halted."),
     "the crash file's newest line is not the halt line")

if failures:
    print("FAIL: crash ring on the boot stick")
    for f in failures:
        print("  - " + f)
    print("--- crash file tail ---")
    print("\n".join(lines[-20:]))
    sys.exit(1)

print(f"PASS: crash ring on the boot stick ({len(export)} of {len(raw)} bytes, {len(lines)} lines)")
print("  last line: " + tail[-1])
PY
rc=$?

if [ "$rc" -ne 0 ]; then
    echo "--- serial (tail) ---"
    tail -n 60 "$SERIAL" 2>/dev/null
fi
exit "$rc"
