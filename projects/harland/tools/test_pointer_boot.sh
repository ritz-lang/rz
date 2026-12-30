#!/bin/bash
# QEMU pointer gate: a USB boot mouse, then a virtio tablet and a virtio
# mouse, through the input syscalls, in one boot.
#
# Boots Harland on q35 with the PS/2 controller off, one qemu-xhci with
# usb-kbd and usb-mouse, and three virtio input devices: a keyboard, a
# tablet and a mouse (MAX_INPUT_DEVICES). The kernel's HID boot driver
# (kernel/src/drivers/usb/hid_boot.ritz) drives the USB pair:
# SET_PROTOCOL(boot), SET_IDLE, Configure Endpoint, a Normal TRB always
# queued. The test moves, clicks and turns each pointer through QMP
# input-send-event and requires each record on both paths:
#
#   [usb] mouse event type=<t> code=<c> value=<v>      the kernel's queue
#   [virtio-input] event type=<t> code=<c> value=<v>   (the word log-input)
#   pointer ...                                        init's typed read
#
# init (projects/indium/src/input_check.ritz) reads through ritzlib.input: a
# PointerTracker folds each packet into a PointerUpdate, and input_axis gives
# the tablet's range. /test/cap_input_child in the same suite is refused
# InputPoll, InputRead and InputAxis without CAP_TYPE_INPUT.
#
# QMP's input-send-event sends each kind of event to a device that takes it
# (naming one needs a display console, and this boot has none), the one the
# guest started last first. So the USB mouse goes first: its steps, then its
# unplug with the left button held, which must release it. Then absolute
# positions, in QEMU's 0..32767 scale that is also the tablet's, reach the
# tablet and relative motion the virtio mouse; buttons and the wheel reach
# one of the two, and either queues the same records.
#
# Every step is injected before init reads any: init's input check reads
# what is queued and returns once the queue stays empty, then the suite ends
# and the machine powers off. If the check starts before the last step is
# sent, the run fails naming that race.
#
# Usage: tools/test_pointer_boot.sh
#        SKIP_BUILD=1     consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N   seconds the boot may take (default 300; TCG: x4)
#        ACCEL=kvm|tcg    the accelerator (default: KVM where it works, else
#                         TCG; tools/accel.sh)
#        POWEROFF_WAIT=N  seconds QEMU gets to power off after the verdict
#                         (default 15)
#        KEEP_WORK=DIR    copy serial.log into DIR as pointer.log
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
for dev in qemu-xhci usb-kbd usb-mouse virtio-keyboard-pci virtio-tablet-pci virtio-mouse-pci; do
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

# The OS image in out/<compiler>/<profile>/, built once per
# compiler per gate by projects/indium/tools/build_os.sh.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

for f in "$KERNEL_ELF" "$LOADER_EFI" "$INITRAMFS_BIN/init.elf"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)" || setup_error "mktemp -d failed (is TMPDIR full?)"
trap '[ -n "${KEEP_WORK:-}" ] && { mkdir -p "$KEEP_WORK"; cp "$WORK"/serial.log "$KEEP_WORK"/pointer.log 2>/dev/null; }; rm -rf "$WORK"' EXIT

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

# q35 with the PS/2 controller off: the USB and virtio devices are the
# machine's only input.
python3 - "$WORK/serial.log" "$TIMEOUT" "$POWEROFF_WAIT" -- \
    qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 1 -m 512M \
    -machine q35,i8042=off \
    -display none -no-reboot \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device qemu-xhci,id=xhci \
    -device usb-kbd,bus=xhci.0 \
    -device usb-mouse,bus=xhci.0,id=usbmouse \
    -device virtio-keyboard-pci \
    -device virtio-tablet-pci \
    -device virtio-mouse-pci \
    -device virtio-blk-pci,drive=initramfs \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -serial "file:$WORK/serial.log" <<'PY'
import json, os, socket, subprocess, sys, tempfile, time

log_path, timeout_s, poweroff_s = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
qemu = sys.argv[5:]

# (QMP events, the kernel's logged records, init's line). A report's motion
# is REL_X, REL_Y then a sync the kernel queues and logs; a wheel notch up
# is REL_WHEEL +1, then its sync.
EV_SYN, EV_KEY, EV_REL, EV_ABS = 0, 1, 2, 3
BTN_LEFT, BTN_RIGHT, BTN_MIDDLE = 272, 273, 274


def absolute(x, y):
    return [{"type": "abs", "data": {"axis": "x", "value": x}},
            {"type": "abs", "data": {"axis": "y", "value": y}}]


def relative(dx, dy):
    return [{"type": "rel", "data": {"axis": "x", "value": dx}},
            {"type": "rel", "data": {"axis": "y", "value": dy}}]


def button(name, down):
    return [{"type": "btn", "data": {"button": name, "down": down}}]


USB_STEPS = [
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

# The tablet's positions, then buttons, motion and the wheel. A tablet's packet
# is ABS_X, ABS_Y then a sync the kernel queues unlogged.
VIRTIO_STEPS = [
    (absolute(1000, 2000), [(EV_ABS, 0, 1000), (EV_ABS, 1, 2000)],
     "pointer moved to x=1000 y=2000"),
    (absolute(30000, 400), [(EV_ABS, 0, 30000), (EV_ABS, 1, 400)],
     "pointer moved to x=30000 y=400"),
    (button("left", True), [(EV_KEY, BTN_LEFT, 1)], "pointer button left down"),
    (button("left", False), [(EV_KEY, BTN_LEFT, 0)], "pointer button left up"),
    (button("right", True), [(EV_KEY, BTN_RIGHT, 1)], "pointer button right down"),
    (button("right", False), [(EV_KEY, BTN_RIGHT, 0)], "pointer button right up"),
    (button("middle", True), [(EV_KEY, BTN_MIDDLE, 1)], "pointer button middle down"),
    (button("middle", False), [(EV_KEY, BTN_MIDDLE, 0)], "pointer button middle up"),
    (relative(11, -4), [(EV_REL, 0, 11), (EV_REL, 1, -4)],
     "pointer moved by dx=11 dy=-4"),
    (button("wheel-up", True), [(EV_REL, 8, 1)], "pointer wheel 1"),
    (button("wheel-up", False), [], None),
    (button("wheel-down", True), [(EV_REL, 8, -1)], "pointer wheel -1"),
    (button("wheel-down", False), [], None),
]

sock_dir = tempfile.mkdtemp(prefix="rz_ptr_", dir=os.environ.get("SOCK_DIR", "/tmp"))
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
    if (b": mouse ready" in data and b": keyboard ready" in data
            and b"[OK] VirtIO input device" in data):
        break
    if b"KERNEL PANIC" in data:
        fail("kernel panic before the USB mouse was ready")
    if b"mouse stopped" in data or b"keyboard stopped" in data:
        fail("the HID boot driver stopped a device during bring-up")
    if proc.poll() is not None:
        fail("QEMU exited before the USB mouse was ready")
    if time.monotonic() > end:
        fail("no \": mouse ready\", \": keyboard ready\" and \"[OK] VirtIO input device\" "
             "within %ds" % timeout_s)
    time.sleep(0.05)
text = serial().decode(errors="replace")
if "HID boot mouse on interface 0, endpoint 0x81" not in text:
    fail("the kernel did not take the usb-mouse as a HID boot mouse")
if "HID boot keyboard on interface 0, endpoint 0x81" not in text:
    fail("the kernel did not take the usb-kbd as a HID boot keyboard")
print("PASS: q35 boot drove a USB boot keyboard and a USB boot mouse on qemu-xhci")
for kind in ("keyboard", "mouse"):
    if "[virtio-input] %s\n" % kind not in text.replace("\r", ""):
        fail("the kernel did not report a virtio %s" % kind)
if "[virtio-input] tablet, x 0..32767, y 0..32767" not in text:
    fail("the kernel did not report the tablet with its 0..32767 axes")
print("PASS: the same boot brought up a virtio keyboard, tablet and mouse")

def usb_record(kind, code, value):
    return b"[usb] mouse event type=%d code=%d value=%d" % (kind, code, value)


def await_records(recs, at):
    """Each of `recs` logged in order after offset `at`; where they end."""
    end = time.monotonic() + step_s
    while True:
        data = serial()
        pos = at
        for rec in recs:
            found = data.find(usb_record(*rec), pos)
            if found < 0:
                break
            pos = found + len(usb_record(*rec))
        else:
            return pos
        if b"KERNEL PANIC" in data:
            fail("kernel panic while the USB mouse was driven")
        if proc.poll() is not None:
            fail("QEMU exited while the USB mouse was driven")
        if time.monotonic() > end:
            fail("%r never reached the kernel pointer queue within %ds of its step"
                 % (usb_record(*rec).decode(), step_s))
        time.sleep(0.01)


# QEMU's usb-mouse adds a report to the last one the guest has not read yet
# when it changes no button, and a wheel notch changes none: a notch up and
# a notch down sent before the guest polls sum to nothing. So each step waits
# until the kernel has logged the records of the one before it.
step_s = max(10, timeout_s // 10)
qmp = Qmp(qmp_path)
logged = len(serial())
for events, recs, _ in USB_STEPS:
    qmp.execute("input-send-event", {"events": events})
    logged = await_records(recs, logged)
print("PASS: QEMU moved the mouse, clicked each button and turned its wheel")

# Unplugged with the left button held: the detach releases it, so no drag
# outlives the mouse.
qmp.execute("input-send-event", {"events": button("left", True)})
await_records([(EV_KEY, BTN_LEFT, 1)], logged)
qmp.execute("device_del", {"id": "usbmouse"})
end = time.monotonic() + 10
while b"mouse gone, buttons released" not in serial():
    if proc.poll() is not None or time.monotonic() > end:
        fail("the unplugged mouse was not detached with its buttons released")
    time.sleep(0.05)
print("PASS: the mouse unplugged with its left button held was detached, the button released")

# The virtio drivers posted 64 event buffers a device, more than these steps
# queue, so they go out back to back.
for events, _, _ in VIRTIO_STEPS:
    qmp.execute("input-send-event", {"events": events})
qmp.sock.close()
if b"[test] input ..." in serial():
    fail("init's input check started before every step was injected")
print("PASS: QEMU moved and clicked the tablet, then moved the virtio mouse and turned its wheel")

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

for want in ("pointer axis x 0..32767", "pointer axis y 0..32767"):
    if want not in text:
        fail("init did not read the tablet's range through input_axis: %r" % want)
print("PASS: input_axis gave the tablet's 0..32767 axes")


def in_order(wants, what):
    """Each of `wants` in the log after the one before it; where they end."""
    at = 0
    for want in wants:
        found = text.find(want, at)
        if found < 0:
            fail("%r %s (in order)" % (want, what))
        at = found + len(want)
    return at


def records(steps, source):
    return ["[%s] event type=%d code=%d value=%d" % (source, kind, code, value)
            if source == "virtio-input" else
            "[usb] mouse event type=%d code=%d value=%d" % (kind, code, value)
            for _, recs, _ in steps for kind, code, value in recs]


def lines(steps):
    return [line for _, _, line in steps if line is not None]


# The drag the unplug ends.
HELD = ["pointer button left down", "pointer button left up"]

# Each step's records reached the kernel's queue and init read its lines, in
# order. The two sets share lines ("pointer button left down"), so every
# line's count is checked too: neither set can stand in for the other.
in_order(records(USB_STEPS, "usb"), "never reached the kernel pointer queue")
in_order(records(VIRTIO_STEPS, "virtio-input"), "never reached the kernel input queue")
in_order(lines(USB_STEPS) + HELD, "was not read by init")
in_order(lines(VIRTIO_STEPS), "was not read by init")
wanted = lines(USB_STEPS) + HELD + lines(VIRTIO_STEPS)
seen = text.replace("\r", "").split("\n")
for line in sorted(set(wanted)):
    got = sum(row.endswith(line) for row in seen)
    if got != wanted.count(line):
        fail("init read %r %d times, not %d" % (line, got, wanted.count(line)))
print("PASS: every position, click, motion and wheel notch reached the kernel's queues "
      "and init as a typed pointer event")
gone = text.find("mouse gone, buttons released")
held = text.rfind("[usb] mouse event type=%d code=%d value=1" % (EV_KEY, BTN_LEFT), 0, gone)
if held < 0 or text.find("[usb] mouse event type=%d code=%d value=0" % (EV_KEY, BTN_LEFT), gone) < 0:
    fail("the held left button was not released onto the queue when the mouse went")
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
