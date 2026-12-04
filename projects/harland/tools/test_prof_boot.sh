#!/bin/bash
# The in-OS profiler end to end (docs/PROFILING.md): one boot of the Harland
# kernel where indium's /bin/init runs `/bin/prof /test/prof_target` as the
# boot's one job (the ESP's harland/cmdline is `-- run=/bin/prof
# /test/prof_target`, projects/indium/docs/DISTRIBUTION.md section 7.4).
#
# prof starts prof_target, has the kernel's sampler profile it, and drains
# the samples onto the console (COM1) as `@prof` frames while it runs. The
# host then reads the captured serial log with rprof (projects/rdb) against
# the image's own prof_target.elf, naming each sample by function and DWARF
# source line, and writes the callgrind file. The boot passes when:
#
#   - init reports `/bin/prof` exited 0 and the machine powers off cleanly,
#     with no kernel exception or panic and no process killed for a fault;
#   - rprof finds a whole session (begin and end frames) with samples, every
#     data frame arrived and none was damaged;
#   - the hottest function is prof_target's hot_loop, at a line of
#     prof_target.ritz, and the callgrind file carries its cost under
#     fn=hot_loop.
#
# KVM (-accel kvm -cpu host) where /dev/kvm opens, else TCG, said up front;
# the timer samples either way.
#
# rprof is a host tool the boot only runs: build the rdb package first.
#
# Usage: tools/test_prof_boot.sh
#        SKIP_BUILD=1   consume the existing out/<compiler>/<profile>/ image
#                       read-only
#        BOOT_TIMEOUT=N  seconds the boot may take (default 180; TCG: x4)
#        KEEP_WORK=DIR   copy the serial log, the report and the callgrind
#                        file into DIR
#        OVMF_CODE=F     OVMF firmware (default: search the usual paths)
#
# Exit: 0 pass; 1 a check or a build failed; 3 a required tool is missing
# (SETUP ERROR).

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HARLAND_DIR="$(dirname "$SCRIPT_DIR")"
PROJECTS_DIR="$(dirname "$HARLAND_DIR")"
ROOT_DIR="$(dirname "$PROJECTS_DIR")"
TIMEOUT="${BOOT_TIMEOUT:-180}"
RPROF="$PROJECTS_DIR/rdb/build/debug/rprof"
TARGET_SOURCE="prof_target.ritz"

EXIT_SETUP=3
setup_error() { echo "SETUP ERROR: $*" >&2; exit "$EXIT_SETUP"; }

command -v qemu-system-x86_64 >/dev/null || setup_error "qemu-system-x86_64 not found"
command -v qemu-img >/dev/null || setup_error "qemu-img not found (qemu-utils)"
command -v python3 >/dev/null || setup_error "python3 not found"
if [ -n "${OVMF_CODE:-}" ]; then
    [ -f "$OVMF_CODE" ] || setup_error "OVMF firmware not found: $OVMF_CODE"
else
    for p in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/x64/OVMF_CODE.4m.fd; do
        if [ -f "$p" ]; then OVMF_CODE="$p"; break; fi
    done
    [ -n "${OVMF_CODE:-}" ] || setup_error "OVMF firmware not found"
fi

ACCEL=(-cpu Haswell-v1) MODE=TCG
if ( exec 3<>/dev/kvm ) 2>/dev/null \
    && printf 'quit\n' | timeout 60 qemu-system-x86_64 -accel kvm -machine none \
        -display none -nodefaults -monitor stdio >/dev/null 2>&1; then
    ACCEL=(-accel kvm -cpu host) MODE=KVM
    echo "boot: KVM"
else
    TIMEOUT=$((TIMEOUT * 4))
    echo "boot: TCG (KVM unavailable)"
fi

# The OS image in out/<compiler>/<profile>/, built once per compiler per
# gate by indium/tools/build_os.sh and consumed read-only here.
. "$HARLAND_DIR/tools/os_out.sh"
os_out_build

[ -x "$RPROF" ] || { echo "FAIL: not built: $RPROF (build the rdb package first)"; exit 1; }
for f in "$KERNEL_ELF" "$LOADER_EFI"; do
    [ -f "$f" ] || { echo "FAIL: not built: $f"; exit 1; }
done
[ -f "$INITRAMFS_BIN/prof.elf" ] || { echo "FAIL: not in the packaged image: /bin/prof"; exit 1; }
TARGET_ELF="$INITRAMFS_TEST/prof_target.elf"
[ -f "$TARGET_ELF" ] || { echo "FAIL: not in the packaged image: /test/prof_target"; exit 1; }

WORK="$(mktemp -d)"
trap '[ -n "${KEEP_WORK:-}" ] && mkdir -p "$KEEP_WORK" && cp "$WORK"/prof_boot.log "$WORK"/rprof.out "$WORK"/callgrind.out "$KEEP_WORK"/ 2>/dev/null; rm -rf "$WORK"' EXIT
python3 "$HARLAND_DIR/tools/mkinitramfs.py" --bin-dir "$INITRAMFS_BIN" --test-dir "$INITRAMFS_TEST" \
    --output "$WORK/initramfs.qcow2" >/dev/null || { echo "FAIL: mkinitramfs failed"; exit 1; }

ESP="$WORK/esp"
mkdir -p "$ESP/EFI/BOOT" "$ESP/harland"
cp "$LOADER_EFI" "$ESP/EFI/BOOT/BOOTX64.EFI"
cp "$KERNEL_ELF" "$ESP/harland/kernel.elf"
printf '%s\n' "-- run=/bin/prof /test/prof_target" > "$ESP/harland/cmdline"
VARS=()
for p in "${OVMF_CODE/CODE/VARS}" /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do
    if [ -f "$p" ]; then
        cp "$p" "$WORK/vars.fd"
        VARS=(-drive "if=pflash,format=raw,file=$WORK/vars.fd")
        break
    fi
done

LOG="$WORK/prof_boot.log"
echo "--- boot: prof /test/prof_target (timeout ${TIMEOUT}s)"
timeout "$TIMEOUT" qemu-system-x86_64 -audio none "${ACCEL[@]}" -smp 2 -m 2G \
    -display none -no-reboot -monitor none -serial "file:$LOG" \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" "${VARS[@]}" \
    -drive "format=raw,file=fat:rw:$ESP" \
    -device virtio-blk-pci,drive=initramfs \
    -drive "file=$WORK/initramfs.qcow2,format=qcow2,if=none,id=initramfs"
qrc=$?

rc=0
fail() { echo "FAIL: $*"; rc=1; }
if [ "$qrc" -eq 124 ]; then
    fail "the boot did not power off within ${TIMEOUT}s"
elif [ "$qrc" -ne 0 ]; then
    fail "QEMU exited $qrc"
fi
if grep -aqE "KERNEL PANIC|!!! EXCEPTION !!!" "$LOG"; then
    fail "kernel exception or panic on the serial console"
fi
if grep -aqF "[fault]" "$LOG"; then
    fail "a process faulted: $(grep -aF "[fault]" "$LOG" | head -1 | tr -d '\r')"
fi
grep -aqF "[prof_target] " "$LOG" || fail "prof_target never reported its rounds"
grep -aqF "[init] run /bin/prof exited 0" "$LOG" \
    || fail "init's run mode did not report /bin/prof's exit 0"

REPORT="$WORK/rprof.out"
CALLGRIND="$WORK/callgrind.out"
if "$RPROF" --callgrind "$CALLGRIND" "$TARGET_ELF" "$LOG" > "$REPORT" 2>&1; then
    cat "$REPORT"
    python3 -I - "$REPORT" "$CALLGRIND" "$TARGET_SOURCE" <<'PY' || rc=1
import re
import sys

report = open(sys.argv[1]).read()
callgrind = open(sys.argv[2]).read()
source = sys.argv[3]
failures = []

header = re.search(r"rprof: pid \d+, (timer|pmu): (\d+) samples; frames (\d+) of (\d+), "
                   r"damaged lines (\d+);", report)
if not header:
    failures.append("no rprof header line")
else:
    samples, got, sent, damaged = (int(header.group(i)) for i in (2, 3, 4, 5))
    if samples == 0:
        failures.append("the session has no samples")
    if got != sent:
        failures.append(f"{sent - got} of {sent} data frames never arrived whole")
    if damaged:
        failures.append(f"{damaged} damaged profile lines")

funcs = report.split("\nfunctions\n", 1)[-1].split("\n\n", 1)[0].splitlines()[1:]
top = funcs[0].split()[-1] if funcs else ""
if top != "hot_loop":
    failures.append(f"the hottest function is {top!r}, not hot_loop")

lines = report.split("\nsource lines\n", 1)[-1].split("\n\n", 1)[0].splitlines()[1:]
hot = [l for l in lines if l.endswith("  hot_loop")]
if not hot or not re.search(re.escape(source) + r":\d+  hot_loop$", hot[0]):
    failures.append(f"hot_loop's hits are not at a line of {source}")

if not re.search(r"^fn=hot_loop\n\d+ \d+$", callgrind, re.M):
    failures.append("the callgrind file has no cost line under fn=hot_loop")
if not callgrind.startswith("# callgrind format\n") or "\nevents: Samples\n" not in callgrind:
    failures.append("the callgrind file has no callgrind header")

if failures:
    for f in failures:
        print("FAIL: " + f)
    sys.exit(1)
PY
else
    cat "$REPORT"
    fail "rprof found no whole profile in the serial log"
fi

if [ "$rc" -ne 0 ]; then
    echo "----- serial tail -----"
    tail -c 3000 "$LOG" | tr -d '\r'
    echo
    echo "-----------------------"
    exit 1
fi
echo "PASS: /test/prof_target profiled on Harland and rendered on the host ($MODE)"
exit 0
