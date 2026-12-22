#!/bin/bash
# QEMU virtio-keyboard extended-key gate.
#
# Boots Harland on q35 with a modern-only virtio-keyboard-pci as the ONLY
# keyboard (i8042 off, no USB), injects a documented key set through the
# QEMU monitor, and requires every Linux evdev code to arrive on both paths:
#
#   [virtio-input] event type=1 code=<code> value=1   the kernel input queue
#   key event code=<code> value=1                     the input syscall
#
# init holds CAP_TYPE_INPUT for this read; /test/cap_input_child in the same
# suite is refused without it. The set is the keys the i8042 PS/2
# byte path cannot carry: they type no terminal byte and are not modifier
# edges.
#
#   sendkey       evdev  Linux name
#   f13           183    KEY_F13
#   f14           184    KEY_F14
#   f15           185    KEY_F15
#   f16           186    KEY_F16
#   f17           187    KEY_F17
#   f24           194    KEY_F24
#   menu          139    KEY_MENU
#   print          99    KEY_SYSRQ
#   volumeup      115    KEY_VOLUMEUP
#   volumedown    114    KEY_VOLUMEDOWN
#   audionext     163    KEY_NEXTSONG
#   audioprev     165    KEY_PREVIOUSSONG
#   mediaselect   226    KEY_MEDIA
#
# QEMU 10.2's sendkey names were checked against the monitor. It rejects
# `www`, `homepage` and `bookmark` as invalid parameters, so KEY_WWW (150),
# KEY_HOMEPAGE (172) and KEY_BOOKMARKS (156) are NOT exercised here, nor is
# any key QEMU has no name for. Do not fake those codes in the kernel: add
# a name above only after this QEMU's monitor accepts it.
#
# The other boot gates keep their paths: tools/test_ps2_boot.sh is i8042 and
# tools/test_laptop_boot.sh is the USB HID laptop. This is the QEMU testing
# path, not a hardware-like one.
#
# Usage: tools/test_virtio_keyboard_boot.sh
#        SKIP_BUILD=1     consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N   seconds the boot may take (default 300; TCG: x4)
#        ACCEL=kvm|tcg    the accelerator (default: KVM where it works, else
#                         TCG; tools/accel.sh)
#        POWEROFF_WAIT=N  seconds QEMU gets to power off after the verdict
#                         (default 15)
#        KEEP_WORK=DIR    copy serial.log into DIR
#        OVMF_CODE=F      OVMF firmware (default: the usual paths)
#
# Exit: 0 = pass; 1 = the boot or a check failed; 3 = a required tool or the
#       build is missing (a SETUP ERROR, not a regression).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
POWEROFF_WAIT="${POWEROFF_WAIT:-15}"

# sendkey name and the evdev code virtio-input must deliver.
KEYS="f13:183 f14:184 f15:185 f16:186 f17:187 f24:194 menu:139 print:99 volumeup:115 volumedown:114 audionext:163 audioprev:165 mediaselect:226"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v python3 >/dev/null || setup_error "python3 not found"
qemu-system-x86_64 -device help 2>/dev/null | grep -q '"virtio-keyboard-pci"' \
    || setup_error "this QEMU has no virtio-keyboard-pci device"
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
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-300}")

# The OS image in out/<compiler>/<profile>/, built once per
# compiler per gate by projects/indium/tools/build_os.sh.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)" || setup_error "mktemp -d failed (is TMPDIR full?)"
trap '[ -n "${KEEP_WORK:-}" ] && { mkdir -p "$KEEP_WORK"; cp "$WORK"/serial.log "$KEEP_WORK"/ 2>/dev/null; }; rm -rf "$WORK"' EXIT

mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"
printf '%s\n' "log-input" > "$WORK/esp/harland/cmdline"

vars=()
if [ -n "$OVMF_VARS" ]; then
    cp "$OVMF_VARS" "$WORK/vars.fd"
    vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
fi

# q35 with the PS/2 controller off, no USB controller and no other input
# device: virtio-keyboard-pci is the machine's only keyboard.
python3 - "$WORK/serial.log" "$TIMEOUT" "$POWEROFF_WAIT" "$KEYS" -- \
    qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 1 -m 512M \
    -machine q35,i8042=off \
    -display none -no-reboot \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-keyboard-pci \
    -device virtio-blk-pci,drive=initramfs \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -serial "file:$WORK/serial.log" <<'PY'
import os, socket, subprocess, sys, tempfile, time

log_path, timeout_s, poweroff_s, keys = (
    sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4])
qemu = sys.argv[6:]
pairs = [k.split(":") for k in keys.split()]

sock_dir = tempfile.mkdtemp(prefix="rz_vkbd_", dir=os.environ.get("SOCK_DIR", "/tmp"))
mon_path = os.path.join(sock_dir, "mon.sock")
qemu += ["-monitor", "unix:%s,server,nowait" % mon_path]
proc = subprocess.Popen(qemu, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def serial():
    try:
        with open(log_path, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return b""


def stop():
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def fail(msg):
    stop()
    print("FAIL: %s" % msg)
    try:
        err = proc.stderr.read() if proc.stderr is not None else b""
    except Exception:
        err = b""
    if err:
        sys.stderr.write(err.decode(errors="replace"))
    sys.exit(1)


def monitor_read(s, seconds=2.0):
    out = b""
    end = time.monotonic() + seconds
    s.settimeout(0.2)
    while time.monotonic() < end:
        try:
            d = s.recv(65536)
        except socket.timeout:
            if out.endswith(b"(qemu) "):
                break
            continue
        if not d:
            break
        out += d
        if out.endswith(b"(qemu) "):
            break
    return out


# Wait for the driver to publish its event queue before typing.
end = time.monotonic() + timeout_s
while True:
    data = serial()
    if b"[OK] VirtIO input device" in data:
        break
    if b"KERNEL PANIC" in data:
        fail("kernel panic before the virtio keyboard came up")
    if proc.poll() is not None:
        fail("QEMU exited before the virtio keyboard came up")
    if time.monotonic() > end:
        fail("no \"[OK] VirtIO input device\" within %ds" % timeout_s)
    time.sleep(0.25)
print("PASS: q35 boot brought up virtio-keyboard-pci as the only keyboard")

mon = socket.socket(socket.AF_UNIX)
mon.settimeout(5)
for _ in range(50):
    try:
        mon.connect(mon_path)
        break
    except OSError:
        time.sleep(0.2)
else:
    fail("could not connect the QEMU monitor socket")
monitor_read(mon)  # banner
for name, _code in pairs:
    mon.sendall(("sendkey %s\n" % name).encode())
    answer = monitor_read(mon)
    if b"invalid parameter" in answer.lower():
        fail("QEMU rejected sendkey %r" % name)
    time.sleep(0.3)
mon.close()
print("PASS: QEMU accepted sendkey %s" % " ".join(name for name, _ in pairs))

# Wait for the suite's verdict, then let init's exit power the machine off.
end = time.monotonic() + timeout_s
while True:
    data = serial()
    if b"KERNEL PANIC" in data:
        fail("kernel panic after the keys were injected")
    if b"ALL TESTS PASSED" in data or b"TESTS FAILED" in data:
        break
    if proc.poll() is not None:
        break
    if time.monotonic() > end:
        fail("no suite verdict within %ds" % timeout_s)
    time.sleep(0.5)

data = serial()
if b"ALL TESTS PASSED" not in data:
    fail("init's Tier-1 suite did not report ALL TESTS PASSED")

for _ in range(poweroff_s):
    if proc.poll() is not None:
        break
    time.sleep(1)
if proc.poll() is None:
    fail("QEMU did not power off after init exited")
if proc.returncode != 0:
    fail("QEMU exit status %d after init powered off" % proc.returncode)

if b"[virtio-input] transport: modern (MMIO)" not in data:
    fail("virtio-keyboard did not come up on the modern (MMIO) transport")
print("PASS: virtio-keyboard-pci is modern-only (no I/O BAR)")

text = data.decode(errors="replace")
for name, code in pairs:
    want = "[virtio-input] event type=1 code=%s value=1" % code
    if want not in text:
        fail("injected %s (evdev %s) never reached the kernel input queue" % (name, code))
    want = "key event code=%s value=1" % code
    if want not in text:
        fail("init did not read %s (evdev %s) through the input syscall" % (name, code))
print("PASS: all %d evdev codes reached the kernel queue and init's input check"
      % len(pairs))
print("PASS: init's Tier-1 suite: ALL TESTS PASSED; init exited and QEMU powered off")
PY
rc=$?
if [ "$rc" -ne 0 ]; then
    echo "----- serial tail -----"
    tail -c 2000 "$WORK/serial.log" 2>/dev/null | tr -d '\r'
    echo
    echo "-----------------------"
fi
exit "$rc"
