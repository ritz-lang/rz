#!/bin/bash
# QEMU USB mouse gate: a HID boot mouse on xHCI through the input syscalls.
#
# Boots Harland on q35 with the PS/2 controller off and one qemu-xhci
# carrying QEMU's usb-kbd and usb-mouse. The kernel's HID boot driver
# (kernel/src/drivers/usb/hid_boot.ritz) drives both: SET_PROTOCOL(boot),
# SET_IDLE, Configure Endpoint, a Normal TRB always queued. Once the mouse
# is ready the test moves it, clicks each button and turns the wheel
# through QMP input-send-event, and requires each record on both paths:
#
#   [usb] mouse event type=<t> code=<c> value=<v>   the kernel pointer queue
#   pointer ...                                    init's typed read
#
# init reads through ritzlib.input (input_check.ritz): a PointerTracker
# folds each report's motion into one PointerUpdate, the same records a
# virtio mouse gives (tools/test_virtio_pointer_boot.sh). The keyboard
# beside the mouse is still a keyboard; /test/cap_input_child is still
# refused the input syscalls without CAP_TYPE_INPUT.
#
# Usage: tools/test_usb_mouse_boot.sh
#        SKIP_BUILD=1     consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N   seconds the boot may take (default 300; TCG: x4)
#        ACCEL=kvm|tcg    the accelerator (default: KVM where it works, else
#                         TCG; tools/accel.sh)
#        POWEROFF_WAIT=N  seconds QEMU gets to power off after the verdict
#                         (default 15)
#        KEEP_WORK=DIR    copy serial.log into DIR as usb_mouse.log
#        OVMF_CODE=F      OVMF firmware (default: the usual paths)
#
# Exit: 0 = pass; 1 = the boot or a check failed; 3 = a required tool or the
#       build is missing (a SETUP ERROR, not a regression).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
POWEROFF_WAIT="${POWEROFF_WAIT:-15}"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v python3 >/dev/null || setup_error "python3 not found"
for dev in qemu-xhci usb-kbd usb-mouse; do
    qemu-system-x86_64 -device help 2>/dev/null | grep -q "\"$dev\"" \
        || setup_error "this QEMU has no $dev device"
done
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

# The OS image in out/<compiler>/<profile>/ (AGAST #5062), built once per
# compiler per gate by projects/indium/tools/build_os.sh.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)" || setup_error "mktemp -d failed (is TMPDIR full?)"
trap '[ -n "${KEEP_WORK:-}" ] && { mkdir -p "$KEEP_WORK"; cp "$WORK"/serial.log "$KEEP_WORK"/usb_mouse.log 2>/dev/null; }; rm -rf "$WORK"' EXIT

mkdir -p "$WORK/esp/EFI/BOOT" "$WORK/esp/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$WORK/esp/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$WORK/esp/harland/kernel.elf"

vars=()
if [ -n "$OVMF_VARS" ]; then
    cp "$OVMF_VARS" "$WORK/vars.fd"
    vars=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
fi

# q35 with the PS/2 controller off and no virtio input device: the USB
# keyboard and mouse are the machine's only input.
python3 - "$WORK/serial.log" "$TIMEOUT" "$POWEROFF_WAIT" -- \
    qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 1 -m 512M \
    -machine q35,i8042=off \
    -display none -no-reboot \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device qemu-xhci,id=xhci \
    -device usb-kbd,bus=xhci.0 \
    -device usb-mouse,bus=xhci.0,id=mouse \
    -device virtio-blk-pci,drive=initramfs \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -serial "file:$WORK/serial.log" <<'PY'
import json, os, socket, subprocess, sys, tempfile, time

log_path, timeout_s, poweroff_s = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
qemu = sys.argv[5:]

# (QMP events, the kernel's logged records, init's line). A report's motion
# is REL_X, REL_Y then a sync the kernel queues and logs; a wheel notch up
# is REL_WHEEL +1, then its sync.
EV_SYN, EV_KEY, EV_REL = 0, 1, 2
BTN_LEFT, BTN_RIGHT, BTN_MIDDLE = 272, 273, 274


def relative(dx, dy):
    return [{"type": "rel", "data": {"axis": "x", "value": dx}},
            {"type": "rel", "data": {"axis": "y", "value": dy}}]


def button(name, down):
    return [{"type": "btn", "data": {"button": name, "down": down}}]


STEPS = [
    (relative(5, -3), [(EV_REL, 0, 5), (EV_REL, 1, -3), (EV_SYN, 0, 0)],
     "pointer moved by dx=5 dy=-3"),
    (relative(-20, 7), [(EV_REL, 0, -20), (EV_REL, 1, 7)], "pointer moved by dx=-20 dy=7"),
    (button("left", True), [(EV_KEY, BTN_LEFT, 1)], "pointer button left down"),
    (button("left", False), [(EV_KEY, BTN_LEFT, 0)], "pointer button left up"),
    (button("right", True), [(EV_KEY, BTN_RIGHT, 1)], "pointer button right down"),
    (button("right", False), [(EV_KEY, BTN_RIGHT, 0)], "pointer button right up"),
    (button("middle", True), [(EV_KEY, BTN_MIDDLE, 1)], "pointer button middle down"),
    (button("middle", False), [(EV_KEY, BTN_MIDDLE, 0)], "pointer button middle up"),
    (button("wheel-up", True), [(EV_REL, 8, 1)], "pointer wheel 1"),
    (button("wheel-up", False), [], None),
    (button("wheel-down", True), [(EV_REL, 8, -1)], "pointer wheel -1"),
    (button("wheel-down", False), [], None),
]

sock_dir = tempfile.mkdtemp(prefix="rz_umouse_", dir=os.environ.get("SOCK_DIR", "/tmp"))
qmp_path = os.path.join(sock_dir, "qmp.sock")
qemu += ["-qmp", "unix:%s,server,nowait" % qmp_path]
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


class Qmp:
    """One QMP connection: a reply per command, asynchronous events skipped."""

    def __init__(self, path):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(5)
        for _ in range(50):
            try:
                self.sock.connect(path)
                break
            except OSError:
                time.sleep(0.2)
        else:
            fail("could not connect the QMP socket")
        self.buf = b""
        self.message()  # greeting
        self.execute("qmp_capabilities")

    def message(self):
        while b"\n" not in self.buf:
            d = self.sock.recv(65536)
            if not d:
                fail("QMP closed the connection")
            self.buf += d
        line, self.buf = self.buf.split(b"\n", 1)
        return json.loads(line)

    def execute(self, cmd, args=None):
        msg = {"execute": cmd}
        if args is not None:
            msg["arguments"] = args
        self.sock.sendall((json.dumps(msg) + "\n").encode())
        while True:
            reply = self.message()
            if "error" in reply:
                fail("QMP refused %s %r: %r" % (cmd, args, reply["error"]))
            if "return" in reply:
                return reply["return"]


# Wait for the HID boot driver to make both devices ready before moving.
end = time.monotonic() + timeout_s
while True:
    data = serial()
    if b": mouse ready" in data and b": keyboard ready" in data:
        break
    if b"KERNEL PANIC" in data:
        fail("kernel panic before the USB mouse was ready")
    if b"mouse stopped" in data or b"keyboard stopped" in data:
        fail("the HID boot driver stopped a device during bring-up")
    if proc.poll() is not None:
        fail("QEMU exited before the USB mouse was ready")
    if time.monotonic() > end:
        fail("no \": mouse ready\" and \": keyboard ready\" within %ds" % timeout_s)
    time.sleep(0.25)
text = serial().decode(errors="replace")
if "HID boot mouse on interface 0, endpoint 0x81" not in text:
    fail("the kernel did not take the usb-mouse as a HID boot mouse")
if "HID boot keyboard on interface 0, endpoint 0x81" not in text:
    fail("the kernel did not take the usb-kbd as a HID boot keyboard")
print("PASS: q35 boot drove a USB boot keyboard and a USB boot mouse on qemu-xhci")

# Sent the moment the mouse is ready, well ahead of init's input check:
# 50 ms apart, each step one report (the mouse is polled every 4 ms, and
# QEMU queues up to 16 reports), so init drains them in one read.
qmp = Qmp(qmp_path)
for events, _, _ in STEPS:
    qmp.execute("input-send-event", {"events": events})
    time.sleep(0.05)
print("PASS: QEMU moved the mouse, clicked each button and turned its wheel")

# Unplugged with the left button held: the detach releases it, so no drag
# outlives the mouse.
qmp.execute("input-send-event", {"events": button("left", True)})
time.sleep(0.05)
qmp.execute("device_del", {"id": "mouse"})
end = time.monotonic() + 10
while b"mouse gone, buttons released" not in serial():
    if proc.poll() is not None or time.monotonic() > end:
        fail("the unplugged mouse was not detached with its buttons released")
    time.sleep(0.05)
qmp.sock.close()
print("PASS: the mouse unplugged with its left button held was detached, the button released")

# Wait for the suite's verdict, then let init's exit power the machine off.
end = time.monotonic() + timeout_s
while True:
    data = serial()
    if b"KERNEL PANIC" in data:
        fail("kernel panic after the pointer was moved")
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

text = data.decode(errors="replace")

# Each step's records reached the pointer queue in order, and init read
# its lines in order.
at = 0
for _, records, _ in STEPS:
    for kind, code, value in records:
        want = "[usb] mouse event type=%d code=%d value=%d" % (kind, code, value)
        found = text.find(want, at)
        if found < 0:
            fail("%r never reached the kernel pointer queue (in order)" % want)
        at = found + len(want)
at = 0
for _, _, line in STEPS:
    if line is None:
        continue
    found = text.find(line, at)
    if found < 0:
        fail("init did not read %r (in order)" % line)
    at = found + len(line)
print("PASS: every motion, click and wheel notch reached the kernel queue "
      "and init as a typed pointer event")
gone = text.find("mouse gone, buttons released")
held = text.rfind("[usb] mouse event type=%d code=%d value=1" % (EV_KEY, BTN_LEFT), 0, gone)
if held < 0 or text.find("[usb] mouse event type=%d code=%d value=0" % (EV_KEY, BTN_LEFT), gone) < 0:
    fail("the held left button was not released onto the queue when the mouse went")
down = text.find("pointer button left down", at)
if down < 0 or text.find("pointer button left up", down) < 0:
    fail("init did not read the held button's press and its release at the unplug")
print("PASS: init read the held button's release at the unplug")
if "mouse stopped" in text:
    fail("the HID boot driver stopped the mouse")
if "[cap_input_child] PASS" not in text:
    fail("cap_input_child was not refused the input syscalls")
print("PASS: cap_input_child without CAP_TYPE_INPUT was refused (Perm)")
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
