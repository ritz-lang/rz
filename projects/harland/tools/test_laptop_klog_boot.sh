#!/bin/bash
# Rehearse a laptop boot nobody can type on: the kernel's log must reach
# \harland\kernel.log on the stick with no panic and no input
# (docs/CRASH_EXPORT.md "The log of a boot that did not panic").
#
# The machine is tools/test_laptop_boot.sh's Acer (q35, 8 vCPUs, amd-iommu,
# an EPYC-Rome CPU, no serial port, no NIC, the stick as USB mass storage) with
# no keyboard: no usb-kbd, and the i8042 off. The boot passes when:
#   - \harland\kernel.log, read from the image while the machine runs, comes to
#     hold the log from the kernel's banner through the [i8042] probe line to
#     rzsh waiting for input;
#   - after a USB mouse is plugged in over QMP, the file comes to hold the
#     mouse's lines too; and
#   - QEMU is then killed, as a held power button would do, and the file still
#     holds all of it, with no panic or exception and no keyboard found.
#
# STICK names the stick (docs/CRASH_EXPORT.md "A write the stick refuses"):
#   sound  (default) takes every write.
#   slow   takes writes at SLOW_BPS bytes a second (QEMU's write throttling),
#          so a page's WRITE (10) outlasts the driver's deadline, as a stick
#          that drops a command after the first 4 KiB would; the save must
#          reset the stick (Bulk-Only reset recovery), go on in smaller
#          writes and still hold the whole log, and the save after it must
#          say so.
#
# The stick's \harland-boot.log is over the loader's BOOT_LOG_CAP before the
# boot, as after some 17 boots: the loader must start it over.
#
# It boots a copy of the image: the one to write to the stick stays as built.
#
# Usage: tools/test_laptop_klog_boot.sh
#        SKIP_BUILD=1   consume an existing out/ OS layer read-only
#        SKIP_IMAGE_BUILD=1  boot LAPTOP_IMG as it is
#        LAPTOP_IMG=F   image to build and boot (default build/laptop.img)
#        BOOT_TIMEOUT=N seconds each wait may take (default 300; TCG: x4)
#        KEEP_WORK=DIR  copy the log read back into DIR
#        OVMF_CODE=F    OVMF firmware (default: search the usual paths)
#        CPU=MODEL      QEMU CPU model (default EPYC-Rome)
#        STICK=MODEL    sound or slow (above)
#        SLOW_BPS=N     the slow stick's write rate (default 700)
#
# Exit: 0 = pass; 1 = the boot or a check failed; 3 = a required tool is
#       missing: a SETUP ERROR.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
CPU="${CPU:-EPYC-Rome}"
STICK="${STICK:-sound}"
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
devices="$(qemu-system-x86_64 -device help 2>/dev/null)"
for d in qemu-xhci usb-storage usb-mouse; do
    grep -q "\"$d\"" <<<"$devices" || setup_error "this QEMU has no $d device"
done

# TCG always, as test_laptop_boot.sh: KVM can only give the host's own CPU.
. "$SCRIPT_DIR/accel.sh"
accel_tcg "the Acer's $CPU CPU; KVM gives the host's" "$CPU"
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

iommu=()
if grep -q '"amd-iommu"' <<<"$devices"; then
    iommu=(-device amd-iommu,intremap=on,xtsup=on)
else
    echo "NOTE: this QEMU has no amd-iommu; the Acer's IOMMU is not rehearsed" >&2
fi

IMAGE="${LAPTOP_IMG:-$HARLAND_DIR/build/laptop.img}"
[ "${SKIP_IMAGE_BUILD:-0}" = 1 ] || bash "$HARLAND_DIR/tools/build_laptop_image.sh" "$IMAGE" \
    || { echo "FAIL: building the laptop image failed"; exit 1; }
[ -f "$IMAGE" ] || setup_error "no image at $IMAGE (run tools/build_laptop_image.sh)"

WORK="$(mktemp -d)" || setup_error "mktemp -d failed (is TMPDIR full?)"
QPID=""
finish() {
    [ -n "$QPID" ] && kill -9 "$QPID" 2>/dev/null
    [ -n "${KEEP_WORK:-}" ] && { mkdir -p "$KEEP_WORK"; cp "$WORK"/*.txt "$KEEP_WORK"/ 2>/dev/null; }
    rm -rf "$WORK"
}
trap finish EXIT
cp "$IMAGE" "$WORK/stick.img" || setup_error "cannot copy $IMAGE"
yes "an older boot" | head -c 70000 > "$WORK/full-boot.log"
python3 "$HARLAND_DIR/inventory/esp_image.py" put "$WORK/stick.img" harland-boot.log "$WORK/full-boot.log" \
    || setup_error "cannot put a full harland-boot.log on the stick"

stick="if=none,id=stick,format=raw,file=$WORK/stick.img,cache=writethrough"
case "$STICK" in
    sound) ;;
    slow) stick="$stick,throttling.bps-write=${SLOW_BPS:-700}" ;;
    *) setup_error "STICK=$STICK: sound or slow" ;;
esac

vars=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

# writethrough: what the kernel wrote is in the image file when QEMU dies.
qemu-system-x86_64 -audio none \
    -machine q35,i8042=off "${ACCEL_ARGS[@]}" -smp 8 -m 4G -nic none \
    "${iommu[@]}" \
    -display none -vga std -serial none -no-reboot -monitor none \
    -qmp "unix:$WORK/qmp.sock,server=on,wait=off" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -device qemu-xhci,id=xhci0 \
    -drive "$stick" \
    -device usb-storage,bus=xhci0.0,drive=stick,removable=on \
    -device qemu-xhci,id=xhci1 >"$WORK/qemu.txt" 2>&1 &
QPID=$!
disown "$QPID"                  # the test kills it: bash need not report that

python3 - "$HARLAND_DIR/inventory" "$WORK" "$QPID" "$TIMEOUT" "$STICK" <<'PY'
import json
import os
import signal
import socket
import sys
import time
from pathlib import Path

inventory, work, qemu, timeout, stick = sys.argv[1], Path(sys.argv[2]), int(sys.argv[3]), float(sys.argv[4]), sys.argv[5]
sys.path.insert(0, inventory)
import esp_image  # noqa: E402

IMG = work / "stick.img"
POLL_S = 2
FIRST_SAVE = ("Harland kernel starting...", "[i8042] ", "[kernel-log] rzsh waits for console input")
# What the first save logged about the stick, which the save after it holds.
STICK_LINES = {
    "sound": (),
    "slow": ("kernel.log WRITE (10) of 8 sector(s) at byte ", ": no CSW in time", " sector(s))"),
}[stick]
AFTER_PLUG = (": connected (USB ", "mouse ready") + STICK_LINES
NEVER = ("KERNEL PANIC", "!!! EXCEPTION !!!", "keyboard ready")


def saved_log():
    """\\harland\\kernel.log as text: the ring's bytes, then zeros."""
    raw = esp_image.read_files(IMG).get("harland/kernel.log", b"")
    text = raw.rstrip(b"\0").decode("utf-8", "replace")
    (work / "kernel-log.txt").write_text(text)
    return text


def fail(why):
    print(f"FAIL: {why}")
    print("--- \\harland\\kernel.log (tail) ---")
    print("\n".join(saved_log().splitlines()[-40:]))
    sys.exit(1)


def running():
    # QEMU is the shell's child: once dead it is a zombie until bash reaps it.
    try:
        stat = Path(f"/proc/{qemu}/stat").read_text()
    except (FileNotFoundError, ProcessLookupError):
        return False
    return stat.rsplit(")", 1)[1].split()[0] != "Z"


def wait_for(lines, what):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        log = saved_log()
        if all(line in log for line in lines):
            return log
        if not running():
            fail(f"QEMU exited before {what}")
        time.sleep(POLL_S)
    log = saved_log()
    fail(f"{what}: missing {[line for line in lines if line not in log]}")


def qmp(*commands):
    with socket.socket(socket.AF_UNIX) as s:
        s.connect(str(work / "qmp.sock"))
        replies = s.makefile("r")
        replies.readline()
        for command in ({"execute": "qmp_capabilities"}, *commands):
            s.sendall(json.dumps(command).encode() + b"\n")
            while True:
                reply = json.loads(replies.readline())
                if "error" in reply:
                    fail(f"QMP {command['execute']}: {reply['error']}")
                if "return" in reply:
                    break


first = wait_for(FIRST_SAVE, "the log of the boot up to rzsh")
if any(line in first for line in AFTER_PLUG[1:]):
    fail("the first save already shows a mouse")
loader = esp_image.read_files(IMG).get("harland-boot.log", b"")
if not loader.startswith(b"\n=== harland loader boot @0 ===\n") or b"an older boot" in loader:
    fail(f"the loader did not start its full log over: {loader[:80]!r}")
print(f"PASS: the loader started its full \\harland-boot.log over ({len(loader)} bytes)")
print(f"PASS: the boot's log is on the {stick} stick ({len(first)} bytes, {len(first.splitlines())} lines)")

qmp({"execute": "device_add", "arguments": {"driver": "usb-mouse", "id": "mouse", "bus": "xhci1.0"}})
wait_for(AFTER_PLUG, "the log of the mouse plugged in after boot")

os.kill(qemu, signal.SIGKILL)
while running():
    time.sleep(0.1)
final = saved_log()
missing = [line for line in FIRST_SAVE + AFTER_PLUG if line not in final]
if missing:
    fail(f"after the power cut the log lost {missing}")
seen = [line for line in NEVER if line in final]
if seen:
    fail(f"the log shows {seen}")
print("PASS: a hotplug saved it again, and it is there after the power cut:")
for line in final.splitlines():
    if any(want in line for want in FIRST_SAVE[1:] + AFTER_PLUG) or "kernel.log" in line:
        print("  " + line)
PY
rc=$?
grep -v "TCG doesn't support requested feature" "$WORK/qemu.txt"
exit "$rc"
