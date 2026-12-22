#!/bin/bash
# QEMU virtio pointer gate: tablet and mouse through the input syscalls.
#
# Boots Harland on q35 with three virtio input devices, a keyboard, a tablet
# and a mouse (the kernel drives each; MAX_INPUT_DEVICES), moves and clicks
# each pointer through QMP input-send-event, and requires each record on both
# paths:
#
#   [virtio-input] event type=<t> code=<c> value=<v>   the kernel input queue
#   pointer ...                                       init's typed read
#
# init reads through ritzlib.input: a PointerTracker folds each packet into a
# PointerUpdate, and input_axis gives the tablet's range. /test/cap_input_child
# in the same suite is refused InputPoll and InputRead without CAP_TYPE_INPUT,
# and InputAxis too.
#
# QMP, not the HMP monitor: QEMU 10.2's `mouse_move` queues only relative
# motion, which the mouse takes even while a tablet is attached. QMP's
# input-send-event sends each kind of event to the device that takes it
# (naming one needs a display console, and this boot has none): absolute
# positions, in QEMU's 0..32767 scale that is also the tablet's, reach the
# tablet and relative motion the mouse. Buttons and the wheel reach one of
# the two; either queues the same records.
#
# Every step is injected before init reads any: init's input check reads
# what is queued and returns once the queue stays empty, then the suite ends
# and the machine powers off. So the steps go out back to back the moment the
# driver posts its event buffers (64 a device, more than the steps queue),
# over a QMP connection opened before then. If init's check starts before the
# last step is sent, or QEMU closes the connection mid-injection, the run
# fails naming that race.
#
# Usage: tools/test_virtio_pointer_boot.sh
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
for dev in virtio-keyboard-pci virtio-tablet-pci virtio-mouse-pci; do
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

# q35 with the PS/2 controller off and no USB controller: the three virtio
# devices are the machine's only input.
python3 - "$WORK/serial.log" "$TIMEOUT" "$POWEROFF_WAIT" -- \
    qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 1 -m 512M \
    -machine q35,i8042=off \
    -display none -no-reboot \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${vars[@]}" \
    -drive "format=raw,file=fat:rw:$WORK/esp" \
    -device virtio-keyboard-pci \
    -device virtio-tablet-pci,id=tablet \
    -device virtio-mouse-pci,id=mouse \
    -device virtio-blk-pci,drive=initramfs \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs" \
    -serial "file:$WORK/serial.log" <<'PY'
import json, os, socket, subprocess, sys, tempfile, time

log_path, timeout_s, poweroff_s = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
qemu = sys.argv[5:]

# (the device meant, QMP events, the kernel's logged records, init's line).
# A tablet's packet is ABS_X, ABS_Y then a sync the kernel queues unlogged;
# a wheel notch up is REL_WHEEL +1.
EV_KEY, EV_REL, EV_ABS = 1, 2, 3
BTN_LEFT, BTN_RIGHT, BTN_MIDDLE = 272, 273, 274


def absolute(x, y):
    return [{"type": "abs", "data": {"axis": "x", "value": x}},
            {"type": "abs", "data": {"axis": "y", "value": y}}]


def relative(dx, dy):
    return [{"type": "rel", "data": {"axis": "x", "value": dx}},
            {"type": "rel", "data": {"axis": "y", "value": dy}}]


def button(name, down):
    return [{"type": "btn", "data": {"button": name, "down": down}}]


STEPS = [
    ("tablet", absolute(1000, 2000), [(EV_ABS, 0, 1000), (EV_ABS, 1, 2000)],
     "pointer moved to x=1000 y=2000"),
    ("tablet", absolute(30000, 400), [(EV_ABS, 0, 30000), (EV_ABS, 1, 400)],
     "pointer moved to x=30000 y=400"),
    ("tablet", button("left", True), [(EV_KEY, BTN_LEFT, 1)], "pointer button left down"),
    ("tablet", button("left", False), [(EV_KEY, BTN_LEFT, 0)], "pointer button left up"),
    ("tablet", button("right", True), [(EV_KEY, BTN_RIGHT, 1)], "pointer button right down"),
    ("tablet", button("right", False), [(EV_KEY, BTN_RIGHT, 0)], "pointer button right up"),
    ("tablet", button("middle", True), [(EV_KEY, BTN_MIDDLE, 1)], "pointer button middle down"),
    ("tablet", button("middle", False), [(EV_KEY, BTN_MIDDLE, 0)], "pointer button middle up"),
    ("mouse", relative(5, -3), [(EV_REL, 0, 5), (EV_REL, 1, -3)],
     "pointer moved by dx=5 dy=-3"),
    ("mouse", button("wheel-up", True), [(EV_REL, 8, 1)], "pointer wheel 1"),
    ("mouse", button("wheel-up", False), [], None),
    ("mouse", button("wheel-down", True), [(EV_REL, 8, -1)], "pointer wheel -1"),
    ("mouse", button("wheel-down", False), [], None),
]

sock_dir = tempfile.mkdtemp(prefix="rz_vptr_", dir=os.environ.get("SOCK_DIR", "/tmp"))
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
            try:
                d = self.sock.recv(65536)
            except OSError as e:
                fail("QMP: no reply from QEMU (%s)" % e)
            if not d:
                fail("QMP closed the connection")
            self.buf += d
        line, self.buf = self.buf.split(b"\n", 1)
        return json.loads(line)

    def execute(self, cmd, args=None):
        msg = {"execute": cmd}
        if args is not None:
            msg["arguments"] = args
        try:
            self.sock.sendall((json.dumps(msg) + "\n").encode())
        except OSError as e:
            fail("QMP %s: QEMU closed the connection (%s); did the guest "
                 "power off first?" % (cmd, e))
        while True:
            reply = self.message()
            if "error" in reply:
                fail("QMP refused %s %r: %r" % (cmd, args, reply["error"]))
            if "return" in reply:
                return reply["return"]


qmp = Qmp(qmp_path)

# Wait for the driver to publish its event queues before moving.
end = time.monotonic() + timeout_s
while True:
    data = serial()
    if b"[OK] VirtIO input device" in data:
        break
    if b"KERNEL PANIC" in data:
        fail("kernel panic before the virtio input devices came up")
    if proc.poll() is not None:
        fail("QEMU exited before the virtio input devices came up")
    if time.monotonic() > end:
        fail("no \"[OK] VirtIO input device\" within %ds" % timeout_s)
    time.sleep(0.05)

for _, events, _, _ in STEPS:
    qmp.execute("input-send-event", {"events": events})
qmp.sock.close()
if b"[test] input ..." in serial():
    fail("init's input check started before every step was injected")

text = serial().decode(errors="replace")
for kind in ("keyboard", "mouse"):
    if "[virtio-input] %s\n" % kind not in text.replace("\r", ""):
        fail("the kernel did not report a virtio %s" % kind)
if "[virtio-input] tablet, x 0..32767, y 0..32767" not in text:
    fail("the kernel did not report the tablet with its 0..32767 axes")
print("PASS: q35 boot brought up a virtio keyboard, tablet and mouse")
print("PASS: QEMU moved and clicked the tablet, then moved the mouse and turned its wheel")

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

# Each step's records reached the queue, and init read its lines in order.
at = 0
for device, _, records, line in STEPS:
    for kind, code, value in records:
        want = "[virtio-input] event type=%d code=%d value=%d" % (kind, code, value)
        if want not in text:
            fail("%s: %r never reached the kernel input queue" % (device, want))
    if line is None:
        continue
    found = text.find(line, at)
    if found < 0:
        fail("%s: init did not read %r (in order)" % (device, line))
    at = found + len(line)
print("PASS: every position, click, motion and wheel notch reached the kernel queue "
      "and init as a typed pointer event")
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
