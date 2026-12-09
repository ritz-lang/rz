#!/bin/bash
# L3: interactive ash on a pty, then rzsh pipes a native echo into Linux wc.
#
# l3init is init. It drives busybox ash (pipeline, jobs, fg, Ctrl-C) and
# then `rzsh -c '/bin/echo alpha | /bin/busybox wc'`. The Linux binary is
# not native, so rzsh starts it through /bin/lx.
#
# KVM on this host is the host CPU and that CPU has no SVM, so this forces
# TCG's qemu64 with svm and npt. The tier-1 list does not name this boot.
#
# Usage: tools/test_lx_l3_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N seconds the boot may take (default 600; TCG: x4)
#        KEEP_WORK=DIR  copy the serial log there
#        OVMF_CODE=F    OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass; 1 a check or a build failed; 3 a required tool is missing.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"

export RZ_IMPL="${RZ_IMPL:-rz0}"
export RITZ_RLLVM="${RITZ_RLLVM:-$ROOT_DIR/projects/ritz/build/producers/6d09671a75b8/rllvm}"
export RITZ_RAZM="${RITZ_RAZM:-$ROOT_DIR/projects/ritz/build/producers/6d09671a75b8/razm}"
export RITZ_RLD="${RITZ_RLD:-$ROOT_DIR/projects/rld/build/debug/rld}"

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
# qemu64 has SSE2. lx is compiled for x86-64-v2, whose copy loops use
# SSE4.1. Without these flags that instruction shuts the guest down.
accel_tcg "svm" "qemu64,+svm,+npt,+ssse3,+sse4.1,+sse4.2,+popcnt"
TIMEOUT=$(accel_timeout "${BOOT_TIMEOUT:-600}")

. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

( cd "$ROOT_DIR" && ./rz build lx --compiler "$OS_COMPILER" && ./rz build rzsh --compiler "$OS_COMPILER" ) || { echo "FAIL: lx or rzsh did not build"; exit 1; }

LX_ELF="$ROOT_DIR/projects/lx/build/debug/lx.elf"
LXK_ELF="$ROOT_DIR/projects/lx/build/debug/lxk.elf"
L3_ELF="$ROOT_DIR/projects/lx/build/debug/l3init.elf"
RZSH_ELF="$ROOT_DIR/projects/rzsh/build/debug/rzsh.elf"
ECHO_ELF="$INITRAMFS_BIN/echo.elf"
BUSYBOX="$ROOT_DIR/projects/lx/guest/busybox-job"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$LX_ELF" "$LXK_ELF" "$L3_ELF" "$RZSH_ELF" "$ECHO_ELF" "$BUSYBOX" "$RITZ_RLD"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
LOG="$WORK/lx_l3_boot.log"
SAVED="$ROOT_DIR/projects/lx/guest/l3-serial.log"
cleanup() {
    if [ -n "${qpid:-}" ] && kill -0 "$qpid" 2>/dev/null; then
        kill "$qpid" 2>/dev/null || true
        wait "$qpid" 2>/dev/null || true
    fi
    if [ -f "$LOG" ]; then
        cp "$LOG" "$SAVED" 2>/dev/null || true
    fi
    if [ -n "${KEEP_WORK:-}" ]; then
        mkdir -p "$KEEP_WORK"
        cp "$LOG" "$KEEP_WORK/lx_l3_boot.log" 2>/dev/null || true
    fi
    rm -rf "$WORK"
}
trap cleanup EXIT

BINDIR="$WORK/bindir"
mkdir -p "$BINDIR"
cp "$L3_ELF" "$BINDIR/l3init.elf"
cp "$LX_ELF" "$BINDIR/lx.elf"
cp "$RZSH_ELF" "$BINDIR/rzsh.elf"
cp "$ECHO_ELF" "$BINDIR/echo.elf"
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$BINDIR" --init l3init \
    --file "$BUSYBOX:/bin/busybox" \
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

echo "--- boot: lx ash and pipe (timeout ${TIMEOUT}s, ${ACCEL_ARGS[*]})"
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 1 -m 2G \
    -display none -no-reboot -monitor none -serial "file:$LOG" \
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
import sys
log = open(sys.argv[1], "rb").read()
fail = False
for bad in (b"KERNEL PANIC", b"EXCEPTION", b"[vm] exit", b"can't access tty", b"l3: "):
    # "l3: ash", "l3: pipe" and "l3: done" are the progress lines. Any other
    # "l3: " line is a driver failure.
    if bad != b"l3: " and bad in log:
        print("FAIL: found", bad.decode())
        fail = True
if b"l3: " in log:
    allowed = (b"l3: ash\n", b"l3: pipe\n", b"l3: done\n")
    start = 0
    while True:
        at = log.find(b"l3: ", start)
        if at < 0:
            break
        line = log[at:log.find(b"\n", at) + 1]
        if line not in allowed:
            print("FAIL: driver", line.decode(errors="replace").rstrip())
            fail = True
        start = at + 4
wc = b"1         1         6"
marks = [b"l3: ash\n", wc, b"Running", b"alive\n", b"l3: pipe\n", wc, b"l3: done\n", b"[exit] init exited with code 0"]
pos = 0
for mark in marks:
    at = log.find(mark, pos)
    if at < 0:
        print("FAIL: missing", mark.decode())
        fail = True
        break
    pos = at + len(mark)
run_at = log.find(b"Running")
if run_at < 0 or log.find(b"sleep", run_at, run_at + 64) < 0:
    print("FAIL: jobs did not name sleep")
    fail = True
if fail:
    sys.exit(1)
print("PASS: ash pipeline, jobs, fg, interrupt, native pipe")
PY
status=$?
if [ "$status" -ne 0 ]; then
    echo "----- serial -----"
    tail -n 160 "$LOG" || true
    exit 1
fi
exit 0
