#!/bin/bash
# L4: a static musl pthread program. Mutex, cond and join, a futex
# ping-pong, a read that stays blocked while another thread runs, and a
# thread stuck writing a full pipe beside one stuck polling an empty one.
#
# l4init is init. The guest's stdin is a pipe and its stdout is a pty.
# The payload is written only after `l4: other`, so that line was printed
# while the read was blocked.
#
# KVM on this host is the host CPU and that CPU has no SVM, so this forces
# TCG's qemu64 with svm and npt. The tier-1 list does not name this boot.
#
# Usage: tools/test_lx_l4_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N seconds the boot may take (default 600; TCG: x4)
#        KEEP_WORK=DIR  copy the serial log there
#        QEMU_MONITOR=P a unix socket for the QEMU monitor, to inspect a hung guest
#        OVMF_CODE=F    OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass; 1 a check or a build failed; 3 a required tool is missing.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"


EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v python3 >/dev/null || setup_error "python3 not found"
command -v timeout >/dev/null || setup_error "timeout not found"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi

. "$SCRIPT_DIR/accel.sh"
# KVM would pass -cpu host. This machine has no SVM.
accel_tcg "the guest runs under SVM and this host CPU has none" "$HARLAND_SVM_CPU"
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-600}")

# ritz1 is the self-hosted compiler. ritz1_bootstrap only builds ritz1.
export COMPILER=ritz1
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

( cd "$ROOT_DIR" && ./rz build lx --compiler "$OS_COMPILER" ) || { echo "FAIL: lx did not build"; exit 1; }

LX_ELF="$ROOT_DIR/projects/lx/build/debug/lx.elf"
LXK_ELF="$ROOT_DIR/projects/lx/build/debug/lxk.elf"
L4_ELF="$ROOT_DIR/projects/lx/build/debug/l4init.elf"
TEST_ELF="$ROOT_DIR/projects/lx/guest/l4test"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$LX_ELF" "$LXK_ELF" "$L4_ELF" "$TEST_ELF"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
LOG="$WORK/lx_l4_boot.log"
SAVED="$ROOT_DIR/projects/lx/build/l4-serial.log"
cleanup() {
    if [ -n "${qpid:-}" ] && kill -0 "$qpid" 2>/dev/null; then
        kill "$qpid" 2>/dev/null || true
        wait "$qpid" 2>/dev/null || true
    fi
    if [ -f "$LOG" ]; then
        mkdir -p "${SAVED%/*}" && cp "$LOG" "$SAVED" 2>/dev/null || true
    fi
    if [ -n "${KEEP_WORK:-}" ]; then
        mkdir -p "$KEEP_WORK"
        cp "$LOG" "$KEEP_WORK/lx_l4_boot.log" 2>/dev/null || true
    fi
    rm -rf "$WORK"
}
trap cleanup EXIT

BINDIR="$WORK/bindir"
mkdir -p "$BINDIR"
cp "$L4_ELF" "$BINDIR/l4init.elf"
cp "$LX_ELF" "$BINDIR/lx.elf"
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$BINDIR" --init l4init \
    --file "$TEST_ELF:/bin/l4test" \
    --file "$LXK_ELF:/bin/lxk.elf" \
    --output "$ESP/harland/initramfs.tar" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"

VARS=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        VARS=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

echo "--- boot: lx threads and futex (timeout ${TIMEOUT}s, ${ACCEL_ARGS[*]})"
MONITOR=none
[ -n "${QEMU_MONITOR:-}" ] && MONITOR="unix:$QEMU_MONITOR,server,nowait"
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 1 -m 2G \
    -display none -no-reboot -monitor "$MONITOR" -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "format=raw,file=fat:rw:$ESP"
rc=$?

if [ "$rc" -eq 124 ]; then
    echo "FAIL: timed out after ${TIMEOUT}s"
    exit 1
fi

if [ ! -f "$LOG" ]; then
    echo "FAIL: no serial log"
    exit 1
fi

python3 - "$LOG" <<'PY'
import re
import sys
log = open(sys.argv[1], "rb").read()
fail = False
for bad in (b"KERNEL PANIC", b"EXCEPTION", b"[vm] exit"):
    if bad in log:
        print("FAIL: found", bad.decode())
        fail = True
allowed = (
    b"l4: child SIGILL ok\n",
    b"l4: child SIGALRM ok\n",
    b"l4: child SIGSEGV ok\n",
    b"l4: munmap isolated\n",
    b"l4: preempted ok\n",
    b"l4: signal return ok\n",
    b"l4: handler context ok\n",
    b"l4: cancelled ok\n",
    b"l4: four vcpus ok\n",
    b"l4: stress 4000 ok\n",
    b"l4: sync ok\n",
    b"l4: resumed ok\n",
    b"l4: other\n",
    b"l4: got abcd\n",
    b"l4: busy sibling ok\n",
    b"l4: ran on\n",
    b"l4: fed ok\n",
    b"l4: unstuck ok\n",
    b"l4: stall 1 ok\n",
    b"l4: stall 4 ok\n",
    b"l4: done\n",
)
start = 0
while True:
    at = log.find(b"l4: ", start)
    if at < 0:
        break
    nl = log.find(b"\n", at)
    if nl < 0:
        nl = len(log)
    line = log[at:nl + 1]
    figure = re.fullmatch(rb"l4: (futex 1000|host call us) [0-9]+\n", line)
    if line not in allowed and figure is None:
        print("FAIL: driver", line.decode(errors="replace").rstrip())
        fail = True
    start = at + 4
marks = [
    b"l4: child SIGILL ok\n",
    b"l4: child SIGALRM ok\n",
    b"l4: child SIGSEGV ok\n",
    b"l4: munmap isolated\n",
    b"l4: preempted ok\n",
    b"l4: signal return ok\n",
    b"l4: handler context ok\n",
    b"l4: cancelled ok\n",
    b"l4: four vcpus ok\n",
    b"l4: stress 4000 ok\n",
    b"l4: sync ok\n",
    b"l4: futex 1000 ",
    b"l4: resumed ok\n",
    b"l4: other\n",
    b"l4: got abcd",
    b"l4: busy sibling ok\n",
    b"l4: stall 1 ok\n",
    b"l4: stall 4 ok\n",
    b"l4: done\n",
    b"[exit] init exited with code 0",
]
pos = 0
for mark in marks:
    at = log.find(mark, pos)
    if at < 0:
        print("FAIL: missing", mark.decode())
        fail = True
        break
    pos = at + len(mark)
if fail:
    sys.exit(1)
m = re.search(rb"l4: futex 1000 ([0-9]+)", log)
if m is None or int(m.group(1)) == 0:
    print("FAIL: futex cycles missing or zero")
    sys.exit(1)
print("PASS: mutex, cond, join, futex", int(m.group(1)) / 1000, "TSC ticks per round trip, blocked read")
PY
status=$?
if [ "$status" -ne 0 ]; then
    echo "----- serial -----"
    tail -n 160 "$LOG" || true
    exit 1
fi
exit 0
