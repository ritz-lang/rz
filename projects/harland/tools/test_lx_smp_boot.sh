#!/bin/bash
# SMP: one process's threads on four vCPUs at once. Two of smptest's
# threads on different vCPUs hand a futex word between them; a page one
# thread makes read-only must stop another vCPU's writes before mprotect
# returns (lxk's TLB shootdown); and four CPU-bound workers, each on a
# vCPU of its own, must finish in under SCALE_LIMIT per mille of the time
# the same four take on a one-vCPU guest. 250 is a perfect quarter, and an
# undisturbed run measures 250-300; the limit is 500 because each vCPU is
# a QEMU thread, and on a loaded or hybrid host one of them can run ~1.7x
# slower than the rest for a whole boot. vCPUs that took turns measure
# 1000 or more. Last, l4test's stall: with a thread stuck writing a full
# host pipe and one stuck polling an empty one, a third's host calls must
# go on: no host wait may hold the others' calls. The time each takes is printed.
#
# smpinit is init: it runs `smptest work` under `lx --cpus 1`, then all of
# smptest under `lx --cpus 4`. Under TCG the BSP runs no vCPU runner and
# the runners skip lx's own CPU, so six CPUs leave four runner CPUs and
# the vCPUs run at once. KVM on this host is the host CPU and that
# CPU has no SVM, so this forces TCG's qemu64 with svm and npt. The tier-1
# list does not name this boot.
#
# Usage: tools/test_lx_smp_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image
#        BOOT_TIMEOUT=N seconds the boot may take (default 600; TCG: x4)
#        KEEP_WORK=DIR  copy the serial log there
#        SCALE_LIMIT=P  the scale check's ceiling, per mille (default 500)
#        OVMF_CODE=F    OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass; 1 a check or a build failed; 3 a required tool is missing.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"

export RZ_IMPL="${RZ_IMPL:-rz0}"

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
SMP_ELF="$ROOT_DIR/projects/lx/build/debug/smpinit.elf"
TEST_ELF="$ROOT_DIR/projects/lx/guest/smptest"
STALL_ELF="$ROOT_DIR/projects/lx/guest/l4test"
for f in "$KERNEL_ELF" "$LOADER_EFI" "$LX_ELF" "$LXK_ELF" "$SMP_ELF" "$TEST_ELF" "$STALL_ELF"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done

WORK="$(mktemp -d)"
LOG="$WORK/lx_smp_boot.log"
cleanup() {
    if [ -n "${qpid:-}" ] && kill -0 "$qpid" 2>/dev/null; then
        kill "$qpid" 2>/dev/null || true
        wait "$qpid" 2>/dev/null || true
    fi
    if [ -n "${KEEP_WORK:-}" ]; then
        mkdir -p "$KEEP_WORK"
        cp "$LOG" "$KEEP_WORK/lx_smp_boot.log" 2>/dev/null || true
    fi
    rm -rf "$WORK"
}
trap cleanup EXIT

BINDIR="$WORK/bindir"
mkdir -p "$BINDIR"
cp "$SMP_ELF" "$BINDIR/smpinit.elf"
cp "$LX_ELF" "$BINDIR/lx.elf"
ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$BINDIR" --init smpinit \
    --file "$TEST_ELF:/bin/smptest" \
    --file "$STALL_ELF:/bin/l4test" \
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

echo "--- boot: lx threads on four vCPUs at once (timeout ${TIMEOUT}s, ${ACCEL_ARGS[*]})"
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL_ARGS[@]}" -smp 6 -m 2G \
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

python3 - "$LOG" "${SCALE_LIMIT:-500}" <<'PY'
import os
import re
import sys
log = open(sys.argv[1], "rb").read()
limit = int(sys.argv[2])
fail = False
for bad in (b"KERNEL PANIC", b"EXCEPTION", b"[vm] exit"):
    if bad in log:
        print("FAIL: found", bad.decode())
        fail = True
for nr in re.findall(rb"enosys ([0-9]+)", log):
    print("FAIL: lxk answered ENOSYS to syscall", nr.decode())
    fail = True
for line in re.findall(rb"smp: FAIL [^\n]*", log):
    print("FAIL:", line.decode(errors="replace"))
    fail = True
spread = re.search(rb"smp: spread ([0-9 ]+)\n", log)
cpus = spread.group(1).split() if spread else []
if len(cpus) != 4 or len(set(cpus)) != 4:
    print("FAIL: the workers did not run on four vCPUs:", b" ".join(cpus).decode())
    fail = True
if re.search(rb"smp: futex 10000 [0-9]+ [0-9]+", log) is None:
    print("FAIL: no futex ping-pong")
    fail = True
if b"smp: shootdown ok" not in log:
    print("FAIL: no shootdown check")
    fail = True
works = {}
fastest = {}            # per run: the least time, in ms, one worker took
worker_ms = []
for line in log.split(b"\n"):
    each = re.match(rb"smp: workers((?: [0-9]+:[0-9]+)+)", line)
    if each:
        worker_ms += [int(w.split(b":")[1]) for w in each.group(1).split()]
    done = re.match(rb"smp: work ([0-9]+) ([0-9]+) ([0-9]+)", line)
    if done and int(done.group(2)) == 4:
        works[int(done.group(1))] = int(done.group(3))
        fastest[int(done.group(1))] = min(worker_ms) if worker_ms else None
        worker_ms = []
scale = None
if 1 not in works or 4 not in works:
    print("FAIL: no work time from both the one-vCPU and the four-vCPU run:", works)
    fail = True
elif fastest.get(4) is None or fastest[4] * 4 * 1000 * 3 < works[1]:
    # Each worker does a quarter of the one-vCPU run's work, so none can
    # take under a third of a quarter of it (3x for the host's core speeds)
    # unless the guest's clock ran at another rate in one of the runs.
    print("FAIL: the guest clock disagrees with itself: a worker on four vCPUs took",
          fastest.get(4), "ms, four on one vCPU", works[1] // 1000, "ms")
    fail = True
else:
    scale = works[4] * 1000 // works[1]
    if scale >= limit:
        print("FAIL: four workers on four vCPUs took", scale, "per mille of their time on one vCPU;",
              "the limit is", limit, "(host load %.1f on %d CPUs)" % (os.getloadavg()[0], os.cpu_count()))
        fail = True
if log.count(b"smp: done") != 2 or log.count(b"smpinit: lx exited 0") != 2:
    print("FAIL: smptest did not finish, or an lx run did not exit 0")
    fail = True
call = re.search(rb"l4: host call us ([0-9]+)", log)
if b"smpinit: stall ok" not in log:
    print("FAIL: a thread stuck on a host pipe stopped the others:",
          b" ".join(re.findall(rb"smpinit: FAIL [^\n]*", log)).decode(errors="replace"))
    fail = True
if call is None:
    print("FAIL: no host call time beside the stuck threads")
    fail = True
if fail:
    sys.exit(1)
print("PASS: workers on vCPUs", b" ".join(cpus).decode() + ", futex ping-pong, shootdown,",
      "four vCPUs took", scale, "per mille of one vCPU's time (", works[4] // 1000, "ms against",
      works[1] // 1000, "ms), a host call beside stuck threads",
      int(call.group(1)), "us")
PY
status=$?
if [ "$status" -ne 0 ]; then
    echo "----- serial -----"
    tail -n 160 "$LOG" || true
    exit 1
fi
exit 0
